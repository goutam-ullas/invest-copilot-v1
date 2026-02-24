import io
import pandas as pd
from datetime import datetime, timezone
from sqlalchemy import text

from ..db import get_engine
from ..core.config import settings

REQUIRED_COLS = {"symbol", "qty"}


def _to_float_or_default(value, default: float = 0.0) -> float:
    try:
        if pd.isna(value):
            return default
        return float(value)
    except Exception:
        return default

def import_positions_csv(content_bytes: bytes, filename: str, account_id: str | None = None) -> dict:
    """
    Supports a simple CSV with columns like:
    symbol,qty,avg_cost,mkt_price,mkt_value,currency

    Any missing optional columns are defaulted.
    """
    engine = get_engine()
    buf = io.BytesIO(content_bytes)
    df = pd.read_csv(buf)

    missing = REQUIRED_COLS - set(df.columns.str.lower())
    # normalize cols to lower
    df.columns = [c.strip().lower() for c in df.columns]
    missing = REQUIRED_COLS - set(df.columns)
    if missing:
        return {"ok": False, "error": f"CSV missing columns: {sorted(list(missing))}"}

    # Numeric coercion (preserve unknown avg_cost before fallback)
    df["qty"] = pd.to_numeric(df["qty"], errors="coerce").fillna(0.0)
    if "avg_cost" not in df.columns:
        df["avg_cost"] = pd.NA
    else:
        df["avg_cost"] = pd.to_numeric(df["avg_cost"], errors="coerce")
    if "mkt_price" in df.columns:
        df["mkt_price"] = pd.to_numeric(df["mkt_price"], errors="coerce")
    else:
        df["mkt_price"] = 0.0
    if "mkt_value" in df.columns:
        df["mkt_value"] = pd.to_numeric(df["mkt_value"], errors="coerce")
    else:
        df["mkt_value"] = pd.NA
    if "currency" not in df.columns:
        df["currency"] = "USD"

    symbols = df["symbol"].astype(str).str.strip().str.upper()
    missing_avg_mask = df["avg_cost"].isna() | (pd.to_numeric(df["avg_cost"], errors="coerce").fillna(0.0) <= 0)
    missing_avg_symbols = sorted(set(symbols[missing_avg_mask].tolist()))

    # Storage fallback defaults
    df["avg_cost"] = pd.to_numeric(df["avg_cost"], errors="coerce").fillna(0.0)
    df["mkt_price"] = pd.to_numeric(df["mkt_price"], errors="coerce").fillna(0.0)
    df["mkt_value"] = pd.to_numeric(df["mkt_value"], errors="coerce")
    df["mkt_value"] = df["mkt_value"].where(df["mkt_value"].notna(), df["qty"] * df["mkt_price"])

    df["account_id"] = account_id or settings.DEFAULT_ACCOUNT_ID
    now = datetime.now(timezone.utc)

    with engine.begin() as conn:
        for _, r in df.iterrows():
            conn.execute(text("""
                INSERT INTO portfolio_positions (
                    account_id, symbol, qty, avg_cost, mkt_price, mkt_value, currency, updated_at
                ) VALUES (
                    :account_id, :symbol, :qty, :avg_cost, :mkt_price, :mkt_value, :currency, :updated_at
                )
                ON CONFLICT (account_id, symbol) DO UPDATE SET
                    qty        = EXCLUDED.qty,
                    avg_cost   = EXCLUDED.avg_cost,
                    mkt_price  = EXCLUDED.mkt_price,
                    mkt_value  = EXCLUDED.mkt_value,
                    currency   = EXCLUDED.currency,
                    updated_at = EXCLUDED.updated_at;
            """), {
                "account_id": r["account_id"],
                "symbol": str(r["symbol"]).strip().upper(),
                "qty": _to_float_or_default(r["qty"], 0.0),
                "avg_cost": _to_float_or_default(r["avg_cost"], 0.0),
                "mkt_price": _to_float_or_default(r["mkt_price"], 0.0),
                "mkt_value": _to_float_or_default(r["mkt_value"], 0.0),
                "currency": str(r["currency"]),
                "updated_at": now
            })

    return {
        "ok": True,
        "rows_upserted": int(df.shape[0]),
        "cost_basis_missing_rows": int(missing_avg_mask.sum()),
        "cost_basis_missing_symbols": missing_avg_symbols[:25],
    }

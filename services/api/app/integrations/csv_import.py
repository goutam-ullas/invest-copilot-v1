import io
import pandas as pd
from datetime import datetime, timezone
from sqlalchemy import text

from ..db import get_engine
from ..core.config import settings

REQUIRED_COLS = {"symbol", "qty"}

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

    # Defaults
    if "avg_cost" not in df.columns: df["avg_cost"] = 0.0
    if "mkt_price" not in df.columns: df["mkt_price"] = 0.0
    if "mkt_value" not in df.columns: df["mkt_value"] = df["qty"] * df["mkt_price"]
    if "currency" not in df.columns: df["currency"] = "USD"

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
                "symbol": str(r["symbol"]).strip(),
                "qty": float(r["qty"]),
                "avg_cost": float(r["avg_cost"]),
                "mkt_price": float(r["mkt_price"]),
                "mkt_value": float(r["mkt_value"]),
                "currency": str(r["currency"]),
                "updated_at": now
            })

    return {"ok": True, "rows_upserted": int(df.shape[0])}

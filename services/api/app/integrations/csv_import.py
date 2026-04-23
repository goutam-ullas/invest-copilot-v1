from __future__ import annotations
import io
import logging
import os
import re
import uuid
import pandas as pd
from datetime import datetime, timezone, date
from sqlalchemy import text

from ..db import get_engine
from ..core.config import settings
from ..data.exchange_registry import parse_symbol, get_currency_for_symbol, get_region_for_symbol

log = logging.getLogger(__name__)
MKT_VALUE_REFRESH_ENABLED = os.getenv("MKT_VALUE_REFRESH_ENABLED", "1").lower() in ("1", "true", "yes")

REQUIRED_POSITIONS_COLS = {"symbol", "qty"}
REQUIRED_LOTS_COLS = {"symbol", "action", "qty", "price"}

# Phase 7.24/Bug 3 — crypto symbols are silently broken in the equity pipeline.
# They have no sector tagged, no consensus targets, no proper quote feed (equity
# quote APIs return 0 or a stale number), and no LA coverage. Strip them at
# ingest and surface a clear error until proper crypto support ships. Keep the
# list broad: bare tickers (BTC), Yahoo-style pairs (BTC-USD), Coinbase-style
# (BTC/USD). Extend as needed but only with user-facing crypto assets — ETF
# wrappers (BITO, IBIT, FBTC) are equities and flow through the normal path.
_CRYPTO_TICKERS: set[str] = {
    "BTC", "ETH", "SOL", "ADA", "DOT", "DOGE", "XRP", "LTC", "AVAX", "MATIC",
    "LINK", "UNI", "XLM", "ATOM", "ALGO", "NEAR", "FIL", "ETC", "BCH", "XTZ",
    "SHIB", "PEPE", "TRX", "TON", "SUI", "APT", "ARB", "OP", "INJ", "TIA",
    "USDT", "USDC", "DAI", "BUSD",
}


def _is_crypto_symbol(sym: str) -> bool:
    """Return True if `sym` looks like a crypto asset that cannot be analyzed
    through the equity pipeline. Matches bare tickers (BTC) + common pair
    suffixes (BTC-USD, BTC/USD, BTCUSDT)."""
    s = (sym or "").strip().upper()
    if not s:
        return False
    # Strip common pair suffixes
    for sep in ("-", "/", "_"):
        if sep in s:
            head = s.split(sep, 1)[0]
            if head in _CRYPTO_TICKERS:
                return True
    if s in _CRYPTO_TICKERS:
        return True
    # Binance-style "BTCUSDT" / "ETHUSDT"
    for quote in ("USDT", "USD", "USDC", "BUSD"):
        if s.endswith(quote) and len(s) > len(quote):
            head = s[:-len(quote)]
            if head in _CRYPTO_TICKERS:
                return True
    return False

# Column alias mapping: common CSV header variants → canonical names
_POSITIONS_COL_ALIASES: dict[str, str] = {
    "ticker": "symbol",
    "stock": "symbol",
    "quantity": "qty",
    "shares": "qty",
    "units": "qty",
    "avg_cost_usd": "avg_cost",
    "cost": "avg_cost",
    "avg_price": "avg_cost",
    "cost_basis": "avg_cost",
    "average_cost": "avg_cost",
    # Phase 7.33 — accept common names for the lot-opening date so
    # split-aware adjustment has a source of truth per position.
    "acquired_at": "purchase_date",
    "acquired_on": "purchase_date",
    "acquired": "purchase_date",
    "date_acquired": "purchase_date",
    "date": "purchase_date",
    "trade_date": "purchase_date",
    "buy_date": "purchase_date",
    "open_date": "purchase_date",
}


def _normalize_columns(df: pd.DataFrame, apply_aliases: bool = True) -> pd.DataFrame:
    """Normalize column names: lowercase, replace special chars with _, apply aliases."""
    df.columns = [re.sub(r'[^a-z0-9]+', '_', c.strip().lower()).strip('_') for c in df.columns]
    if apply_aliases:
        df.columns = [_POSITIONS_COL_ALIASES.get(c, c) for c in df.columns]
    return df


def _to_float_or_default(value, default: float = 0.0) -> float:
    try:
        if pd.isna(value):
            return default
        return float(value)
    except Exception:
        return default


def _detect_format(columns: list[str]) -> str:
    """
    Return 'lots' if the CSV looks like a transaction feed, else 'positions'.
    Transaction CSVs have an 'action' column (buy/sell) plus a date column.
    """
    cols = {c.strip().lower() for c in columns}
    has_action = "action" in cols
    has_date = bool(cols & {"date", "trade_date", "transaction_date"})
    if has_action and has_date:
        return "lots"
    return "positions"


def _import_positions(df: pd.DataFrame, account_id: str, user_id: str, engine) -> dict:
    missing = REQUIRED_POSITIONS_COLS - set(df.columns)
    if missing:
        return {"ok": False, "error": f"CSV missing columns: {sorted(list(missing))}"}

    # Phase 7.24/Bug 3 — drop crypto rows before aggregation so they never
    # reach portfolio_positions. Equity quote/sector pipelines can't price
    # or classify them; silently keeping them produced "Financial Services —
    # $32 BTC" artifacts across the analytics surface.
    if "symbol" in df.columns:
        sym_upper = df["symbol"].astype(str).str.strip().str.upper()
        crypto_mask = sym_upper.map(_is_crypto_symbol)
        skipped_crypto = sorted(set(sym_upper[crypto_mask].tolist()))
        if len(skipped_crypto) > 0:
            df = df.loc[~crypto_mask].reset_index(drop=True)
    else:
        skipped_crypto = []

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
    # Phase 7.33 — optional `purchase_date` column. Accepts any shape
    # pandas can coerce to datetime (ISO, US, dayfirst handled by the
    # default tolerant parser). Missing / unparseable → NaT → stored
    # as SQL NULL; legacy imports keep working.
    if "purchase_date" in df.columns:
        df["purchase_date"] = pd.to_datetime(
            df["purchase_date"], errors="coerce", format="mixed"
        ).dt.date
    else:
        df["purchase_date"] = None

    symbols = df["symbol"].astype(str).str.strip().str.upper()
    missing_avg_mask = df["avg_cost"].isna() | (pd.to_numeric(df["avg_cost"], errors="coerce").fillna(0.0) <= 0)
    missing_avg_symbols = sorted(set(symbols[missing_avg_mask].tolist()))

    df["avg_cost"] = pd.to_numeric(df["avg_cost"], errors="coerce").fillna(0.0)
    df["mkt_price"] = pd.to_numeric(df["mkt_price"], errors="coerce").fillna(0.0)
    df["mkt_value"] = pd.to_numeric(df["mkt_value"], errors="coerce")
    df["mkt_value"] = df["mkt_value"].where(df["mkt_value"].notna(), df["qty"] * df["mkt_price"])

    now = datetime.now(timezone.utc)
    intl_symbols: list[str] = []
    with engine.begin() as conn:
        for _, r in df.iterrows():
            sym = str(r["symbol"]).strip().upper()
            _, suffix = parse_symbol(sym)
            local_ccy = get_currency_for_symbol(sym) if suffix else str(r["currency"])
            region = get_region_for_symbol(sym)
            if suffix:
                intl_symbols.append(sym)
            pd_val = r.get("purchase_date")
            # pandas NaT is falsy but needs explicit handling.
            try:
                if pd_val is None or pd.isna(pd_val):
                    pd_val = None
            except Exception:
                pass
            conn.execute(text("""
                INSERT INTO portfolio_positions (
                    account_id, symbol, user_id, qty, avg_cost, mkt_price, mkt_value,
                    currency, updated_at, exchange_suffix, region, local_currency,
                    purchase_date
                ) VALUES (
                    :account_id, :symbol, :user_id, :qty, :avg_cost, :mkt_price, :mkt_value,
                    :currency, :updated_at, :exchange_suffix, :region, :local_currency,
                    :purchase_date
                )
                ON CONFLICT (account_id, symbol) DO UPDATE SET
                    user_id          = EXCLUDED.user_id,
                    qty              = EXCLUDED.qty,
                    avg_cost         = EXCLUDED.avg_cost,
                    mkt_price        = EXCLUDED.mkt_price,
                    mkt_value        = EXCLUDED.mkt_value,
                    currency         = EXCLUDED.currency,
                    updated_at       = EXCLUDED.updated_at,
                    exchange_suffix  = EXCLUDED.exchange_suffix,
                    region           = EXCLUDED.region,
                    local_currency   = EXCLUDED.local_currency,
                    purchase_date    = COALESCE(EXCLUDED.purchase_date, portfolio_positions.purchase_date);
            """), {
                "account_id": account_id,
                "symbol": sym,
                "user_id": user_id,
                "qty": _to_float_or_default(r["qty"], 0.0),
                "avg_cost": _to_float_or_default(r["avg_cost"], 0.0),
                "mkt_price": _to_float_or_default(r["mkt_price"], 0.0),
                "mkt_value": _to_float_or_default(r["mkt_value"], 0.0),
                "currency": str(r["currency"]),
                "updated_at": now,
                "exchange_suffix": suffix,
                "region": region,
                "local_currency": local_ccy,
                "purchase_date": pd_val,
            })

    return {
        "ok": True,
        "format": "positions",
        "rows_upserted": int(df.shape[0]),
        "cost_basis_missing_rows": int(missing_avg_mask.sum()),
        "cost_basis_missing_symbols": missing_avg_symbols[:25],
        "international_symbols": intl_symbols[:50],
        # Phase 7.24/Bug 3 — surface skipped crypto so the UI can show a
        # "Crypto holdings not analyzed — X, Y, Z" chip rather than silently
        # dropping them.
        "skipped_crypto_symbols": skipped_crypto,
    }


def _import_lots(df: pd.DataFrame, account_id: str, user_id: str, engine) -> dict:
    missing = REQUIRED_LOTS_COLS - set(df.columns)
    if missing:
        return {"ok": False, "error": f"Lots CSV missing columns: {sorted(list(missing))}"}

    # Normalise date column name
    date_col = next((c for c in df.columns if c in {"date", "trade_date", "transaction_date"}), None)
    if date_col:
        df = df.rename(columns={date_col: "trade_date"})

    df["qty"] = pd.to_numeric(df["qty"], errors="coerce").fillna(0.0)
    df["price"] = pd.to_numeric(df["price"], errors="coerce").fillna(0.0)
    df["action"] = df["action"].astype(str).str.strip().str.lower()
    df["symbol"] = df["symbol"].astype(str).str.strip().str.upper()

    # Phase 7.24/Bug 3 — drop crypto lots up-front; same rationale as
    # _import_positions. Surface the dropped set in the return payload.
    crypto_mask_lots = df["symbol"].map(_is_crypto_symbol)
    skipped_crypto_lots = sorted(set(df.loc[crypto_mask_lots, "symbol"].tolist()))
    if len(skipped_crypto_lots) > 0:
        df = df.loc[~crypto_mask_lots].reset_index(drop=True)

    if "notes" not in df.columns:
        df["notes"] = None

    now = datetime.now(timezone.utc)
    rows_inserted = 0

    with engine.begin() as conn:
        for _, r in df.iterrows():
            action = str(r["action"]).lower()
            if action not in ("buy", "sell"):
                continue
            qty = _to_float_or_default(r["qty"], 0.0)
            price = _to_float_or_default(r["price"], 0.0)
            if qty <= 0 or price <= 0:
                continue

            # Parse trade_date
            try:
                td = pd.to_datetime(r["trade_date"]).date().isoformat()
            except Exception:
                td = date.today().isoformat()

            lot_id = str(uuid.uuid4())
            conn.execute(text("""
                INSERT INTO portfolio_lots (lot_id, user_id, account_id, symbol, action, qty, price, trade_date, notes, source, created_at)
                VALUES (:lot_id, :user_id, :account_id, :symbol, :action, :qty, :price, :trade_date, :notes, :source, :created_at)
            """), {
                "lot_id": lot_id,
                "user_id": user_id,
                "account_id": account_id,
                "symbol": str(r["symbol"]),
                "action": action,
                "qty": qty,
                "price": price,
                "trade_date": td,
                "notes": r.get("notes") if pd.notna(r.get("notes", None)) else None,
                "source": "csv",
                "created_at": now,
            })
            rows_inserted += 1

        # Recompute portfolio_positions from lots
        _recompute_positions_from_lots(conn, user_id=user_id, account_id=account_id, now=now)

    return {
        "ok": True,
        "format": "lots",
        "rows_inserted": rows_inserted,
        "cost_basis_missing_rows": 0,
        "cost_basis_missing_symbols": [],
        "skipped_crypto_symbols": skipped_crypto_lots,
    }


def _recompute_positions_from_lots(conn, user_id: str, account_id: str, now) -> None:
    """
    Aggregate portfolio_lots into portfolio_positions:
      net_qty = SUM(buy_qty) - SUM(sell_qty)
      avg_cost = weighted average cost of remaining buy lots (FIFO approximation)
    """
    rows = conn.execute(text("""
        SELECT symbol,
               SUM(CASE WHEN action='buy' THEN qty ELSE 0 END)  AS total_buy_qty,
               SUM(CASE WHEN action='sell' THEN qty ELSE 0 END) AS total_sell_qty,
               SUM(CASE WHEN action='buy' THEN qty * price ELSE 0 END) AS total_buy_cost
        FROM portfolio_lots
        WHERE user_id = :user_id AND account_id = :account_id
        GROUP BY symbol
    """), {"user_id": user_id, "account_id": account_id}).mappings().all()

    for row in rows:
        sym = str(row["symbol"]).upper().strip()
        buy_qty = float(row["total_buy_qty"] or 0.0)
        sell_qty = float(row["total_sell_qty"] or 0.0)
        net_qty = buy_qty - sell_qty
        buy_cost = float(row["total_buy_cost"] or 0.0)
        avg_cost = (buy_cost / buy_qty) if buy_qty > 0 else 0.0

        conn.execute(text("""
            INSERT INTO portfolio_positions (account_id, symbol, user_id, qty, avg_cost, updated_at)
            VALUES (:account_id, :symbol, :user_id, :qty, :avg_cost, :updated_at)
            ON CONFLICT (account_id, symbol) DO UPDATE SET
                user_id    = EXCLUDED.user_id,
                qty        = EXCLUDED.qty,
                avg_cost   = EXCLUDED.avg_cost,
                updated_at = EXCLUDED.updated_at
        """), {
            "account_id": account_id,
            "symbol": sym,
            "user_id": user_id,
            "qty": round(net_qty, 6),
            "avg_cost": round(avg_cost, 6),
            "updated_at": now,
        })


def import_positions_csv(
    content_bytes: bytes,
    filename: str,
    account_id: str | None = None,
    user_id: str | None = None,
) -> dict:
    """
    Accepts two CSV formats:
    - Positions snapshot: symbol, qty, [avg_cost, mkt_price, mkt_value, currency]
    - Transaction lots:   symbol, action, qty, price, date/trade_date, [notes]
    Format is auto-detected from column names.
    """
    engine = get_engine()
    buf = io.BytesIO(content_bytes)
    df = pd.read_csv(buf)
    # Normalize headers: lowercase, replace special chars, apply aliases
    df = _normalize_columns(df, apply_aliases=False)
    fmt = _detect_format(df.columns.tolist())

    # Apply column aliases only for positions format (lots have their own columns)
    if fmt == "positions":
        df.columns = [_POSITIONS_COL_ALIASES.get(c, c) for c in df.columns]

    from ..core.config import settings
    acct = settings.DEFAULT_ACCOUNT_ID
    uid = user_id or "default"

    if fmt == "lots":
        result = _import_lots(df, account_id=acct, user_id=uid, engine=engine)
    else:
        result = _import_positions(df, account_id=acct, user_id=uid, engine=engine)

    # Post-import: enrich mkt_value with latest market prices
    if result.get("ok") and MKT_VALUE_REFRESH_ENABLED:
        try:
            enriched = enrich_mkt_values(account_id=acct, user_id=uid)
            result["mkt_value_enriched"] = enriched.get("enriched", 0)
        except Exception as e:
            log.warning("post-import mkt_value enrichment failed: %s", e)

    return result


def enrich_mkt_values(
    account_id: str = "primary",
    user_id: str | None = None,
    region: str = "us",
) -> dict:
    """
    Fill mkt_price and mkt_value for positions missing market price data.
    Uses latest close from market_price_daily, falling back to external providers.
    Returns {"ok": bool, "enriched": int}. Never raises.
    """
    if not MKT_VALUE_REFRESH_ENABLED:
        return {"ok": True, "enriched": 0, "skipped": True}
    try:
        eng = get_engine()
        with eng.connect() as conn:
            # Find positions needing enrichment
            uid_filter = "AND user_id = :uid" if user_id else ""
            rows = conn.execute(text(f"""
                SELECT symbol, qty FROM portfolio_positions
                WHERE account_id = :acct {uid_filter}
                  AND COALESCE(qty, 0) > 0
                  AND (mkt_price IS NULL OR mkt_price <= 0)
            """), {"acct": account_id, **({"uid": user_id} if user_id else {})}).fetchall()

            if not rows:
                return {"ok": True, "enriched": 0}

            symbols = [str(r[0]).upper() for r in rows]
            qty_map = {str(r[0]).upper(): float(r[1] or 0) for r in rows}

            # Batch fetch latest prices from market_price_daily
            from ..engines.portfolio_metrics import _latest_price_by_symbol
            price_map = _latest_price_by_symbol(region, symbols)

            # Fallback: fetch live price for symbols not in DB
            missing = [s for s in symbols if s not in price_map]
            if missing:
                try:
                    from ..data.market_data import fetch_price_snapshot
                    for sym in missing[:20]:  # cap live fetches
                        snap = fetch_price_snapshot(sym, region=region)
                        if snap and snap.price and snap.price > 0:
                            price_map[sym] = snap.price
                except Exception as e:
                    log.warning("live price fallback failed: %s", e)

            # Update positions
            enriched = 0
            for sym in symbols:
                price = price_map.get(sym)
                if not price or price <= 0:
                    continue
                qty = qty_map.get(sym, 0)
                mkt_val = qty * price
                conn.execute(text(f"""
                    UPDATE portfolio_positions
                    SET mkt_price = :price, mkt_value = :val
                    WHERE account_id = :acct AND symbol = :sym
                      {uid_filter}
                """), {"price": price, "val": mkt_val, "acct": account_id,
                       "sym": sym, **({"uid": user_id} if user_id else {})})
                enriched += 1
            conn.commit()
            return {"ok": True, "enriched": enriched}
    except Exception as e:
        log.warning("enrich_mkt_values failed: %s", e)
        return {"ok": False, "error": str(e)}

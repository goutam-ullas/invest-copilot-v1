# app/integrations/broker_sync_utils.py
"""
Shared utilities for broker sync operations (Plaid, Schwab).
Handles upserting positions and inserting new lots into the DB.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone

from sqlalchemy import text

logger = logging.getLogger(__name__)


def upsert_broker_positions(
    conn,
    positions: list[dict],
    account_id: str,
    user_id: str,
    source: str,
) -> int:
    """
    Bulk upsert a list of positions to portfolio_positions.
    Each position dict must have: symbol, qty, avg_cost, mkt_price (all optional except symbol/qty).
    Returns count of rows upserted.
    """
    if not positions:
        return 0

    # Phase 7.24/Bug 3 — guard against crypto leaking in via broker sync.
    # Plaid + Schwab can both return crypto positions; they don't fit the
    # equity analysis pipeline (no sector, no consensus, no proper quote
    # feed). Import the check from csv_import so there's one source of truth.
    try:
        from .csv_import import _is_crypto_symbol
    except Exception:
        _is_crypto_symbol = lambda _s: False  # noqa: E731

    now = datetime.now(timezone.utc)
    count = 0
    skipped_crypto: list[str] = []
    for pos in positions:
        sym = str(pos.get("symbol", "")).upper().strip()
        if not sym:
            continue
        if len(sym) > 10 or _is_crypto_symbol(sym):
            skipped_crypto.append(sym)
            continue
        qty = float(pos.get("qty") or 0.0)
        avg_cost_raw = pos.get("avg_cost")
        avg_cost = float(avg_cost_raw) if avg_cost_raw is not None else None
        mkt_price = float(pos.get("mkt_price") or 0.0)
        mkt_value = round(qty * mkt_price, 4) if mkt_price else 0.0
        currency = str(pos.get("currency") or "USD")

        conn.execute(text("""
            INSERT INTO portfolio_positions
                (account_id, symbol, user_id, qty, avg_cost, mkt_price, mkt_value, currency, updated_at, source)
            VALUES
                (:account_id, :symbol, :user_id, :qty, :avg_cost, :mkt_price, :mkt_value, :currency, :updated_at, :source)
            ON CONFLICT (account_id, symbol, user_id) DO UPDATE SET
                qty        = EXCLUDED.qty,
                avg_cost   = EXCLUDED.avg_cost,
                mkt_price  = EXCLUDED.mkt_price,
                mkt_value  = EXCLUDED.mkt_value,
                currency   = EXCLUDED.currency,
                updated_at = EXCLUDED.updated_at,
                source     = EXCLUDED.source
        """), {
            "account_id": account_id,
            "symbol": sym,
            "user_id": user_id,
            "qty": round(qty, 6),
            "avg_cost": round(avg_cost, 6) if avg_cost is not None else None,
            "mkt_price": round(mkt_price, 6),
            "mkt_value": round(mkt_value, 4),
            "currency": currency,
            "updated_at": now,
            "source": source,
        })
        count += 1

    if skipped_crypto:
        logger.info(
            "broker_sync(%s): skipped %d crypto positions (%s) — not supported by equity pipeline",
            source, len(skipped_crypto), ",".join(sorted(set(skipped_crypto))[:10]),
        )

    return count


def insert_new_lots(
    conn,
    lots: list[dict],
    account_id: str,
    user_id: str,
    source: str,
) -> int:
    """
    Insert new transaction lots into portfolio_lots.
    Each lot dict must have: lot_id (dedup key), symbol, action, qty, price, trade_date.
    Uses ON CONFLICT DO NOTHING to skip already-imported transactions.
    Returns count of newly inserted rows.
    """
    if not lots:
        return 0

    now = datetime.now(timezone.utc)
    inserted = 0
    for lot in lots:
        lot_id = str(lot.get("lot_id", "")).strip()
        sym = str(lot.get("symbol", "")).upper().strip()
        action = str(lot.get("action", "buy")).lower().strip()
        if not lot_id or not sym or action not in ("buy", "sell"):
            continue
        qty = float(lot.get("qty") or 0.0)
        price = float(lot.get("price") or 0.0)
        trade_date = str(lot.get("trade_date", ""))[:10]
        notes = lot.get("notes")

        if qty <= 0 or price <= 0 or not trade_date:
            continue

        # Content-based dedup: skip if an identical trade already exists under
        # a different lot_id (e.g. order ID vs activity ID for the same trade).
        existing = conn.execute(text("""
            SELECT 1 FROM portfolio_lots
            WHERE user_id = :user_id AND account_id = :account_id
              AND symbol = :symbol AND action = :action
              AND qty = :qty AND price = :price
              AND trade_date = CAST(:trade_date AS DATE)
            LIMIT 1
        """), {
            "user_id": user_id,
            "account_id": account_id,
            "symbol": sym,
            "action": action,
            "qty": round(qty, 6),
            "price": round(price, 6),
            "trade_date": trade_date,
        }).first()
        if existing:
            continue

        result = conn.execute(text("""
            INSERT INTO portfolio_lots
                (lot_id, user_id, account_id, symbol, action, qty, price, trade_date, notes, source, created_at)
            VALUES
                (:lot_id, :user_id, :account_id, :symbol, :action, :qty, :price, CAST(:trade_date AS DATE), :notes, :source, :created_at)
            ON CONFLICT (lot_id) DO NOTHING
        """), {
            "lot_id": lot_id,
            "user_id": user_id,
            "account_id": account_id,
            "symbol": sym,
            "action": action,
            "qty": round(qty, 6),
            "price": round(price, 6),
            "trade_date": trade_date,
            "notes": notes,
            "source": source,
            "created_at": now,
        })
        if result.rowcount:
            inserted += 1

    return inserted


def recompute_positions_for_account(conn, account_id: str, user_id: str) -> None:
    """
    Re-aggregate portfolio_positions from portfolio_lots for all symbols
    in the given account. Updates qty and avg_cost from lot history.
    """
    symbols_row = conn.execute(text("""
        SELECT DISTINCT symbol
        FROM portfolio_lots
        WHERE account_id = :acct AND user_id = :uid
    """), {"acct": account_id, "uid": user_id}).all()

    now = datetime.now(timezone.utc)

    for (sym,) in symbols_row:
        agg = conn.execute(text("""
            SELECT
                SUM(CASE WHEN action='buy'  THEN qty         ELSE 0 END) AS buy_qty,
                SUM(CASE WHEN action='sell' THEN qty         ELSE 0 END) AS sell_qty,
                SUM(CASE WHEN action='buy'  THEN qty * price ELSE 0 END) AS buy_cost
            FROM portfolio_lots
            WHERE user_id = :uid AND account_id = :acct AND symbol = :sym
        """), {"uid": user_id, "acct": account_id, "sym": sym}).mappings().first()

        buy_qty = float(agg["buy_qty"] or 0.0)
        sell_qty = float(agg["sell_qty"] or 0.0)
        net_qty = buy_qty - sell_qty
        buy_cost = float(agg["buy_cost"] or 0.0)
        avg_cost = (buy_cost / buy_qty) if buy_qty > 0 else 0.0

        conn.execute(text("""
            INSERT INTO portfolio_positions
                (account_id, symbol, user_id, qty, avg_cost, updated_at)
            VALUES
                (:account_id, :symbol, :user_id, :qty, :avg_cost, :updated_at)
            ON CONFLICT (account_id, symbol, user_id) DO UPDATE SET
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

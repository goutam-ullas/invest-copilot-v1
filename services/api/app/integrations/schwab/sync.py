# app/integrations/schwab/sync.py
"""
Sync a Schwab connection: refresh token if expired, fetch positions + transactions,
upsert into portfolio_positions and portfolio_lots.
"""
from __future__ import annotations

import logging
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import text
from sqlalchemy.engine import Engine

from ...db import get_engine
from ..broker_crypto import decrypt_token, encrypt_token
from ..broker_sync_utils import (
    insert_new_lots,
    recompute_positions_for_account,
    upsert_broker_positions,
)
from . import client as schwab_client

logger = logging.getLogger(__name__)

_FIRST_SYNC_DAYS = 730  # 2 years
_REFRESH_DAYS = 90


def sync_schwab_connection(
    connection_id: str,
    user_id: str,
    engine: Engine | None = None,
) -> dict:
    """Sync a Schwab connection. Returns dict with sync stats."""
    eng = engine or get_engine()

    # 1. Load connection row
    with eng.connect() as conn:
        row = conn.execute(
            text(
                """
                SELECT access_token_enc, refresh_token_enc, token_expires_at,
                       account_id, broker_account_ref, last_sync_at
                FROM broker_connections
                WHERE connection_id = :cid AND user_id = :uid AND status != 'disconnected'
                """
            ),
            {"cid": connection_id, "uid": user_id},
        ).mappings().first()

    if not row:
        raise ValueError(f"Connection {connection_id} not found for user {user_id}")

    access_token = decrypt_token(row["access_token_enc"])
    refresh_token_enc = row["refresh_token_enc"]
    token_expires_at = row["token_expires_at"]
    account_id = row["account_id"]
    account_hash = row["broker_account_ref"] or ""
    last_sync_at = row["last_sync_at"]

    now = datetime.now(timezone.utc)

    # 2. Refresh access token if expired (or within 60s of expiry)
    if token_expires_at and token_expires_at <= now + timedelta(seconds=60):
        logger.info("Refreshing Schwab access token for connection %s", connection_id)
        refresh_token = decrypt_token(refresh_token_enc)
        new_tokens = schwab_client.refresh_access_token(refresh_token)
        access_token = new_tokens["access_token"]
        expires_in = int(new_tokens.get("expires_in", 1800))
        new_expires_at = now + timedelta(seconds=expires_in)

        with eng.begin() as conn:
            conn.execute(
                text(
                    """
                    UPDATE broker_connections
                    SET access_token_enc = :atk, token_expires_at = :exp, updated_at = :now
                    WHERE connection_id = :cid
                    """
                ),
                {
                    "atk": encrypt_token(access_token),
                    "exp": new_expires_at,
                    "now": now,
                    "cid": connection_id,
                },
            )

    # 3. Fetch positions
    raw_positions = schwab_client.get_positions(access_token, account_hash)
    positions: list[dict] = []
    for pos in raw_positions:
        instrument = pos.get("instrument", {})
        symbol = instrument.get("symbol", "").strip().upper()
        if not symbol:
            continue
        long_qty = float(pos.get("longQuantity", 0) or 0)
        mkt_value = float(pos.get("marketValue", 0) or 0)
        mkt_price = (mkt_value / long_qty) if long_qty > 0 else 0.0
        avg_cost = float(pos.get("averagePrice", 0) or 0)
        positions.append({
            "symbol": symbol,
            "qty": long_qty,
            "mkt_price": mkt_price,
            "avg_cost": avg_cost,
        })

    # 4. Fetch transactions
    end_date = date.today()
    if last_sync_at:
        start_date = end_date - timedelta(days=_REFRESH_DAYS)
    else:
        start_date = end_date - timedelta(days=_FIRST_SYNC_DAYS)

    raw_txns = schwab_client.get_transactions(
        access_token, account_hash, str(start_date), str(end_date)
    )

    lots: list[dict] = []
    for t in raw_txns:
        t_type = str(t.get("type", "")).upper()
        if t_type != "TRADE":
            continue
        instruction = str(t.get("orderLeg", {}).get("instruction", "") or "").upper()
        if instruction not in ("BUY", "SELL"):
            # Try nested tradingActivity path
            ta = t.get("tradingActivity", {})
            instruction = str(ta.get("orderInstruction", "") or "").upper()
            if instruction not in ("BUY", "SELL"):
                continue

        txn_item = t.get("transactionItem", {})
        instrument = txn_item.get("instrument", {})
        symbol = instrument.get("symbol", "").strip().upper()
        if not symbol:
            continue

        qty = abs(float(txn_item.get("amount", 0) or 0))
        price = abs(float(txn_item.get("price", 0) or 0))
        trade_date = str(t.get("tradeDate", t.get("transactionDate", "")))[:10]
        txn_id = str(t.get("transactionId", "")).strip()

        if not txn_id or qty <= 0 or price <= 0 or not trade_date:
            continue

        lots.append({
            "lot_id": f"schwab_{txn_id}",
            "symbol": symbol,
            "action": instruction.lower(),
            "qty": qty,
            "price": price,
            "trade_date": trade_date,
        })

    # 5. Write to DB
    positions_upserted = 0
    lots_inserted = 0

    with eng.begin() as conn:
        positions_upserted = upsert_broker_positions(conn, positions, account_id, user_id, source="schwab")
        lots_inserted = insert_new_lots(conn, lots, account_id, user_id, source="schwab")
        if lots_inserted > 0:
            recompute_positions_for_account(conn, account_id, user_id)

    # 6. Update connection status
    with eng.begin() as conn:
        conn.execute(
            text(
                """
                UPDATE broker_connections
                SET status = 'active', last_sync_at = :now, last_error = NULL, updated_at = :now
                WHERE connection_id = :cid
                """
            ),
            {"now": now, "cid": connection_id},
        )

    logger.info(
        "Schwab sync complete: connection=%s positions=%d lots=%d",
        connection_id, positions_upserted, lots_inserted,
    )
    return {
        "ok": True,
        "positions_synced": positions_upserted,
        "lots_inserted": lots_inserted,
    }

# app/integrations/snaptrade/sync.py
"""
Sync a SnapTrade connection: fetch holdings + activities,
upsert into portfolio_positions and portfolio_lots.

Mirrors plaid/sync.py but uses SnapTrade's per-user userId/userSecret
instead of per-connection access tokens.
"""
from __future__ import annotations

import logging
from datetime import date, timedelta, datetime, timezone

from sqlalchemy import text
from sqlalchemy.engine import Engine

from ...db import get_engine
from ..broker_crypto import decrypt_token
from ..broker_sync_utils import (
    insert_new_lots,
    recompute_positions_for_account,
    upsert_broker_positions,
)
from . import client as snaptrade_client

logger = logging.getLogger(__name__)

# How far back to fetch activities on first sync vs refresh
_FIRST_SYNC_DAYS = 730  # 2 years
_REFRESH_DAYS = 90


def sync_snaptrade_connection(
    connection_id: str,
    user_id: str,
    engine: Engine | None = None,
) -> dict:
    """
    Sync a SnapTrade connection. Returns dict with sync stats.
    """
    eng = engine or get_engine()

    # 1. Load connection row
    with eng.connect() as conn:
        row = conn.execute(
            text(
                """
                SELECT account_id, snaptrade_account_id, last_sync_at
                FROM broker_connections
                WHERE connection_id = :cid AND user_id = :uid AND status != 'disconnected'
                """
            ),
            {"cid": connection_id, "uid": user_id},
        ).mappings().first()

    if not row:
        raise ValueError(f"Connection {connection_id} not found for user {user_id}")

    account_id = row["account_id"]
    snap_account_id = row["snaptrade_account_id"]
    last_sync_at = row["last_sync_at"]

    if not snap_account_id:
        raise ValueError(f"Connection {connection_id} has no snaptrade_account_id")

    # 2. Load SnapTrade user secrets
    with eng.connect() as conn:
        secret_row = conn.execute(
            text(
                """
                SELECT snaptrade_user_id, user_secret_enc
                FROM snaptrade_user_secrets
                WHERE user_id = :uid
                """
            ),
            {"uid": user_id},
        ).mappings().first()

    if not secret_row:
        raise ValueError(f"No SnapTrade registration found for user {user_id}")

    snap_user_id = secret_row["snaptrade_user_id"]
    user_secret = decrypt_token(secret_row["user_secret_enc"])

    # 3. Trigger transaction sync so SnapTrade pulls history from the brokerage.
    #    This is async — the data may not appear until the next sync cycle,
    #    but we call it every time to ensure the pipeline stays primed.
    snaptrade_client.trigger_transaction_sync(snap_user_id, user_secret)

    # 4. Fetch holdings → positions
    raw_positions = snaptrade_client.get_holdings(snap_user_id, user_secret, snap_account_id)

    positions: list[dict] = []
    for p in raw_positions:
        ticker = p.get("symbol")
        if not ticker:
            continue
        positions.append({
            "symbol": ticker,
            "qty": p.get("qty", 0),
            "mkt_price": p.get("mkt_price", 0),
            "avg_cost": p.get("avg_cost"),
        })

    # 5. Fetch activities → lots
    end_date = date.today()
    if last_sync_at:
        start_date = end_date - timedelta(days=_REFRESH_DAYS)
    else:
        start_date = end_date - timedelta(days=_FIRST_SYNC_DAYS)

    lots = snaptrade_client.get_activities(
        snap_user_id, user_secret, snap_account_id, start_date, end_date,
    )

    # 6. Write to DB using shared broker_sync_utils
    positions_upserted = 0
    lots_inserted = 0

    with eng.begin() as conn:
        positions_upserted = upsert_broker_positions(conn, positions, account_id, user_id, source="snaptrade")
        lots_inserted = insert_new_lots(conn, lots, account_id, user_id, source="snaptrade")
        if lots_inserted > 0:
            recompute_positions_for_account(conn, account_id, user_id)

    # 7. Update connection status
    now = datetime.now(timezone.utc)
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
        "SnapTrade sync complete: connection=%s positions=%d lots=%d",
        connection_id, positions_upserted, lots_inserted,
    )
    return {
        "ok": True,
        "positions_synced": positions_upserted,
        "lots_inserted": lots_inserted,
    }

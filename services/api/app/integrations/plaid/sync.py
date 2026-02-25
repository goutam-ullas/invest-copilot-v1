# app/integrations/plaid/sync.py
"""
Sync a Plaid investment connection: fetch holdings + transactions,
upsert into portfolio_positions and portfolio_lots.
"""
from __future__ import annotations

import logging
from datetime import datetime, date, timedelta, timezone

from sqlalchemy import text
from sqlalchemy.engine import Engine

from ...db import get_engine
from ..broker_crypto import decrypt_token
from ..broker_sync_utils import (
    insert_new_lots,
    recompute_positions_for_account,
    upsert_broker_positions,
)
from . import client as plaid_client

logger = logging.getLogger(__name__)

# How far back to fetch transactions on first sync
_FIRST_SYNC_DAYS = 730  # 2 years
_REFRESH_DAYS = 90


def sync_plaid_connection(
    connection_id: str,
    user_id: str,
    engine: Engine | None = None,
) -> dict:
    """
    Sync a Plaid connection. Returns dict with sync stats.
    """
    eng = engine or get_engine()

    # 1. Load connection row
    with eng.connect() as conn:
        row = conn.execute(
            text(
                """
                SELECT access_token_enc, account_id, last_sync_at, plaid_item_id
                FROM broker_connections
                WHERE connection_id = :cid AND user_id = :uid AND status != 'disconnected'
                """
            ),
            {"cid": connection_id, "uid": user_id},
        ).mappings().first()

    if not row:
        raise ValueError(f"Connection {connection_id} not found for user {user_id}")

    access_token = decrypt_token(row["access_token_enc"])
    account_id = row["account_id"]
    last_sync_at = row["last_sync_at"]

    # 2. Fetch holdings → build positions list
    holdings, securities = plaid_client.get_holdings(access_token)

    positions: list[dict] = []
    for h in holdings:
        sec = securities.get(h["security_id"], {})
        ticker = sec.get("ticker_symbol")
        if not ticker:
            continue  # skip securities without a ticker

        qty = h["quantity"]
        mkt_price = h["institution_price"]
        cost_basis = h["cost_basis"]
        # Keep None when Plaid doesn't report cost basis — store NULL in DB so the
        # display can show "cost basis unknown" rather than treating $0 as the basis.
        avg_cost = (cost_basis / qty) if (cost_basis is not None and qty > 0) else None

        positions.append({
            "symbol": ticker,
            "qty": qty,
            "mkt_price": mkt_price,
            "avg_cost": avg_cost,
        })

    # 3. Fetch investment transactions
    end_date = date.today()
    if last_sync_at:
        # Refresh: go back 90 days to catch any backdated corrections
        start_date = end_date - timedelta(days=_REFRESH_DAYS)
    else:
        # First sync: 2 years back
        start_date = end_date - timedelta(days=_FIRST_SYNC_DAYS)

    all_txns = plaid_client.get_investment_transactions(access_token, start_date, end_date)

    # Filter to buy/sell transactions and map to lot format.
    # Plaid returns `subtype` for production data (e.g. "buy", "sell",
    # "buy to cover", "sell short") and `type` for sandbox overrides.
    # Accept either field so sandbox and production both work.
    _BUY_VALUES = {"buy", "buy to cover", "reinvest"}
    _SELL_VALUES = {"sell", "sell short"}

    lots: list[dict] = []
    for t in all_txns:
        subtype = t["subtype"].lower().strip()
        txn_type = t["type"].lower().strip()

        if subtype in _BUY_VALUES or txn_type in _BUY_VALUES:
            action = "buy"
        elif subtype in _SELL_VALUES or txn_type in _SELL_VALUES:
            action = "sell"
        else:
            continue  # cash, fee, transfer, dividend — skip

        sec = securities.get(t["security_id"] or "", {})
        ticker = sec.get("ticker_symbol")
        if not ticker:
            continue

        qty = abs(t["quantity"])
        price = t["price"]
        if qty <= 0 or price <= 0:
            continue

        lots.append({
            "lot_id": f"plaid_{t['investment_transaction_id']}",
            "symbol": ticker,
            "action": action,
            "qty": qty,
            "price": price,
            "trade_date": t["date"],
        })

    # 4. Write to DB
    positions_upserted = 0
    lots_inserted = 0

    with eng.begin() as conn:
        positions_upserted = upsert_broker_positions(conn, positions, account_id, user_id, source="plaid")
        lots_inserted = insert_new_lots(conn, lots, account_id, user_id, source="plaid")
        if lots_inserted > 0:
            recompute_positions_for_account(conn, account_id, user_id)

    # 5. Update connection status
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
        "Plaid sync complete: connection=%s positions=%d lots=%d",
        connection_id, positions_upserted, lots_inserted,
    )
    return {
        "ok": True,
        "positions_synced": positions_upserted,
        "lots_inserted": lots_inserted,
    }

from __future__ import annotations
# app/integrations/ibkr/sync.py
from datetime import datetime, timezone
from sqlalchemy import text

from ...db import get_engine
from ...core.config import settings
from .client import connect_ibkr


def sync_ibkr_positions(account_id: str | None = None) -> dict:
    if not settings.IBKR_ENABLED:
        return {
            "ok": False,
            "error": "IBKR sync disabled (set IBKR_ENABLED=true and provide reachable IBKR_HOST/PORT).",
        }

    acct = account_id or settings.DEFAULT_ACCOUNT_ID
    engine = get_engine()

    try:
        ib = connect_ibkr()
    except Exception as e:
        return {"ok": False, "error": f"IBKR connection failed: {e}"}

    try:
        positions = ib.positions()
    finally:
        try:
            ib.disconnect()
        except Exception:
            pass

    now = datetime.now(timezone.utc)
    upserts = 0

    with engine.begin() as conn:
        for p in positions:
            sym = getattr(p.contract, "symbol", None)
            if not sym:
                continue

            qty = float(p.position or 0.0)
            if qty == 0:
                continue

            avg_cost = float(getattr(p, "avgCost", 0.0) or 0.0)
            currency = getattr(p.contract, "currency", "USD") or "USD"

            conn.execute(
                text("""
                    INSERT INTO portfolio_positions (
                        account_id, symbol, qty, avg_cost, mkt_price, mkt_value, currency, updated_at, source
                    ) VALUES (
                        :account_id, :symbol, :qty, :avg_cost, :mkt_price, :mkt_value, :currency, :updated_at, :source
                    )
                    ON CONFLICT (account_id, symbol, user_id) DO UPDATE SET
                        qty        = EXCLUDED.qty,
                        avg_cost   = EXCLUDED.avg_cost,
                        currency   = EXCLUDED.currency,
                        updated_at = EXCLUDED.updated_at,
                        source     = EXCLUDED.source;
                """),
                {
                    "account_id": acct,
                    "symbol": sym,
                    "qty": qty,
                    "avg_cost": avg_cost,
                    "mkt_price": 0.0,
                    "mkt_value": 0.0,
                    "currency": currency,
                    "updated_at": now,
                    "source": "IBKR",
                },
            )
            upserts += 1

    return {"ok": True, "positions_upserted": upserts}

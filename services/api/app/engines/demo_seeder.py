from __future__ import annotations

import logging
import os
from datetime import datetime, timezone

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

DEMO_MODE_ENABLED = os.getenv("DEMO_MODE_ENABLED", "0").lower() in ("1", "true", "yes")

# ---------------------------------------------------------------------------
# Template definitions
# ---------------------------------------------------------------------------

TEMPLATES: dict[str, list[dict]] = {
    "tech_heavy": [
        {"symbol": "AAPL",  "qty": 50, "avg_cost": 170.0},
        {"symbol": "MSFT",  "qty": 30, "avg_cost": 380.0},
        {"symbol": "GOOGL", "qty": 20, "avg_cost": 155.0},
        {"symbol": "AMZN",  "qty": 25, "avg_cost": 178.0},
        {"symbol": "NVDA",  "qty": 15, "avg_cost": 875.0},
        {"symbol": "META",  "qty": 20, "avg_cost": 485.0},
        {"symbol": "TSLA",  "qty": 10, "avg_cost": 175.0},
        {"symbol": "JPM",   "qty": 40, "avg_cost": 195.0},
    ],
}


def seed_demo_portfolio(user_id: str, template: str = "tech_heavy") -> dict:
    """
    Seed a demo user with sample portfolio positions and a welcome insight.
    Returns {"ok": bool, ...}. Never raises.
    """
    if not DEMO_MODE_ENABLED:
        return {"ok": True, "skipped": True, "reason": "demo_mode_disabled"}

    holdings = TEMPLATES.get(template)
    if not holdings:
        return {"ok": False, "error": f"unknown template: {template}"}

    try:
        eng = get_engine()
        now_iso = datetime.now(timezone.utc).isoformat()
        today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")

        with eng.connect() as conn:
            # Insert portfolio positions
            for h in holdings:
                mkt_value = h["qty"] * h["avg_cost"]
                conn.execute(
                    text("""
                        INSERT INTO portfolio_positions
                            (account_id, symbol, user_id, qty, avg_cost, mkt_value, currency, updated_at, source)
                        VALUES
                            (:account_id, :symbol, :user_id, :qty, :avg_cost, :mkt_value, :currency, :updated_at, :source)
                        ON CONFLICT (account_id, symbol) DO UPDATE SET
                            qty = EXCLUDED.qty,
                            avg_cost = EXCLUDED.avg_cost,
                            mkt_value = EXCLUDED.mkt_value,
                            updated_at = EXCLUDED.updated_at
                    """),
                    {
                        "account_id": "MAIN",
                        "symbol": h["symbol"],
                        "user_id": user_id,
                        "qty": h["qty"],
                        "avg_cost": h["avg_cost"],
                        "mkt_value": mkt_value,
                        "currency": "USD",
                        "updated_at": now_iso,
                        "source": "demo",
                    },
                )

            # Insert welcome insight
            conn.execute(
                text("""
                    INSERT INTO user_advisor_insights
                        (user_id, insight_date, type, headline, detail, urgency)
                    VALUES
                        (:user_id, :insight_date, :type, :headline, :detail, :urgency)
                """),
                {
                    "user_id": user_id,
                    "insight_date": today_str,
                    "type": "portfolio_pulse",
                    "headline": "Welcome to Dawo! This is a sample portfolio.",
                    "detail": (
                        "You're exploring Dawo with a tech-heavy demo portfolio. "
                        "Browse your holdings, ask Dawo questions, and see how AI-powered "
                        "portfolio intelligence works. Sign up to import your real portfolio."
                    ),
                    "urgency": "normal",
                },
            )

            conn.commit()

        return {"ok": True, "positions": len(holdings), "template": template}

    except Exception as e:
        log.exception("seed_demo_portfolio failed for user %s: %s", user_id, e)
        return {"ok": False, "error": str(e)}

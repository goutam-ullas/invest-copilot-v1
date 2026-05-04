# app/engines/data_export.py
"""GDPR Article 20 — data portability.

Returns the authenticated user's structured data as a JSON bundle so
they can take their data elsewhere or audit what we hold. Mirrors the
`_USER_TABLES` set deletion uses, minus a few internal-state-only
tables that aren't user-meaningful (e.g. usage counters get summarized).

Pre-beta legal review B5.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)


# Tables with `user_id` column that are user-meaningful (vs. ephemeral
# usage counters or screener-internal tier rows).
_EXPORT_TABLES_USER_ID = [
    "portfolio_positions",
    "portfolio_lots",
    "portfolio_accounts",
    "broker_connections",
    "user_subscriptions",
    "thesis_versions",
    "investment_goals",
    "user_preferences",
    "chat_sessions",
    "chat_messages",
]

# Sensitive token columns to redact from the export so the user can't
# accidentally leak credentials by sharing the file.
_REDACT_COLUMNS = {
    "access_token_enc",
    "refresh_token_enc",
    "user_secret_enc",
    "stripe_customer_id",
    "stripe_subscription_id",
}


def _redact_row(row: dict) -> dict:
    return {k: ("[redacted]" if k in _REDACT_COLUMNS else v) for k, v in row.items()}


def _serialize(value):
    """Make sqlalchemy row values JSON-safe."""
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, (bytes, bytearray)):
        return value.decode("utf-8", errors="replace")
    return value


def export_user_data(user_id: str) -> dict:
    """Return a JSON-serializable dict of every row owned by `user_id`.

    Shape:
        {
          "user_id": "...",
          "exported_at": "2026-05-04T...Z",
          "profile": { id, email, country_code, ... },
          "tables": {
            "portfolio_positions": [ { ... }, ... ],
            "user_preferences":   [ { ... } ],
            ...
          }
        }
    """
    eng = get_engine()
    out: dict = {
        "user_id": user_id,
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "profile": None,
        "tables": {},
    }

    try:
        with eng.connect() as conn:
            # Profile row first — special-cased because PK column is `id`.
            try:
                row = conn.execute(text(
                    "SELECT * FROM app_users WHERE id = :uid"
                ), {"uid": user_id}).mappings().fetchone()
                if row:
                    out["profile"] = {
                        k: _serialize(v) for k, v in _redact_row(dict(row)).items()
                    }
            except Exception as e:
                log.warning("data_export: profile fetch failed for %s: %s", user_id, e)

            for table in _EXPORT_TABLES_USER_ID:
                try:
                    rows = conn.execute(text(
                        f"SELECT * FROM {table} WHERE user_id = :uid"
                    ), {"uid": user_id}).mappings().all()
                    out["tables"][table] = [
                        {k: _serialize(v) for k, v in _redact_row(dict(r)).items()}
                        for r in rows
                    ]
                except Exception as e:
                    # Table may not exist on older deployments — log + skip.
                    log.debug("data_export: skip %s for %s: %s", table, user_id, e)
                    out["tables"][table] = []

    except Exception as e:
        log.exception("export_user_data(%s) failed: %s", user_id, e)
        return {"ok": False, "error": str(e)}

    out["ok"] = True
    return out

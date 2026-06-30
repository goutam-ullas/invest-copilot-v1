"""portfolio_snapshot — durable shared store for the portfolio diagnostic blob.

2026-06-29 — Fix 3 of the diagnostic-flow review. Pure persistence (fetch /
persist / invalidate) over `portfolio_analytics_snapshot`. The assembly lives in
`copilot_tools._diagnose_portfolio`, which uses this as a read-through cache:
read a fresh persisted blob if present (cross-worker, durable, well beyond the
120s process caches), else assemble + persist. Invalidated on any portfolio
mutation via `_invalidate_all_portfolio_caches`.

All functions return plain values and never raise. Gated by
`PORTFOLIO_SNAPSHOT_ENABLED` (default off) so the read-through is a no-op until
enabled (the diagnostic still works, just recomputing as before).
"""

from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timezone, timedelta

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

PORTFOLIO_SNAPSHOT_ENABLED = os.getenv(
    "PORTFOLIO_SNAPSHOT_ENABLED", "0"
).lower() in ("1", "true", "yes", "on")

# TTL backstop for price/market drift; holdings changes are handled by explicit
# invalidation, so this can be generous.
SNAPSHOT_MAX_AGE_HOURS = int(os.getenv("PORTFOLIO_SNAPSHOT_MAX_AGE_HOURS", "6"))


# Schema version of the assembled diagnostic blob. BUMP THIS whenever the
# _diagnose_portfolio payload shape/assembly changes — fetch only returns rows
# matching the current version, so a deploy auto-invalidates stale snapshots
# (otherwise old buggy blobs serve for up to the TTL after a fix ships).
# v2: stress-scenarios dict→list normalization + factor `available` flag.
SNAPSHOT_SCHEMA_VERSION = "portfolio_diagnostic:v2"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _scope(user_id: str, account_id: str | None, region: str) -> tuple[str, str, str]:
    return user_id, (account_id or ""), (region or "us")


def fetch_portfolio_snapshot(
    user_id: str,
    account_id: str | None = None,
    region: str = "us",
    max_age_hours: int | None = None,
) -> dict | None:
    """Return the persisted diagnostic blob if present AND fresher than
    max_age_hours; else None. Never raises."""
    if not PORTFOLIO_SNAPSHOT_ENABLED or not user_id:
        return None
    u, a, r = _scope(user_id, account_id, region)
    ttl = SNAPSHOT_MAX_AGE_HOURS if max_age_hours is None else max_age_hours
    try:
        eng = get_engine()
        with eng.connect() as conn:
            row = conn.execute(
                text(
                    "SELECT snapshot_json, computed_at FROM portfolio_analytics_snapshot "
                    "WHERE user_id = :u AND account_id = :a AND region = :r "
                    "AND model_version = :ver LIMIT 1"
                ),
                {"u": u, "a": a, "r": r, "ver": SNAPSHOT_SCHEMA_VERSION},
            ).fetchone()
        if not row or not row[0]:
            return None
        # Freshness check
        computed_at = row[1]
        try:
            ca = (computed_at if hasattr(computed_at, "tzinfo")
                  else datetime.fromisoformat(str(computed_at).replace("Z", "+00:00")))
            if ca.tzinfo is None:
                ca = ca.replace(tzinfo=timezone.utc)
            if _now() - ca > timedelta(hours=ttl):
                return None
        except Exception:
            return None
        blob = row[0]
        if isinstance(blob, str):
            blob = json.loads(blob)
        if isinstance(blob, dict):
            blob = dict(blob)
            blob["_from_snapshot"] = True
            return blob
        return None
    except Exception as e:
        log.warning("fetch_portfolio_snapshot(%s) failed: %s", user_id, e)
        return None


def persist_portfolio_snapshot(
    user_id: str,
    payload: dict,
    account_id: str | None = None,
    region: str = "us",
) -> bool:
    """Upsert the diagnostic blob for (user, account, region). Never raises."""
    if not PORTFOLIO_SNAPSHOT_ENABLED or not user_id or not isinstance(payload, dict):
        return False
    u, a, r = _scope(user_id, account_id, region)
    now_iso = _now().isoformat()
    # Don't persist the read-through marker.
    clean = {k: v for k, v in payload.items() if k != "_from_snapshot"}
    try:
        eng = get_engine()
        is_sqlite = eng.dialect.name == "sqlite"
        blob = json.dumps(clean, default=str)
        with eng.connect() as conn:
            conflict = (
                "ON CONFLICT(user_id, account_id, region) DO UPDATE SET "
                if is_sqlite
                else "ON CONFLICT (user_id, account_id, region) DO UPDATE SET "
            )
            conn.execute(
                text(
                    "INSERT INTO portfolio_analytics_snapshot "
                    "(user_id, account_id, region, snapshot_json, computed_at, model_version, created_at) "
                    "VALUES (:u, :a, :r, :blob, :now, :ver, :now) "
                    + conflict
                    + "snapshot_json = excluded.snapshot_json, computed_at = excluded.computed_at, "
                    + "model_version = excluded.model_version"
                ),
                {"u": u, "a": a, "r": r, "blob": blob, "now": now_iso, "ver": SNAPSHOT_SCHEMA_VERSION},
            )
            conn.commit()
        return True
    except Exception as e:
        log.warning("persist_portfolio_snapshot(%s) failed: %s", user_id, e)
        return False


def invalidate_portfolio_snapshot(user_id: str) -> None:
    """Delete all snapshot rows for a user — called on any portfolio mutation
    (CSV import / broker sync / position edit). Never raises."""
    if not user_id:
        return
    try:
        eng = get_engine()
        with eng.connect() as conn:
            conn.execute(
                text("DELETE FROM portfolio_analytics_snapshot WHERE user_id = :u"),
                {"u": user_id},
            )
            conn.commit()
    except Exception as e:
        log.warning("invalidate_portfolio_snapshot(%s) failed: %s", user_id, e)

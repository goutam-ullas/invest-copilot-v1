"""Phase 7.16f — add `expires_at` column to `coverage_universe`.

Enables the `recently_researched` tier with a TTL. Pro on-demand
analysis clicks upsert a row with tier='recently_researched' and
expires_at=now+7d; `get_covered_universe()` filters to non-expired
rows; a weekly cleanup cron deletes expired ones.

Zero-risk additive column; existing rows get NULL expires_at (treated
as "no expiry" for legacy user-set tiers like 'watching').
"""
from __future__ import annotations

from sqlalchemy import text


def _safe(conn, sql: str) -> None:
    nested = conn.begin_nested()
    try:
        conn.execute(text(sql))
        nested.commit()
    except Exception:
        nested.rollback()


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    _safe(conn, f"ALTER TABLE coverage_universe ADD COLUMN expires_at {ts_type}")
    _safe(conn, "CREATE INDEX IF NOT EXISTS idx_coverage_universe_tier_expires "
                "ON coverage_universe (tier, expires_at)")


def downgrade(conn) -> None:
    return

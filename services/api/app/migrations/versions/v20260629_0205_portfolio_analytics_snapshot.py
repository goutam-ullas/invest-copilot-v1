"""portfolio_analytics_snapshot — durable shared portfolio diagnostic snapshot.

2026-06-29 — Fix 3 of the diagnostic-flow review. The "Diagnose my portfolio"
chat flow recomputed analytics the dashboard already had (the only sharing was
a process-local 120s cache that misses across Fly's 2 workers, and stress_test
had no cache at all). This table is a durable, cross-worker source of truth: the
assembled diagnostic blob (concentration / sectors / missing sectors /
risk-adjusted return / factor tilts / stress / attention items) persisted per
(user, account, region) with a computed-at timestamp. The chat reads it through
instead of recomputing; it's invalidated on any portfolio mutation. Mirrors the
DB-backed `portfolio_factor_exposure` freshness pattern.
"""

from __future__ import annotations

from sqlalchemy import text


def _safe(conn, sql: str) -> None:
    try:
        with conn.begin_nested():
            conn.execute(text(sql))
    except Exception:
        pass


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    json_type = "TEXT" if is_sqlite else "JSONB"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"
    pk = "INTEGER PRIMARY KEY AUTOINCREMENT" if is_sqlite else "INTEGER PRIMARY KEY GENERATED ALWAYS AS IDENTITY"

    conn.execute(
        text(
            f"""
            CREATE TABLE IF NOT EXISTS portfolio_analytics_snapshot (
                id            {pk},
                user_id       TEXT NOT NULL,
                account_id    TEXT NOT NULL DEFAULT '',
                region        TEXT NOT NULL DEFAULT 'us',
                snapshot_json {json_type},
                computed_at   {ts_type} DEFAULT {now_expr},
                model_version TEXT NOT NULL DEFAULT 'portfolio_diagnostic:v1',
                created_at    {ts_type} DEFAULT {now_expr}
            )
            """
        )
    )

    # One current row per (user, account, region) — the persist path upserts.
    _safe(
        conn,
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_portfolio_snapshot_scope "
        "ON portfolio_analytics_snapshot(user_id, account_id, region)",
    )

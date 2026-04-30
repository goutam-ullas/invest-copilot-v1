"""
Migration 0118: Add `auth_event_log` table.

Phase DD2 Tier 3 — instrument auth events so eval_auth_session_health
(G13) can compute a real success rate. Currently the eval skips with
"auth_event_log_not_instrumented" because the table doesn't exist.

Schema:
  id          bigserial PRIMARY KEY
  ts          timestamptz NOT NULL DEFAULT now()
  outcome     text NOT NULL  -- 'success' | 'invalid_token' | 'missing_token'
                             --   | 'expired' | 'config_error' | 'other'
  user_id     text           -- Supabase sub claim (success only); null on
                             --   pre-decode failures
  reason      text           -- failure detail (HTTP detail message); null
                             --   on success
  request_path text          -- best-effort request path (FastAPI dep
                             --   doesn't carry it; future enhancement)

Indexes:
  - ts DESC for the 24h rolling-window query in eval_auth_session_health

Volume estimate: ~tens of thousands of events/day at scale; cheap.
Retention: rolling 30d cleanup is added in a separate cron (Phase DD2
Tier 3 follow-up).

Idempotent: CREATE TABLE IF NOT EXISTS + CREATE INDEX IF NOT EXISTS.
"""
from __future__ import annotations
from sqlalchemy import text


def _safe(conn, sql: str) -> None:
    try:
        conn.execute(text(sql))
    except Exception:
        pass


def upgrade(conn) -> None:
    _safe(conn, """
        CREATE TABLE IF NOT EXISTS auth_event_log (
            id           BIGSERIAL PRIMARY KEY,
            ts           TIMESTAMPTZ NOT NULL DEFAULT now(),
            outcome      TEXT NOT NULL,
            user_id      TEXT,
            reason       TEXT,
            request_path TEXT
        )
    """)
    _safe(conn, """
        CREATE INDEX IF NOT EXISTS auth_event_log_ts_desc_idx
            ON auth_event_log (ts DESC)
    """)
    _safe(conn, """
        CREATE INDEX IF NOT EXISTS auth_event_log_outcome_ts_idx
            ON auth_event_log (outcome, ts DESC)
    """)


def downgrade(conn) -> None:
    _safe(conn, "DROP TABLE IF EXISTS auth_event_log")

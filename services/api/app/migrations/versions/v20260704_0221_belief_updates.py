# app/migrations/versions/v20260704_0221_belief_updates.py
"""Expectations Engine Phase 4 (PR-4.3) — the scoped-belief-update ledger.

One table:

  belief_updates — an append-only audit of every scoped belief update. A SMALL
                    event (minor price move / minor news / rating nudge) applies
                    ONE bounded, logged delta to the last locked distribution (no
                    full pipeline re-run); a MAJOR event (earnings print / fired
                    trigger / new 10-K) routes to a full run_symbol re-run. Every
                    decision — including 'full_rerun' and 'noop' — is logged here
                    so the GJP-style frequent-small-update cadence is auditable
                    and the cost saving is measurable.

Written by app/engines/expectations/belief_update.py, GATED behind
XE_BELIEF_UPDATE_ENABLED (default off). Ship-dark.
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
    pk = "INTEGER PRIMARY KEY AUTOINCREMENT" if is_sqlite else "BIGSERIAL PRIMARY KEY"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    json_type = "TEXT" if is_sqlite else "JSONB"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS belief_updates (
          id              {pk},
          symbol          TEXT NOT NULL,
          region          TEXT NOT NULL DEFAULT 'us',
          run_ts          {ts_type} NOT NULL,
          model_version   TEXT NOT NULL DEFAULT 'expectations_engine:v1',
          event_type      TEXT,                      -- price_move | news | rating | guidance | earnings | trigger_fired
          classification  TEXT,                      -- minor | major
          action          TEXT,                      -- scoped_delta | full_rerun | noop
          driver          TEXT,                      -- the driver nudged (scoped_delta)
          delta_notches   REAL,                      -- bounded ±cap
          prev_p50        REAL,
          new_p50         REAL,
          spot            REAL,
          rationale       TEXT,
          model_id        TEXT,
          payload_json    {json_type},
          created_at      {ts_type} DEFAULT {now_expr}
        )
    """))

    if is_sqlite:
        _safe(conn,
            "CREATE INDEX IF NOT EXISTS ix_belief_updates_sym "
            "ON belief_updates(symbol, region, run_ts)"
        )
    else:
        _safe(conn,
            "CREATE INDEX IF NOT EXISTS ix_belief_updates_sym "
            "ON belief_updates(symbol, region, run_ts DESC)"
        )


def downgrade(conn) -> None:
    _safe(conn, "DROP TABLE IF EXISTS belief_updates")

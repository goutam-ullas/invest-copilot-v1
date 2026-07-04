# app/migrations/versions/v20260704_0219_scenario_triggers.py
"""Expectations Engine Phase 4 (PR-4.2) — the scenario-trigger store.

One table:

  scenario_triggers — the engine-authored falsifiable watch items. Each scenario
                    (bear/base/bull) the Phase-4 clusterer derives from the
                    posterior Monte-Carlo distribution carries ONE trigger:
                    {metric, comparator, threshold, unit, deadline} attributed to
                    the scenario's dominant driver. These rows are the falsifier-
                    watchers wired into job_event_driven_reanalysis (a crossed
                    threshold → a reanalysis candidate) AND the suggestion source
                    for ACC revisit conditions (a user can adopt an engine trigger
                    as a structured, machine-resolvable revisit condition).

Idempotent per (symbol, region, run_ts, scenario_kind) — a re-run of the engine
for the same (symbol, run day) overwrites the triggers.

Written by app/engines/expectations/expectations_pipeline.py (persist path),
GATED behind XE_SCENARIO_TRIGGERS_ENABLED (default off). Ship-dark: nothing reads
this table until the watcher flag is on.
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
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS scenario_triggers (
          id              {pk},
          symbol          TEXT NOT NULL,
          region          TEXT NOT NULL DEFAULT 'us',
          run_ts          {ts_type} NOT NULL,
          model_version   TEXT NOT NULL DEFAULT 'expectations_engine:v1',
          scenario_kind   TEXT NOT NULL,           -- bear | base | bull
          dominant_driver TEXT,
          trigger_metric  TEXT NOT NULL,           -- revenue_growth_yoy | operating_margin | price_return
          comparator      TEXT NOT NULL,           -- below | above
          threshold       REAL,
          unit            TEXT,                     -- pct | usd
          deadline        TEXT,                     -- ISO date (next earnings / horizon)
          fair_value      REAL,
          rationale       TEXT,
          -- watcher lifecycle (set when the falsifier fires / is superseded)
          fired_at        {ts_type},
          resolved_at     {ts_type},
          created_at      {ts_type} DEFAULT {now_expr}
        )
    """))

    _safe(conn,
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_scenario_triggers_key "
        "ON scenario_triggers(symbol, region, run_ts, scenario_kind)"
    )
    if is_sqlite:
        _safe(conn,
            "CREATE INDEX IF NOT EXISTS ix_scenario_triggers_sym "
            "ON scenario_triggers(symbol, region, run_ts)"
        )
    else:
        _safe(conn,
            "CREATE INDEX IF NOT EXISTS ix_scenario_triggers_sym "
            "ON scenario_triggers(symbol, region, run_ts DESC)"
        )
    # the watcher scans the freshest, not-yet-fired triggers whose deadline is
    # still open — index the (fired_at) partition to keep that scan cheap.
    _safe(conn,
        "CREATE INDEX IF NOT EXISTS ix_scenario_triggers_active "
        "ON scenario_triggers(fired_at)"
    )


def downgrade(conn) -> None:
    _safe(conn, "DROP TABLE IF EXISTS scenario_triggers")

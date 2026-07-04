# app/migrations/versions/v20260704_0218_expectations_monitor_runs.py
"""Expectations Engine Phase 5 (PR-5.3) — integrity-monitor snapshots.

`expectations_monitor_runs` records one row per monitor run (anchor_alarm /
entropy_floor / coverage_autopilot) over the ship-dark engine ledger, so the
nightly integrity guards leave an auditable trail (and a dashboard can chart the
drift of |p50 − spot|, the distribution-collapse fraction, and realized coverage
over time). Read-only over the ledger — the snapshot is the only write, gated by
XE_MONITORS_ENABLED.

Additive; no existing table touched.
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
    bool_type = "INTEGER" if is_sqlite else "BOOLEAN"
    bool_false = "0" if is_sqlite else "false"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS expectations_monitor_runs (
          id             {pk},
          run_ts         {ts_type} NOT NULL,
          monitor        TEXT NOT NULL,
          model_version  TEXT NOT NULL DEFAULT 'expectations_engine:v1',
          region         TEXT NOT NULL DEFAULT 'us',
          horizon_days   INTEGER NOT NULL DEFAULT 365,
          n              INTEGER,
          alert          {bool_type} NOT NULL DEFAULT {bool_false},
          report_json    {json_type},
          created_at     {ts_type} DEFAULT {now_expr}
        )
    """))
    if is_sqlite:
        _safe(conn,
            "CREATE INDEX IF NOT EXISTS ix_expectations_monitor_runs_key "
            "ON expectations_monitor_runs(monitor, run_ts)"
        )
    else:
        _safe(conn,
            "CREATE INDEX IF NOT EXISTS ix_expectations_monitor_runs_key "
            "ON expectations_monitor_runs(monitor, run_ts DESC)"
        )


def downgrade(conn) -> None:
    _safe(conn, "DROP TABLE IF EXISTS expectations_monitor_runs")

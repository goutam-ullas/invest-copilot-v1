"""Signal monitor baselines and alerts tables."""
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
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS signal_monitor_baselines (
            engine_name  TEXT NOT NULL,
            metric_name  TEXT NOT NULL,
            baseline_value REAL,
            sample_size  INTEGER,
            computed_at  {ts_type} DEFAULT {now_expr},
            PRIMARY KEY (engine_name, metric_name)
        )
    """))

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS signal_monitor_alerts (
            id           INTEGER PRIMARY KEY {"AUTOINCREMENT" if is_sqlite else "GENERATED ALWAYS AS IDENTITY"},
            engine_name  TEXT NOT NULL,
            metric_name  TEXT NOT NULL,
            expected     REAL,
            actual       REAL,
            deviation_std REAL,
            alert_at     {ts_type} DEFAULT {now_expr}
        )
    """))

    if is_sqlite:
        _safe(conn, "CREATE INDEX IF NOT EXISTS ix_sma_engine ON signal_monitor_alerts(engine_name, alert_at)")
    else:
        _safe(conn, "CREATE INDEX IF NOT EXISTS ix_sma_engine ON signal_monitor_alerts(engine_name, alert_at DESC)")

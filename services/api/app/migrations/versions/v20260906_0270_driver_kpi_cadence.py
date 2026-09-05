"""Observations carry their cadence (driver-model plan, Phase 2).

A fiscal year's value and the derived fourth quarter's value share a
period_end and a source but are different observations (twelve months vs
three). The unique key must say so. The table had no rows in production when
this ran, so recreating it on SQLite (tests) and re-keying it on Postgres are
both safe.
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
    if is_sqlite:
        conn.execute(text("DROP TABLE IF EXISTS driver_kpi_observations"))
        conn.execute(text("""
            CREATE TABLE driver_kpi_observations (
              id                INTEGER PRIMARY KEY AUTOINCREMENT,
              symbol            TEXT NOT NULL,
              region            TEXT NOT NULL DEFAULT 'us',
              driver_id         TEXT NOT NULL,
              period_end        TEXT NOT NULL,
              cadence           TEXT NOT NULL DEFAULT 'quarterly',
              value             REAL NOT NULL,
              unit              TEXT,
              source            TEXT NOT NULL,
              source_ref        TEXT,
              quote             TEXT,
              dated_at          TEXT,
              extraction_model  TEXT,
              created_at        TEXT DEFAULT CURRENT_TIMESTAMP,
              UNIQUE (symbol, region, driver_id, period_end, source, cadence)
            )"""))
        return
    _safe(conn, "ALTER TABLE driver_kpi_observations ADD COLUMN cadence TEXT NOT NULL DEFAULT 'quarterly'")
    _safe(conn, "ALTER TABLE driver_kpi_observations DROP CONSTRAINT "
                "driver_kpi_observations_symbol_region_driver_id_period_end_source_key")
    _safe(conn, "ALTER TABLE driver_kpi_observations ADD CONSTRAINT driver_kpi_observations_obs_key "
                "UNIQUE (symbol, region, driver_id, period_end, source, cadence)")

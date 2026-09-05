"""Drop the pre-cadence unique key on driver_kpi_observations, by lookup.

Migration 0270 tried to drop it by its full auto-generated name; Postgres had
truncated that name to 63 characters, so the drop silently did nothing and
two unique keys coexisted. The old one then rejected a fiscal year beside
its derived fourth quarter. Find every unique constraint on the table that
is not the cadence-aware one and drop it.
"""
from __future__ import annotations

from sqlalchemy import text


def upgrade(conn) -> None:
    if conn.engine.dialect.name == "sqlite":
        return  # 0270 recreated the table with the right key on SQLite
    rows = conn.execute(text("""
        SELECT conname FROM pg_constraint
        WHERE conrelid = 'driver_kpi_observations'::regclass AND contype = 'u'
          AND conname <> 'driver_kpi_observations_obs_key'""")).fetchall()
    for (name,) in rows:
        try:
            with conn.begin_nested():
                conn.execute(text(f'ALTER TABLE driver_kpi_observations DROP CONSTRAINT "{name}"'))
        except Exception:
            pass
    try:
        with conn.begin_nested():
            conn.execute(text("ALTER TABLE driver_kpi_observations ADD CONSTRAINT driver_kpi_observations_obs_key "
                              "UNIQUE (symbol, region, driver_id, period_end, source, cadence)"))
    except Exception:
        pass

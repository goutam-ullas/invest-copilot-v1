"""The driver spine (driver-model plan, Phase 1, 2026-09-06).

Four tables. A company's operating model is a STRUCTURE (which drivers, and the
arithmetic that maps their paths to the DCF's growth and margin paths), stored
versioned and reviewable; its VALUES come from six sources side by side;
OBSERVATIONS are the KPI numbers with provenance that feed those values; and
SENSITIVITIES replace the lever tornado with shocks on business quantities.
"""
from __future__ import annotations

from sqlalchemy import text


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    js = "TEXT" if is_sqlite else "JSONB"
    now = "CURRENT_TIMESTAMP" if is_sqlite else "now()"
    pk = "INTEGER PRIMARY KEY AUTOINCREMENT" if is_sqlite else "INTEGER PRIMARY KEY GENERATED ALWAYS AS IDENTITY"

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS company_driver_models (
          id              {pk},
          symbol          TEXT NOT NULL,
          region          TEXT NOT NULL DEFAULT 'us',
          version         INTEGER NOT NULL,
          archetype       TEXT NOT NULL,
          status          TEXT NOT NULL,            -- fallback | draft | active | rejected
          structure_json  {js} NOT NULL,            -- segments, drivers, arithmetic, constants
          identity_json   {js},                     -- the identity check that admitted it
          authored_by     TEXT,                     -- 'fallback' | model id | user id
          reviewed_by     TEXT,
          reason          TEXT,                     -- why fallback / why rejected
          created_at      {ts} DEFAULT {now},
          UNIQUE (symbol, region, version)
        )
    """))
    conn.execute(text("CREATE INDEX IF NOT EXISTS ix_cdm_symbol ON company_driver_models(symbol, region, status)"))

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS driver_values (
          id              {pk},
          symbol          TEXT NOT NULL,
          region          TEXT NOT NULL DEFAULT 'us',
          model_version   INTEGER NOT NULL,
          driver_id       TEXT NOT NULL,
          source          TEXT NOT NULL,            -- reported | trend | consensus | price_implied | evidence_implied | user
          horizon_idx     INTEGER NOT NULL,         -- 0 = last reported FY, 1..N = forecast years
          value           REAL,
          basis_json      {js},
          as_of           {ts},
          run_ts          {ts} DEFAULT {now}
        )
    """))
    conn.execute(text("CREATE INDEX IF NOT EXISTS ix_dv_symbol ON driver_values(symbol, region, model_version, driver_id, source)"))

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS driver_kpi_observations (
          id                {pk},
          symbol            TEXT NOT NULL,
          region            TEXT NOT NULL DEFAULT 'us',
          driver_id         TEXT NOT NULL,
          period_end        TEXT NOT NULL,
          value             REAL NOT NULL,
          unit              TEXT,
          source            TEXT NOT NULL,          -- company_segments | xbrl | transcript | press_release
          source_ref        TEXT,
          quote             TEXT,
          dated_at          {ts},
          extraction_model  TEXT,
          created_at        {ts} DEFAULT {now},
          UNIQUE (symbol, region, driver_id, period_end, source)
        )
    """))

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS driver_sensitivities (
          id              {pk},
          symbol          TEXT NOT NULL,
          region          TEXT NOT NULL DEFAULT 'us',
          model_version   INTEGER NOT NULL,
          driver_id       TEXT NOT NULL,
          shock_size      REAL NOT NULL,
          shock_basis     TEXT NOT NULL,            -- '1sd of N observations' | 'archetype default'
          price_up        REAL,
          price_down      REAL,
          run_ts          {ts} DEFAULT {now}
        )
    """))
    conn.execute(text("CREATE INDEX IF NOT EXISTS ix_ds_symbol ON driver_sensitivities(symbol, region, model_version, run_ts)"))

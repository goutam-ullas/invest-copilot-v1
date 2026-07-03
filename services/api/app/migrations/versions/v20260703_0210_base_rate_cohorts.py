# app/migrations/versions/v20260703_0210_base_rate_cohorts.py
"""Expectations Engine Phase 1 (PR-1.1) — the base-rate library.

One table:

  base_rate_cohorts — empirical forward-outcome distributions per reference
                      class, the "outside view" priors that regularize the
                      expectations inversion and shrink every forward driver.

A cohort is keyed by `cohort_key` (sector × sales-size-decile × trailing-3y
growth-quintile, plus a margin-tercile / ROIC-quintile secondary segment for
the margin / ROIC metrics) at a given `metric` × `horizon_yrs`. Coarser
fallback levels (sector×size, sector, global) are ALSO stored as their own
rows so a sparse full cohort can fall back to a populated parent with a
widened SD (see base_rate_engine.get_prior).

`r_direct` is the DIRECT multi-horizon persistence correlation (corr of the
metric level at t vs t+horizon across the cohort) — NEVER a compounded 1-yr
fade. This column is the load-bearing fix for the over-mean-reversion failure
(a 4-yr fade must use r_4y, not r_1y**4).

`source` distinguishes the in-house XBRL recompute ('xbrl', the load-bearing
path) from the Mauboussin Base Rate Book seed ('mauboussin', the guardrail /
cold-start fallback). Both can coexist for the same (cohort, metric, horizon)
so the engine can cross-check in-house cells against their Mauboussin analog.

Written by: app/engines/expectations/base_rate_engine.py (recompute) — flag
gated behind XE_BASE_RATES_ENABLED (default off). Read by the inversion.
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
        CREATE TABLE IF NOT EXISTS base_rate_cohorts (
          id             {pk},
          cohort_key     TEXT NOT NULL,
          sector         TEXT NOT NULL DEFAULT 'ALL',
          cohort_level   TEXT NOT NULL DEFAULT 'full',
          metric         TEXT NOT NULL,
          horizon_yrs    INTEGER NOT NULL,
          n              INTEGER,
          mean           REAL,
          median         REAL,
          sd             REAL,
          r_direct       REAL,
          quantiles_json {json_type},
          low_confidence {bool_type} DEFAULT {bool_false},
          source         TEXT NOT NULL DEFAULT 'xbrl',
          computed_at    {ts_type} DEFAULT {now_expr}
        )
    """))

    # One cohort cell per (key, metric, horizon, source). xbrl + mauboussin
    # rows for the same cell coexist (cross-check), hence source in the key.
    _safe(conn,
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_base_rate_cohorts_key "
        "ON base_rate_cohorts(cohort_key, metric, horizon_yrs, source)"
    )
    # Lookup path: metric + horizon within a level (fallback walks levels).
    _safe(conn,
        "CREATE INDEX IF NOT EXISTS ix_base_rate_cohorts_lookup "
        "ON base_rate_cohorts(metric, horizon_yrs, cohort_level)"
    )
    _safe(conn,
        "CREATE INDEX IF NOT EXISTS ix_base_rate_cohorts_sector "
        "ON base_rate_cohorts(sector, metric, horizon_yrs)"
    )


def downgrade(conn) -> None:
    _safe(conn, "DROP TABLE IF EXISTS base_rate_cohorts")

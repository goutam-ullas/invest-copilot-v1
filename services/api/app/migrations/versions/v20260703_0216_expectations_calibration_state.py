# app/migrations/versions/v20260703_0216_expectations_calibration_state.py
"""Expectations Engine Phase 3 (PR-3.4/3.5) — aggregation + calibration state.

Two tables (both DELIBERATELY optional — the aggregator/calibration cold-start
without any rows here, using the underconfident defaults; these tables only
MATURE the engine live as resolved outcomes accrue):

  expectations_cell_skill — trailing per-cell (seat_id × sector × horizon)
        proper-scoring SKILL, the weight input for the aggregator's
        skill-weighted median notch. Below n=30 resolved outcomes the aggregator
        SHRINKS the weight to EQUAL — so an empty table is the correct cold-start
        (every seat weighted equally). Recomputed nightly from forecast_scores by
        the monthly feedback refit (Phase 6); until then it stays empty and the
        aggregator uses equal weights.

  interval_calibration_maps — the isotonic probability maps + interval-widening
        multipliers, keyed by (object_type, sector, horizon_days). Seeded from
        eval_calibration's shrunk bins as they accrue; ABSENT → the cold-start
        defaults apply (logit-shrink ~0.65 toward the scenario_prior baseline;
        1.4× interval widening — deliberately underconfident day one).

Neither table is required for run_symbol to produce a forecast. They are the
feedback-loop substrate that turns the deliberately-underconfident cold-start
into a calibrated engine over 1-2 quarters of live resolution.

Written by app/engines/expectations/{forecast_aggregator,interval_calibration}.py.
Ship-dark: the whole engine is behind XE_ENGINE_ENABLED (default off).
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
    # Dialect-aware boolean default: Postgres rejects an INTEGER default on a
    # BOOLEAN column (aborts release_command); SQLite maps BOOLEAN→INTEGER.
    bool_type = "INTEGER" if is_sqlite else "BOOLEAN"
    bool_false = "0" if is_sqlite else "false"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    # ── Per-cell trailing skill (the aggregator's weight input) ──────────────
    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS expectations_cell_skill (
          id            {pk},
          seat_id       TEXT NOT NULL,
          sector        TEXT NOT NULL DEFAULT 'ALL',
          horizon_days  INTEGER NOT NULL DEFAULT 365,
          object_type   TEXT NOT NULL DEFAULT 'price_quantiles',
          -- n resolved outcomes backing the skill estimate. The aggregator
          -- shrinks the weight to EQUAL below XE_AGG_MIN_SKILL_N (default 30).
          n_resolved    INTEGER NOT NULL DEFAULT 0,
          -- skill ∈ roughly [0,1]: fraction of a proper score the seat beats the
          -- naive baseline by (1 = perfect edge over naive, 0.5 = no edge).
          skill         REAL,
          -- the raw proper scores backing skill (audit).
          mean_score    REAL,
          baseline_score REAL,
          updated_at    {ts_type} DEFAULT {now_expr}
        )
    """))
    _safe(conn,
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_expectations_cell_skill_key "
        "ON expectations_cell_skill(seat_id, sector, horizon_days, object_type)"
    )

    # ── Interval-calibration maps (isotonic + widening multipliers) ──────────
    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS interval_calibration_maps (
          id            {pk},
          object_type   TEXT NOT NULL DEFAULT 'price_quantiles',
          sector        TEXT NOT NULL DEFAULT 'ALL',
          horizon_days  INTEGER NOT NULL DEFAULT 365,
          -- n resolved outcomes backing the map (0 → cold-start defaults apply).
          n_resolved    INTEGER NOT NULL DEFAULT 0,
          -- the isotonic probability map (list of {{lo,hi,calibrated}}) lifted
          -- from eval_calibration's shrunk bins.
          isotonic_json {json_type},
          -- the interval-widening multiplier (>=1.0 widens; cold-start 1.4).
          widen_mult    REAL NOT NULL DEFAULT 1.4,
          -- the logit-shrink toward the scenario_prior baseline (cold-start ~0.65).
          logit_shrink  REAL NOT NULL DEFAULT 0.65,
          is_cold_start {bool_type} NOT NULL DEFAULT {bool_false},
          updated_at    {ts_type} DEFAULT {now_expr}
        )
    """))
    _safe(conn,
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_interval_calibration_maps_key "
        "ON interval_calibration_maps(object_type, sector, horizon_days)"
    )


def downgrade(conn) -> None:
    _safe(conn, "DROP TABLE IF EXISTS interval_calibration_maps")
    _safe(conn, "DROP TABLE IF EXISTS expectations_cell_skill")

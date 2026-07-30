"""A stored, versioned map from stated conviction to realized hit probability.

Measured on the first resolved cohort: calls stamped ~53 conviction hit 33.5%
and calls stamped ~67 hit 42.1% — the ordering is right but the level is ~20
points high, and the resulting Brier (0.284) is worse than answering "50%" every
time. A fitted map fixes the level, but a map fitted on ONE two-week cohort
scored over ONE three-month window does not generalize, so the fit is stored
with its full provenance (cohort span, sample size, cohort count, and Brier
before/after under cross-validation) and the decision to apply it is separate
from the decision to compute it.
"""
from __future__ import annotations

from sqlalchemy import text


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    bool_type = "INTEGER" if is_sqlite else "BOOLEAN"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS conviction_calibration_map (
          id                       INTEGER PRIMARY KEY {"AUTOINCREMENT" if is_sqlite else "GENERATED ALWAYS AS IDENTITY"},
          version                  TEXT NOT NULL,
          method                   TEXT NOT NULL,
          region                   TEXT NOT NULL DEFAULT 'us',
          time_horizon_days        INTEGER NOT NULL,
          -- Platt scaling: p_calibrated = sigmoid(a * logit(p_raw) + b)
          param_a                  REAL,
          param_b                  REAL,
          -- provenance: what this was fitted on
          fit_n                    INTEGER,
          fit_cohorts              INTEGER,
          fit_start                {ts_type},
          fit_end                  {ts_type},
          -- honesty metrics: in-sample improvement is guaranteed and meaningless,
          -- so the cross-validated figure is the one that counts
          brier_raw                REAL,
          brier_const50            REAL,
          brier_calibrated_insample REAL,
          brier_calibrated_cv      REAL,
          cv_folds                 INTEGER,
          cv_grouping              TEXT,
          is_active                {bool_type} DEFAULT {"0" if is_sqlite else "false"},
          notes                    TEXT,
          created_at               {ts_type} DEFAULT {now_expr}
        )
    """))
    conn.execute(text(
        "CREATE INDEX IF NOT EXISTS ix_conviction_map_lookup "
        "ON conviction_calibration_map(region, time_horizon_days, created_at)"
    ))

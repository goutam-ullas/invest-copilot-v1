"""Benchmark-relative calibration + conviction Brier scoring.

The existing hit definition is absolute — POSITIVE hits when the price rose,
NEUTRAL when it stayed within ±5% of entry. Over a quarter where the average
name moved +4% to +9%, that measures the market more than the analyst: NEUTRAL
calls fail structurally and directional calls inherit the tape. This adds the
benchmark-relative view alongside it (nothing existing is replaced):

  * analyst_predictions   — the benchmark's return over each prediction's own
                            window, and the name's excess return over it.
  * methodology_accuracy  — benchmark-relative hit rate, conviction Brier score,
                            average excess return, and the benchmark-evaluable
                            sample size (its own denominator: a prediction can
                            be absolute-judgeable but lack benchmark prices).
  * conviction_calibration — realized hit rate per conviction bucket, so
                            "80-conviction" can be checked against reality.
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
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    # -- per-prediction benchmark + excess return, one pair per horizon
    for horizon in ("3m", "6m", "12m"):
        _safe(conn, f"ALTER TABLE analyst_predictions ADD COLUMN benchmark_return_{horizon} REAL")
        _safe(conn, f"ALTER TABLE analyst_predictions ADD COLUMN excess_return_{horizon} REAL")

    # -- aggregate skill metrics alongside the existing absolute hit_rate/mape
    _safe(conn, "ALTER TABLE methodology_accuracy ADD COLUMN hit_rate_vs_benchmark REAL")
    _safe(conn, "ALTER TABLE methodology_accuracy ADD COLUMN brier_score REAL")
    _safe(conn, "ALTER TABLE methodology_accuracy ADD COLUMN avg_excess_return REAL")
    _safe(conn, "ALTER TABLE methodology_accuracy ADD COLUMN sample_size_benchmark INTEGER")

    # -- conviction calibration: is a stated conviction of N% right N% of the time?
    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS conviction_calibration (
          id                    INTEGER PRIMARY KEY {"AUTOINCREMENT" if is_sqlite else "GENERATED ALWAYS AS IDENTITY"},
          bucket_lo             INTEGER NOT NULL,
          bucket_hi             INTEGER NOT NULL,
          time_horizon_days     INTEGER NOT NULL,
          region                TEXT NOT NULL DEFAULT 'us',
          sample_size           INTEGER,
          mean_conviction       REAL,
          hit_rate_vs_benchmark REAL,
          brier_score           REAL,
          avg_excess_return     REAL,
          updated_at            {ts_type} DEFAULT {now_expr}
        )
    """))
    conn.execute(text(
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_conviction_calibration_bucket "
        "ON conviction_calibration(bucket_lo, time_horizon_days, region)"
    ))

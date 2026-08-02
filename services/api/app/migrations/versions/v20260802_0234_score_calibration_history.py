# app/migrations/versions/v20260802_0234_score_calibration_history.py
"""Per-anchor, per-bin realised excess returns — the calibrator's memory.

WHY A TABLE. `score_calibration.Calibrator` accumulates {anchor: {bin: mean excess return}} and fits
a walk-forward map from it. In a backtest that history is built by walking the panel, which costs
~20 minutes. A FORWARD book has to seal monthly, and cannot re-derive twenty years of history on
every seal — so the history is persisted once and appended to thereafter.

It also makes the calibration AUDITABLE: the fitted map at any past anchor can be reconstructed
exactly from rows with `anchor < that anchor`, which is the same PIT rule the code enforces.
"""
from __future__ import annotations

from sqlalchemy import text


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS score_calibration_history (
          id            INTEGER PRIMARY KEY {"AUTOINCREMENT" if is_sqlite else "GENERATED ALWAYS AS IDENTITY"},
          model_version TEXT NOT NULL,
          region        TEXT NOT NULL DEFAULT 'us',
          anchor        TEXT NOT NULL,
          bin           INTEGER NOT NULL,
          mean_excess   REAL,
          n_names       INTEGER,
          created_at    {ts_type} DEFAULT {now_expr}
        )
    """))
    # One row per (model_version, region, anchor, bin) — re-running a backfill must UPDATE, never
    # duplicate, or the bin means silently double-count the anchors that were replayed.
    conn.execute(text(
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_score_calib_hist "
        "ON score_calibration_history(model_version, region, anchor, bin)"))
    conn.execute(text(
        "CREATE INDEX IF NOT EXISTS ix_score_calib_hist_anchor "
        "ON score_calibration_history(model_version, region, anchor)"))

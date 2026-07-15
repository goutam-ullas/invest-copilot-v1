# app/migrations/versions/v20260715_0226_macro_factor_tilt.py
"""Persisted macro-factor cross-sectional tilt (productionized Layer A).

Stores, per (symbol, region, run), the deterministic macro-factor expected-return
tilt: the name's PIT macro factor betas dotted with regime-conditioned premia fit
walk-forward over the universe, then z-scored cross-sectionally. Additive, read-
only for the forecaster; nothing depends on it until a seat/reader is enabled.
"""
from __future__ import annotations

from sqlalchemy import text


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    json_type = "TEXT" if is_sqlite else "JSONB"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS macro_factor_tilt (
          id         INTEGER PRIMARY KEY {"AUTOINCREMENT" if is_sqlite else "GENERATED ALWAYS AS IDENTITY"},
          symbol     TEXT NOT NULL,
          region     TEXT NOT NULL DEFAULT 'us',
          run_ts     {ts_type},
          as_of      {ts_type},
          tilt_z     REAL,
          tilt_raw   REAL,
          regime     TEXT,
          betas_json {json_type},
          model_version TEXT DEFAULT 'macro_factor_tilt:v1',
          created_at {ts_type} DEFAULT {now_expr}
        )
    """))
    if is_sqlite:
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_macro_factor_tilt_sym "
            "ON macro_factor_tilt(symbol, region, run_ts)"))
    else:
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_macro_factor_tilt_sym "
            "ON macro_factor_tilt(symbol, region, run_ts DESC)"))

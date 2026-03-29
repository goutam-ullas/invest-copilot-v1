# app/migrations/versions/v20260329_0063_factor_exposure_depth.py
"""Add symbol_factor_scores table and return_attribution_json column."""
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
    json_type = "TEXT" if is_sqlite else "JSONB"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS symbol_factor_scores (
          id              INTEGER PRIMARY KEY {"AUTOINCREMENT" if is_sqlite else "GENERATED ALWAYS AS IDENTITY"},
          symbol          TEXT NOT NULL,
          region          TEXT NOT NULL DEFAULT 'us',
          beta            REAL,
          size_score      REAL,
          value_score     REAL,
          growth_score    REAL,
          momentum_score  REAL,
          quality_score   REAL,
          risk_score      REAL,
          style_box       TEXT,
          run_ts          {ts_type},
          created_at      {ts_type} DEFAULT {now_expr}
        )
    """))

    if is_sqlite:
        conn.execute(text(
            "CREATE UNIQUE INDEX IF NOT EXISTS uq_sym_factor_sym_region "
            "ON symbol_factor_scores(symbol, region)"
        ))
    else:
        conn.execute(text(
            "CREATE UNIQUE INDEX IF NOT EXISTS uq_sym_factor_sym_region "
            "ON symbol_factor_scores(symbol, region)"
        ))

    # Add return_attribution_json to portfolio_factor_exposure
    _safe(conn, f"ALTER TABLE portfolio_factor_exposure ADD COLUMN return_attribution_json {json_type}")

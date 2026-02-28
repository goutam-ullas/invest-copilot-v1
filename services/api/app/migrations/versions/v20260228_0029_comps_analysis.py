from __future__ import annotations
from sqlalchemy import text


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    json_type = "TEXT" if is_sqlite else "JSONB"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS comps_analysis (
          id                       INTEGER PRIMARY KEY {"AUTOINCREMENT" if is_sqlite else "GENERATED ALWAYS AS IDENTITY"},
          symbol                   TEXT NOT NULL,
          region                   TEXT NOT NULL DEFAULT 'us',
          run_ts                   {ts_type},
          peer_symbols             {json_type},
          peer_count               INTEGER,
          peer_multiples           {json_type},
          subject_multiples        {json_type},
          peer_median_multiples    {json_type},
          relative_value_pct       REAL,
          regression_implied_value REAL,
          regression_r2            REAL,
          valuation_band           TEXT,
          summary                  TEXT,
          created_at               {ts_type} DEFAULT {now_expr}
        )
    """))

    if is_sqlite:
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_comps_analysis_sym "
            "ON comps_analysis(symbol, region, run_ts)"
        ))
    else:
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_comps_analysis_sym "
            "ON comps_analysis(symbol, region, run_ts DESC)"
        ))

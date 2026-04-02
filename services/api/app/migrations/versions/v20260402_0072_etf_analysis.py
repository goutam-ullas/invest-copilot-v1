"""Create etf_analysis table for ETF-native analysis metrics."""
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
    pk = "AUTOINCREMENT" if is_sqlite else "GENERATED ALWAYS AS IDENTITY"

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS etf_analysis (
          id                          INTEGER PRIMARY KEY {pk},
          symbol                      TEXT NOT NULL,
          region                      TEXT NOT NULL DEFAULT 'us',
          run_ts                      {ts_type} DEFAULT {now_expr},

          -- Metadata
          asset_class                 TEXT,
          category                    TEXT,
          expense_ratio               REAL,
          expense_ratio_category_avg  REAL,
          aum                         REAL,
          dividend_yield              REAL,

          -- Holdings analysis
          holdings_count              INTEGER,
          top10_weight                REAL,
          holdings_hhi                REAL,

          -- Allocation (JSON arrays)
          sector_weights_json         {json_type},
          country_weights_json        {json_type},
          top_holdings_json           {json_type},

          -- Performance
          return_1m                   REAL,
          return_3m                   REAL,
          return_1y                   REAL,
          return_3y_ann               REAL,
          volatility_1y               REAL,
          max_drawdown_1y             REAL,
          tracking_error              REAL,
          sharpe_ratio                REAL,

          -- Constituent quality
          avg_quality_score           REAL,
          avg_growth_score            REAL,
          avg_value_score             REAL,
          avg_momentum_score          REAL,
          pct_holdings_scored         REAL,

          -- Composite
          etf_score                   REAL,
          etf_rating                  TEXT,

          -- Flags
          flags_json                  {json_type},

          created_at                  {ts_type} DEFAULT {now_expr}
        )
    """))

    if is_sqlite:
        _safe(conn, "CREATE INDEX IF NOT EXISTS ix_etf_analysis_sym ON etf_analysis(symbol, region, run_ts)")
    else:
        _safe(conn, "CREATE INDEX IF NOT EXISTS ix_etf_analysis_sym ON etf_analysis(symbol, region, run_ts DESC)")

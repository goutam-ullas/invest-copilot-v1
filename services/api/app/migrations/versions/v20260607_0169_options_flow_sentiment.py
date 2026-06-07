"""Options-flow sentiment scores — graded bullish/bearish positioning signal."""
from __future__ import annotations
from sqlalchemy import text


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    json_type = "TEXT" if is_sqlite else "JSONB"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS options_flow_sentiment_scores (
          id                     INTEGER PRIMARY KEY {"AUTOINCREMENT" if is_sqlite else "GENERATED ALWAYS AS IDENTITY"},
          symbol                 TEXT NOT NULL,
          region                 TEXT NOT NULL DEFAULT 'us',
          run_ts                 {ts_type},
          score                  REAL,
          label                  TEXT,
          confidence             REAL,
          put_call_volume_ratio  REAL,
          net_premium_score      REAL,
          call_prem_usd          REAL,
          put_prem_usd           REAL,
          unusual_contract_count INTEGER,
          components_json        {json_type},
          data_quality           TEXT,
          created_at             {ts_type} DEFAULT {now_expr}
        )
    """))
    if is_sqlite:
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_options_flow_sentiment_sym "
            "ON options_flow_sentiment_scores(symbol, region, run_ts)"
        ))
    else:
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_options_flow_sentiment_sym "
            "ON options_flow_sentiment_scores(symbol, region, run_ts DESC)"
        ))

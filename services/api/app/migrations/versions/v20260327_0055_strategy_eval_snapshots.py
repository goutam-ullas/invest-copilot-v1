from __future__ import annotations
from sqlalchemy import text


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    json_type = "TEXT" if is_sqlite else "JSONB"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS strategy_eval_snapshots (
          id         INTEGER PRIMARY KEY {"AUTOINCREMENT" if is_sqlite else "GENERATED ALWAYS AS IDENTITY"},
          user_id    TEXT NOT NULL,
          region     TEXT NOT NULL DEFAULT 'us',
          snapshot_ts {ts_type} NOT NULL,
          trade_type TEXT NOT NULL,
          symbol     TEXT NOT NULL,
          swap_to_symbol TEXT,
          current_weight_pct REAL,
          target_weight_pct  REAL,
          price_at_snapshot  REAL,
          swap_to_price      REAL,
          dollar_amount      REAL,
          portfolio_value    REAL,
          conviction         REAL,
          reason             TEXT,
          as_is_composition  {json_type},
          created_at {ts_type} DEFAULT {now_expr}
        )
    """))

    if is_sqlite:
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_ses_user_ts "
            "ON strategy_eval_snapshots(user_id, snapshot_ts)"
        ))
    else:
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_ses_user_ts "
            "ON strategy_eval_snapshots(user_id, snapshot_ts DESC)"
        ))

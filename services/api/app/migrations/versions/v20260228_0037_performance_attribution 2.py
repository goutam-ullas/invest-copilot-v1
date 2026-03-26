from __future__ import annotations

from sqlalchemy import text


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    json_type = "TEXT" if is_sqlite else "JSONB"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS performance_attribution (
          id                        INTEGER PRIMARY KEY {"AUTOINCREMENT" if is_sqlite else "GENERATED ALWAYS AS IDENTITY"},
          account_id                TEXT NOT NULL,
          user_id                   TEXT,
          period_start              TEXT NOT NULL,
          period_end                TEXT NOT NULL,
          period_days               INTEGER,
          portfolio_return_pct      REAL,
          benchmark_return_pct      REAL,
          active_return_pct         REAL,
          brinson_json              {json_type},
          allocation_effect_total   REAL,
          selection_effect_total    REAL,
          interaction_effect_total  REAL,
          factor_attribution_json   {json_type},
          factor_alpha_pct          REAL,
          thesis_attribution_json   {json_type},
          run_ts                    {ts_type},
          created_at                {ts_type} DEFAULT {now_expr}
        )
    """))

    if is_sqlite:
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_perf_attr_acct "
            "ON performance_attribution(account_id, period_end)"
        ))
    else:
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_perf_attr_acct "
            "ON performance_attribution(account_id, period_end DESC)"
        ))

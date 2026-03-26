from __future__ import annotations

from sqlalchemy import text


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    json_type = "TEXT" if is_sqlite else "JSONB"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS portfolio_factor_exposure (
          id                    INTEGER PRIMARY KEY {"AUTOINCREMENT" if is_sqlite else "GENERATED ALWAYS AS IDENTITY"},
          account_id            TEXT NOT NULL,
          user_id               TEXT,
          run_ts                {ts_type},
          factor_json           {json_type},
          benchmark_json        {json_type},
          tilts_json            {json_type},
          active_risk           REAL,
          top_contributors_json {json_type},
          created_at            {ts_type} DEFAULT {now_expr}
        )
    """))

    if is_sqlite:
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_portfolio_factor_exposure_acct "
            "ON portfolio_factor_exposure(account_id, run_ts)"
        ))
    else:
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_portfolio_factor_exposure_acct "
            "ON portfolio_factor_exposure(account_id, run_ts DESC)"
        ))

from __future__ import annotations

from sqlalchemy import text


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    json_type = "TEXT" if is_sqlite else "JSONB"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS forward_models (
          id                   INTEGER PRIMARY KEY {"AUTOINCREMENT" if is_sqlite else "GENERATED ALWAYS AS IDENTITY"},
          symbol               TEXT NOT NULL,
          user_id              TEXT,
          region               TEXT NOT NULL DEFAULT 'us',
          run_ts               {ts_type},
          wacc                 REAL,
          beta                 REAL,
          risk_free_rate       REAL,
          erp                  REAL,
          size_premium         REAL,
          scenario_json        {json_type},
          assumptions_json     {json_type},
          intrinsic_value_json {json_type},
          sensitivity_json     {json_type},
          model_version        TEXT DEFAULT 'v1',
          data_quality         TEXT,
          data_notes           TEXT,
          created_at           {ts_type} DEFAULT {now_expr}
        )
    """))

    if is_sqlite:
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_forward_models_sym "
            "ON forward_models(symbol, user_id, region, run_ts)"
        ))
    else:
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_forward_models_sym "
            "ON forward_models(symbol, user_id, region, run_ts DESC)"
        ))

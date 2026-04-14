"""Create analyst_predictions and methodology_accuracy tables for Lead Analyst calibration."""
from __future__ import annotations
from sqlalchemy import text


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    json_type = "TEXT" if is_sqlite else "JSONB"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    # -- analyst_predictions: tracks Lead Analyst predictions for calibration
    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS analyst_predictions (
          id                INTEGER PRIMARY KEY {"AUTOINCREMENT" if is_sqlite else "GENERATED ALWAYS AS IDENTITY"},
          symbol            TEXT NOT NULL,
          region            TEXT NOT NULL DEFAULT 'us',
          run_ts            {ts_type},
          predicted_target  REAL,
          predicted_view    TEXT,
          methodology_used  {json_type},
          conviction        INTEGER,
          sector            TEXT,
          actual_price_3m   REAL,
          actual_price_6m   REAL,
          actual_price_12m  REAL,
          error_3m          REAL,
          error_6m          REAL,
          error_12m         REAL,
          created_at        {ts_type} DEFAULT {now_expr}
        )
    """))

    if is_sqlite:
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_analyst_predictions_sym "
            "ON analyst_predictions(symbol, region, run_ts)"
        ))
    else:
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_analyst_predictions_sym "
            "ON analyst_predictions(symbol, region, run_ts DESC)"
        ))

    # -- methodology_accuracy: tracks which valuation methods work best per sector
    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS methodology_accuracy (
          id                  INTEGER PRIMARY KEY {"AUTOINCREMENT" if is_sqlite else "GENERATED ALWAYS AS IDENTITY"},
          methodology         TEXT NOT NULL,
          sector              TEXT NOT NULL,
          time_horizon_days   INTEGER NOT NULL,
          hit_rate            REAL,
          mape                REAL,
          sample_size         INTEGER,
          updated_at          {ts_type} DEFAULT {now_expr}
        )
    """))

    conn.execute(text(
        "CREATE UNIQUE INDEX IF NOT EXISTS ix_methodology_accuracy_key "
        "ON methodology_accuracy(methodology, sector, time_horizon_days)"
    ))

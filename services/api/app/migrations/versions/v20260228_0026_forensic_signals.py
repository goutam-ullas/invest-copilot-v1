# app/migrations/versions/v20260228_0026_forensic_signals.py
"""
Migration 0026: Create forensic_signals table.

Stores Beneish M-score, Piotroski F-score, and accruals signals computed
from XBRL data in company_facts. No external data sources required.
"""
from __future__ import annotations
from sqlalchemy import text


def _safe(conn, sql: str) -> None:
    try:
        conn.execute(text("SAVEPOINT _sp"))
        conn.execute(text(sql))
        conn.execute(text("RELEASE SAVEPOINT _sp"))
    except Exception:
        try:
            conn.execute(text("ROLLBACK TO SAVEPOINT _sp"))
        except Exception:
            pass


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    bool_type = "INTEGER" if is_sqlite else "BOOLEAN"
    json_type = "TEXT" if is_sqlite else "JSONB"
    pk_suffix = "AUTOINCREMENT" if is_sqlite else "GENERATED ALWAYS AS IDENTITY"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    _safe(conn, f"""
        CREATE TABLE IF NOT EXISTS forensic_signals (
          id                INTEGER PRIMARY KEY {pk_suffix},
          symbol            TEXT NOT NULL,
          region            TEXT NOT NULL DEFAULT 'us',
          run_ts            {ts_type},
          beneish_m         REAL,
          beneish_flag      {bool_type},
          beneish_inputs    {json_type},
          piotroski_f       INTEGER,
          piotroski_signals {json_type},
          accruals_ratio    REAL,
          sloan_ratio       REAL,
          interpretation    TEXT,
          data_quality      TEXT,
          created_at        {ts_type} DEFAULT {now_expr}
        )
    """)

    if is_sqlite:
        _safe(conn,
            "CREATE INDEX IF NOT EXISTS ix_forensic_signals_sym "
            "ON forensic_signals(symbol, region, run_ts)"
        )
    else:
        _safe(conn,
            "CREATE INDEX IF NOT EXISTS ix_forensic_signals_sym "
            "ON forensic_signals(symbol, region, run_ts DESC)"
        )

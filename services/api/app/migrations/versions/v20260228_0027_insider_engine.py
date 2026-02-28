# app/migrations/versions/v20260228_0027_insider_engine.py
"""
Migration 0027: Create insider transaction and signal tables.

- insider_transactions: raw SEC Form 4 insider transactions
- institutional_ownership: quarterly 13F institutional holdings
- insider_signals: aggregated per-symbol insider signals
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
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"
    pk_type = "INTEGER PRIMARY KEY AUTOINCREMENT" if is_sqlite else "INTEGER PRIMARY KEY GENERATED ALWAYS AS IDENTITY"

    # SEC Form 4 insider transactions (raw)
    _safe(conn, f"""
        CREATE TABLE IF NOT EXISTS insider_transactions (
          id               {pk_type},
          symbol           TEXT NOT NULL,
          cik              TEXT,
          filer_name       TEXT,
          filer_role       TEXT,
          transaction_date TEXT,
          transaction_type TEXT,
          shares           REAL,
          price_per_share  REAL,
          value_usd        REAL,
          form_type        TEXT DEFAULT '4',
          filed_at         TEXT,
          accession_number TEXT,
          created_at       {ts_type} DEFAULT {now_expr},
          UNIQUE(symbol, accession_number, filer_name, transaction_date)
        )
    """)
    _safe(conn, """
        CREATE INDEX IF NOT EXISTS ix_insider_txn_sym_date
        ON insider_transactions(symbol, transaction_date)
    """)

    # Quarterly 13F institutional ownership (supplementary)
    _safe(conn, f"""
        CREATE TABLE IF NOT EXISTS institutional_ownership (
          id               {pk_type},
          symbol           TEXT NOT NULL,
          period_date      TEXT NOT NULL,
          institution_name TEXT,
          institution_cik  TEXT,
          shares           REAL,
          pct_outstanding  REAL,
          change_shares    REAL,
          change_pct       REAL,
          filing_date      TEXT,
          created_at       {ts_type} DEFAULT {now_expr},
          UNIQUE(symbol, period_date, institution_cik)
        )
    """)
    _safe(conn, """
        CREATE INDEX IF NOT EXISTS ix_inst_own_sym_period
        ON institutional_ownership(symbol, period_date)
    """)

    # Aggregated insider signals (computed)
    _safe(conn, f"""
        CREATE TABLE IF NOT EXISTS insider_signals (
          id                  {pk_type},
          symbol              TEXT NOT NULL,
          region              TEXT NOT NULL DEFAULT 'us',
          run_ts              {ts_type},
          net_buy_90d_usd     REAL,
          net_buy_180d_usd    REAL,
          exec_buy_count      INTEGER,
          exec_sell_count     INTEGER,
          director_buy_count  INTEGER,
          major_holder_entry  {bool_type} DEFAULT 0,
          major_holder_exit   {bool_type} DEFAULT 0,
          signals_json        {json_type},
          created_at          {ts_type} DEFAULT {now_expr},
          UNIQUE(symbol, run_ts)
        )
    """)
    _safe(conn, """
        CREATE INDEX IF NOT EXISTS ix_insider_signals_sym_ts
        ON insider_signals(symbol, run_ts)
    """)

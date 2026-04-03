# app/migrations/versions/v20260403_0078_tax_intelligence.py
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
    bool_type = "INTEGER" if is_sqlite else "BOOLEAN"
    json_type = "TEXT" if is_sqlite else "JSONB"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"
    date_type = "TEXT" if is_sqlite else "DATE"
    pk = "INTEGER PRIMARY KEY AUTOINCREMENT" if is_sqlite else "INTEGER PRIMARY KEY GENERATED ALWAYS AS IDENTITY"

    # ── realized_gains: one row per matched sell-lot ↔ buy-lot pair ──
    wash_default = "0" if is_sqlite else "FALSE"
    niit_default = "0" if is_sqlite else "FALSE"
    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS realized_gains (
            id              {pk},
            user_id         TEXT NOT NULL,
            account_id      TEXT NOT NULL,
            symbol          TEXT NOT NULL,
            sell_lot_id     TEXT NOT NULL,
            buy_lot_id      TEXT NOT NULL,
            qty_matched     DOUBLE PRECISION NOT NULL,
            buy_price       DOUBLE PRECISION NOT NULL,
            sell_price      DOUBLE PRECISION NOT NULL,
            gain_loss       DOUBLE PRECISION NOT NULL,
            holding_days    INTEGER NOT NULL,
            term            TEXT NOT NULL,
            method          TEXT NOT NULL DEFAULT 'fifo',
            wash_sale_flag  {bool_type} DEFAULT {wash_default},
            sell_date       {date_type} NOT NULL,
            buy_date        {date_type} NOT NULL,
            created_at      {ts_type} DEFAULT {now_expr}
        )
    """))

    if is_sqlite:
        _safe(conn, "CREATE INDEX IF NOT EXISTS ix_realized_gains_user_sym ON realized_gains(user_id, symbol, sell_date)")
        _safe(conn, "CREATE INDEX IF NOT EXISTS ix_realized_gains_user_term ON realized_gains(user_id, term, sell_date)")
    else:
        _safe(conn, "CREATE INDEX IF NOT EXISTS ix_realized_gains_user_sym ON realized_gains(user_id, symbol, sell_date DESC)")
        _safe(conn, "CREATE INDEX IF NOT EXISTS ix_realized_gains_user_term ON realized_gains(user_id, term, sell_date DESC)")

    # ── tax_config: per-user tax settings ──
    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS tax_config (
            user_id         TEXT PRIMARY KEY,
            jurisdiction    TEXT NOT NULL DEFAULT 'US',
            filing_status   TEXT NOT NULL DEFAULT 'single',
            federal_bracket REAL,
            state_rate      REAL DEFAULT 0,
            stcg_rate       REAL,
            ltcg_rate       REAL DEFAULT 0.15,
            niit_applies    {bool_type} DEFAULT {niit_default},
            uk_basic_rate   REAL DEFAULT 0.10,
            uk_higher_rate  REAL DEFAULT 0.20,
            uk_annual_exempt REAL DEFAULT 3000,
            updated_at      {ts_type} DEFAULT {now_expr}
        )
    """))

    # ── Add remaining_qty to portfolio_lots for lot matching ──
    _safe(conn, "ALTER TABLE portfolio_lots ADD COLUMN remaining_qty DOUBLE PRECISION")
    # Backfill: for buy lots, remaining_qty = qty; for sell lots, remaining_qty = 0
    _safe(conn, "UPDATE portfolio_lots SET remaining_qty = qty WHERE action = 'buy' AND remaining_qty IS NULL")
    _safe(conn, "UPDATE portfolio_lots SET remaining_qty = 0 WHERE action = 'sell' AND remaining_qty IS NULL")

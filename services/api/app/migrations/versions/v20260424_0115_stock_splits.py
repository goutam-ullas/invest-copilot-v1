"""
Migration 0115: Create stock_splits table.

Phase 7.33 — the system has zero corporate-action infrastructure today,
so long-term holders of NVDA (2024-06-10 10:1), AAPL (2020/2014), GOOG
(2022-07-18 20:1), AMZN (2022-06-06 20:1), TSLA (2020/2022), and BKNG
(2024-05-17 10:1) see fake catastrophic losses because their
pre-split `portfolio_positions.avg_cost` is compared against a
post-split live quote.

This table is the anchor for split-adjusted cost-basis display. A
position's `avg_cost` is never mutated; instead, `splits_engine`
reads this table and emits `avg_cost_adj` derived on read, preserving
audit integrity.

Schema:
- PK = (symbol, ex_date). Idempotent; re-ingesting the same FMP
  response is a no-op.
- `numerator` / `denominator` store the ratio as the vendor returns
  it (FMP `/stable/stock-splits` returns these fields literally).
  For NVDA's 10:1 split: numerator=10, denominator=1. Factor = 10.
  For a reverse 1:10: numerator=1, denominator=10. Factor = 0.1.
- `provider` traces the source for reconciliation when different
  vendors disagree on a less-trafficked symbol.
"""
from __future__ import annotations
from sqlalchemy import text


def _safe(conn, sql: str) -> None:
    try:
        conn.execute(text(sql))
    except Exception:
        pass


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"
    date_type = "TEXT" if is_sqlite else "DATE"

    _safe(conn, f"""
        CREATE TABLE IF NOT EXISTS stock_splits (
          symbol        TEXT NOT NULL,
          ex_date       {date_type} NOT NULL,
          numerator     INTEGER NOT NULL,
          denominator   INTEGER NOT NULL,
          provider      TEXT,
          fetched_at    {ts_type} DEFAULT {now_expr},
          PRIMARY KEY (symbol, ex_date)
        )
    """)
    _safe(conn,
        "CREATE INDEX IF NOT EXISTS ix_stock_splits_symbol ON stock_splits(symbol)"
    )


def downgrade(conn) -> None:
    _safe(conn, "DROP INDEX IF EXISTS ix_stock_splits_symbol")
    _safe(conn, "DROP TABLE IF EXISTS stock_splits")

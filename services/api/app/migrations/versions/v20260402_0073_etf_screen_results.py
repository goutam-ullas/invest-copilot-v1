"""Create etf_screen_results table for ETF screener."""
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
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"
    pk = "AUTOINCREMENT" if is_sqlite else "GENERATED ALWAYS AS IDENTITY"

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS etf_screen_results (
          id              INTEGER PRIMARY KEY {pk},
          run_ts          {ts_type} DEFAULT {now_expr},
          symbol          TEXT NOT NULL,
          name            TEXT,
          asset_class     TEXT,
          category        TEXT,
          expense_ratio   REAL,
          dividend_yield  REAL,
          aum             REAL,
          risk_level      TEXT,
          return_1y       REAL,
          volatility_1y   REAL,
          sharpe_ratio    REAL,
          holdings_count  INTEGER,
          top10_weight    REAL,
          etf_score       REAL,
          etf_rating      TEXT,
          avg_quality_score REAL,
          sector          TEXT,
          region          TEXT DEFAULT 'us'
        )
    """))

    if is_sqlite:
        _safe(conn, "CREATE INDEX IF NOT EXISTS ix_etf_screen_sym ON etf_screen_results(run_ts, asset_class, symbol)")
    else:
        _safe(conn, "CREATE INDEX IF NOT EXISTS ix_etf_screen_sym ON etf_screen_results(run_ts DESC, asset_class, symbol)")

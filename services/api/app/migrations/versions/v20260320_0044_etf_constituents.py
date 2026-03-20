# app/migrations/versions/v20260320_0044_etf_constituents.py
"""
Migration 0044: Create etf_constituents table.

Caches ETF constituent data (holdings and weights) for portfolio
overlap / look-through analysis.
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
    pk_suffix = "AUTOINCREMENT" if is_sqlite else "GENERATED ALWAYS AS IDENTITY"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    _safe(conn, f"""
        CREATE TABLE IF NOT EXISTS etf_constituents (
          id                  INTEGER PRIMARY KEY {pk_suffix},
          etf_symbol          TEXT NOT NULL,
          constituent_symbol  TEXT NOT NULL,
          weight_pct          REAL,
          fetched_at          {ts_type} DEFAULT {now_expr},
          UNIQUE(etf_symbol, constituent_symbol)
        )
    """)

    _safe(conn,
        "CREATE INDEX IF NOT EXISTS ix_etf_constituents_etf "
        "ON etf_constituents(etf_symbol)"
    )

# app/migrations/versions/v20260504_0129_symbol_beta.py
"""Per-symbol levered beta + sector unlevered beta cache.

Closes audit fix #3 from ~/Desktop/dawo-dcf-vs-damodaran.md. Replaces
the existing volatility-proxy fallback with Damodaran-style raw
regression (when 2y of weekly returns is available) or sector
unlevered beta re-levered with company D/E (Hamada equation) when it
isn't. Single biggest WACC error fix for high-volatility names like
TSLA, where today's 1.0 default vs ~2.0 published beta = ~50%
WACC understatement.
"""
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
    json_type = "TEXT" if is_sqlite else "JSONB"
    pk_col = (
        "id INTEGER PRIMARY KEY AUTOINCREMENT"
        if is_sqlite
        else "id INTEGER PRIMARY KEY GENERATED ALWAYS AS IDENTITY"
    )
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS symbol_beta (
          {pk_col},
          symbol                TEXT NOT NULL,
          region                TEXT NOT NULL DEFAULT 'us',
          computed_at           {ts_type} NOT NULL DEFAULT {now_expr},
          beta                  REAL NOT NULL,
          source                TEXT NOT NULL,
          raw_beta              REAL,
          alpha                 REAL,
          r_squared             REAL,
          n_obs                 INTEGER,
          sector                TEXT,
          sector_unlevered_beta REAL,
          debt_to_equity        REAL,
          tax_rate              REAL,
          source_blob           {json_type}
        )
    """))
    _safe(conn, "CREATE INDEX IF NOT EXISTS idx_symbol_beta_lookup ON symbol_beta(symbol, region, computed_at DESC)")

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS sector_unlevered_beta (
          {pk_col},
          sector          TEXT NOT NULL UNIQUE,
          unlevered_beta  REAL NOT NULL,
          source          TEXT NOT NULL DEFAULT 'damodaran',
          fetched_at      {ts_type} NOT NULL DEFAULT {now_expr},
          source_blob     {json_type}
        )
    """))

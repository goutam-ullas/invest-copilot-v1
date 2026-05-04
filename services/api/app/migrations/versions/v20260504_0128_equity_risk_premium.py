# app/migrations/versions/v20260504_0128_equity_risk_premium.py
"""Daily-computed implied equity risk premium for the DCF engine.

Replaces the hardcoded 5.5% in forward_model.py with a Gordon-Growth
ERP refreshed from live SPX yield + FRED 10y UST + 10y breakeven.
See plan: data-driven ERP (audit fix #1).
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
        CREATE TABLE IF NOT EXISTS equity_risk_premium (
          {pk_col},
          computed_at  {ts_type} NOT NULL DEFAULT {now_expr},
          region       TEXT NOT NULL DEFAULT 'us',
          erp          REAL NOT NULL,
          rf_10y       REAL NOT NULL,
          cash_yield   REAL NOT NULL,
          lt_growth    REAL NOT NULL,
          source_blob  {json_type}
        )
    """))
    _safe(conn, "CREATE INDEX IF NOT EXISTS idx_erp_computed_at ON equity_risk_premium(computed_at DESC, region)")

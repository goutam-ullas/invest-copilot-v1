# app/migrations/versions/v20260703_0211_implied_expectations.py
"""Expectations Engine Phase 1 (PR-1.3) — the implied-expectations store.

One table:

  implied_expectations — per-symbol reverse-DCF inversion output: the full
                         vector of forward drivers the market price implies
                         (year-1 growth, growth-fade rate, steady-state margin,
                         margin-ramp horizon), each scored as a percentile of
                         its base-rate cohort, plus the solve residual and the
                         dual (implied-ERP-given-consensus-growth) diagnostic.

"Price enters the system once, as the question": the headline is
`growth_durability_pct` — the percentile of the implied multi-year growth path
in its cohort's forward-CAGR distribution ("the market is pricing a pXX
growth-durability path"). `invertible=False` rows (banks / REITs / insurance,
or sparse data) record WHY rather than a garbage FCF inversion.

Written by: app/engines/expectations/expectations_inversion.py — pure Python,
zero LLM. Read-only for the LA quant briefing behind XE_IMPLIED_BRIEF (off).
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
    pk = "INTEGER PRIMARY KEY AUTOINCREMENT" if is_sqlite else "BIGSERIAL PRIMARY KEY"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    json_type = "TEXT" if is_sqlite else "JSONB"
    bool_type = "INTEGER" if is_sqlite else "BOOLEAN"
    bool_true = "1" if is_sqlite else "true"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS implied_expectations (
          id                    {pk},
          symbol                TEXT NOT NULL,
          region                TEXT NOT NULL DEFAULT 'us',
          run_ts                {ts_type} NOT NULL,
          spot                  REAL,
          wacc                  REAL,
          invertible            {bool_type} DEFAULT {bool_true},
          reason                TEXT,
          implied_g0            REAL,
          implied_fade_lambda   REAL,
          implied_terminal_margin REAL,
          implied_fade_horizon  REAL,
          implied_5y_cagr       REAL,
          growth_durability_pct REAL,
          solve_residual        REAL,
          solve_method          TEXT,
          cohort_key            TEXT,
          implied_wacc_dual     REAL,
          implied_erp_dual      REAL,
          payload_json          {json_type},
          created_at            {ts_type} DEFAULT {now_expr}
        )
    """))

    # One inversion per (symbol, region, publish-instant).
    _safe(conn,
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_implied_expectations_key "
        "ON implied_expectations(symbol, region, run_ts)"
    )
    if is_sqlite:
        _safe(conn,
            "CREATE INDEX IF NOT EXISTS ix_implied_expectations_sym "
            "ON implied_expectations(symbol, region, run_ts)"
        )
    else:
        _safe(conn,
            "CREATE INDEX IF NOT EXISTS ix_implied_expectations_sym "
            "ON implied_expectations(symbol, region, run_ts DESC)"
        )


def downgrade(conn) -> None:
    _safe(conn, "DROP TABLE IF EXISTS implied_expectations")

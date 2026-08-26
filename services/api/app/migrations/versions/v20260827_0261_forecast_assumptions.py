"""Record what each valuation FORECAST, so it can be marked on its own claim.

A DCF returns a present value and predicts no price on a date, so scoring it
against price at any horizon is a category error — it is most of why the DCF
read worst in production (MAPE 0.544) while the sell-side price target read
best (0.261), the PT being the only method whose output IS the quantity being
measured.

What a DCF actually claims is a set of forecasts about the business: revenue
compounding at some rate, a margin at year five. Those are checkable against
realised fundamentals with no reference to price at all, which makes them the
only fair basis for saying whether the analysis was right.

The row is written at publish time and resolved later. It also carries the
fundamentals AS OF the forecast, because "realised growth since we said it"
cannot be computed after the fact without knowing where we started.
"""
from __future__ import annotations

from sqlalchemy import text


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"
    pk = "INTEGER PRIMARY KEY AUTOINCREMENT" if is_sqlite else "BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY"

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS forecast_assumptions (
          id                 {pk},
          symbol             TEXT NOT NULL,
          region             TEXT NOT NULL DEFAULT 'us',
          run_ts             {ts_type} NOT NULL,
          model_version      TEXT,
          scenario           TEXT NOT NULL,

          -- what we forecast
          growth_cagr        REAL,
          margin_y5          REAL,
          terminal_growth    REAL,
          wacc_premium_bps   INTEGER,
          horizon_years      INTEGER DEFAULT 5,

          -- where we started, so realised growth is computable later
          base_revenue       REAL,
          base_margin        REAL,
          base_period_end    TEXT,

          -- filled by the resolver, once per elapsed year
          realised_growth_1y REAL,
          realised_growth_2y REAL,
          realised_growth_3y REAL,
          realised_margin_1y REAL,
          realised_margin_2y REAL,
          realised_margin_3y REAL,
          resolved_at        {ts_type},

          created_at         {ts_type} DEFAULT {now_expr}
        )
    """))

    # One row per (symbol, run, scenario). A re-run publishes a new run_ts and
    # therefore a new forecast; the old one stays as its own observation.
    conn.execute(text(
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_forecast_assumptions_run "
        "ON forecast_assumptions(symbol, region, run_ts, scenario)"
    ))
    if is_sqlite:
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_forecast_assumptions_unresolved "
            "ON forecast_assumptions(resolved_at, run_ts)"
        ))
    else:
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_forecast_assumptions_unresolved "
            "ON forecast_assumptions(resolved_at, run_ts DESC)"
        ))

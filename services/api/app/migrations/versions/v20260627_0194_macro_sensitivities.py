# app/migrations/versions/v20260627_0194_macro_sensitivities.py
"""Migration 0194 — macro_sensitivities (Macro Research Desk Track A2).

Per-stock MACRO SENSITIVITIES — the betas of a name's own weekly return on the
three macro factor families, so the desk reads each name's ACTUAL macro exposure
rather than inferring it from its sector alone:

  • rate_beta   — ∂(weekly return)/∂(Δ 10Y yield, DGS10).  NEGATIVE = hurt by
                  rising rates = long-duration / rate-sensitive.
  • fx_beta     — ∂(weekly return)/∂(broad USD weekly % change, DTWEXBGS).
  • credit_beta — ∂(weekly return)/∂(Δ HY OAS, BAMLH0A0HYM2).  NEGATIVE = hurt
                  by widening credit spreads = credit-sensitive.

Computed deterministically (numpy multivariate OLS of weekly stock returns on the
three weekly factor changes + intercept) over ~3y of overlapping weeks. `r2` is
the regression fit; `lookback_weeks` the number of aligned weeks used. One row per
(symbol, region), upserted idempotently by `macro_sensitivity.run_macro_sensitivities`.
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
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"
    pk = "AUTOINCREMENT" if is_sqlite else "GENERATED ALWAYS AS IDENTITY"

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS macro_sensitivities (
          id             INTEGER PRIMARY KEY {pk},
          symbol         TEXT NOT NULL,
          region         TEXT NOT NULL DEFAULT 'us',
          rate_beta      REAL,
          fx_beta        REAL,
          credit_beta    REAL,
          r2             REAL,
          lookback_weeks INTEGER NOT NULL DEFAULT 0,
          run_ts         {ts_type},
          created_at     {ts_type} DEFAULT {now_expr}
        )
    """))

    # One sensitivity row per (symbol, region) — used both for the per-name read
    # (latest-by-run_ts) and for upsert idempotency.
    _safe(conn,
        "CREATE INDEX IF NOT EXISTS ix_macro_sensitivities_sym "
        "ON macro_sensitivities(symbol, region)"
    )

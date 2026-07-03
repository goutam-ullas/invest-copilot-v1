# app/migrations/versions/v20260703_0212_forecast_distributions.py
"""Expectations Engine Phase 2 (PR-2.3) — the prior-only distribution store.

One table:

  forecast_distributions — per-symbol PRIOR-ONLY (zero-LLM) Monte-Carlo output:
                           the assembled per-parameter prior, the fair-value
                           quantiles (p10/p25/p50/p75/p90/mean) from N
                           correlated DCF draws, and the expected-return
                           decomposition (carry + fundamental + rerating). This
                           is the deterministic spine every later (LLM-graded)
                           distribution rests on — and, by itself, a scoreable
                           baseline seat (model_version='baseline:prior:v1')
                           written to the forecast_ledger.

The min-spread floor (idio-vol-derived) that widens degenerate priors is
persisted alongside so the resolver / renderer can see WHY a distribution was
floored. `invertible=False` rows (banks / REITs / insurance, or sparse data)
record the abstention reason rather than a garbage FCF distribution — mirroring
implied_expectations.

Written by: app/engines/expectations/prior_assembler.py +
forward_model.run_dcf_distribution — pure Python, zero LLM. Ship-dark behind
XE_PRIOR_SPINE_ENABLED (default off).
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
    # Dialect-aware boolean defaults: Postgres rejects an INTEGER default on a
    # BOOLEAN column (aborts the release_command migration); SQLite maps
    # BOOLEAN→INTEGER so the `true`/`false` literals are fine there too.
    bool_true = "1" if is_sqlite else "true"
    bool_false = "0" if is_sqlite else "false"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS forecast_distributions (
          id                    {pk},
          symbol                TEXT NOT NULL,
          region                TEXT NOT NULL DEFAULT 'us',
          run_ts                {ts_type} NOT NULL,
          model_version         TEXT NOT NULL DEFAULT 'baseline:prior:v1',
          spot                  REAL,
          wacc                  REAL,
          invertible            {bool_type} DEFAULT {bool_true},
          reason                TEXT,
          sector                TEXT,
          cohort_key            TEXT,
          n_draws               INTEGER,
          seed                  INTEGER,
          fv_p10                REAL,
          fv_p25                REAL,
          fv_p50                REAL,
          fv_p75                REAL,
          fv_p90                REAL,
          fv_mean               REAL,
          er_p50                REAL,
          er_carry              REAL,
          er_fundamental        REAL,
          er_rerating           REAL,
          idio_vol_daily        REAL,
          min_spread_frac       REAL,
          spread_floored        {bool_type} DEFAULT {bool_false},
          prior_json            {json_type},
          distribution_json     {json_type},
          payload_json          {json_type},
          created_at            {ts_type} DEFAULT {now_expr}
        )
    """))

    # One distribution per (symbol, region, model_version, publish-instant).
    _safe(conn,
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_forecast_distributions_key "
        "ON forecast_distributions(symbol, region, model_version, run_ts)"
    )
    if is_sqlite:
        _safe(conn,
            "CREATE INDEX IF NOT EXISTS ix_forecast_distributions_sym "
            "ON forecast_distributions(symbol, region, run_ts)"
        )
    else:
        _safe(conn,
            "CREATE INDEX IF NOT EXISTS ix_forecast_distributions_sym "
            "ON forecast_distributions(symbol, region, run_ts DESC)"
        )


def downgrade(conn) -> None:
    _safe(conn, "DROP TABLE IF EXISTS forecast_distributions")

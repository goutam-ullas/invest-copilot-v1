from __future__ import annotations

from sqlalchemy import text


def upgrade(conn) -> None:
    """Realized forward-return outcomes per Lead Analyst verdict, at fixed
    horizons, with SPY-relative alpha. Backfilled as verdicts mature. This is
    the measurement backbone: it lets us validate verdicts, the Haiku triage,
    and funnel channels against REALIZED returns rather than a self-referential
    label. One row per (symbol, verdict_run_ts, horizon_days)."""
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    bool_type = "INTEGER" if is_sqlite else "BOOLEAN"
    false_lit = "0" if is_sqlite else "FALSE"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"
    pk = (
        "INTEGER PRIMARY KEY AUTOINCREMENT"
        if is_sqlite
        else "INTEGER PRIMARY KEY GENERATED ALWAYS AS IDENTITY"
    )

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS verdict_outcomes (
          id                  {pk},
          symbol              TEXT NOT NULL,
          region              TEXT NOT NULL DEFAULT 'us',
          verdict_run_ts      {ts_type} NOT NULL,
          model_version       TEXT,
          view                TEXT,           -- POSITIVE | NEUTRAL | NEGATIVE
          conviction          REAL,
          valuation_rank      REAL,
          entry_channel       TEXT,           -- which funnel channel surfaced it (nullable)
          horizon_days        INTEGER NOT NULL,
          entry_ts            {ts_type},
          entry_px            REAL,
          exit_target_ts      {ts_type},
          exit_ts             {ts_type},
          exit_px             REAL,
          realized_return     REAL,           -- exit/entry - 1
          benchmark_return    REAL,           -- SPY over the same window
          alpha               REAL,           -- realized - benchmark
          matured             {bool_type} DEFAULT {false_lit},
          directional_correct {bool_type},    -- POS&ret>0 / NEG&ret<0 / NEU&|ret|<band
          created_at          {ts_type} DEFAULT {now_expr},
          updated_at          {ts_type} DEFAULT {now_expr}
        )
    """))
    conn.execute(text(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_verdict_outcomes "
        "ON verdict_outcomes(symbol, verdict_run_ts, horizon_days)"
    ))
    if is_sqlite:
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_verdict_outcomes_view "
            "ON verdict_outcomes(view, horizon_days, matured)"
        ))
    else:
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_verdict_outcomes_view "
            "ON verdict_outcomes(view, horizon_days, matured)"
        ))

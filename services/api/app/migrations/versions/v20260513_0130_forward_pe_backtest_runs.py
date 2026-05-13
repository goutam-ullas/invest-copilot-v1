# app/migrations/versions/v20260513_0130_forward_pe_backtest_runs.py
"""Forward-PE backtest table (Phase Q8d, 2026-05-13).

Stores periodic Haiku-judge scores comparing each LA run's chosen
`forward_pe.multiple` against the actual realized forward P/E
N days after the analysis ran. Surfaces aggregate accuracy +
worst-offender symbols on the founder dashboard for manual review.

Companion to the existing `llm_judge_scores` (Phase 7.12c) and
`pit_backtest_runs` (Phase 7.14b) tables — same shape, same
read pattern.

One row per (la_run_ts, symbol, scenario, scoring_checkpoint).
The same LA row is scored at 30d, 90d, and 180d post-run as
realized data accrues, giving three accuracy snapshots over time.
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
        CREATE TABLE IF NOT EXISTS forward_pe_backtest_runs (
          {pk_col},
          -- When the scoring was run (NOT the LA run itself)
          run_ts                 {ts_type} NOT NULL DEFAULT {now_expr},
          symbol                 TEXT NOT NULL,
          region                 TEXT NOT NULL DEFAULT 'us',
          -- LA row being scored (joins back to analyst_research.run_ts)
          la_run_ts              {ts_type} NOT NULL,
          scenario               TEXT NOT NULL,  -- 'bear' | 'base' | 'bull'
          -- Agent's chosen multiple from per_scenario_assumptions.<scen>.forward_pe.multiple
          agent_multiple         REAL NOT NULL,
          -- Market consensus PE at LA-run time (from Q8a annotation,
          -- or fetched from consensus_estimates if absent)
          market_multiple_at_la  REAL,
          -- Actual realized forward PE N days after the LA ran
          -- (sampled from consensus_estimates history at that checkpoint)
          realized_multiple      REAL,
          -- Days forward of la_run_ts when realized_multiple was sampled
          -- (typically 30, 90, or 180)
          realized_window_days   INTEGER NOT NULL,
          -- Quantitative error: |agent − realized| / max(realized, 1)
          relative_error         REAL,
          -- Haiku narrative score 1-5; null if the judge call wasn't
          -- run (some rows are scored quantitatively only to save cost)
          judge_score            INTEGER,
          -- Haiku's narrative justification for the score
          judge_rationale        TEXT,
          -- Free-form additional metadata: peer citations, sector
          -- median at scoring time, etc.
          metadata_json          {json_type}
        )
    """))
    _safe(conn, "CREATE INDEX IF NOT EXISTS idx_fpe_bt_symbol_run ON forward_pe_backtest_runs(symbol, la_run_ts DESC)")
    _safe(conn, "CREATE INDEX IF NOT EXISTS idx_fpe_bt_run_ts ON forward_pe_backtest_runs(run_ts DESC)")
    _safe(conn, "CREATE INDEX IF NOT EXISTS idx_fpe_bt_window ON forward_pe_backtest_runs(realized_window_days, run_ts DESC)")
    # Idempotency: one row per (la_run_ts, symbol, scenario, window)
    _safe(conn, """
        CREATE UNIQUE INDEX IF NOT EXISTS uq_fpe_bt_unique
        ON forward_pe_backtest_runs(symbol, la_run_ts, scenario, realized_window_days)
    """)

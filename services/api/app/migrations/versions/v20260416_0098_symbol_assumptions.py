"""Create symbol_assumptions table for per-company calibrated DCF inputs.

Level 1 of the assumption-calibration plan. Replaces a handful of module-level
globals (WACC_RISK_FREE, _GROWTH_CAPS, terminal_growth tiers, 18×/14× exit
multiples) with per-symbol rows produced by the deterministic calibrator
(engines/assumption_calibrator.py).

Rows carry a provenance JSON so downstream consumers can tell whether a value
came from the calibrator, a bias-corrected calibrator (Level 4), a run-time
override (Level 2), or was left to module default.

Also creates symbol_assumptions_history as an append-only mirror. Level 1
populates both tables on every successful calibration so Level 4's feedback
loop has data to regress over the moment it's turned on.
"""
from __future__ import annotations

from sqlalchemy import text


def _safe(conn, sql: str) -> None:
    """Run a DDL statement inside a SAVEPOINT — a single failure doesn't
    abort the whole migration transaction. Mirrors the pattern used by other
    migrations in this tree (e.g. v20260228_0034_market_events)."""
    nested = conn.begin_nested()
    try:
        conn.execute(text(sql))
        nested.commit()
    except Exception:
        nested.rollback()


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    json_type = "TEXT" if is_sqlite else "JSONB"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    # -- symbol_assumptions: current calibrated DCF inputs per (symbol, region)
    _safe(conn, f"""
        CREATE TABLE IF NOT EXISTS symbol_assumptions (
          symbol              TEXT NOT NULL,
          region              TEXT NOT NULL DEFAULT 'us',
          -- Revenue growth scenarios (decimal, e.g. 0.18 = 18%)
          growth_base         REAL,
          growth_bull         REAL,
          growth_bear         REAL,
          -- Margin trajectory (EBITDA margin, decimal)
          margin_start        REAL,
          margin_y5           REAL,
          -- Terminal/exit assumptions
          exit_multiple       REAL,      -- EV/EBITDA multiple at terminal year
          terminal_growth     REAL,      -- Gordon-growth g (decimal)
          -- WACC inputs (fed into _compute_wacc per-call)
          wacc_risk_free      REAL,
          wacc_beta           REAL,
          wacc_cost_of_debt   REAL,
          -- Quality metadata
          confidence          REAL,      -- 0..1, min availability of source inputs
          source_provenance   {json_type},  -- {{field: "calibrator"|"default"|"bias_adjusted"|...}}
          updated_at          {ts_type} DEFAULT {now_expr},
          PRIMARY KEY (symbol, region)
        )
    """)

    _safe(conn, (
        "CREATE INDEX IF NOT EXISTS ix_symbol_assumptions_updated "
        "ON symbol_assumptions(updated_at)"
    ))

    # -- symbol_assumptions_history: append-only snapshot for feedback-loop
    #    regression (Level 4). We start accruing rows from Level 1 day 1.
    _safe(conn, f"""
        CREATE TABLE IF NOT EXISTS symbol_assumptions_history (
          id                  INTEGER PRIMARY KEY {"AUTOINCREMENT" if is_sqlite else "GENERATED ALWAYS AS IDENTITY"},
          symbol              TEXT NOT NULL,
          region              TEXT NOT NULL DEFAULT 'us',
          snapshot_ts         {ts_type} DEFAULT {now_expr},
          growth_base         REAL,
          growth_bull         REAL,
          growth_bear         REAL,
          margin_start        REAL,
          margin_y5           REAL,
          exit_multiple       REAL,
          terminal_growth     REAL,
          wacc_risk_free      REAL,
          wacc_beta           REAL,
          wacc_cost_of_debt   REAL,
          confidence          REAL,
          source_provenance   {json_type}
        )
    """)

    if is_sqlite:
        _safe(conn, (
            "CREATE INDEX IF NOT EXISTS ix_symbol_assumptions_history_sym "
            "ON symbol_assumptions_history(symbol, region, snapshot_ts)"
        ))
    else:
        _safe(conn, (
            "CREATE INDEX IF NOT EXISTS ix_symbol_assumptions_history_sym "
            "ON symbol_assumptions_history(symbol, region, snapshot_ts DESC)"
        ))

"""Add assumption_bias_corrections for the Level-4 feedback loop.

Level 4 of the assumption-calibration plan. The feedback engine
(engines/assumption_calibration_feedback.py) compares what the calibrator
predicted ~1 year ago vs. what actually happened (derived from
earnings_actuals + fundamentals refresh). The median error per
(sector, dimension) becomes a bias correction the calibrator subtracts
before writing its next row.

The history table that feeds this regression was created in Level 1
(see v20260416_0098_symbol_assumptions.py — symbol_assumptions_history),
so Level 4 only needs the corrections table itself.

Schema:
  (sector, dimension)   composite PK — e.g. ("Technology", "growth_base")
  bias                  FLOAT — signed error (predicted - realized)
  sample_size           INT  — how many (symbol, quarter) pairs fed in
  last_updated          timestamp

Intentionally small. Bias is a scalar per cell; variance / confidence
intervals can be layered in later without migration churn.
"""
from __future__ import annotations

from sqlalchemy import text


def _safe(conn, sql: str) -> None:
    """DDL inside a SAVEPOINT — one failure doesn't abort the txn."""
    nested = conn.begin_nested()
    try:
        conn.execute(text(sql))
        nested.commit()
    except Exception:
        nested.rollback()


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    _safe(conn, f"""
        CREATE TABLE IF NOT EXISTS assumption_bias_corrections (
          sector        TEXT NOT NULL,
          dimension     TEXT NOT NULL,
          bias          REAL NOT NULL DEFAULT 0,
          sample_size   INTEGER NOT NULL DEFAULT 0,
          last_updated  {ts_type} DEFAULT {now_expr},
          PRIMARY KEY (sector, dimension)
        )
    """)

    _safe(conn, (
        "CREATE INDEX IF NOT EXISTS ix_assumption_bias_corrections_dim "
        "ON assumption_bias_corrections(dimension)"
    ))

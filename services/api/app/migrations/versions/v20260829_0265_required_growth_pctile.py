"""The required-path percentile, as its own field.

`valuation_rank` is NOT being redefined to hold this, deliberately. They point in
opposite directions -- a high valuation_rank means attractive (POSITIVE bands
71-100, magnitude from expected upside) while a high percentile means DEMANDING,
because the price requires a path the reference class has rarely delivered. A
redefinition would invert the meaning of 2,140 sealed rows under a column name
that then reads as its own opposite.

They also measure different things: valuation_rank blends six judged dimensions,
this measures one thing against base rates.

CARRIES ITS COHORT SNAPSHOT, and must. The percentile is against each name's OWN
cohort, and cohort assignment is not uniform -- MSFT's falls back to size-only at
n=52 while others do not. Two names at p92 are demanding relative to different
reference classes, so this is NOT cross-sectionally rankable and the snapshot id
is what stops someone treating it as if it were.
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
    real = "REAL" if is_sqlite else "DOUBLE PRECISION"

    # 0..1. The percentile of the implied 5y revenue CAGR against the cohort's
    # realised FORWARD outcomes -- not against today's universe.
    _safe(conn, f"ALTER TABLE analyst_research ADD COLUMN required_growth_pctile {real}")
    # Which base-rate build produced it. Without this the number is not
    # comparable to any other row, including the same symbol next week.
    _safe(conn, "ALTER TABLE analyst_research ADD COLUMN cohort_snapshot_id TEXT")
    # Which kernel solved the path it is a percentile of. Kernel configuration
    # moves implied growth ~70x more than price does.
    _safe(conn, "ALTER TABLE analyst_research ADD COLUMN kernel_id TEXT")

    if is_sqlite:
        _safe(conn, "CREATE INDEX IF NOT EXISTS ix_analyst_research_pctile "
                    "ON analyst_research(symbol, required_growth_pctile)")
    else:
        _safe(conn, "CREATE INDEX IF NOT EXISTS ix_analyst_research_pctile "
                    "ON analyst_research(symbol, required_growth_pctile DESC)")

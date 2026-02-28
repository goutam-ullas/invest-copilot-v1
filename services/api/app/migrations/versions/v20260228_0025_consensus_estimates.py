# app/migrations/versions/v20260228_0025_consensus_estimates.py
"""
Migration 0025: Create consensus_estimates, earnings_actuals, estimate_revisions tables.

Stores sell-side EPS/revenue estimates, historical earnings actuals vs estimates,
and EPS estimate revision history for the consensus engine (Phase 1A).
"""
from __future__ import annotations
from sqlalchemy import text


def _safe(conn, sql: str) -> None:
    try:
        conn.execute(text("SAVEPOINT _sp"))
        conn.execute(text(sql))
        conn.execute(text("RELEASE SAVEPOINT _sp"))
    except Exception:
        try:
            conn.execute(text("ROLLBACK TO SAVEPOINT _sp"))
        except Exception:
            pass


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    pk_suffix = "AUTOINCREMENT" if is_sqlite else "GENERATED ALWAYS AS IDENTITY"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    # Sell-side consensus estimates (forward EPS and revenue)
    _safe(conn, f"""
        CREATE TABLE IF NOT EXISTS consensus_estimates (
          id           INTEGER PRIMARY KEY {pk_suffix},
          symbol       TEXT NOT NULL,
          region       TEXT NOT NULL DEFAULT 'us',
          period_type  TEXT,
          period_end   TEXT,
          eps_est_mean REAL,
          eps_est_high REAL,
          eps_est_low  REAL,
          rev_est_mean REAL,
          num_analysts INTEGER,
          fetched_at   {ts_type} DEFAULT {now_expr}
        )
    """)

    if is_sqlite:
        _safe(conn,
            "CREATE INDEX IF NOT EXISTS ix_consensus_estimates_sym "
            "ON consensus_estimates(symbol, region, period_end)"
        )
    else:
        _safe(conn,
            "CREATE INDEX IF NOT EXISTS ix_consensus_estimates_sym "
            "ON consensus_estimates(symbol, region, period_end)"
        )

    # Historical earnings actuals vs estimates (beat/miss record)
    _safe(conn, f"""
        CREATE TABLE IF NOT EXISTS earnings_actuals (
          id            INTEGER PRIMARY KEY {pk_suffix},
          symbol        TEXT NOT NULL,
          period_end    TEXT NOT NULL,
          actual_eps    REAL,
          estimated_eps REAL,
          surprise_pct  REAL,
          surprise_dir  TEXT,
          reported_at   {ts_type},
          source        TEXT DEFAULT 'finnhub',
          UNIQUE(symbol, period_end)
        )
    """)

    if is_sqlite:
        _safe(conn,
            "CREATE INDEX IF NOT EXISTS ix_earnings_actuals_sym "
            "ON earnings_actuals(symbol, period_end)"
        )
    else:
        _safe(conn,
            "CREATE INDEX IF NOT EXISTS ix_earnings_actuals_sym "
            "ON earnings_actuals(symbol, period_end DESC)"
        )

    # EPS estimate revision history
    _safe(conn, f"""
        CREATE TABLE IF NOT EXISTS estimate_revisions (
          id              INTEGER PRIMARY KEY {pk_suffix},
          symbol          TEXT NOT NULL,
          period_end      TEXT NOT NULL,
          revision_date   TEXT NOT NULL,
          eps_est_before  REAL,
          eps_est_after   REAL,
          revision_pct    REAL,
          direction       TEXT,
          UNIQUE(symbol, period_end, revision_date)
        )
    """)

    if is_sqlite:
        _safe(conn,
            "CREATE INDEX IF NOT EXISTS ix_estimate_revisions_sym "
            "ON estimate_revisions(symbol, revision_date)"
        )
    else:
        _safe(conn,
            "CREATE INDEX IF NOT EXISTS ix_estimate_revisions_sym "
            "ON estimate_revisions(symbol, revision_date DESC)"
        )

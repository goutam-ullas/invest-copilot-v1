from __future__ import annotations
from sqlalchemy import text


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS universe_scores (
          id          INTEGER PRIMARY KEY {"AUTOINCREMENT" if is_sqlite else "GENERATED ALWAYS AS IDENTITY"},
          symbol      TEXT NOT NULL,
          region      TEXT NOT NULL DEFAULT 'us',
          run_ts      {ts_type} NOT NULL,
          target_base     REAL,
          upside_pct      REAL,
          confidence      REAL,
          score_valuation REAL,
          score_quality   REAL,
          score_risk      REAL,
          score_composite REAL,
          view            TEXT,
          conviction      REAL,
          industry        TEXT,
          sector          TEXT,
          market_cap      REAL,
          pe_fwd          REAL,
          ps_fwd          REAL,
          ev_ebitda       REAL,
          fcf_yield       REAL,
          growth_rate     REAL,
          vol_1y          REAL,
          created_at      {ts_type} DEFAULT {now_expr}
        )
    """))

    if is_sqlite:
        conn.execute(text(
            "CREATE UNIQUE INDEX IF NOT EXISTS ux_universe_scores_sym_run "
            "ON universe_scores(symbol, region, run_ts)"
        ))
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_universe_scores_view "
            "ON universe_scores(view, score_composite)"
        ))
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_universe_scores_sector "
            "ON universe_scores(sector, view)"
        ))
    else:
        conn.execute(text(
            "CREATE UNIQUE INDEX IF NOT EXISTS ux_universe_scores_sym_run "
            "ON universe_scores(symbol, region, run_ts)"
        ))
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_universe_scores_view "
            "ON universe_scores(view, score_composite DESC)"
        ))
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_universe_scores_sector "
            "ON universe_scores(sector, view)"
        ))

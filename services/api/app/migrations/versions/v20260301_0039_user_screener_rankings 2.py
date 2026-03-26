# app/migrations/versions/v20260301_0039_user_screener_rankings.py
"""
Migration 0039: Create user_screener_rankings table.

Stores per-user re-weighted screener ranks. Each daily screener run produces
global factor scores; this table re-weights those scores by the user's IPS-derived
methodology weights so the analyst and advisor see a personalized symbol shortlist.
"""
from __future__ import annotations
from sqlalchemy import text


def _safe(conn, sql: str) -> None:
    try:
        conn.execute(text("SAVEPOINT _sp_0039"))
        conn.execute(text(sql))
        conn.execute(text("RELEASE SAVEPOINT _sp_0039"))
    except Exception:
        try:
            conn.execute(text("ROLLBACK TO SAVEPOINT _sp_0039"))
        except Exception:
            pass


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    _safe(conn, f"""
        CREATE TABLE IF NOT EXISTS user_screener_rankings (
          id             INTEGER PRIMARY KEY {"AUTOINCREMENT" if is_sqlite else "GENERATED ALWAYS AS IDENTITY"},
          user_id        TEXT NOT NULL,
          region         TEXT NOT NULL DEFAULT 'us',
          symbol         TEXT NOT NULL,
          run_ts         {ts_type},
          methodology    TEXT NOT NULL DEFAULT 'balanced',
          user_score     REAL,
          user_rank      INTEGER,
          global_rank    INTEGER,
          w_growth       REAL,
          w_value        REAL,
          w_quality      REAL,
          w_mom          REAL,
          w_risk         REAL,
          score_growth   REAL,
          score_value    REAL,
          score_quality  REAL,
          score_momentum REAL,
          score_risk     REAL,
          created_at     {ts_type} DEFAULT {now_expr}
        )
    """)

    if is_sqlite:
        _safe(conn, (
            "CREATE INDEX IF NOT EXISTS ix_usr_rankings_user_region_run "
            "ON user_screener_rankings(user_id, region, run_ts)"
        ))
        _safe(conn, (
            "CREATE INDEX IF NOT EXISTS ix_usr_rankings_user_region_rank "
            "ON user_screener_rankings(user_id, region, user_rank)"
        ))
    else:
        _safe(conn, (
            "CREATE INDEX IF NOT EXISTS ix_usr_rankings_user_region_run "
            "ON user_screener_rankings(user_id, region, run_ts DESC)"
        ))
        _safe(conn, (
            "CREATE INDEX IF NOT EXISTS ix_usr_rankings_user_region_rank "
            "ON user_screener_rankings(user_id, region, user_rank ASC)"
        ))

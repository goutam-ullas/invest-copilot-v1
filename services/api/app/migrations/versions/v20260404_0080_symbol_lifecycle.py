"""Symbol lifecycle table — unified tiering for all asset types.

Replaces coverage_universe with a single lifecycle model:
  INDEXED → TRACKED → COVERED → DEEP_COVERED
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
    bool_type = "INTEGER" if is_sqlite else "BOOLEAN"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS symbol_lifecycle (
            id          INTEGER PRIMARY KEY {"AUTOINCREMENT" if is_sqlite else "GENERATED ALWAYS AS IDENTITY"},
            user_id     TEXT NOT NULL,
            symbol      TEXT NOT NULL,
            region      TEXT NOT NULL DEFAULT 'us',
            asset_type  TEXT NOT NULL DEFAULT 'us_stock',
            stage       TEXT NOT NULL DEFAULT 'indexed',
            entry_reason TEXT,
            portfolio_weight REAL,
            is_pinned   {bool_type} DEFAULT {0 if is_sqlite else 'FALSE'},
            promoted_at {ts_type},
            last_analyzed_at {ts_type},
            created_at  {ts_type} DEFAULT {now_expr}
        )
    """))

    # Unique constraint: one row per (user, symbol, region)
    if is_sqlite:
        _safe(conn, """
            CREATE UNIQUE INDEX IF NOT EXISTS uq_symbol_lifecycle_user_sym
            ON symbol_lifecycle(user_id, symbol, region)
        """)
    else:
        _safe(conn, """
            CREATE UNIQUE INDEX IF NOT EXISTS uq_symbol_lifecycle_user_sym
            ON symbol_lifecycle(user_id, symbol, region)
        """)

    # Index for stage-based queries (orchestrator, scheduler)
    if is_sqlite:
        _safe(conn, """
            CREATE INDEX IF NOT EXISTS ix_symbol_lifecycle_stage
            ON symbol_lifecycle(stage, region)
        """)
    else:
        _safe(conn, """
            CREATE INDEX IF NOT EXISTS ix_symbol_lifecycle_stage
            ON symbol_lifecycle(stage, region)
        """)

    # Index for user-scoped lookups
    _safe(conn, """
        CREATE INDEX IF NOT EXISTS ix_symbol_lifecycle_user
        ON symbol_lifecycle(user_id, region, stage)
    """)

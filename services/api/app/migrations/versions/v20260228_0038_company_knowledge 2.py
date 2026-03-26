# app/migrations/versions/v20260228_0038_company_knowledge.py
"""
Migration 0038: Create company_knowledge table.

Stores per-company persistent memory that accumulates across analyst runs.
Management guidance accuracy, earnings beat/miss patterns, competitive position
insights, and key risks — all retrieved before each analysis and updated after
each earnings cycle.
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
    bool_type = "INTEGER" if is_sqlite else "BOOLEAN"
    json_type = "TEXT" if is_sqlite else "JSONB"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    _safe(conn, f"""
        CREATE TABLE IF NOT EXISTS company_knowledge (
          id             INTEGER PRIMARY KEY {"AUTOINCREMENT" if is_sqlite else "GENERATED ALWAYS AS IDENTITY"},
          symbol         TEXT NOT NULL,
          knowledge_type TEXT NOT NULL,
          content        TEXT NOT NULL,
          confidence     REAL DEFAULT 0.7,
          evidence_refs  {json_type},
          valid_until    TEXT,
          superseded     {bool_type} DEFAULT {"0" if is_sqlite else "false"},
          created_at     {ts_type} DEFAULT {now_expr},
          updated_at     {ts_type} DEFAULT {now_expr}
        )
    """)

    # Index on (symbol, knowledge_type) for active entries
    if is_sqlite:
        _safe(conn, (
            "CREATE INDEX IF NOT EXISTS ix_company_knowledge_sym_type "
            "ON company_knowledge(symbol, knowledge_type)"
        ))
    else:
        _safe(conn, (
            "CREATE INDEX IF NOT EXISTS ix_company_knowledge_sym_type "
            "ON company_knowledge(symbol, knowledge_type) WHERE NOT superseded"
        ))

    # Index for expiry queries
    _safe(conn, (
        "CREATE INDEX IF NOT EXISTS ix_company_knowledge_valid_until "
        "ON company_knowledge(symbol, valid_until)"
    ))

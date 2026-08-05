# app/migrations/versions/v20260806_0245_macro_actors.py
"""Dalio-engine Phase 4: the actor monitor column.

`macro_cycle_state.actors_json` — the seventh governed module: who buys the
bonds (auction demand states, SOMA absorption, foreign-holdings trend) plus
the forward-only Fedspeak tone read (supplementary, outside the manifest-seal
system by declaration).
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
    json_type = "TEXT" if is_sqlite else "JSONB"
    _safe(conn, f"ALTER TABLE macro_cycle_state ADD COLUMN actors_json {json_type}")


def downgrade(conn) -> None:
    return None

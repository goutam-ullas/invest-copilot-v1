"""Immutable canonical allocator payload on accepted macro state records."""
from __future__ import annotations

from sqlalchemy import inspect, text


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    json_type = "TEXT" if is_sqlite else "JSONB"
    columns = {column["name"] for column in inspect(conn).get_columns("macro_cycle_state_acceptance")}
    if "allocator_payload_json" not in columns:
        conn.execute(text(
            f"ALTER TABLE macro_cycle_state_acceptance ADD COLUMN allocator_payload_json {json_type}"
        ))
    if "allocator_payload_hash" not in columns:
        conn.execute(text(
            "ALTER TABLE macro_cycle_state_acceptance ADD COLUMN allocator_payload_hash TEXT"
        ))


def downgrade(conn) -> None:
    return None

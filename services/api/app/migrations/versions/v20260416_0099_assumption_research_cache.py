"""Add research-packet cache columns to symbol_assumptions.

Level 3 of the assumption-calibration plan. The Assumptions Researcher
(engines/assumptions_researcher.py) runs a Haiku pre-flight call per
symbol to generate a structured research packet (growth / margins / exit
multiple / WACC inputs + rationales + citations). Packets are cached on
symbol_assumptions to keep the per-run cost low — stale packets (>48h)
get regenerated.

Two columns:
  research_packet_json  — Pydantic-validated packet output
  research_packet_at    — timestamp of last successful Haiku call

Not a PK change; both columns are nullable so existing rows keep working
unchanged until the researcher runs for that symbol.
"""
from __future__ import annotations

from sqlalchemy import text


def _safe(conn, sql: str) -> None:
    """DDL inside a SAVEPOINT — one failure doesn't abort the transaction."""
    nested = conn.begin_nested()
    try:
        conn.execute(text(sql))
        nested.commit()
    except Exception:
        nested.rollback()


def _has_column(conn, table: str, column: str) -> bool:
    """Dialect-aware column-existence check.

    Postgres: query information_schema.
    SQLite:   PRAGMA table_info + parse.
    """
    dialect = conn.engine.dialect.name
    try:
        if dialect == "sqlite":
            rows = conn.execute(text(f"PRAGMA table_info({table})")).fetchall()
            return any(r[1] == column for r in rows)
        # postgres / others
        row = conn.execute(
            text(
                "SELECT 1 FROM information_schema.columns "
                "WHERE table_name = :t AND column_name = :c"
            ),
            {"t": table, "c": column},
        ).fetchone()
        return row is not None
    except Exception:
        return False


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    json_type = "TEXT" if is_sqlite else "JSONB"

    # Guard each ALTER — re-running the migration on a partially-applied DB
    # (e.g. migration ran, then crashed before updating schema_migrations)
    # shouldn't explode. The _safe SAVEPOINT already handles the "column
    # already exists" error on postgres, but sqlite 3 < 3.35 errors the
    # whole transaction, so we branch on existence.
    if not _has_column(conn, "symbol_assumptions", "research_packet_json"):
        _safe(conn, (
            f"ALTER TABLE symbol_assumptions "
            f"ADD COLUMN research_packet_json {json_type}"
        ))

    if not _has_column(conn, "symbol_assumptions", "research_packet_at"):
        _safe(conn, (
            f"ALTER TABLE symbol_assumptions "
            f"ADD COLUMN research_packet_at {ts_type}"
        ))

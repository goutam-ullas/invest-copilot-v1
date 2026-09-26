"""Separate forward read claims from historical replays.

Rows created before this migration were often seeded from historical driver
values. They remain useful as methodology replays, but they cannot support a
forward-performance claim. New rows default to ``forward`` and can only be
scored once a source publication dated after the sealed read is available.
"""
from __future__ import annotations

from sqlalchemy import text


def _safe(conn, statement: str) -> None:
    try:
        conn.execute(text(statement))
    except Exception:
        # SQLite and Postgres report duplicate columns differently. Migrations
        # in this repository are intentionally safe to re-run during setup.
        pass


def upgrade(conn) -> None:
    _safe(conn, "ALTER TABLE driver_read_ledger ADD COLUMN claim_mode TEXT DEFAULT 'forward'")
    _safe(conn, "ALTER TABLE driver_read_ledger ADD COLUMN next_print_published_at TEXT")
    conn.execute(text(
        "UPDATE driver_read_ledger SET claim_mode = 'historical_replay' "
        "WHERE claim_mode IS NULL OR claim_mode = 'forward'"
    ))
    conn.execute(text(
        "CREATE INDEX IF NOT EXISTS ix_drl_claim_mode "
        "ON driver_read_ledger(region, claim_mode, read_at)"
    ))

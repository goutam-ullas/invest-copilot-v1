# app/migrations/versions/v20260704_0220_examined_conviction_revisit_struct.py
"""Expectations Engine Phase 4 (PR-4.2, the ACC bridge) — structured revisit
condition columns on examined_conviction.

The existing `revisit_condition` is FREE-TEXT (display-only, no resolver). Phase
4's scenario triggers are structured {metric, comparator, threshold, deadline}.
To let a user ADOPT an engine scenario trigger as a machine-resolvable revisit
condition — so a fired trigger can auto-resolve the conviction — we add nullable
structured columns ALONGSIDE the free-text one (fully backward compatible: every
existing row keeps revisit_kind='free_text' by default and untouched free-text).

  revisit_kind        'free_text' (default, legacy) | 'falsifier'
  revisit_metric      revenue_growth_yoy | operating_margin | price_return
  revisit_comparator  below | above
  revisit_threshold   REAL
  revisit_unit        pct | usd
  revisit_source_run_ts  the engine run whose scenario trigger was adopted

ALTERs are individually savepoint-wrapped (_safe) so a column that already
exists (idempotent re-run) or a dialect quirk can't abort the release_command.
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
    # TEXT + REAL only — no booleans, no non-default integers, so the DEFAULT
    # literals are dialect-safe on both SQLite and Postgres.
    _safe(conn, "ALTER TABLE examined_conviction ADD COLUMN revisit_kind TEXT DEFAULT 'free_text'")
    _safe(conn, "ALTER TABLE examined_conviction ADD COLUMN revisit_metric TEXT")
    _safe(conn, "ALTER TABLE examined_conviction ADD COLUMN revisit_comparator TEXT")
    _safe(conn, "ALTER TABLE examined_conviction ADD COLUMN revisit_threshold REAL")
    _safe(conn, "ALTER TABLE examined_conviction ADD COLUMN revisit_unit TEXT")
    _safe(conn, "ALTER TABLE examined_conviction ADD COLUMN revisit_source_run_ts TEXT")
    # resolver access pattern: scan un-resolved falsifier convictions whose
    # deadline (in revisit_by) has passed. Index the (revisit_kind) partition.
    _safe(conn,
        "CREATE INDEX IF NOT EXISTS ix_ec_revisit_kind "
        "ON examined_conviction(revisit_kind)"
    )


def downgrade(conn) -> None:
    # SQLite pre-3.35 can't DROP COLUMN; Postgres can. Best-effort, savepoint-wrapped.
    for col in ("revisit_kind", "revisit_metric", "revisit_comparator",
                "revisit_threshold", "revisit_unit", "revisit_source_run_ts"):
        _safe(conn, f"ALTER TABLE examined_conviction DROP COLUMN {col}")

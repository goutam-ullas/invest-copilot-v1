"""Seam B: a claim tagged to one driver of its company's vocabulary
(driver-model plan, Phase 5).

One row per (claim, structure version): the driver the claim moves, the
direction it implies for that driver's value, the tagger's confidence, and
where the tag came from (a rule, a model, or a person). Claim ids are the
deterministic ids from claim_typer, so a re-extraction of the same
disclosure keeps its tag; a new structure version re-tags from scratch.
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
    ts = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    now = "CURRENT_TIMESTAMP" if is_sqlite else "now()"
    pk = "INTEGER PRIMARY KEY AUTOINCREMENT" if is_sqlite else "INTEGER PRIMARY KEY GENERATED ALWAYS AS IDENTITY"
    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS driver_claim_tags (
          id                 {pk},
          symbol             TEXT NOT NULL,
          region             TEXT NOT NULL DEFAULT 'us',
          claim_id           TEXT NOT NULL,
          structure_version  INTEGER NOT NULL,
          driver_id          TEXT,
          polarity           TEXT NOT NULL DEFAULT 'unclear',
          confidence         REAL,
          scope              TEXT,
          source             TEXT NOT NULL,
          model              TEXT,
          reason             TEXT,
          claim_text         TEXT,
          created_at         {ts} DEFAULT {now}
        )
    """))
    _safe(conn, "CREATE UNIQUE INDEX IF NOT EXISTS ux_driver_claim_tags_key "
                "ON driver_claim_tags(symbol, region, claim_id, structure_version)")
    _safe(conn, "CREATE INDEX IF NOT EXISTS ix_driver_claim_tags_sym "
                "ON driver_claim_tags(symbol, region, structure_version)")

# app/migrations/versions/v20260703_0213_evidence_packs.py
"""Expectations Engine Phase 3 (PR-3.1) — the blind evidence pack store.

One table:

  evidence_packs — a structured, content-hashable evidence pack per symbol.
                   In blind mode it carries ONLY price-blind evidence
                   (fundamentals, growth/margin history, segment mix, dated
                   filing/news snippets, sector/cohort context) — NEVER spot,
                   price targets, ratings, prior-verdict, upside, or any
                   dollar-valued target. The `content_hash` is a UNIQUE key
                   over the canonical (sort-keyed) JSON so the same pack
                   content dedups to one immutable row — replays, the later
                   grader seats, and the perturbation harness all key off it.

`blind` records whether the pack is a blind pack (the only mode the LLM
grader seats may consume). `linter_ok` records whether the pack passed the
deterministic anti-leakage linter. `as_of` is the anchor date the pack was
assembled at (PIT filtering); NULL = "now". The pack is IMMUTABLE: writes
are INSERT ... ON CONFLICT (content_hash) DO NOTHING — same content never
rewrites, different content mints a new row.

Written by: app/engines/quant_briefing.build_pack + the Phase-3 seat
orchestrator (a later PR). Pure assembly + one Haiku retrieval call; no
valuation math. Ship-dark behind XE_BLIND_PACKS_ENABLED (default off) —
the pack BUILDER (build_pack) is pure + safe-on; the flag only gates the
batch persistence path.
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
    pk = "INTEGER PRIMARY KEY AUTOINCREMENT" if is_sqlite else "BIGSERIAL PRIMARY KEY"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    json_type = "TEXT" if is_sqlite else "JSONB"
    bool_type = "INTEGER" if is_sqlite else "BOOLEAN"
    # Dialect-aware boolean defaults: Postgres rejects an INTEGER default on a
    # BOOLEAN column (aborts the release_command migration); SQLite maps
    # BOOLEAN→INTEGER so the `true`/`false` literals are fine there too.
    bool_true = "1" if is_sqlite else "true"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS evidence_packs (
          id                 {pk},
          content_hash       TEXT NOT NULL,
          symbol             TEXT NOT NULL,
          region             TEXT NOT NULL DEFAULT 'us',
          run_ts             {ts_type} NOT NULL,
          as_of              {ts_type},
          blind              {bool_type} DEFAULT {bool_true},
          pack_version       TEXT NOT NULL DEFAULT 'evidence_pack:v1',
          linter_ok          {bool_type} DEFAULT {bool_true},
          linter_findings    {json_type},
          n_snippets         INTEGER DEFAULT 0,
          pack_json          {json_type},
          created_at         {ts_type} DEFAULT {now_expr}
        )
    """))

    # The content hash is the immutability + dedup key. Same content → one row.
    _safe(conn,
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_evidence_packs_hash "
        "ON evidence_packs(content_hash)"
    )
    if is_sqlite:
        _safe(conn,
            "CREATE INDEX IF NOT EXISTS ix_evidence_packs_sym "
            "ON evidence_packs(symbol, region, run_ts)"
        )
    else:
        _safe(conn,
            "CREATE INDEX IF NOT EXISTS ix_evidence_packs_sym "
            "ON evidence_packs(symbol, region, run_ts DESC)"
        )


def downgrade(conn) -> None:
    _safe(conn, "DROP TABLE IF EXISTS evidence_packs")

# app/migrations/versions/v20260703_0214_evidence_claims.py
"""Expectations Engine Phase 3 (PR-3.2) — the typed, tiered evidence claim store.

One table:

  evidence_claims — the normalized, tiered claim vocabulary the later grader
                    seats may cite. Each claim carries a DETERMINISTIC
                    `claim_id` (a stable hash over symbol + source_ref +
                    normalized text — same underlying disclosure always maps to
                    the same id across runs, so a seat's citation stays valid on
                    re-extraction), a `tier`:
                      - A = quantified in-filing (hard 10-K/10-Q numbers; the
                            strongest, highest notch cap)
                      - B = guidance, credibility-weighted by the earnings
                            beat/met/miss track record
                      - C = narrative (soft, lowest notch cap)
                    a `source` pointer (which engine + row it came from), the
                    `as_of` / `dated_at` provenance, a `polarity`
                    (positive/negative/neutral), a `driver` (the P&L axis it
                    touches), and the raw structured `claim_json`.

`notch_cap` is the per-tier maximum notch magnitude the grader seats may
apply when citing this claim (A=4, B=2, C=1 in 0.25σ units) — persisted so
the seat validator can clip over-cap notches deterministically without
re-deriving the tier. `credibility_band` (B claims only) carries the
guidance track-record band that weights the claim.

The claim set is content-addressed per (symbol, claim_id): re-extraction
upserts the same id (idempotent). Written by
app/engines/expectations/claim_typer.py — pure normalization over the
existing risk/opportunity/transcript/segment extractions; zero LLM, zero
valuation math. Ship-dark behind XE_CLAIM_TYPER_ENABLED (default off) — the
typer itself is pure + safe-on; the flag only gates the batch persistence
path.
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
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS evidence_claims (
          id                 {pk},
          claim_id           TEXT NOT NULL,
          symbol             TEXT NOT NULL,
          region             TEXT NOT NULL DEFAULT 'us',
          run_ts             {ts_type} NOT NULL,
          tier               TEXT NOT NULL,
          notch_cap          INTEGER NOT NULL DEFAULT 1,
          source             TEXT NOT NULL,
          source_ref         TEXT,
          driver             TEXT,
          polarity           TEXT NOT NULL DEFAULT 'neutral',
          horizon            TEXT,
          credibility_band   TEXT,
          dated_at           {ts_type},
          as_of              {ts_type},
          claim_text         TEXT,
          claim_json         {json_type},
          claim_set_version  TEXT NOT NULL DEFAULT 'claim_typer:v1',
          created_at         {ts_type} DEFAULT {now_expr}
        )
    """))

    # (symbol, claim_id) is the idempotent upsert key — the same underlying
    # disclosure re-extracted maps to the same row.
    _safe(conn,
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_evidence_claims_key "
        "ON evidence_claims(symbol, claim_id)"
    )
    if is_sqlite:
        _safe(conn,
            "CREATE INDEX IF NOT EXISTS ix_evidence_claims_sym "
            "ON evidence_claims(symbol, region, run_ts)"
        )
    else:
        _safe(conn,
            "CREATE INDEX IF NOT EXISTS ix_evidence_claims_sym "
            "ON evidence_claims(symbol, region, run_ts DESC)"
        )
    _safe(conn,
        "CREATE INDEX IF NOT EXISTS ix_evidence_claims_tier "
        "ON evidence_claims(symbol, tier)"
    )


def downgrade(conn) -> None:
    _safe(conn, "DROP TABLE IF EXISTS evidence_claims")

# app/migrations/versions/v20260724_0228_analyst_tables_ddl.py
"""Canonical CREATE TABLE for `analyst_research` + `analyst_rankings`.

These two tables — the primary per-symbol Lead Analyst output — were never
defined by a migration. In production they exist (bootstrapped out-of-band, then
extended by ALTER-only migrations for user_id/valuation_rank/industry/etc.), but
an environment built from migrations alone has NO such tables, and 35 test
fixtures each hand-roll their own divergent copy. That gap already caused real
breakage: a reader that named a column the local copy happened to lack failed
the whole query (see reasoning_artifact.py / get_la_verdict).

This migration adopts the tables into the migration system. The column set,
types, indexes, and primary keys below mirror the live production schema
(introspected 2026-07-24), and every statement is `IF NOT EXISTS`, so on
production it is a pure no-op — nothing is recreated or altered, and prod's
existing constraints are untouched. On a fresh Postgres database it creates the
canonical shape a single time (see SCOPE below for why SQLite is excluded).

SCOPE — Postgres only. The stated risk is a real environment (Postgres) rebuilt
from migrations having no analyst tables. SQLite is used exclusively by the test
suite, where ~15 fixtures already hand-roll their OWN divergent copies of these
tables — some omitting real columns, some inventing columns prod does not have
(e.g. a `model_version` on analyst_rankings). Materializing a single canonical
SQLite shape here would retroactively collide with every one of those fixtures.
Since no non-test environment uses SQLite, this migration no-ops on SQLite and
takes effect only on Postgres — closing the real risk with zero test churn. The
reader-side `SELECT *` fix (reasoning_artifact / get_la_verdict) already makes the
code tolerant of the fixtures' divergence.

One deliberate deviation from prod: prod marks several non-key `analyst_rankings`
columns NOT NULL (rank / analyst_view / conviction / analyst_score); this DDL
leaves them nullable. Real writers always populate them, and on prod the whole
statement is an `IF NOT EXISTS` no-op, so prod's constraints are untouched; the
looser shape only matters on a fresh Postgres build, where being permissive is
harmless.

Additive and idempotent: safe to run anywhere, changes nothing where the tables
already exist.
"""
from __future__ import annotations

from sqlalchemy import text


def upgrade(conn) -> None:
    # Postgres only — see the module docstring. On SQLite (tests only) the
    # fixtures own these tables' shape, so this migration must not touch them.
    if conn.engine.dialect.name == "sqlite":
        return

    ts = "TIMESTAMPTZ"
    json_t = "JSONB"
    dbl = "DOUBLE PRECISION"
    now = "now()"
    pk_id = "BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY"

    # ── analyst_research ── PK = id (identity); UNIQUE (run_ts, symbol) is the
    # ON CONFLICT target the writer relies on.
    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS analyst_research (
          id                {pk_id},
          run_ts            {ts} NOT NULL,
          symbol            TEXT NOT NULL,
          region            TEXT,
          sources_used      TEXT,
          thesis            TEXT,
          risks             TEXT,
          view              TEXT,
          conviction        INTEGER,
          notes             TEXT,
          created_at        {ts} NOT NULL DEFAULT {now},
          thesis_json       {json_t},
          evidence_ids      {json_t},
          confidence        INTEGER,
          confidence_reason TEXT,
          model_version     TEXT,
          insight           TEXT,
          checklist_json    {json_t},
          screener_run_ts   {ts},
          price_snapshot    {json_t},
          target_range      {json_t},
          upside_pct        {dbl},
          why_now           TEXT,
          user_id           TEXT,
          valuation_rank    INTEGER,
          industry          TEXT
        )
    """))
    conn.execute(text(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_analyst_run_symbol "
        "ON analyst_research (run_ts, symbol)"))
    conn.execute(text(
        f"CREATE INDEX IF NOT EXISTS idx_analyst_research_run_ts "
        f"ON analyst_research (run_ts DESC)"))
    conn.execute(text(
        "CREATE INDEX IF NOT EXISTS idx_analyst_research_symbol "
        "ON analyst_research (symbol)"))
    conn.execute(text(
        f"CREATE INDEX IF NOT EXISTS idx_analyst_research_user_region_run "
        f"ON analyst_research (user_id, region, run_ts DESC)"))

    # ── analyst_rankings ── PK = (run_ts, symbol); no surrogate id in prod.
    # Non-key columns are left NULLABLE even though prod marks several NOT NULL —
    # see the module docstring (avoids over-constraining pre-existing callers;
    # a no-op on prod, where the stricter constraints already stand).
    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS analyst_rankings (
          run_ts            {ts} NOT NULL,
          symbol            TEXT NOT NULL,
          rank              INTEGER,
          analyst_view      TEXT,
          conviction        INTEGER,
          analyst_score     {dbl},
          explanation_short TEXT,
          evidence_ids      {json_t},
          sources_used      TEXT DEFAULT 'UNKNOWN',
          config_snapshot   {json_t},
          created_at        {ts} NOT NULL DEFAULT {now},
          checklist_json    {json_t},
          screener_run_ts   {ts},
          region            TEXT,
          price_snapshot    {json_t},
          target_range      {json_t},
          upside_pct        {dbl},
          why_now           TEXT,
          user_id           TEXT,
          probability_bull  REAL,
          primary_risk      TEXT,
          key_disagreements TEXT,
          valuation_rank    INTEGER,
          PRIMARY KEY (run_ts, symbol)
        )
    """))
    conn.execute(text(
        "CREATE INDEX IF NOT EXISTS idx_analyst_rankings_run_rank "
        "ON analyst_rankings (run_ts, rank)"))
    conn.execute(text(
        "CREATE INDEX IF NOT EXISTS idx_analyst_rankings_symbol "
        "ON analyst_rankings (symbol)"))
    conn.execute(text(
        f"CREATE INDEX IF NOT EXISTS idx_analyst_rankings_user_region_run "
        f"ON analyst_rankings (user_id, region, run_ts DESC)"))

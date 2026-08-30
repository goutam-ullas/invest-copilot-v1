"""Guards for the shared `analyst_research` SQLite fixture.

`analyst_research` is created by a Postgres-only migration
(v20260724_0228_analyst_tables_ddl), so the SQLite test suite has to create the
table itself. That used to be ~37 hand-written copies, drifting independently:
a column added to the real table broke only whichever fixture happened to
exercise the real writer, and the failure looked unrelated to its cause.

tests/helpers.create_analyst_research_table() is now the single definition, and
it derives its columns from the migration. These tests are what keeps that
claim honest — the first pins the derivation to the migration, the second runs
the real persistence path against the fixture, which is the check that would
have caught the original breakage at its source.
"""
from __future__ import annotations

import pathlib
import re
from datetime import datetime, timezone

import pytest
from sqlalchemy import create_engine, text

from app.engines.analyst_modules import persistence
from tests.helpers import create_analyst_research_table

_MIGRATION_SRC = (
    pathlib.Path(__file__).resolve().parents[1]
    / "app" / "migrations" / "versions" / "v20260724_0228_analyst_tables_ddl.py"
)


def _fixture_columns(eng) -> list[str]:
    with eng.connect() as conn:
        return [r[1] for r in conn.execute(text("PRAGMA table_info(analyst_research)"))]


@pytest.fixture
def eng(tmp_path):
    e = create_engine(f"sqlite:///{tmp_path/'ar.db'}")
    with e.begin() as conn:
        create_analyst_research_table(conn)
    return e


def test_fixture_contains_every_column_the_migration_creates(eng):
    """Every column of the adoption migration's CREATE TABLE is present.

    Parsed straight out of the migration's source here, deliberately NOT via
    the helper's own extraction, so a bug in that extraction shows up as a
    mismatch rather than cancelling itself out.

    A SUPERSET, not equality: the adoption migration is the table's starting
    shape, and later migrations ADD COLUMN to it. Demanding equality asserted
    the table never grew — which is precisely the drift this fixture exists to
    absorb, and it failed the moment view_basis and required_growth_pctile
    landed. `test_alter_added_columns_are_present` covers the additions.
    """
    src = _MIGRATION_SRC.read_text()
    start = src.index("CREATE TABLE IF NOT EXISTS analyst_research (")
    body = src[start : src.index('""")', start)]
    migration_cols = [
        line.strip().split()[0]
        for line in body.splitlines()[1:]
        if line.strip() and not line.strip().startswith(")")
    ]
    assert migration_cols, "could not parse the migration's column list"

    missing = [c for c in migration_cols if c not in _fixture_columns(eng)]
    assert not missing, f"fixture is missing migration columns: {missing}"


def test_alter_added_columns_are_present(eng):
    """Columns added AFTER the adoption migration must reach the fixture too —
    the literal-SQL case and the f-string case, which are found by different
    passes of the derivation."""
    cols = _fixture_columns(eng)
    assert "required_growth_pctile" in cols   # literal ALTER (v20260829_0265)
    assert "view_basis" in cols               # f-string ALTER (v20260829_0264)


def test_fixture_is_idempotent_and_accepts_extra_columns(tmp_path):
    e = create_engine(f"sqlite:///{tmp_path/'idem.db'}")
    with e.begin() as conn:
        create_analyst_research_table(conn)
        create_analyst_research_table(conn)  # IF NOT EXISTS — no error
    e2 = create_engine(f"sqlite:///{tmp_path/'extra.db'}")
    create_analyst_research_table(e2, extra_columns={"updated_at": "TEXT"})  # Engine form
    assert "updated_at" in _fixture_columns(e2)


def test_real_persistence_path_writes_into_the_fixture(eng, monkeypatch):
    """The regression guard: run analyst_modules.persistence.write_research —
    the module that names every column — against the shared fixture.

    A column added to the migration but missing from the fixture fails here
    ("table analyst_research has no column named X"), at the place that
    explains the cause, instead of in an arbitrary unrelated test file.
    """
    monkeypatch.setattr(persistence, "get_engine", lambda: eng)
    run_ts = datetime(2026, 8, 29, 12, 0, tzinfo=timezone.utc)

    def _write(view: str, conviction: int) -> None:
        persistence.write_research(
            run_ts=run_ts,
            screener_run_ts=run_ts,
            symbol="AAPL",
            region="us",
            user_id="u-1",
            view=view,
            conviction=conviction,
            score=71.5,
            thesis="Margins inflect as the services mix rises.",
            risks="Multiple compression if growth stalls.",
            checklist_json={"scorecard": {"valuation": "POSITIVE"}},
            evidence_ids=[1, 2, 3],
            price_snapshot={"spot": 210.0},
            target_range={"target_low": 180, "target_base": 240, "target_high": 300},
            upside_pct=0.14,
            why_now="Guidance raised for a third straight quarter.",
            sources_used="10-K,10-Q",
            model_version="lead_analyst:v1",
            insight="Street still models the hardware cycle.",
            sanitize_pg_text=lambda s: s,
            sanitize_obj=lambda o: o,
            json_safe=lambda o: o,
            safe_float=lambda v: None if v is None else float(v),
            valuation_rank=72,
            industry="Technology Hardware",
        )

    _write("POSITIVE", 70)

    with eng.connect() as conn:
        row = conn.execute(text(
            "SELECT symbol, view, conviction, model_version, valuation_rank, industry, "
            "upside_pct, why_now, target_range FROM analyst_research"
        )).fetchall()
    assert len(row) == 1
    assert row[0][:6] == ("AAPL", "POSITIVE", 70, "lead_analyst:v1", 72, "Technology Hardware")

    # The writer's ON CONFLICT (run_ts, symbol) upsert needs the UNIQUE index
    # the fixture emits — a second write updates in place rather than duplicating.
    _write("NEGATIVE", 40)
    with eng.connect() as conn:
        rows = conn.execute(text(
            "SELECT view, conviction FROM analyst_research"
        )).fetchall()
    assert rows == [("NEGATIVE", 40)]


def test_derivation_catches_a_RUNTIME_built_alter():
    """v20260829_0264 writes `ALTER TABLE {table} ADD COLUMN view_basis TEXT`
    inside a loop over ("analyst_research", "verdict_outcomes"). A literal-text
    scan cannot see a table name that only exists at runtime, and silently
    missed the column — the exact drift this helper exists to prevent. The
    derivation therefore also EXECUTES each migration against the recorder.
    """
    from tests.helpers import _canonical_analyst_research_ddl

    names = {c.split()[0].lower() for c in _canonical_analyst_research_ddl()}
    assert "view_basis" in names, (
        "a column added via an f-string ALTER is missing — the derivation "
        "regressed to literal-text scanning only"
    )


def test_derivation_catches_a_literal_alter():
    """The plain case, so a regression in either pass is attributable."""
    from tests.helpers import _canonical_analyst_research_ddl

    names = {c.split()[0].lower() for c in _canonical_analyst_research_ddl()}
    assert "required_growth_pctile" in names


def test_no_column_carries_an_unresolved_placeholder():
    """Pass 1 scans SOURCE text, so `ADD COLUMN x {real}` captures the literal
    "{real}" and produces DDL SQLite rejects with `unrecognized token: "{"`.
    This was live: the derivation emitted `required_growth_pctile {real}` and
    every fixture using it failed to create its table.
    """
    from tests.helpers import _canonical_analyst_research_ddl

    bad = [c for c in _canonical_analyst_research_ddl() if "{" in c or "}" in c]
    assert not bad, f"unresolved placeholders in derived DDL: {bad}"

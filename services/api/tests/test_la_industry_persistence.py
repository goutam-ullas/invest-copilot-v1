"""Bug 5 — `analyst_research.industry` carry-forward in the LA write path.

Phase 3 of the top-down stack wires
`assumptions_researcher._lookup_industry_growth_anchor` to query
`analyst_research.industry` so a symbol → industry → `industry_outlook`
join can resolve the calibrator's terminal-growth anchor. The Phase 2
backfill (`scripts/backfill_analyst_research_industry.py`) populated the
column on existing rows, but the LA write path
(`analyst_modules.persistence.write_research`) was inserting fresh rows
with `industry=NULL`, silently breaking the calibrator's industry view
on every refresh.

These tests pin the carry-forward behavior:
1. `_resolve_industry` reads the latest non-null `analyst_research`
   row first.
2. Falls back to `symbol_enrichment.industry` when no prior row
   has it.
3. Returns None when both sources miss.
4. `write_research` resolves and persists industry without the caller
   needing to thread the parameter explicitly.
"""
from __future__ import annotations

from datetime import datetime, timezone

import pytest
from sqlalchemy import create_engine, text


@pytest.fixture
def eng(tmp_path):
    db = tmp_path / "test.db"
    e = create_engine(f"sqlite:///{db}")
    with e.connect() as conn:
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS analyst_research (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT NOT NULL,
                user_id TEXT,
                region TEXT DEFAULT 'us',
                run_ts TEXT,
                screener_run_ts TEXT,
                sources_used TEXT,
                thesis TEXT,
                risks TEXT,
                view TEXT,
                conviction REAL,
                notes TEXT,
                thesis_json TEXT,
                evidence_ids TEXT,
                confidence REAL,
                confidence_reason TEXT,
                model_version TEXT,
                insight TEXT,
                checklist_json TEXT,
                price_snapshot TEXT,
                target_range TEXT,
                upside_pct REAL,
                why_now TEXT,
                valuation_rank INTEGER,
                -- Added with v20260829_0265. This fixture duplicates the
                -- analyst_research schema by hand, as 37 test files do, so a
                -- new column has to be added here too or the insert fails with
                -- "no column named ...". Only this file breaks because it is
                -- the only one inserting through the real persistence path.
                required_growth_pctile REAL,
                cohort_snapshot_id TEXT,
                kernel_id TEXT,
                industry TEXT,
                UNIQUE(run_ts, symbol)
            )
        """))
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS symbol_enrichment (
                symbol TEXT PRIMARY KEY,
                sector TEXT,
                industry TEXT,
                market_cap REAL
            )
        """))
        conn.commit()
    return e


# ---------------------------------------------------------------------------
# _resolve_industry — cascade unit tests
# ---------------------------------------------------------------------------


def test_resolve_industry_prefers_analyst_research(eng):
    """A prior analyst_research row with industry='Semiconductors' wins
    over symbol_enrichment.industry='Wrong Industry'."""
    from app.engines.analyst_modules.persistence import _resolve_industry

    with eng.connect() as conn:
        conn.execute(
            text(
                "INSERT INTO analyst_research (symbol, industry, run_ts) "
                "VALUES ('NVDA', 'Semiconductors & Semi Equipment', '2026-04-01')"
            )
        )
        conn.execute(
            text(
                "INSERT INTO symbol_enrichment (symbol, industry) "
                "VALUES ('NVDA', 'Wrong Industry')"
            )
        )
        conn.commit()

        result = _resolve_industry("NVDA", conn)

    assert result == "Semiconductors & Semi Equipment"


def test_resolve_industry_picks_latest_run_ts(eng):
    """When multiple prior rows exist, returns the industry from the
    most recent run_ts so a symbol that re-classifies (rare) catches up."""
    from app.engines.analyst_modules.persistence import _resolve_industry

    with eng.connect() as conn:
        conn.execute(
            text(
                "INSERT INTO analyst_research (symbol, industry, run_ts) "
                "VALUES ('AMZN', 'Internet & Direct Marketing Retail', '2026-01-01')"
            )
        )
        conn.execute(
            text(
                "INSERT INTO analyst_research (symbol, industry, run_ts) "
                "VALUES ('AMZN', 'Broadline Retail', '2026-04-01')"
            )
        )
        conn.commit()

        result = _resolve_industry("AMZN", conn)

    assert result == "Broadline Retail"


def test_resolve_industry_skips_null_rows(eng):
    """A more recent run with industry=NULL must not shadow an earlier
    row that DID have industry populated by the backfill."""
    from app.engines.analyst_modules.persistence import _resolve_industry

    with eng.connect() as conn:
        conn.execute(
            text(
                "INSERT INTO analyst_research (symbol, industry, run_ts) "
                "VALUES ('JPM', 'Banks', '2026-03-01')"
            )
        )
        conn.execute(
            text(
                "INSERT INTO analyst_research (symbol, industry, run_ts) "
                "VALUES ('JPM', NULL, '2026-04-01')"
            )
        )
        conn.commit()

        result = _resolve_industry("JPM", conn)

    assert result == "Banks"


def test_resolve_industry_falls_back_to_symbol_enrichment(eng):
    """No prior analyst_research row → use symbol_enrichment."""
    from app.engines.analyst_modules.persistence import _resolve_industry

    with eng.connect() as conn:
        conn.execute(
            text(
                "INSERT INTO symbol_enrichment (symbol, industry) "
                "VALUES ('TSLA', 'Automobiles')"
            )
        )
        conn.commit()

        result = _resolve_industry("TSLA", conn)

    assert result == "Automobiles"


def test_resolve_industry_returns_none_when_all_sources_miss(eng):
    """No row anywhere → None. Calibrator handles None gracefully via
    the static fallback map."""
    from app.engines.analyst_modules.persistence import _resolve_industry

    with eng.connect() as conn:
        result = _resolve_industry("UNKNOWN", conn)

    assert result is None


def test_resolve_industry_strips_whitespace_and_returns_none_on_blank(eng):
    """Defensive: whitespace-only industry strings should not leak
    through as junk — return None so the cascade can try the next
    source."""
    from app.engines.analyst_modules.persistence import _resolve_industry

    with eng.connect() as conn:
        conn.execute(
            text(
                "INSERT INTO analyst_research (symbol, industry, run_ts) "
                "VALUES ('XYZ', '   ', '2026-04-01')"
            )
        )
        conn.execute(
            text(
                "INSERT INTO symbol_enrichment (symbol, industry) "
                "VALUES ('XYZ', 'Real Industry')"
            )
        )
        conn.commit()

        result = _resolve_industry("XYZ", conn)

    # Empty-after-strip on first source → cascade to symbol_enrichment.
    assert result == "Real Industry"


# ---------------------------------------------------------------------------
# write_research — integration: industry is resolved and persisted
# ---------------------------------------------------------------------------


def _sqlite_safe_kwargs() -> dict:
    """Helpers required by `write_research` — stripped to identity-style
    so we can run against SQLite without relying on the production
    sanitization stack."""
    return {
        "sanitize_pg_text": lambda s: s,
        "sanitize_obj": lambda o: o,
        "json_safe": lambda o: o,
        "safe_float": lambda v: float(v) if v is not None else None,
    }


def _patched_jsonb_for_sqlite(eng, monkeypatch):
    """Point write_research at SQLite + rewrite the `CAST(... AS jsonb)`
    fragments so SQLite's parser is happy. We intercept text() at the
    persistence module level so the patch is contained and other
    callers are unaffected."""
    from app.engines.analyst_modules import persistence as pmod

    real_text = pmod.text

    def _sqlite_text(sql: str):
        return real_text(sql.replace("AS jsonb", "AS TEXT"))

    monkeypatch.setattr(pmod, "text", _sqlite_text)
    monkeypatch.setattr(pmod, "get_engine", lambda: eng)


def test_write_research_carries_forward_industry_from_prior_row(eng, monkeypatch):
    """Seed a prior analyst_research row with industry → fresh write_research
    call (industry not passed) → new row picks up the industry via
    `_resolve_industry`."""
    from app.engines.analyst_modules.persistence import write_research

    with eng.connect() as conn:
        conn.execute(
            text(
                "INSERT INTO analyst_research (symbol, industry, run_ts) "
                "VALUES ('NVDA', 'Semiconductors & Semi Equipment', '2026-04-01')"
            )
        )
        conn.commit()

    _patched_jsonb_for_sqlite(eng, monkeypatch)

    write_research(
        run_ts=datetime.now(timezone.utc),
        screener_run_ts=datetime.now(timezone.utc),
        symbol="NVDA",
        region="us",
        user_id="default",
        view="POSITIVE",
        conviction=70,
        score=70.0,
        thesis="Test",
        risks="Test",
        checklist_json={},
        evidence_ids=[],
        price_snapshot=None,
        target_range=None,
        upside_pct=0.15,
        why_now=None,
        sources_used="lead_analyst",
        model_version="lead_analyst:v1",
        insight=None,
        **_sqlite_safe_kwargs(),
    )

    with eng.connect() as conn:
        row = conn.execute(
            text(
                "SELECT industry FROM analyst_research "
                "WHERE symbol='NVDA' AND model_version='lead_analyst:v1' "
                "ORDER BY run_ts DESC LIMIT 1"
            )
        ).fetchone()

    assert row is not None
    assert row[0] == "Semiconductors & Semi Equipment"


def test_write_research_falls_back_to_symbol_enrichment(eng, monkeypatch):
    """Cold-start path: no prior analyst_research row, but
    symbol_enrichment.industry is populated → write_research uses it."""
    from app.engines.analyst_modules.persistence import write_research

    with eng.connect() as conn:
        conn.execute(
            text(
                "INSERT INTO symbol_enrichment (symbol, industry) "
                "VALUES ('JPM', 'Banks')"
            )
        )
        conn.commit()

    _patched_jsonb_for_sqlite(eng, monkeypatch)

    write_research(
        run_ts=datetime.now(timezone.utc),
        screener_run_ts=datetime.now(timezone.utc),
        symbol="JPM",
        region="us",
        user_id="default",
        view="NEUTRAL",
        conviction=50,
        score=50.0,
        thesis="Test",
        risks="Test",
        checklist_json={},
        evidence_ids=[],
        price_snapshot=None,
        target_range=None,
        upside_pct=0.05,
        why_now=None,
        sources_used="lead_analyst",
        model_version="lead_analyst:v1",
        insight=None,
        **_sqlite_safe_kwargs(),
    )

    with eng.connect() as conn:
        row = conn.execute(
            text(
                "SELECT industry FROM analyst_research "
                "WHERE symbol='JPM' AND model_version='lead_analyst:v1' LIMIT 1"
            )
        ).fetchone()

    assert row is not None
    assert row[0] == "Banks"


def test_write_research_industry_null_when_no_source(eng, monkeypatch):
    """Both sources miss → write proceeds, row has industry=NULL.
    Calibrator's `_lookup_industry_growth_anchor` falls through to
    `_static_anchor(sector)` so analysis is unaffected — only the
    industry-anchored growth refinement is unavailable for this symbol
    until the next backfill."""
    from app.engines.analyst_modules.persistence import write_research

    _patched_jsonb_for_sqlite(eng, monkeypatch)

    write_research(
        run_ts=datetime.now(timezone.utc),
        screener_run_ts=datetime.now(timezone.utc),
        symbol="OBSCURE",
        region="us",
        user_id="default",
        view="NEUTRAL",
        conviction=40,
        score=40.0,
        thesis="Test",
        risks="Test",
        checklist_json={},
        evidence_ids=[],
        price_snapshot=None,
        target_range=None,
        upside_pct=0.0,
        why_now=None,
        sources_used="lead_analyst",
        model_version="lead_analyst:v1",
        insight=None,
        **_sqlite_safe_kwargs(),
    )

    with eng.connect() as conn:
        row = conn.execute(
            text(
                "SELECT industry FROM analyst_research "
                "WHERE symbol='OBSCURE' LIMIT 1"
            )
        ).fetchone()

    assert row is not None
    assert row[0] is None


def test_write_research_explicit_industry_overrides_resolver(eng, monkeypatch):
    """When the caller passes `industry=...` explicitly (e.g. the batch
    path knowing it from screener enrichment), the resolver short-circuits
    and the explicit value wins."""
    from app.engines.analyst_modules.persistence import write_research

    with eng.connect() as conn:
        conn.execute(
            text(
                "INSERT INTO analyst_research (symbol, industry, run_ts) "
                "VALUES ('AAPL', 'Stale Industry', '2026-01-01')"
            )
        )
        conn.commit()

    _patched_jsonb_for_sqlite(eng, monkeypatch)

    write_research(
        run_ts=datetime.now(timezone.utc),
        screener_run_ts=datetime.now(timezone.utc),
        symbol="AAPL",
        region="us",
        user_id="default",
        view="POSITIVE",
        conviction=65,
        score=65.0,
        thesis="Test",
        risks="Test",
        checklist_json={},
        evidence_ids=[],
        price_snapshot=None,
        target_range=None,
        upside_pct=0.10,
        why_now=None,
        sources_used="lead_analyst",
        model_version="lead_analyst:v1",
        insight=None,
        industry="Technology Hardware, Storage & Peripherals",
        **_sqlite_safe_kwargs(),
    )

    with eng.connect() as conn:
        row = conn.execute(
            text(
                "SELECT industry FROM analyst_research "
                "WHERE symbol='AAPL' AND model_version='lead_analyst:v1' LIMIT 1"
            )
        ).fetchone()

    assert row is not None
    assert row[0] == "Technology Hardware, Storage & Peripherals"

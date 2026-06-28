# services/api/tests/test_industry_outlook.py
"""Phase 2 (top-down) — industry_outlook engine tests.

Mirrors the SQLite-fixture-with-migration pattern from
test_macro_outlook.py and test_pit_backtest.py.

Covers:
- select_active_industries top-N selection
- gather_industry_inputs top-companies-by-market-cap
- Haiku schema validation: pass and reject paths
- Direct unit test of _validate_industry_view_schema
- Idempotent persistence (composite-PK upsert)
- Quarterly budget circuit breaker
- Cost telemetry persistence
- Macro snapshot threading into the synthesis call
- Disabled-flag short-circuit
- Migration creates expected schema and indexes
- analyst_research.industry column added by migration B
"""
from __future__ import annotations

import importlib
import json
import math
from typing import Any

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


def _create_supporting_tables(engine) -> None:
    """The Phase 2 migrations touch / depend on `analyst_research`,
    `symbol_enrichment`, `company_docs`, `transcript_extractions`, and
    `macro_outlook`. The first two have no dedicated CREATE TABLE migration
    in the codebase (production schema bootstraps them via FastAPI startup
    + ALTER migrations). For SQLite tests we create minimal stubs first;
    `run_migrations()` then runs migration 0120a which ALTERs analyst_research
    to add `industry` and migration 0120 which creates industry_outlook +
    industry_outlook_run_log.
    """
    with engine.connect() as conn:
        # analyst_research — minimal columns the engine reads. No `industry`
        # column here; migration 0120a adds it.
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS analyst_research (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT NOT NULL,
                user_id TEXT,
                region TEXT DEFAULT 'us',
                run_ts TEXT,
                thesis TEXT,
                view TEXT,
                conviction REAL,
                model_version TEXT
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
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS company_docs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT NOT NULL,
                doc_type TEXT,
                content TEXT,
                published_at TEXT
            )
        """))
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS transcript_extractions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT NOT NULL,
                quarter_end TEXT,
                summary_json TEXT
            )
        """))
        conn.commit()


@pytest.fixture
def eng(tmp_path):
    """Fresh SQLite with bootstrap supporting tables + all migrations applied."""
    db = tmp_path / "test.db"
    engine = create_engine(f"sqlite:///{db}")
    _create_supporting_tables(engine)
    run_migrations(engine=engine)
    return engine


def _reload_industry_outlook(monkeypatch, *, enabled: bool, eng, budget_usd: float | None = None, cache_enabled: bool | None = None):
    """Reload industry_outlook with the requested env state and pointed at `eng`."""
    monkeypatch.setenv("INDUSTRY_OUTLOOK_ENABLED", "1" if enabled else "0")
    if budget_usd is not None:
        monkeypatch.setenv("INDUSTRY_OUTLOOK_QUARTERLY_BUDGET_USD", str(budget_usd))
    if cache_enabled is not None:
        monkeypatch.setenv("INDUSTRY_OUTLOOK_HAIKU_CACHE_ENABLED", "1" if cache_enabled else "0")
    import app.engines.industry_outlook as io
    importlib.reload(io)
    monkeypatch.setattr(io, "INDUSTRY_OUTLOOK_ENABLED", enabled)
    if budget_usd is not None:
        monkeypatch.setattr(io, "INDUSTRY_OUTLOOK_QUARTERLY_BUDGET_USD", float(budget_usd))
    if cache_enabled is not None:
        monkeypatch.setattr(io, "INDUSTRY_OUTLOOK_HAIKU_CACHE_ENABLED", cache_enabled)
    import app.db as db
    monkeypatch.setattr(db, "get_engine", lambda: eng)
    return io


def _seed_analyst_research_industry(eng, rows: list[tuple[str, str]]) -> None:
    """Insert (symbol, industry) pairs into analyst_research."""
    with eng.connect() as conn:
        for sym, ind in rows:
            conn.execute(
                text("INSERT INTO analyst_research (symbol, industry) VALUES (:s, :i)"),
                {"s": sym, "i": ind},
            )
        conn.commit()


# ---------------------------------------------------------------------------
# Validator unit tests
# ---------------------------------------------------------------------------


def _valid_view() -> dict[str, Any]:
    return {
        "cycle_position": "mid_expansion",
        "demand_growth_12m": 0.06,
        "demand_growth_3y": 0.05,
        "supply_growth_3y": 0.04,
        "regulatory_pressure": "medium",
        "catalysts": [
            {"name": "AI capex cycle", "horizon_months": 12, "sign": "positive"},
        ],
        "risks": [
            {"name": "Macro slowdown", "severity": "medium"},
        ],
        "confidence_score": 0.7,
    }


def test_validate_industry_view_schema_rules():
    from app.engines.industry_outlook import _validate_industry_view_schema as V

    cleaned, err = V(_valid_view())
    assert err is None
    assert cleaned is not None
    assert cleaned["cycle_position"] == "mid_expansion"
    assert cleaned["confidence_score"] == pytest.approx(0.7)

    # bad enum
    bad = _valid_view()
    bad["cycle_position"] = "cycle"
    cleaned, err = V(bad)
    assert cleaned is None and "cycle_position_invalid" in err

    # numeric out-of-range — values >50 are rejected outright (no coercion)
    bad = _valid_view()
    bad["demand_growth_12m"] = 75.0
    cleaned, err = V(bad)
    assert cleaned is None and "demand_growth_12m_out_of_range" in err

    # NaN
    bad = _valid_view()
    bad["demand_growth_3y"] = float("nan")
    cleaned, err = V(bad)
    assert cleaned is None and "nan_or_inf" in err

    # Inf
    bad = _valid_view()
    bad["supply_growth_3y"] = float("inf")
    cleaned, err = V(bad)
    assert cleaned is None and "nan_or_inf" in err

    # catalysts empty/absent is TOLERATED (defaults to []) — a dropped
    # supplementary list must not discard an otherwise-complete view.
    ok = _valid_view()
    ok["catalysts"] = []
    cleaned, err = V(ok)
    assert cleaned is not None and cleaned["catalysts"] == [], err
    ok2 = _valid_view()
    del ok2["catalysts"]
    cleaned, err = V(ok2)
    assert cleaned is not None and cleaned["catalysts"] == [], err

    # catalysts list too long
    bad = _valid_view()
    bad["catalysts"] = [
        {"name": f"c{i}", "horizon_months": 6, "sign": "positive"} for i in range(6)
    ]
    cleaned, err = V(bad)
    assert cleaned is None and "catalysts_size_out_of_range" in err

    # missing HARD-required field (cycle_position is the only strict anchor)
    bad = _valid_view()
    del bad["cycle_position"]
    cleaned, err = V(bad)
    assert cleaned is None and "cycle_position" in err

    # absent/invalid regulatory_pressure is TOLERATED → defaults to "medium"
    # (it's supplementary context, dropped on long outputs; don't toss the view).
    ok = _valid_view()
    del ok["regulatory_pressure"]
    cleaned, err = V(ok)
    assert cleaned is not None and cleaned["regulatory_pressure"] == "medium", err
    ok2 = _valid_view()
    ok2["regulatory_pressure"] = "bogus"
    assert V(ok2)[0]["regulatory_pressure"] == "medium"

    # negative confidence
    bad = _valid_view()
    bad["confidence_score"] = -0.1
    cleaned, err = V(bad)
    assert cleaned is None and "confidence_score_out_of_range" in err

    # confidence > 1
    bad = _valid_view()
    bad["confidence_score"] = 1.5
    cleaned, err = V(bad)
    assert cleaned is None and "confidence_score_out_of_range" in err

    # ABSENT confidence_score is TOLERATED → defaults to neutral 0.5 (Haiku drops
    # this trailing scalar on long outputs; don't discard the whole view over it).
    ok = _valid_view()
    del ok["confidence_score"]
    cleaned, err = V(ok)
    assert cleaned is not None and cleaned["confidence_score"] == 0.5, err

    # bad risk severity
    bad = _valid_view()
    bad["risks"] = [{"name": "X", "severity": "extreme"}]
    cleaned, err = V(bad)
    assert cleaned is None and "severity_invalid" in err

    # horizon_months out of range
    bad = _valid_view()
    bad["catalysts"] = [{"name": "X", "horizon_months": 100, "sign": "positive"}]
    cleaned, err = V(bad)
    assert cleaned is None and "horizon_months_out_of_range" in err

    # absent `risks` is salvaged to [] (the regression that motivated Phase-6's
    # tolerance — a long demand_composition output sometimes drops `risks`).
    ok = _valid_view()
    del ok["risks"]
    cleaned, err = V(ok)
    assert cleaned is not None and cleaned["risks"] == [], err
    # but a PRESENT malformed risk is still rejected (strictness preserved)
    bad = _valid_view()
    bad["risks"] = [{"name": "X", "severity": "extreme"}]
    assert V(bad)[0] is None


def test_validator_coerces_value_above_1():
    """Haiku occasionally emits growth as a percentage (2.8 meaning 2.8%).
    The validator should coerce |v| in (1.0, 50.0] to v/100.0 and re-validate."""
    from app.engines.industry_outlook import _validate_industry_view_schema as V

    view = _valid_view()
    view["demand_growth_12m"] = 2.8
    cleaned, err = V(view)
    assert err is None, f"unexpected rejection: {err}"
    assert cleaned is not None
    assert cleaned["demand_growth_12m"] == pytest.approx(0.028)


def test_validator_accepts_decimal_fraction_directly():
    """Decimal-fraction inputs should pass through without coercion."""
    from app.engines.industry_outlook import _validate_industry_view_schema as V

    view = _valid_view()
    view["demand_growth_12m"] = 0.05
    cleaned, err = V(view)
    assert err is None
    assert cleaned is not None
    assert cleaned["demand_growth_12m"] == pytest.approx(0.05)


def test_validator_rejects_out_of_range_above_50():
    """Values with |v| > 50 are rejected — no reasonable growth >50%."""
    from app.engines.industry_outlook import _validate_industry_view_schema as V

    view = _valid_view()
    view["demand_growth_12m"] = 75.0
    cleaned, err = V(view)
    assert cleaned is None
    assert "demand_growth_12m_out_of_range" in err


def test_validator_handles_negative_values_correctly():
    """Negative percentage values (e.g. -2.5 meaning -2.5%) coerce to -0.025."""
    from app.engines.industry_outlook import _validate_industry_view_schema as V

    view = _valid_view()
    view["demand_growth_12m"] = -2.5
    cleaned, err = V(view)
    assert err is None, f"unexpected rejection: {err}"
    assert cleaned is not None
    assert cleaned["demand_growth_12m"] == pytest.approx(-0.025)


def test_synthesis_prompt_contains_decimal_format_directive():
    """The Haiku system prompt must explicitly direct decimal fraction output
    so the model stops emitting raw percentages."""
    from app.engines.industry_outlook import _SYSTEM_PROMPT

    assert "NUMERIC OUTPUT FORMAT" in _SYSTEM_PROMPT
    assert "decimal fractions" in _SYSTEM_PROMPT
    assert "0.05" in _SYSTEM_PROMPT


# ---------------------------------------------------------------------------
# select_active_industries
# ---------------------------------------------------------------------------


def test_select_active_industries_top_25(monkeypatch, eng):
    io = _reload_industry_outlook(monkeypatch, enabled=True, eng=eng)
    # Seed 50 distinct industries with descending symbol counts (industry_00 has
    # the most symbols, industry_49 has the fewest).
    rows: list[tuple[str, str]] = []
    for i in range(50):
        n = 50 - i
        ind = f"industry_{i:02d}"
        for j in range(n):
            rows.append((f"S{i:02d}{j:03d}", ind))
    _seed_analyst_research_industry(eng, rows)

    # Cap by MAX_INDUSTRIES (default 30) — but test the 25 cap explicitly via limit.
    out = io.select_active_industries(limit=25)
    assert out == [f"industry_{i:02d}" for i in range(25)]


# ---------------------------------------------------------------------------
# gather_industry_inputs
# ---------------------------------------------------------------------------


def test_gather_industry_inputs_pulls_top_companies(monkeypatch, eng):
    io = _reload_industry_outlook(monkeypatch, enabled=True, eng=eng)
    industry = "Semiconductors & Semiconductor Equipment"

    # Seed 8 symbols in this industry with varied market caps.
    rows = [(f"SYM{i}", industry) for i in range(8)]
    _seed_analyst_research_industry(eng, rows)
    # Seed market caps in company_profiles — the table the gather query reads
    # (`LEFT JOIN company_profiles cp ... ORDER BY cp.market_cap DESC`), NOT
    # symbol_enrichment. Seeding the wrong table left every mcap at 0, so the
    # rows tied and fell back to insertion order (the long-standing failure).
    with eng.connect() as conn:
        for i in range(8):
            conn.execute(text(
                "INSERT INTO company_profiles (symbol, sector, industry, market_cap) "
                "VALUES (:s, 'Information Technology', :i, :mc)"
            ), {"s": f"SYM{i}", "i": industry, "mc": float(i + 1) * 1e10})
        conn.commit()

    inputs = io.gather_industry_inputs(industry)
    syms = [c["symbol"] for c in inputs["companies"]]
    # Top 5 by market cap (descending) — SYM7, SYM6, SYM5, SYM4, SYM3 are the largest 5.
    assert syms[:5] == ["SYM7", "SYM6", "SYM5", "SYM4", "SYM3"]


# ---------------------------------------------------------------------------
# Synthesize call (mocked Anthropic)
# ---------------------------------------------------------------------------


class _FakeUsage:
    def __init__(self, in_t: int, out_t: int, cr_t: int = 0, cc_t: int = 0):
        self.input_tokens = in_t
        self.output_tokens = out_t
        self.cache_read_input_tokens = cr_t
        self.cache_creation_input_tokens = cc_t


class _FakeBlock:
    def __init__(self, payload: dict):
        self.type = "tool_use"
        self.input = payload


class _FakeResponse:
    def __init__(self, payload: dict, usage: _FakeUsage):
        self.content = [_FakeBlock(payload)]
        self.usage = usage


class _FakeMessages:
    def __init__(self, payload: dict, usage: _FakeUsage, *, captured: list[dict] | None = None):
        self._payload = payload
        self._usage = usage
        self._captured = captured if captured is not None else []

    def create(self, **kwargs):
        self._captured.append(kwargs)
        return _FakeResponse(self._payload, self._usage)


class _FakeClient:
    def __init__(self, payload: dict, usage: _FakeUsage, *, captured: list[dict] | None = None):
        self.messages = _FakeMessages(payload, usage, captured=captured)


def test_synthesize_haiku_schema_validation_passes_on_valid(monkeypatch, eng):
    io = _reload_industry_outlook(monkeypatch, enabled=True, eng=eng)
    payload = _valid_view()
    usage = _FakeUsage(in_t=8000, out_t=600, cr_t=2000, cc_t=0)
    client = _FakeClient(payload, usage)
    out = io.synthesize_industry_view("Semiconductors & Semiconductor Equipment", {"as_of_date": "2026-05-01"}, client=client)
    assert out["ok"] is True
    assert out["view"]["cycle_position"] == "mid_expansion"
    assert out["haiku_input_tokens"] == 8000
    assert out["haiku_output_tokens"] == 600
    assert out["haiku_cost_usd"] > 0


def test_synthesize_haiku_schema_validation_rejects_malformed(monkeypatch, eng):
    io = _reload_industry_outlook(monkeypatch, enabled=True, eng=eng)
    bad = _valid_view()
    bad["cycle_position"] = "cycle"
    bad["demand_growth_12m"] = 2.5
    usage = _FakeUsage(in_t=8000, out_t=600)
    client = _FakeClient(bad, usage)
    out = io.synthesize_industry_view("Banks", {"as_of_date": "2026-05-01"}, client=client)
    assert out["ok"] is False
    assert "schema_invalid" in out["reason"]
    # Cost telemetry still recorded — we did pay for the API call.
    assert out["haiku_cost_usd"] > 0


# ---------------------------------------------------------------------------
# Refresh — idempotent persistence + circuit breaker + cost telemetry
# ---------------------------------------------------------------------------


def test_refresh_persists_rows_idempotent(monkeypatch, eng):
    io = _reload_industry_outlook(monkeypatch, enabled=True, eng=eng)
    payload = _valid_view()
    usage = _FakeUsage(in_t=8000, out_t=600)
    client = _FakeClient(payload, usage)

    industries = ["Semiconductors & Semiconductor Equipment"]
    res1 = io.refresh_industry_outlook(force_industries=industries, client=client)
    assert res1["ok"] is True
    assert res1["industries_succeeded"] == 1
    assert res1["rows_written"] == 1

    # PK collision triggers DO UPDATE; row count must NOT increase.
    res2 = io.refresh_industry_outlook(force_industries=industries, client=client)
    assert res2["industries_succeeded"] == 1

    with eng.connect() as conn:
        cnt = int(conn.execute(text("SELECT COUNT(*) FROM industry_outlook")).scalar() or 0)
    assert cnt == 1


def test_quarterly_budget_circuit_breaker(monkeypatch, eng):
    io = _reload_industry_outlook(monkeypatch, enabled=True, eng=eng, budget_usd=1.0)
    payload = _valid_view()
    # Set token counts so each call costs ~$0.95 (input 950000 → $0.95 in 1M-tok pricing).
    usage = _FakeUsage(in_t=950_000, out_t=0)
    client = _FakeClient(payload, usage)

    industries = ["A_industry", "B_industry", "C_industry"]
    res = io.refresh_industry_outlook(force_industries=industries, client=client)

    # After call #1: cumulative=$0.95 (under $1.0). After call #2: cumulative=$1.90 (>=$1.0).
    # The budget gate fires BEFORE call #3, so 2 succeed and 1 is skipped.
    assert res["industries_succeeded"] == 2
    assert res["total_cost_usd"] == pytest.approx(1.90, rel=0.01)
    assert any("budget_exceeded" in e for e in res["errors"])
    assert res["industries_attempted"] == 2  # the 3rd was never attempted

    with eng.connect() as conn:
        cnt = int(conn.execute(text("SELECT COUNT(*) FROM industry_outlook")).scalar() or 0)
    assert cnt == 2


def test_haiku_cost_telemetry_recorded(monkeypatch, eng):
    io = _reload_industry_outlook(monkeypatch, enabled=True, eng=eng)
    payload = _valid_view()
    usage = _FakeUsage(in_t=10_000, out_t=2_000, cr_t=5_000, cc_t=0)
    client = _FakeClient(payload, usage)

    industry = "Semiconductors & Semiconductor Equipment"
    io.refresh_industry_outlook(force_industries=[industry], client=client)

    with eng.connect() as conn:
        row = conn.execute(text(
            "SELECT haiku_cost_usd, haiku_input_tokens, haiku_output_tokens "
            "FROM industry_outlook WHERE industry = :ind"
        ), {"ind": industry}).fetchone()
    assert row is not None
    cost, in_t, out_t = row[0], row[1], row[2]
    expected = (10_000 * 1.00 + 2_000 * 5.00 + 5_000 * 0.10 + 0 * 1.25) / 1_000_000.0
    assert cost == pytest.approx(expected, rel=1e-6)
    assert in_t == 10_000
    assert out_t == 2_000


def test_macro_outlook_context_threaded_into_synthesis(monkeypatch, eng):
    io = _reload_industry_outlook(monkeypatch, enabled=True, eng=eng)

    # Pre-populate macro_outlook with a recession_prob_12m row.
    with eng.connect() as conn:
        conn.execute(text("""
            INSERT INTO macro_outlook
              (as_of_date, indicator, horizon, value, source)
            VALUES ('2026-05-01', 'recession_prob_12m', 'fy1', 0.65, 'derived_yc')
        """))
        conn.commit()

    payload = _valid_view()
    usage = _FakeUsage(in_t=8_000, out_t=600)
    captured: list[dict] = []
    client = _FakeClient(payload, usage, captured=captured)

    io.refresh_industry_outlook(force_industries=["Banks"], client=client)

    # The captured `messages` should contain the macro snapshot with our recession prob row.
    assert len(captured) == 1
    msgs = captured[0]["messages"]
    user_text = msgs[0]["content"]
    assert "recession_prob_12m" in user_text
    assert "0.65" in user_text


def test_disabled_flag_short_circuits(monkeypatch, eng):
    io = _reload_industry_outlook(monkeypatch, enabled=False, eng=eng)
    res = io.refresh_industry_outlook()
    assert res["ok"] is True
    assert res.get("skipped") is True
    assert res["reason"] == "feature_disabled"
    assert res["rows_written"] == 0
    with eng.connect() as conn:
        cnt = int(conn.execute(text("SELECT COUNT(*) FROM industry_outlook")).scalar() or 0)
        run_cnt = int(conn.execute(text("SELECT COUNT(*) FROM industry_outlook_run_log")).scalar() or 0)
    assert cnt == 0
    assert run_cnt == 0


# ---------------------------------------------------------------------------
# Schema introspection
# ---------------------------------------------------------------------------


def test_industry_outlook_table_schema(eng):
    with eng.connect() as conn:
        # Tables exist.
        for name in ("industry_outlook", "industry_outlook_run_log"):
            row = conn.execute(text(
                "SELECT name FROM sqlite_master WHERE type='table' AND name=:n"
            ), {"n": name}).first()
            assert row is not None, f"table missing: {name}"

        # Columns on industry_outlook.
        cols = {r[1] for r in conn.execute(text("PRAGMA table_info(industry_outlook)")).fetchall()}
        expected = {
            "as_of_date", "industry", "cycle_position",
            "demand_growth_12m", "demand_growth_3y", "supply_growth_3y",
            "regulatory_pressure", "catalysts_json", "risks_json",
            "confidence_score", "sources_json",
            "haiku_cost_usd", "haiku_input_tokens", "haiku_output_tokens",
            "ingested_at",
        }
        missing = expected - cols
        assert not missing, f"missing columns: {missing}"

        # Index exists.
        idxs = {r[0] for r in conn.execute(text(
            "SELECT name FROM sqlite_master WHERE type='index' AND tbl_name='industry_outlook'"
        )).fetchall()}
        assert "idx_industry_outlook_industry" in idxs

        # Run-log columns.
        log_cols = {r[1] for r in conn.execute(text("PRAGMA table_info(industry_outlook_run_log)")).fetchall()}
        for c in ("run_id", "started_at", "finished_at", "industries_attempted",
                  "industries_succeeded", "total_cost_usd", "error_summary"):
            assert c in log_cols, f"run_log missing column: {c}"


def test_gather_recovers_from_first_subquery_failure(monkeypatch, eng):
    """If the first sub-query (companies) fails, subsequent sub-queries
    must still run (savepoint isolation). Regression for the prod
    `InFailedSqlTransaction` cascade."""
    io = _reload_industry_outlook(monkeypatch, enabled=True, eng=eng)
    industry = "Banks"

    # Drop analyst_research so the companies sub-query fails with
    # `no such table`. company_docs/transcript_extractions/macro_outlook
    # remain intact, so they should still produce data.
    with eng.connect() as conn:
        conn.execute(text("DROP TABLE analyst_research"))
        # Seed macro_outlook so the macro_snapshot sub-query has data.
        conn.execute(text("""
            INSERT INTO macro_outlook
              (as_of_date, indicator, horizon, value, source)
            VALUES ('2026-05-01', 'recession_prob_12m', 'fy1', 0.42, 'derived_yc')
        """))
        conn.commit()

    inputs = io.gather_industry_inputs(industry)

    # Companies sub-query failed — its error is captured.
    assert inputs["companies"] == []
    assert any(e.startswith("companies:") for e in inputs["fetch_errors"]), \
        f"expected companies error in fetch_errors, got {inputs['fetch_errors']}"

    # Macro snapshot sub-query ran — proves savepoint contained the failure.
    assert "recession_prob_12m" in (inputs.get("macro_snapshot") or {}), \
        "macro_snapshot sub-query should have run after companies failed"
    assert inputs["macro_snapshot"]["recession_prob_12m"]["value"] == pytest.approx(0.42)


def test_gather_persists_when_some_subqueries_empty(monkeypatch, eng):
    """When only some sub-queries return data (no companies, no filings,
    no transcripts) the gather still produces a usable payload and the
    orchestrator persists the row."""
    io = _reload_industry_outlook(monkeypatch, enabled=True, eng=eng)
    industry = "Banks"

    # Seed only the analyst_research mapping; no companies in symbol_enrichment,
    # no filings, no transcripts, only macro_outlook context.
    _seed_analyst_research_industry(eng, [("BAC", industry)])
    with eng.connect() as conn:
        conn.execute(text("""
            INSERT INTO macro_outlook
              (as_of_date, indicator, horizon, value, source)
            VALUES ('2026-05-01', 'fed_funds', 'spot', 5.0, 'fred')
        """))
        conn.commit()

    payload = _valid_view()
    usage = _FakeUsage(in_t=8000, out_t=600)
    client = _FakeClient(payload, usage)

    res = io.refresh_industry_outlook(force_industries=[industry], client=client)
    assert res["ok"] is True
    assert res["industries_succeeded"] == 1
    assert res["rows_written"] == 1


def test_gather_handles_pre_aborted_conn(monkeypatch, eng):
    """If conn arrives in a pre-aborted state, the function defensively
    rolls back and proceeds. Tests the entry-time `conn.rollback()`."""
    io = _reload_industry_outlook(monkeypatch, enabled=True, eng=eng)
    industry = "Banks"

    _seed_analyst_research_industry(eng, [("JPM", industry)])

    # Open a conn, deliberately corrupt its tx state with bad SQL, then
    # hand it to the gather function.
    with eng.connect() as conn:
        try:
            conn.execute(text("SELECT * FROM nonexistent_table_xyz"))
        except Exception:
            pass  # leave conn in whatever state SQLA puts it
        # gather should defensively rollback then proceed.
        inputs = io.gather_industry_inputs(industry, conn=conn)

    assert inputs["industry"] == industry
    # At least the macro_snapshot key must be set (empty dict acceptable).
    assert "macro_snapshot" in inputs
    # Companies sub-query should run — analyst_research has the seed row.
    syms = [c["symbol"] for c in inputs.get("companies", [])]
    assert "JPM" in syms, f"expected JPM in companies after pre-aborted entry, got {syms}"


def test_analyst_research_industry_column_added(eng):
    with eng.connect() as conn:
        cols = {r[1] for r in conn.execute(text("PRAGMA table_info(analyst_research)")).fetchall()}
        assert "industry" in cols, "industry column missing on analyst_research"

        # Round-trip — insert null, then update.
        conn.execute(text("INSERT INTO analyst_research (symbol, region) VALUES ('TEST', 'us')"))
        conn.commit()
        row = conn.execute(text(
            "SELECT industry FROM analyst_research WHERE symbol = 'TEST'"
        )).fetchone()
        assert row is not None and row[0] is None

        conn.execute(text(
            "UPDATE analyst_research SET industry = 'Banks' WHERE symbol = 'TEST'"
        ))
        conn.commit()
        row = conn.execute(text(
            "SELECT industry FROM analyst_research WHERE symbol = 'TEST'"
        )).fetchone()
        assert row is not None and row[0] == "Banks"


# ---------------------------------------------------------------------------
# Phase 2 — forward demand/supply-balance fields (2026-06-28)
# ---------------------------------------------------------------------------

def _valid_view_with_balance() -> dict[str, Any]:
    v = _valid_view()
    v.update({
        "demand_drivers": [
            {"indicator": "auto_saar", "current_value": 15.4, "direction": "-",
             "contribution": "strong", "rationale": "SAAR rolling over"},
        ],
        "supply_response": "loosening",
        "demand_supply_balance": -0.35,
        "pricing_power": "weak",
        "margin_direction": "compressing",
        "variant_vs_consensus": {"has_variant": True, "claim": "units rolling over", "evidence": "auto_saar"},
    })
    return v


def test_validate_accepts_balance_fields():
    from app.engines.industry_outlook import _validate_industry_view_schema as V
    cleaned, err = V(_valid_view_with_balance())
    assert cleaned is not None, err
    assert cleaned["demand_supply_balance"] == -0.35
    assert cleaned["pricing_power"] == "weak"
    assert cleaned["supply_response"] == "loosening"
    assert cleaned["margin_direction"] == "compressing"
    assert cleaned["variant_vs_consensus"]["has_variant"] is True
    assert cleaned["demand_drivers"][0]["indicator"] == "auto_saar"


def test_validate_balance_fields_optional_additive():
    # Old view without the new fields still validates; new fields default None.
    from app.engines.industry_outlook import _validate_industry_view_schema as V
    cleaned, err = V(_valid_view())
    assert cleaned is not None, err
    for k in ("demand_supply_balance", "pricing_power", "supply_response",
              "margin_direction", "demand_drivers", "variant_vs_consensus"):
        assert cleaned[k] is None


def test_validate_rejects_bad_balance_fields():
    from app.engines.industry_outlook import _validate_industry_view_schema as V
    base = _valid_view_with_balance()
    assert V({**base, "pricing_power": "bogus"})[0] is None
    assert V({**base, "supply_response": "nope"})[0] is None
    assert V({**base, "margin_direction": "x"})[0] is None
    assert V({**base, "demand_supply_balance": 5})[0] is None
    assert V({**base, "demand_supply_balance": -2})[0] is None
    # demand_driver missing the required indicator key rejects
    assert V({**base, "demand_drivers": [{"rationale": "x"}]})[0] is None


def test_persist_round_trips_balance_fields(eng):
    from app.engines.industry_outlook import (
        _validate_industry_view_schema, _persist_industry_outlook_row,
    )
    cleaned, _ = _validate_industry_view_schema(_valid_view_with_balance())
    with eng.connect() as conn:
        ok = _persist_industry_outlook_row(
            industry="Automobiles", as_of_date="2026-06-28", view=cleaned,
            sources={}, haiku_cost_usd=0.0, haiku_input_tokens=0,
            haiku_output_tokens=0, conn=conn,
        )
        assert ok
        row = conn.execute(text(
            "SELECT demand_supply_balance, pricing_power, supply_response, "
            "margin_direction, demand_drivers_json, variant_vs_consensus_json "
            "FROM industry_outlook WHERE industry='Automobiles'"
        )).fetchone()
    assert row is not None
    assert row[0] == -0.35
    assert row[1] == "weak"
    assert row[2] == "loosening"
    assert row[4] is not None and "auto_saar" in row[4]
    assert row[5] is not None and "has_variant" in row[5]


def test_gather_injects_real_economy_substrate(eng):
    import app.engines.industry_outlook as io
    # Seed a forward-demand indicator that real_economy_map links to the FMP
    # industry name "Auto - Manufacturers" (the prod taxonomy — NOT the GICS
    # "Automobiles"; the map is keyed on FMP names).
    with eng.connect() as conn:
        for d, v in (("2026-01-01", 16.2), ("2026-06-01", 15.4)):
            conn.execute(text(
                "INSERT INTO macro_panel (asof_date, indicator, value, source, category, region) "
                "VALUES (:d,'auto_saar',:v,'TEST','real_demand','US')"), {"d": d, "v": v})
        conn.execute(text(
            "INSERT INTO analyst_research (symbol, industry) VALUES ('F','Auto - Manufacturers')"))
        conn.commit()
    with eng.connect() as conn:
        out = io._gather_with_conn("Auto - Manufacturers", conn)
    inds = {d["indicator"] for d in out.get("real_economy", [])}
    assert "auto_saar" in inds


# ── Phase 6: demand composition (named-driver attribution) ────────────

def _valid_view_with_composition() -> dict[str, Any]:
    v = _valid_view_with_balance()
    v["demand_composition"] = {
        "headline_growth": -0.03,
        "components": [
            {"name": "New-vehicle units", "share_pct": 70, "growth": -0.05, "trend": "declining",
             "consensus_gap": "Street models flat SAAR"},
            {"name": "Pro / services", "share_pct": 18, "growth": 0.08, "trend": "accelerating"},
            {"name": "EV", "share_pct": 12, "growth": -0.02, "trend": "digesting"},
        ],
        "swing_factor": "services attach offsets unit softness",
    }
    return v


def test_validate_accepts_demand_composition():
    from app.engines.industry_outlook import _validate_industry_view_schema as V
    cleaned, err = V(_valid_view_with_composition())
    assert cleaned is not None, err
    dc = cleaned["demand_composition"]
    assert dc is not None
    assert dc["headline_growth"] == -0.03
    assert len(dc["components"]) == 3
    assert dc["components"][0]["name"] == "New-vehicle units"
    assert dc["components"][0]["share_pct"] == 70
    assert dc["components"][0]["growth"] == -0.05
    assert dc["swing_factor"].startswith("services")


def test_composition_optional_absent_is_none():
    from app.engines.industry_outlook import _validate_industry_view_schema as V
    cleaned, _ = V(_valid_view_with_balance())  # no composition key
    assert cleaned["demand_composition"] is None


def test_composition_tolerant_never_rejects_view():
    # A malformed composition must NOT reject the whole view — it degrades to None.
    from app.engines.industry_outlook import _validate_industry_view_schema as V
    for bad in ("not a dict", {"components": "nope"}, {"components": []},
                {"components": [{"no_name": 1}]}, {"components": [{"name": "  "}]}):
        cleaned, err = V({**_valid_view_with_balance(), "demand_composition": bad})
        assert cleaned is not None, f"view wrongly rejected for {bad!r}: {err}"
        assert cleaned["demand_composition"] is None, bad


def test_composition_percentage_growth_coercion_and_clamps():
    from app.engines.industry_outlook import _validate_industry_view_schema as V
    view = {**_valid_view_with_balance(), "demand_composition": {
        "components": [
            {"name": "AI/HBM", "share_pct": 140, "growth": 30, "trend": "supply-short"},  # 30 → 0.30; share clamps 100
            {"name": "blank-share", "growth": -200},  # growth -200 → dropped (>200 abs after /100? -200→-2.0 clamp -0.95)
        ],
    }}
    cleaned, err = V(view)
    assert cleaned is not None, err
    comps = cleaned["demand_composition"]["components"]
    assert comps[0]["growth"] == 0.30          # percentage coerced
    assert comps[0]["share_pct"] == 100.0      # clamped to 100
    assert comps[1]["growth"] == -0.95         # clamped floor


def test_composition_caps_at_four_components():
    from app.engines.industry_outlook import _validate_industry_view_schema as V
    many = {"components": [{"name": f"seg{i}"} for i in range(8)]}
    cleaned, _ = V({**_valid_view_with_balance(), "demand_composition": many})
    assert len(cleaned["demand_composition"]["components"]) == 4


def test_persist_round_trips_composition(eng):
    from app.engines.industry_outlook import (
        _validate_industry_view_schema, _persist_industry_outlook_row,
    )
    cleaned, _ = _validate_industry_view_schema(_valid_view_with_composition())
    with eng.connect() as conn:
        ok = _persist_industry_outlook_row(
            industry="Autos6", as_of_date="2026-06-28", view=cleaned,
            sources={}, haiku_cost_usd=0.0, haiku_input_tokens=0,
            haiku_output_tokens=0, conn=conn,
        )
        assert ok
        row = conn.execute(text(
            "SELECT demand_composition_json FROM industry_outlook WHERE industry='Autos6'"
        )).fetchone()
    assert row is not None and row[0] is not None
    assert "New-vehicle units" in row[0]


def test_synthesis_prompt_and_schema_carry_composition():
    from app.engines.industry_outlook import _SYSTEM_PROMPT, _TOOL_SCHEMA
    assert "DEMAND COMPOSITION" in _SYSTEM_PROMPT
    assert "demand_composition" in _TOOL_SCHEMA["input_schema"]["properties"]


# ── Phase 7: margin composition (price/cost/mix bridge + competitive basis) ──

def _valid_view_with_margin() -> dict[str, Any]:
    v = _valid_view_with_balance()
    v["margin_composition"] = {
        "bridge": [
            {"driver": "ASP / pricing", "contribution_bps": 250, "direction": "tailwind",
             "mechanism": "AI mix lifts blended ASP", "competitive_basis": "supply-short, low rivalry"},
            {"driver": "Wafer / packaging cost", "contribution_bps": -80, "direction": "headwind",
             "mechanism": "leading-edge capacity tight"},
            {"driver": "Opex leverage", "contribution_bps": 30, "direction": "tailwind"},
        ],
        "pricing_power_basis": "concentrated market + high switching costs",
        "variant_vs_consensus": "Street models flat margins; we see expansion from mix",
    }
    return v


def test_validate_accepts_margin_composition():
    from app.engines.industry_outlook import _validate_industry_view_schema as V
    cleaned, err = V(_valid_view_with_margin())
    assert cleaned is not None, err
    mc = cleaned["margin_composition"]
    assert mc is not None and len(mc["bridge"]) == 3
    assert mc["bridge"][0]["driver"] == "ASP / pricing"
    assert mc["bridge"][0]["contribution_bps"] == 250
    assert mc["bridge"][0]["competitive_basis"].startswith("supply-short")
    assert mc["pricing_power_basis"].startswith("concentrated")


def test_margin_composition_absent_is_none_and_tolerant():
    from app.engines.industry_outlook import _validate_industry_view_schema as V
    # absent → None; never rejects the view
    assert V(_valid_view_with_balance())[0]["margin_composition"] is None
    for bad in ("nope", {"bridge": "x"}, {"bridge": []}, {"bridge": [{"no_driver": 1}]}):
        cleaned, err = V({**_valid_view_with_balance(), "margin_composition": bad})
        assert cleaned is not None, f"wrongly rejected for {bad!r}: {err}"
        assert cleaned["margin_composition"] is None, bad


def test_margin_bridge_direction_inferred_and_clamped():
    from app.engines.industry_outlook import _validate_industry_view_schema as V
    view = {**_valid_view_with_balance(), "margin_composition": {"bridge": [
        {"driver": "price", "contribution_bps": 9999},   # clamp to 2000, infer tailwind
        {"driver": "cost", "contribution_bps": -50},      # infer headwind
    ]}}
    legs = V(view)[0]["margin_composition"]["bridge"]
    assert legs[0]["contribution_bps"] == 2000 and legs[0]["direction"] == "tailwind"
    assert legs[1]["direction"] == "headwind"


def test_persist_round_trips_margin_composition(eng):
    from app.engines.industry_outlook import (
        _validate_industry_view_schema, _persist_industry_outlook_row,
    )
    cleaned, _ = _validate_industry_view_schema(_valid_view_with_margin())
    with eng.connect() as conn:
        ok = _persist_industry_outlook_row(
            industry="Semis7", as_of_date="2026-06-28", view=cleaned,
            sources={}, haiku_cost_usd=0.0, haiku_input_tokens=0,
            haiku_output_tokens=0, conn=conn,
        )
        assert ok
        row = conn.execute(text(
            "SELECT margin_composition_json FROM industry_outlook WHERE industry='Semis7'"
        )).fetchone()
    assert row is not None and row[0] is not None
    assert "ASP / pricing" in row[0] and "competitive_basis" in row[0]


def test_prompt_and_schema_carry_margin_composition():
    from app.engines.industry_outlook import _SYSTEM_PROMPT, _TOOL_SCHEMA
    assert "MARGIN COMPOSITION" in _SYSTEM_PROMPT
    assert "competitive_basis" in _SYSTEM_PROMPT
    assert "margin_composition" in _TOOL_SCHEMA["input_schema"]["properties"]

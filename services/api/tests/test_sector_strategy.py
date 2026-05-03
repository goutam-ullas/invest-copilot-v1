# services/api/tests/test_sector_strategy.py
"""Phase 4 — sector strategy engine tests.

Covers:
- _classify_cycle: each rule branch
- _compute_macro_fit: financials lift on curve steepening
- _compute_cycle_fit: consumer disc penalty in late_expansion
- _compute_industry_aggregate: weighted by confidence
- _blend_composite: weights bounded [-1, +1]
- _recommendation_from_score: enum mapping
- refresh_sector_strategy: idempotent, persists rows, schema valid
- skip_haiku=True path: writes rows without LLM call
- Disabled flag short-circuits
- get_latest_sector_strategy: reads back the latest row
- Migration creates expected schema
"""
from __future__ import annotations

import importlib

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations


@pytest.fixture
def eng(tmp_path):
    db = tmp_path / "test.db"
    e = create_engine(f"sqlite:///{db}")
    with e.connect() as conn:
        # analyst_research stub for migration 0120a.
        conn.execute(text(
            "CREATE TABLE IF NOT EXISTS analyst_research (id INTEGER PRIMARY KEY, symbol TEXT)"
        ))
        conn.commit()
    run_migrations(engine=e)
    return e


def _reload_ss(monkeypatch, *, enabled: bool, eng, budget_usd: float | None = None):
    monkeypatch.setenv("SECTOR_STRATEGY_ENABLED", "1" if enabled else "0")
    if budget_usd is not None:
        monkeypatch.setenv("SECTOR_STRATEGY_QUARTERLY_BUDGET_USD", str(budget_usd))
    import app.engines.sector_strategy as ss
    importlib.reload(ss)
    monkeypatch.setattr(ss, "SECTOR_STRATEGY_ENABLED", enabled)
    if budget_usd is not None:
        monkeypatch.setattr(ss, "SECTOR_STRATEGY_QUARTERLY_BUDGET_USD", float(budget_usd))
    import app.db as db
    monkeypatch.setattr(db, "get_engine", lambda: eng)
    return ss


def _seed_macro(eng, indicator: str, value: float, *, source: str = "fred",
                horizon: str = "spot", low: float | None = None, high: float | None = None,
                as_of: str = "2026-04-15"):
    with eng.connect() as conn:
        conn.execute(text("""
            INSERT INTO macro_outlook
              (as_of_date, indicator, horizon, value, central_tendency_low, central_tendency_high, source)
            VALUES (:a, :i, :h, :v, :l, :hi, :s)
        """), {"a": as_of, "i": indicator, "h": horizon, "v": value, "l": low, "hi": high, "s": source})
        conn.commit()


def _seed_industry(eng, *, industry: str, dg3y: float, conf: float = 0.7,
                   reg: str = "medium", as_of: str = "2026-04-15"):
    with eng.connect() as conn:
        conn.execute(text("""
            INSERT INTO industry_outlook
              (as_of_date, industry, cycle_position, demand_growth_3y,
               regulatory_pressure, catalysts_json, risks_json,
               confidence_score, sources_json)
            VALUES (:a, :i, 'mid_expansion', :dg3y, :reg, '[]', '[]', :conf, '{}')
        """), {"a": as_of, "i": industry, "dg3y": dg3y, "reg": reg, "conf": conf})
        conn.commit()


# ---------------------------------------------------------------------------


def test_classify_cycle_rules():
    from app.engines.sector_strategy import _classify_cycle
    assert _classify_cycle({"recession_prob_12m": {"value": 0.7}}) == "recession"
    assert _classify_cycle({"composite_leading_idx": {"value": 0.5},
                            "unemployment": {"value": 5.5}}) == "recovery"
    assert _classify_cycle({"real_gdp_yoy": {"value": 3.0},
                            "fed_funds": {"value": 4.5}}) == "late_expansion"
    assert _classify_cycle({}) == "mid_expansion"


def test_compute_macro_fit_financials_curve_steepening():
    from app.engines.sector_strategy import _compute_macro_fit
    snap = {
        "ust_10y": {"value": 4.5},
        "ust_3m": {"value": 2.0},
        "fed_funds": {"value": 4.0},
    }
    score = _compute_macro_fit("Financials", snap)
    assert score > 0  # steep curve helps banks


def test_compute_macro_fit_real_estate_high_rates_penalty():
    from app.engines.sector_strategy import _compute_macro_fit
    snap = {"fed_funds": {"value": 6.5}}
    score = _compute_macro_fit("Real Estate", snap)
    assert score < 0


def test_compute_cycle_fit_consumer_disc_late_expansion_penalty():
    from app.engines.sector_strategy import _compute_cycle_fit
    score = _compute_cycle_fit("Consumer Discretionary", "late_expansion")
    assert score < 0


def test_compute_cycle_fit_energy_late_expansion_lift():
    from app.engines.sector_strategy import _compute_cycle_fit
    score = _compute_cycle_fit("Energy", "late_expansion")
    assert score > 0


def test_compute_industry_aggregate_weighted_by_confidence():
    from app.engines.sector_strategy import _compute_industry_aggregate
    # Two industries roll up to Information Technology.
    rows = [
        {"industry": "Semiconductors & Semiconductor Equipment",
         "demand_growth_3y": 0.20, "confidence_score": 0.9, "regulatory_pressure": "low"},
        {"industry": "Software & Services",
         "demand_growth_3y": 0.10, "confidence_score": 0.5, "regulatory_pressure": "medium"},
    ]
    score, breakdown = _compute_industry_aggregate("Information Technology", rows)
    assert breakdown["matched_count"] == 2
    assert score > 0  # both growing > 3.5% baseline


def test_compute_industry_aggregate_returns_zero_on_no_matches():
    from app.engines.sector_strategy import _compute_industry_aggregate
    rows = [{"industry": "Banks", "demand_growth_3y": 0.05, "confidence_score": 0.7}]
    score, breakdown = _compute_industry_aggregate("Energy", rows)
    assert score == 0.0
    assert breakdown["matched_count"] == 0


def test_blend_composite_clamped():
    from app.engines.sector_strategy import _blend_composite
    assert _blend_composite(2.0, 2.0, 2.0) <= 1.0  # clamps high
    assert _blend_composite(-2.0, -2.0, -2.0) >= -1.0  # clamps low
    # Pure linear midpoint
    out = _blend_composite(0.5, 0.5, 0.5)
    assert out == pytest.approx(0.5, abs=0.001)


def test_recommendation_thresholds():
    from app.engines.sector_strategy import _recommendation_from_score
    assert _recommendation_from_score(0.50) == "overweight"
    assert _recommendation_from_score(0.10) == "neutral"
    assert _recommendation_from_score(-0.50) == "underweight"


# ---------------------------------------------------------------------------
# Refresh orchestrator
# ---------------------------------------------------------------------------


class _FakeUsage:
    def __init__(self, in_t=5000, out_t=300):
        self.input_tokens = in_t
        self.output_tokens = out_t
        self.cache_read_input_tokens = 0
        self.cache_creation_input_tokens = 0


class _FakeBlock:
    def __init__(self, payload):
        self.type = "tool_use"
        self.input = payload


class _FakeResponse:
    def __init__(self, payload, usage):
        self.content = [_FakeBlock(payload)]
        self.usage = usage


class _FakeMessages:
    def __init__(self, payload, usage):
        self._p = payload
        self._u = usage

    def create(self, **kwargs):
        return _FakeResponse(self._p, self._u)


class _FakeClient:
    def __init__(self, payload, usage):
        self.messages = _FakeMessages(payload, usage)


_VALID_NARRATIVE = {
    "market_implied_view": "Street pays 22x forward P/E for sustained AI capex through 2028.",
    "priced_in_summary": "Consensus underweights segment-level export-control fragility on China revenue. Recent FOMC stance suggests rate-relief tailwind is overdone.",
    "confidence": 0.7,
}


def test_refresh_sector_strategy_skip_haiku_writes_rows(monkeypatch, eng):
    ss = _reload_ss(monkeypatch, enabled=True, eng=eng)
    # Seed minimal macro context.
    _seed_macro(eng, "real_gdp_yoy", 2.4)
    _seed_macro(eng, "fed_funds", 4.0)
    _seed_macro(eng, "ust_10y", 4.3)
    _seed_macro(eng, "ust_3m", 2.0)
    _seed_industry(eng, industry="Banks", dg3y=0.05)
    res = ss.refresh_sector_strategy(skip_haiku=True)
    assert res["ok"] is True
    assert res["sectors_succeeded"] == 11
    assert res["total_cost_usd"] == 0.0  # no Haiku calls
    with eng.connect() as conn:
        cnt = int(conn.execute(text("SELECT COUNT(*) FROM sector_strategy")).scalar() or 0)
    assert cnt == 11


def test_refresh_sector_strategy_idempotent(monkeypatch, eng):
    ss = _reload_ss(monkeypatch, enabled=True, eng=eng)
    _seed_macro(eng, "fed_funds", 4.0)
    client = _FakeClient(_VALID_NARRATIVE, _FakeUsage(in_t=5000, out_t=300))

    res1 = ss.refresh_sector_strategy(force_sectors=["Financials"], client=client)
    assert res1["sectors_succeeded"] == 1
    res2 = ss.refresh_sector_strategy(force_sectors=["Financials"], client=client)
    assert res2["sectors_succeeded"] == 1
    with eng.connect() as conn:
        cnt = int(conn.execute(text(
            "SELECT COUNT(*) FROM sector_strategy WHERE sector = 'Financials'"
        )).scalar() or 0)
    assert cnt == 1


def test_disabled_flag_short_circuits(monkeypatch, eng):
    ss = _reload_ss(monkeypatch, enabled=False, eng=eng)
    res = ss.refresh_sector_strategy()
    assert res["ok"] is True
    assert res["skipped"] is True
    assert res["reason"] == "feature_disabled"
    with eng.connect() as conn:
        cnt = int(conn.execute(text("SELECT COUNT(*) FROM sector_strategy")).scalar() or 0)
    assert cnt == 0


def test_get_latest_sector_strategy_reads_back(monkeypatch, eng):
    ss = _reload_ss(monkeypatch, enabled=True, eng=eng)
    _seed_macro(eng, "fed_funds", 4.0)
    client = _FakeClient(_VALID_NARRATIVE, _FakeUsage())
    ss.refresh_sector_strategy(force_sectors=["Energy"], client=client)
    out = ss.get_latest_sector_strategy("Energy")
    assert out is not None
    assert out["sector"] == "Energy"
    assert out["recommendation"] in {"overweight", "neutral", "underweight"}
    assert out["market_implied_view"] is not None


def test_budget_circuit_breaker(monkeypatch, eng):
    ss = _reload_ss(monkeypatch, enabled=True, eng=eng, budget_usd=0.005)
    client = _FakeClient(_VALID_NARRATIVE, _FakeUsage(in_t=2000, out_t=200))
    res = ss.refresh_sector_strategy(force_sectors=["Energy", "Materials", "Industrials"], client=client)
    # First call costs (2000*1.0 + 200*5.0)/1e6 = $0.003. After call #1: $0.003.
    # After call #2: $0.006 (exceeds $0.005). Gate stops call #3.
    assert res["sectors_succeeded"] == 2
    assert any("budget_exceeded" in e for e in res["errors"])


# ---------------------------------------------------------------------------
# Schema
# ---------------------------------------------------------------------------


def test_load_macro_snapshot_recovers_from_aborted_tx(monkeypatch, eng):
    """If conn is in a failed-tx state from upstream, _load_macro_snapshot
    rolls back defensively and still returns data. Regression test for
    the savepoint omission that propagated from industry_outlook."""
    from app.engines.sector_strategy import _load_macro_snapshot

    _seed_macro(eng, "fed_funds", 4.5)

    with eng.connect() as conn:
        try:
            conn.execute(text("SELECT * FROM table_does_not_exist_xyz"))
        except Exception:
            pass
        snap = _load_macro_snapshot(conn)

    assert "fed_funds" in snap
    assert snap["fed_funds"]["value"] == pytest.approx(4.5)


def test_load_industry_rows_uses_savepoint(monkeypatch, eng):
    """_load_latest_industry_rows is wrapped in a savepoint so a failure
    in the macro snapshot above it doesn't poison this read."""
    from app.engines.sector_strategy import (
        _load_latest_industry_rows,
        _load_macro_snapshot,
    )

    _seed_industry(eng, industry="Banks", dg3y=0.05)

    with eng.connect() as conn:
        # Simulate a prior aborted statement.
        try:
            conn.execute(text("SELECT 1 FROM no_such_table"))
        except Exception:
            pass
        # Both reads should still succeed.
        snap = _load_macro_snapshot(conn)
        assert isinstance(snap, dict)
        rows = _load_latest_industry_rows(conn)

    industries = {r["industry"] for r in rows}
    assert "Banks" in industries


def test_sector_strategy_table_schema(eng):
    with eng.connect() as conn:
        row = conn.execute(text(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='sector_strategy'"
        )).first()
        assert row is not None
        cols = {r[1] for r in conn.execute(text("PRAGMA table_info(sector_strategy)")).fetchall()}
        for c in ("as_of_date", "sector", "composite_score", "macro_fit_score",
                  "cycle_fit_score", "industry_aggregate_score", "recommendation",
                  "market_implied_view", "priced_in_summary", "confidence",
                  "haiku_cost_usd"):
            assert c in cols, f"missing column: {c}"

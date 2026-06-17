# tests/test_cross_entity_fixes.py
"""Regression tests for the cross-entity-signals (Phase 8) review fixes.

Covers:
  - LA cross-signal pattern directions + the superinvestor positioning vote
    (a silent sign-flip here biases every verdict; previously untested).
  - The broadened superinvestor cusip→ticker resolver (tier-1 map + unique
    fuzzy name fallback).
  - The engine never-raise contract ({ok: False} on an outer failure) for the
    3 new batch refreshers.
  - OHLC-dependent technicals (stochastic) go inert on production-shaped
    close+volume-only history — the condition the read-path fix addresses.
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines.analyst_tools import (
    _handle_cross_signal_analysis,
    _PATTERN_DIRECTION,
    _CROSS_SIGNAL_PATTERNS,
)
from app.engines.superinvestor_engine import _resolve_symbol, run_superinvestor_refresh
from app.engines.institutional_engine import CUSIP_SYMBOL


@pytest.fixture
def db_engine(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path / 'test.db'}")
    run_migrations(engine=eng)
    return eng


@pytest.fixture
def conn(db_engine):
    c = db_engine.connect()
    yield c
    c.close()


def _no_network(monkeypatch):
    """Stop the cross-signal handler making slow/external calls so the test is
    hermetic — only the seeded/patched signals reach the vote logic."""
    monkeypatch.setattr("app.data.market_data.fetch_options_flow_signal", lambda *a, **k: {})


# ---------------------------------------------------------------------------
# Cross-signal pattern directions — a sign-flip here would skew net_direction
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("pid,direction", [
    ("smart_money_confluence", "bullish"),
    ("smart_money_divergence", "bearish"),
    ("concentration_demand_risk", "bearish"),
    ("macd_bollinger_breakout", "bullish"),
    ("volume_divergence_warning", "bearish"),
    ("oversold_reversal_setup", "bullish"),
    ("overbought_distribution", "bearish"),
    ("flow_momentum_alignment", "bullish"),
    ("high_dispersion_caution", "bearish"),
    ("consensus_convergence_bullish", "bullish"),
])
def test_new_pattern_directions(pid, direction):
    assert _PATTERN_DIRECTION.get(pid) == direction


def test_every_pattern_has_a_direction():
    ids = {p["id"] for p in _CROSS_SIGNAL_PATTERNS}
    missing = sorted(i for i in ids if i not in _PATTERN_DIRECTION)
    assert not missing, f"patterns without a direction: {missing}"


# ---------------------------------------------------------------------------
# Superinvestor positioning vote (the verdict-moving sign)
# ---------------------------------------------------------------------------

def test_superinvestor_accumulation_votes_bullish(conn, monkeypatch):
    _no_network(monkeypatch)
    monkeypatch.setattr(
        "app.engines.superinvestor_engine.fetch_superinvestor_signal",
        lambda sym: {
            "has_known_holders": True, "investor_count": 4, "recent_change": "added",
            "added_count": 4, "exited_count": 0, "names": ["Berkshire"],
        },
    )
    out = _handle_cross_signal_analysis({}, symbol="AAPL", conn=conn)
    pvn = out["positioning_vs_narrative"]
    assert any("superinvestors accumulating" in s for s in pvn["positioning_signals"])
    assert pvn["market_positioning"] == "bullish"


def test_superinvestor_reduction_votes_bearish(conn, monkeypatch):
    _no_network(monkeypatch)
    monkeypatch.setattr(
        "app.engines.superinvestor_engine.fetch_superinvestor_signal",
        lambda sym: {
            "has_known_holders": True, "investor_count": 1, "recent_change": "sold",
            "added_count": 0, "exited_count": 3, "names": [],
        },
    )
    out = _handle_cross_signal_analysis({}, symbol="AAPL", conn=conn)
    pvn = out["positioning_vs_narrative"]
    assert any("superinvestors reducing" in s for s in pvn["positioning_signals"])
    assert pvn["market_positioning"] == "bearish"


def test_no_superinvestor_no_vote(conn, monkeypatch):
    _no_network(monkeypatch)
    monkeypatch.setattr(
        "app.engines.superinvestor_engine.fetch_superinvestor_signal", lambda sym: None
    )
    out = _handle_cross_signal_analysis({}, symbol="AAPL", conn=conn)
    pvn = out["positioning_vs_narrative"]
    assert not any("superinvestor" in s.lower() for s in pvn["positioning_signals"])


# ---------------------------------------------------------------------------
# Superinvestor resolver — tier-1 cusip map + unique fuzzy name fallback
# ---------------------------------------------------------------------------

def test_resolve_symbol_tier1_cusip_map():
    cusip, sym = next(iter(CUSIP_SYMBOL.items()))
    assert _resolve_symbol(cusip, None, {}) == sym


def test_resolve_symbol_unknown_no_name():
    assert _resolve_symbol("000000000", None, {}) is None


def test_resolve_symbol_fuzzy_unique_match(monkeypatch):
    import app.engines.company_name_index as cni
    monkeypatch.setattr(cni, "match_companies_in_text", lambda name, fuzzy=True: {"NVDA"})
    assert _resolve_symbol("999999999", "NVIDIA Corporation", {}) == "NVDA"


def test_resolve_symbol_fuzzy_ambiguous_returns_none(monkeypatch):
    import app.engines.company_name_index as cni
    monkeypatch.setattr(cni, "match_companies_in_text", lambda name, fuzzy=True: {"AA", "BB"})
    assert _resolve_symbol("999999999", "Ambiguous Holdings", {}) is None


def test_resolve_symbol_cache_short_circuits(monkeypatch):
    import app.engines.company_name_index as cni
    calls = {"n": 0}

    def _match(name, fuzzy=True):
        calls["n"] += 1
        return {"TSLA"}

    monkeypatch.setattr(cni, "match_companies_in_text", _match)
    cache: dict[str, str | None] = {}
    assert _resolve_symbol("888888888", "Tesla Inc", cache) == "TSLA"
    assert _resolve_symbol("888888888", "Tesla Inc", cache) == "TSLA"
    assert calls["n"] == 1  # second lookup served from cache


# ---------------------------------------------------------------------------
# Never-raise contract — outer failure → {ok: False}, not an exception
# ---------------------------------------------------------------------------

def test_superinvestor_refresh_exception_returns_ok_false(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.superinvestor_engine.get_engine", lambda: db_engine)

    def _boom(conn):
        raise RuntimeError("db boom")

    monkeypatch.setattr("app.engines.superinvestor_engine._get_active_filers", _boom)
    result = run_superinvestor_refresh()
    assert result["ok"] is False
    assert "error" in result


def test_supply_chain_refresh_exception_returns_ok_false(monkeypatch):
    import app.engines.supply_chain_engine as sce
    monkeypatch.setattr(sce, "SUPPLY_CHAIN_ENABLED", True)

    def _boom():
        raise RuntimeError("engine boom")

    monkeypatch.setattr(sce, "get_engine", _boom)
    result = sce.run_supply_chain_refresh(symbols=["AAPL"])
    assert result["ok"] is False
    assert "error" in result


def test_fund_flow_refresh_exception_returns_ok_false(monkeypatch):
    import app.engines.fund_flow_engine as ffe
    monkeypatch.setattr(ffe, "FUND_FLOW_ENABLED", True)

    def _boom():
        raise RuntimeError("engine boom")

    monkeypatch.setattr(ffe, "get_engine", _boom)
    result = ffe.run_fund_flow_refresh()
    assert result["ok"] is False
    assert "error" in result


# ---------------------------------------------------------------------------
# OHLC-dependent technicals go inert without high/low (the read-path fix's why)
# ---------------------------------------------------------------------------

def _series(with_ohlc: bool, n: int = 60) -> list[dict]:
    out = []
    for i in range(n):
        close = 100.0 + (i % 7) - (i % 5) + i * 0.1
        bar: dict = {"close": close, "volume": 1_000_000 + i * 1000}
        if with_ohlc:
            bar["high"] = close + 1.5
            bar["low"] = close - 1.5
            bar["open"] = close - 0.3
        out.append(bar)
    return out


def test_stochastic_inert_without_ohlc():
    from app.data.market_data import compute_price_signals
    with_ohlc = compute_price_signals(_series(True))
    without = compute_price_signals(_series(False))
    # With high/low present the stochastic computes; on production-shaped
    # close+volume-only history it must be None (the inertness the read-path
    # fix removes by carrying OHLC out of market_price_daily).
    assert with_ohlc.get("stoch_k") is not None
    assert without.get("stoch_k") is None


def test_mixed_ohlc_history_does_not_crash():
    """Production-after-partial-backfill shape: old rows are close+volume only,
    recent rows carry full OHLC. Must NOT raise (the independent high/low
    filtering used to misalign the arrays and raise max([])), and must compute
    the stochastic over the aligned recent bars."""
    from app.data.market_data import compute_price_signals
    old = _series(False, n=60)   # close + volume only (pre-backfill rows)
    recent = _series(True, n=60)  # full OHLC (backfilled rows)
    ps = compute_price_signals(old + recent)
    assert ps.get("available") is not False
    assert ps.get("stoch_k") is not None   # 60 aligned OHLC bars ≥ 14
    assert ps.get("pivot") is not None

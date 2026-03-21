"""Tests for Finnhub basic-financials integration and its usage in analyst + screener."""
from __future__ import annotations

import pytest

from app.integrations import finnhub


# ---------------------------------------------------------------------------
# finnhub.get_basic_financials
# ---------------------------------------------------------------------------

def test_get_basic_financials_empty_symbol():
    assert finnhub.get_basic_financials("") is None
    assert finnhub.get_basic_financials(None) is None


def test_get_basic_financials_no_api_key(monkeypatch):
    """When _fetch_json returns None (e.g. no API key), get_basic_financials returns None."""
    monkeypatch.setattr(finnhub, "_CACHE", {}, raising=False)
    monkeypatch.setattr(finnhub, "_fetch_json", lambda path, params: None)
    assert finnhub.get_basic_financials("AAPL") is None


def test_get_basic_financials_uses_cache(monkeypatch):
    """Verify cache hit returns stored metrics without calling _fetch_json."""
    fake_metrics = {"forwardPE": 25.0, "evEbitdaTTM": 18.5}
    monkeypatch.setattr(finnhub, "_CACHE", {}, raising=False)
    finnhub._set_cached(("basic_financials", "AAPL"), fake_metrics)

    result = finnhub.get_basic_financials("AAPL")
    assert result == fake_metrics


def test_get_basic_financials_parses_response(monkeypatch):
    """Verify that the metric sub-dict is extracted and cached."""
    api_response = {
        "metric": {
            "forwardPE": 28.3,
            "evEbitdaTTM": 22.1,
            "psTTM": 7.5,
            "currentDividendYieldTTM": 0.55,
            "roeTTM": 145.0,
        },
        "metricType": "all",
        "symbol": "AAPL",
    }
    monkeypatch.setattr(finnhub, "_CACHE", {}, raising=False)
    monkeypatch.setattr(finnhub, "_fetch_json", lambda path, params: api_response)

    result = finnhub.get_basic_financials("aapl")
    assert result is not None
    assert result["forwardPE"] == 28.3
    assert result["evEbitdaTTM"] == 22.1

    # Check it was cached
    cached = finnhub._get_cached(("basic_financials", "AAPL"))
    assert cached is not None
    assert cached["forwardPE"] == 28.3


def test_get_basic_financials_bad_response(monkeypatch):
    monkeypatch.setattr(finnhub, "_CACHE", {}, raising=False)
    monkeypatch.setattr(finnhub, "_fetch_json", lambda path, params: None)
    assert finnhub.get_basic_financials("AAPL") is None

    monkeypatch.setattr(finnhub, "_fetch_json", lambda path, params: {"no_metric": True})
    assert finnhub.get_basic_financials("MSFT") is None


# ---------------------------------------------------------------------------
# analyst._compute_valuation_signals fallback
# ---------------------------------------------------------------------------

def test_analyst_valuation_fallback_populates_from_finnhub(monkeypatch):
    """When screen_row has no pe_fwd/ev_ebitda, the fallback should call Finnhub."""
    from app.engines.analyst import _compute_valuation_signals

    fake_metrics = {
        "forwardPE": 30.0,
        "evEbitdaTTM": 20.0,
        "psTTM": 8.0,
    }
    monkeypatch.setattr(
        "app.integrations.finnhub.get_basic_financials",
        lambda sym: fake_metrics,
    )

    result = _compute_valuation_signals(
        screen_row={"symbol": "AAPL", "market_cap": 3e12},
        facts_out={},
        price_snapshot={"price": 200.0},
    )

    assert result["pe_fwd"] == 30.0
    assert result["ev_ebitda"] == 20.0
    assert result["ps_fwd"] == 8.0


def test_analyst_valuation_no_fallback_when_data_present(monkeypatch):
    """When screen_row already has pe_fwd and ev_ebitda, skip the Finnhub call."""
    from app.engines.analyst import _compute_valuation_signals

    call_count = {"n": 0}

    def _no_call(sym):
        call_count["n"] += 1
        return {"forwardPE": 999}

    monkeypatch.setattr(
        "app.integrations.finnhub.get_basic_financials",
        _no_call,
    )

    result = _compute_valuation_signals(
        screen_row={"symbol": "AAPL", "pe_fwd": 25.0, "ev_ebitda": 18.0, "ps_fwd": 7.0},
        facts_out={},
        price_snapshot={"price": 200.0},
    )

    assert result["pe_fwd"] == 25.0
    assert result["ev_ebitda"] == 18.0
    assert call_count["n"] == 0


def test_analyst_valuation_fallback_handles_exception(monkeypatch):
    """If Finnhub call throws, valuation should still return (with None multiples)."""
    from app.engines.analyst import _compute_valuation_signals

    monkeypatch.setattr(
        "app.integrations.finnhub.get_basic_financials",
        lambda sym: (_ for _ in ()).throw(RuntimeError("network error")),
    )

    result = _compute_valuation_signals(
        screen_row={"symbol": "AAPL"},
        facts_out={},
        price_snapshot={"price": 200.0},
    )

    # Should not crash; pe_fwd remains None
    assert result["pe_fwd"] is None


def test_analyst_valuation_fallback_partial_fill(monkeypatch):
    """If screen_row has pe_fwd but not ev_ebitda, only ev_ebitda should be filled."""
    from app.engines.analyst import _compute_valuation_signals

    fake_metrics = {
        "forwardPE": 30.0,
        "evEbitdaTTM": 20.0,
        "psTTM": 8.0,
    }
    monkeypatch.setattr(
        "app.integrations.finnhub.get_basic_financials",
        lambda sym: fake_metrics,
    )

    result = _compute_valuation_signals(
        screen_row={"symbol": "AAPL", "pe_fwd": 25.0},
        facts_out={},
        price_snapshot={"price": 200.0},
    )

    # pe_fwd should NOT be overridden since it exists; ev_ebitda triggers the fallback path
    # but pe_fwd guard (`if not pe_fwd`) means existing value is preserved
    assert result["pe_fwd"] == 25.0
    assert result["ev_ebitda"] == 20.0
    assert result["ps_fwd"] == 8.0

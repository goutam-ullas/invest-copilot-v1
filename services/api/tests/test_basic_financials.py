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

def test_analyst_valuation_fallback_populates_from_consensus(monkeypatch, tmp_path):
    """When screen_row has no pe_fwd, the fallback computes it from consensus_estimates."""
    from sqlalchemy import create_engine, text
    from app.migrations.runner import run_migrations
    from app.engines.analyst import _compute_valuation_signals

    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)

    # Seed consensus data: eps=8.48 → pe_fwd = 200/8.48 ≈ 23.58
    with eng.connect() as conn:
        conn.execute(text(
            "INSERT INTO consensus_estimates (symbol, period_end, eps_est_mean, rev_est_mean) "
            "VALUES ('AAPL', '2026-12-31', 8.48, 400000000000)"
        ))
        conn.commit()

    monkeypatch.setattr("app.engines.analyst.get_engine", lambda: eng)

    result = _compute_valuation_signals(
        screen_row={"symbol": "AAPL", "market_cap": 3e12},
        facts_out={},
        price_snapshot={"price": 200.0},
    )

    assert result["pe_fwd"] is not None
    assert abs(result["pe_fwd"] - 200.0 / 8.48) < 0.1
    # ps_fwd = market_cap / rev_est_mean = 3e12 / 4e11 = 7.5
    assert result["ps_fwd"] is not None
    assert abs(result["ps_fwd"] - 7.5) < 0.1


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


def test_analyst_valuation_fallback_handles_db_exception(monkeypatch):
    """If consensus DB lookup throws, valuation should still return (with None multiples)."""
    from app.engines.analyst import _compute_valuation_signals

    class _BrokenEngine:
        def connect(self):
            raise RuntimeError("db error")

    monkeypatch.setattr("app.engines.analyst.get_engine", lambda: _BrokenEngine())

    result = _compute_valuation_signals(
        screen_row={"symbol": "AAPL"},
        facts_out={},
        price_snapshot={"price": 200.0},
    )

    # Should not crash; pe_fwd remains None since consensus lookup failed
    assert result["pe_fwd"] is None


def test_analyst_valuation_partial_fill_preserves_pe_fwd(monkeypatch, tmp_path):
    """If screen_row has pe_fwd but not ev_ebitda, pe_fwd is preserved; ev_ebitda
    comes from company_facts if available, otherwise stays None."""
    from sqlalchemy import create_engine
    from app.migrations.runner import run_migrations
    from app.engines.analyst import _compute_valuation_signals

    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)

    monkeypatch.setattr("app.engines.analyst.get_engine", lambda: eng)

    result = _compute_valuation_signals(
        screen_row={"symbol": "AAPL", "pe_fwd": 25.0},
        facts_out={},
        price_snapshot={"price": 200.0},
    )

    # pe_fwd should NOT be overridden since it already exists
    assert result["pe_fwd"] == 25.0
    # ev_ebitda stays None — no company_facts with ebitda seeded, no Finnhub fallback
    assert result["ev_ebitda"] is None

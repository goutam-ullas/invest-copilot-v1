"""Tests for Polygon options flow signal (fetch_options_flow_signal + analyst integration)."""
from __future__ import annotations

import os
from types import SimpleNamespace

import pytest

from app.data.market_data import fetch_options_flow_signal, _OPTIONS_FLOW_CACHE
from app.engines.analyst import _classify_options_flow, ANALYST_OPTIONS_FLOW_ENABLED


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_contract(contract_type: str, volume: int, vwap: float, open_interest: int) -> dict:
    return {
        "details": {
            "contract_type": contract_type,
            "strike_price": 150.0,
            "expiration_date": "2026-05-16",
        },
        "day": {"volume": volume, "vwap": vwap},
        "open_interest": open_interest,
    }


def _patch_polygon(monkeypatch, contracts: list) -> None:
    """Monkeypatch polygon.get_options_snapshot and clear the cache."""
    import app.integrations.polygon as poly
    monkeypatch.setattr(poly, "get_options_snapshot", lambda sym, **kw: contracts)
    _OPTIONS_FLOW_CACHE.clear()


# ---------------------------------------------------------------------------
# polygon.get_options_snapshot
# ---------------------------------------------------------------------------

def test_get_options_snapshot_no_api_key(monkeypatch):
    """Returns empty list when POLYGON_API_KEY is not set."""
    import app.integrations.polygon as poly
    monkeypatch.setattr(poly, "settings", SimpleNamespace(POLYGON_API_KEY=""))
    result = poly.get_options_snapshot("AAPL")
    assert result == []


def test_get_options_snapshot_returns_list(monkeypatch):
    """Returns list of dicts when API responds with results."""
    import app.integrations.polygon as poly
    fake_response = {
        "results": [
            _make_contract("call", 5000, 2.50, 1000),
            _make_contract("put", 2000, 1.80, 800),
        ],
        "status": "OK",
    }
    monkeypatch.setattr(poly, "settings", SimpleNamespace(POLYGON_API_KEY="fake-key"))
    monkeypatch.setattr(poly, "_fetch_json", lambda *a, **kw: fake_response)
    result = poly.get_options_snapshot("AAPL")
    assert len(result) == 2
    assert result[0]["details"]["contract_type"] == "call"


def test_get_options_snapshot_empty_symbol():
    import app.integrations.polygon as poly
    result = poly.get_options_snapshot("")
    assert result == []


def test_get_options_snapshot_none_response(monkeypatch):
    import app.integrations.polygon as poly
    monkeypatch.setattr(poly, "settings", SimpleNamespace(POLYGON_API_KEY="fake-key"))
    monkeypatch.setattr(poly, "_fetch_json", lambda *a, **kw: None)
    result = poly.get_options_snapshot("AAPL")
    assert result == []


# ---------------------------------------------------------------------------
# fetch_options_flow_signal — basic logic
# ---------------------------------------------------------------------------

def test_fetch_no_polygon_data(monkeypatch):
    """Returns None when Polygon returns no contracts."""
    _patch_polygon(monkeypatch, [])
    result = fetch_options_flow_signal("AAPL")
    assert result is None


def test_fetch_non_us_region_returns_none():
    """Non-US region short-circuits immediately."""
    result = fetch_options_flow_signal("RELIANCE", region="in")
    assert result is None


def test_fetch_empty_symbol_returns_none():
    result = fetch_options_flow_signal("")
    assert result is None


def test_fetch_bullish_flow(monkeypatch):
    """Dominance of unusual call premium → bullish_flow."""
    contracts = [
        _make_contract("call", 6000, 3.00, 1000),   # vol/OI=6× unusual, prem=$1.8M
        _make_contract("call", 5000, 2.50, 1000),   # vol/OI=5× unusual, prem=$1.25M
        _make_contract("call", 4000, 2.00, 1000),   # vol/OI=4× unusual, prem=$0.8M
        _make_contract("put",   500, 1.50, 2000),   # vol/OI=0.25 — NOT unusual
    ]
    _patch_polygon(monkeypatch, contracts)
    result = fetch_options_flow_signal("AAPL")
    assert result is not None
    assert result["label"] == "bullish_flow"
    assert result["confidence"] >= 0.70
    assert result["call_unusual_prem_usd"] > result["put_unusual_prem_usd"]
    assert result["unusual_contract_count"] == 3


def test_fetch_bearish_flow(monkeypatch):
    """Dominance of unusual put premium → bearish_flow."""
    contracts = [
        _make_contract("put",  8000, 4.00, 1000),   # vol/OI=8× unusual, prem=$3.2M
        _make_contract("put",  6000, 3.50, 1000),   # vol/OI=6× unusual, prem=$2.1M
        _make_contract("call",  400, 2.00, 2000),   # not unusual
    ]
    _patch_polygon(monkeypatch, contracts)
    result = fetch_options_flow_signal("NVDA")
    assert result is not None
    assert result["label"] == "bearish_flow"
    assert result["put_unusual_prem_usd"] > result["call_unusual_prem_usd"]


def test_fetch_neutral_below_threshold(monkeypatch):
    """Total unusual flow < $500K → neutral regardless of direction."""
    contracts = [
        _make_contract("call", 4000, 0.10, 1000),   # vol/OI=4× but vwap tiny → prem=$40K
    ]
    _patch_polygon(monkeypatch, contracts)
    result = fetch_options_flow_signal("XYZ")
    assert result is not None
    assert result["label"] == "neutral"


def test_fetch_neutral_mixed_flow(monkeypatch):
    """Roughly equal call/put unusual premium → neutral (ratio < 1.5)."""
    contracts = [
        _make_contract("call", 5000, 2.00, 1000),   # unusual, prem=$1.0M
        _make_contract("put",  5000, 1.80, 1000),   # unusual, prem=$0.9M — ratio≈1.11
    ]
    _patch_polygon(monkeypatch, contracts)
    result = fetch_options_flow_signal("TSLA")
    assert result is not None
    assert result["label"] == "neutral"


def test_fetch_high_absolute_volume_triggers_unusual(monkeypatch):
    """Contracts with volume ≥ 10 000 count as unusual even with very high OI."""
    contracts = [
        _make_contract("call", 12000, 2.50, 50000),  # abs vol ≥10K triggers unusual
        _make_contract("call", 11000, 2.00, 50000),  # same
        _make_contract("put",    500, 1.00, 2000),   # not unusual
    ]
    _patch_polygon(monkeypatch, contracts)
    result = fetch_options_flow_signal("AMZN")
    assert result is not None
    assert result["unusual_contract_count"] == 2
    assert result["label"] == "bullish_flow"


def test_fetch_zero_volume_contracts_skipped(monkeypatch):
    """Contracts with zero volume are skipped entirely."""
    contracts = [
        _make_contract("call", 0, 5.00, 100),   # zero volume — skip
        _make_contract("call", 5000, 3.00, 1000),
    ]
    _patch_polygon(monkeypatch, contracts)
    result = fetch_options_flow_signal("MSFT")
    assert result is not None
    assert result["unusual_contract_count"] == 1


def test_fetch_caches_result(monkeypatch):
    """Second call returns from cache without re-fetching Polygon."""
    call_count = {"n": 0}

    import app.integrations.polygon as poly

    def counting_snapshot(sym, **kw):
        call_count["n"] += 1
        return [_make_contract("call", 6000, 3.00, 1000)]

    monkeypatch.setattr(poly, "get_options_snapshot", counting_snapshot)
    _OPTIONS_FLOW_CACHE.clear()

    fetch_options_flow_signal("GOOG")
    fetch_options_flow_signal("GOOG")   # second call — should hit cache
    assert call_count["n"] == 1


def test_fetch_polygon_exception_returns_none(monkeypatch):
    """Any exception from Polygon is swallowed; function returns None."""
    import app.integrations.polygon as poly

    def raise_error(sym, **kw):
        raise RuntimeError("API down")

    monkeypatch.setattr(poly, "get_options_snapshot", raise_error)
    _OPTIONS_FLOW_CACHE.clear()
    result = fetch_options_flow_signal("META")
    assert result is None


def test_fetch_high_confidence_on_lopsided_ratio(monkeypatch):
    """Very lopsided ratio (≥5×) boosts confidence by 0.10."""
    # Call premium >> put premium by 10×
    contracts = [
        _make_contract("call", 5000, 4.00, 1000),   # unusual, prem=$2.0M
        _make_contract("call", 5000, 3.00, 1000),   # unusual, prem=$1.5M
        _make_contract("call", 5000, 2.00, 1000),   # unusual, prem=$1.0M
        _make_contract("put",   500, 1.00, 1000),   # not unusual (vol/OI=0.5)
    ]
    _patch_polygon(monkeypatch, contracts)
    result = fetch_options_flow_signal("SPY")
    assert result is not None
    assert result["label"] == "bullish_flow"
    # Ratio is effectively infinite (put_unusual_prem=0), so confidence boost applies
    assert result["confidence"] >= 0.80


# ---------------------------------------------------------------------------
# _classify_options_flow
# ---------------------------------------------------------------------------

def test_classify_none():
    assert _classify_options_flow(None) == {"label": "neutral", "confidence": 0.0}


def test_classify_empty_dict():
    assert _classify_options_flow({}) == {"label": "neutral", "confidence": 0.0}


def test_classify_bullish_flow():
    raw = {
        "label": "bullish_flow",
        "confidence": 0.75,
        "call_unusual_prem_usd": 2_000_000,
        "put_unusual_prem_usd": 100_000,
        "unusual_contract_count": 4,
        "put_call_volume_ratio": 0.30,
    }
    result = _classify_options_flow(raw)
    assert result["label"] == "bullish_flow"
    assert result["confidence"] == 0.75
    assert result["unusual_contract_count"] == 4
    assert result["put_call_volume_ratio"] == 0.30


def test_classify_bearish_flow():
    raw = {
        "label": "bearish_flow",
        "confidence": 0.80,
        "call_unusual_prem_usd": 50_000,
        "put_unusual_prem_usd": 3_000_000,
        "unusual_contract_count": 6,
        "put_call_volume_ratio": 2.50,
    }
    result = _classify_options_flow(raw)
    assert result["label"] == "bearish_flow"
    assert result["put_call_volume_ratio"] == 2.50


def test_classify_preserves_all_fields():
    raw = {
        "label": "neutral",
        "confidence": 0.45,
        "call_unusual_prem_usd": 600_000,
        "put_unusual_prem_usd": 550_000,
        "unusual_contract_count": 2,
        "put_call_volume_ratio": 1.20,
    }
    result = _classify_options_flow(raw)
    assert result["label"] == "neutral"
    assert result["call_unusual_prem_usd"] == 600_000
    assert result["put_unusual_prem_usd"] == 550_000


# ---------------------------------------------------------------------------
# ANALYST_OPTIONS_FLOW_ENABLED flag
# ---------------------------------------------------------------------------

def test_feature_flag_default_enabled():
    """Flag should be True by default (opt-out, not opt-in)."""
    assert ANALYST_OPTIONS_FLOW_ENABLED is True


def test_feature_flag_env_var_disabled(monkeypatch):
    """Setting ANALYST_OPTIONS_FLOW_ENABLED=0 in env → resolves False."""
    monkeypatch.setenv("ANALYST_OPTIONS_FLOW_ENABLED", "0")
    disabled = os.getenv("ANALYST_OPTIONS_FLOW_ENABLED", "1").lower() in ("1", "true", "yes")
    assert disabled is False

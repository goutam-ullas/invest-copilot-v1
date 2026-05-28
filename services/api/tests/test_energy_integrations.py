"""Tests for the three energy macro integrations (B3.b).

Each integration is exercised with monkey-patched HTTP responses so CI never
hits the live endpoints. We assert the parse shape and the graceful-None
behavior on transport / parse failures.
"""
from __future__ import annotations

import os
from unittest.mock import patch

import pytest


# ── Baker Hughes rig count scrape ──────────────────────────────────────


class _FakeResp:
    def __init__(self, status_code: int = 200, text: str = ""):
        self.status_code = status_code
        self.text = text


def test_baker_hughes_parses_total_us_and_date():
    from app.integrations import baker_hughes
    html = """
      <html><body>
        <h2>North America Rotary Rig Count</h2>
        <p>Total U.S. Rotary Rig Count this week</p>
        <table><tr><td>612</td></tr></table>
        <p>Date: 23 May 2026</p>
      </body></html>
    """
    with patch.object(baker_hughes.requests, "get",
                      return_value=_FakeResp(200, html)):
        out = baker_hughes.fetch_latest_us_rig_count()
    assert out is not None
    assert out["rig_count"] == 612
    assert out["as_of"] == "2026-05-23"
    assert out["source_url"].startswith("https://rigcount.bakerhughes.com")


def test_baker_hughes_returns_none_on_non_200():
    from app.integrations import baker_hughes
    with patch.object(baker_hughes.requests, "get",
                      return_value=_FakeResp(500, "")):
        assert baker_hughes.fetch_latest_us_rig_count() is None


def test_baker_hughes_returns_none_on_no_match():
    from app.integrations import baker_hughes
    with patch.object(baker_hughes.requests, "get",
                      return_value=_FakeResp(200, "no labels here")):
        assert baker_hughes.fetch_latest_us_rig_count() is None


def test_baker_hughes_drops_out_of_range_count():
    """The Total U.S. label-digit match must reject implausible values
    so a CSS-class change doesn't surface garbage downstream."""
    from app.integrations import baker_hughes
    html = "<p>Total U.S. Rotary Rig Count 99999</p>"
    with patch.object(baker_hughes.requests, "get",
                      return_value=_FakeResp(200, html)):
        assert baker_hughes.fetch_latest_us_rig_count() is None


# ── EIA weekly petroleum status ────────────────────────────────────────


class _EIAResp:
    def __init__(self, payload: dict, status_code: int = 200):
        self.status_code = status_code
        self._payload = payload
        self.text = ""

    def json(self):
        return self._payload


def test_eia_returns_none_without_api_key(monkeypatch):
    from app.integrations import eia
    monkeypatch.delenv("EIA_API_KEY", raising=False)
    # Also clear in-process cache to make sure a previous test didn't seed it
    eia._CACHE.clear()
    assert eia.fetch_weekly_petroleum_status() is None


def test_eia_parses_all_four_series(monkeypatch):
    from app.integrations import eia
    monkeypatch.setenv("EIA_API_KEY", "stub")
    eia._CACHE.clear()

    def _payload_for(series_id):
        # First row = latest, second row = prev (matches sort[direction]=desc)
        return {"response": {"data": [
            {"period": "2026-05-23", "value": 425000, "units": "thousand barrels"},
            {"period": "2026-05-16", "value": 427400, "units": "thousand barrels"},
        ]}}

    def _fake_get(url, params, headers, timeout):
        sid = url.rsplit("/", 1)[-1]
        return _EIAResp(_payload_for(sid))

    with patch.object(eia.requests, "get", side_effect=_fake_get):
        out = eia.fetch_weekly_petroleum_status()
    assert out is not None
    for label in ("crude_stocks", "crude_production", "crude_imports", "gasoline_stocks"):
        assert label in out, label
        sig = out[label]
        assert sig["value"] == 425000
        assert sig["prev_value"] == 427400
        assert sig["delta"] == 425000 - 427400
        assert sig["as_of"] == "2026-05-23"
    assert out["as_of"] == "2026-05-23"
    assert out["source_url"].startswith("https://www.eia.gov/")


def test_eia_returns_none_when_all_series_fail(monkeypatch):
    from app.integrations import eia
    monkeypatch.setenv("EIA_API_KEY", "stub")
    eia._CACHE.clear()
    with patch.object(eia.requests, "get",
                      return_value=_EIAResp({}, status_code=500)):
        assert eia.fetch_weekly_petroleum_status() is None


# ── OPEC press releases ────────────────────────────────────────────────


def test_opec_classify_production_decision():
    from app.integrations import opec
    assert opec._classify(
        "OPEC+ extends voluntary production cuts through 2026Q4"
    ) == "production_decision"


def test_opec_classify_market_report():
    from app.integrations import opec
    assert opec._classify(
        "Monthly Oil Market Report — May 2026"
    ) == "market_report"


def test_opec_classify_general():
    from app.integrations import opec
    assert opec._classify(
        "OPEC Secretary General speaks at IEF conference"
    ) == "general"


def test_opec_returns_none_when_both_paths_fail():
    """If feedparser path AND press-room path both return nothing, the
    integration must return None — never raise, never partial-data."""
    from app.integrations import opec
    with patch.object(opec.requests, "get",
                      return_value=_FakeResp(500, "")):
        assert opec.fetch_latest_opec_release() is None


def test_opec_normalize_date_valid():
    from app.integrations import opec
    assert opec._normalize_date("25 May 2026") == "2026-05-25"


def test_opec_normalize_date_invalid():
    from app.integrations import opec
    assert opec._normalize_date("not a date") is None
    assert opec._normalize_date("25 NotAMonth 2026") is None
    assert opec._normalize_date("") is None


# ── FRED v2 fallback ───────────────────────────────────────────────────


class _FREDResp:
    def __init__(self, payload: dict, status_code: int = 200):
        self.status_code = status_code
        self._payload = payload

    def json(self):
        return self._payload


def test_fred_petroleum_returns_none_without_key(monkeypatch):
    from app.integrations import fred_energy
    monkeypatch.delenv("FRED_API_KEY", raising=False)
    assert fred_energy.fetch_weekly_petroleum_via_fred() is None


def test_fred_petroleum_parses_all_series(monkeypatch):
    """When FRED returns two observations per series, the engine should
    compose a dict matching the EIA shape so the engine swap is
    transparent."""
    from app.integrations import fred_energy
    monkeypatch.setenv("FRED_API_KEY", "stub")

    def _fake_get(url, params, headers, timeout):
        if url.endswith("/series"):
            return _FREDResp({"seriess": [{"units_short": "thousand barrels"}]})
        # observations endpoint
        return _FREDResp({"observations": [
            {"date": "2026-05-23", "value": "425000"},
            {"date": "2026-05-16", "value": "427400"},
        ]})

    with patch.object(fred_energy.requests, "get", side_effect=_fake_get):
        out = fred_energy.fetch_weekly_petroleum_via_fred()
    assert out is not None
    for label in ("crude_stocks", "crude_production", "crude_imports", "gasoline_stocks"):
        assert label in out, label
        s = out[label]
        assert s["value"] == 425000.0
        assert s["prev_value"] == 427400.0
        assert s["delta"] == 425000.0 - 427400.0
        assert s["as_of"] == "2026-05-23"
    assert out["as_of"] == "2026-05-23"
    assert out["source_url"].startswith("https://fred.stlouisfed.org/")


def test_fred_petroleum_drops_non200_response(monkeypatch):
    from app.integrations import fred_energy
    monkeypatch.setenv("FRED_API_KEY", "stub")
    with patch.object(fred_energy.requests, "get",
                      return_value=_FREDResp({}, status_code=500)):
        assert fred_energy.fetch_weekly_petroleum_via_fred() is None


def test_fred_petroleum_skips_missing_observations(monkeypatch):
    """FRED uses '.' for missing values — those should be filtered out."""
    from app.integrations import fred_energy
    monkeypatch.setenv("FRED_API_KEY", "stub")

    def _fake_get(url, params, headers, timeout):
        if url.endswith("/series"):
            return _FREDResp({"seriess": [{"units_short": "x"}]})
        return _FREDResp({"observations": [{"date": "2026-05-23", "value": "."}]})

    with patch.object(fred_energy.requests, "get", side_effect=_fake_get):
        assert fred_energy.fetch_weekly_petroleum_via_fred() is None


def test_fred_rig_count_returns_none_without_key(monkeypatch):
    from app.integrations import fred_energy
    monkeypatch.delenv("FRED_API_KEY", raising=False)
    assert fred_energy.fetch_rig_count_via_fred() is None


def test_fred_rig_count_parses_valid_observation(monkeypatch):
    from app.integrations import fred_energy
    monkeypatch.setenv("FRED_API_KEY", "stub")
    with patch.object(fred_energy.requests, "get",
                      return_value=_FREDResp({"observations": [
                          {"date": "2026-05-23", "value": "612"},
                          {"date": "2026-05-16", "value": "609"},
                      ]})):
        out = fred_energy.fetch_rig_count_via_fred()
    assert out is not None
    assert out["rig_count"] == 612
    assert out["as_of"] == "2026-05-23"
    assert "fred.stlouisfed.org" in out["source_url"]


def test_fred_rig_count_rejects_out_of_range(monkeypatch):
    from app.integrations import fred_energy
    monkeypatch.setenv("FRED_API_KEY", "stub")
    with patch.object(fred_energy.requests, "get",
                      return_value=_FREDResp({"observations": [
                          {"date": "2026-05-23", "value": "99999"},
                      ]})):
        assert fred_energy.fetch_rig_count_via_fred() is None

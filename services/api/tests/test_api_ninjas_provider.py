"""Tests for api_ninjas provider — offline only, no live HTTP.

Verifies the defensive posture: silent return on missing key,
circuit breaker on repeated failures, graceful handling of empty
responses, and correct query param construction.
"""
from __future__ import annotations

import pytest

pytestmark = pytest.mark.unit


class _FakeResponse:
    def __init__(self, status_code: int, payload=None, text: str = ""):
        self.status_code = status_code
        self._payload = payload if payload is not None else {}
        self.text = text

    def json(self):
        return self._payload


def _stub_requests(monkeypatch, status=200, payload=None, raises: Exception | None = None):
    """Install a fake requests.get that captures params for assertions."""
    captured: dict = {}
    import app.providers.api_ninjas as mod

    def fake_get(url, headers=None, params=None, timeout=None):
        captured["url"] = url
        captured["headers"] = headers
        captured["params"] = params
        if raises is not None:
            raise raises
        return _FakeResponse(status, payload)

    monkeypatch.setattr(mod.requests, "get", fake_get)
    # Reset circuit breaker between tests.
    mod._consecutive_failures = 0
    return captured


def test_noop_without_api_key(monkeypatch):
    monkeypatch.delenv("API_NINJAS_API_KEY", raising=False)
    from app.providers.api_ninjas import get_earnings_transcript

    result = get_earnings_transcript("AAPL")
    assert result is None


def test_fetch_returns_dict_on_200(monkeypatch):
    monkeypatch.setenv("API_NINJAS_API_KEY", "fake-key-for-test")
    payload = {
        "date": "2026-02-01T14:30:00",
        "timestamp": 1738423800,
        "ticker": "AAPL",
        "cik": "320193",
        "year": 2026,
        "quarter": 1,
        "transcript": "Good morning everyone, and welcome to the call..." * 50,
    }
    captured = _stub_requests(monkeypatch, status=200, payload=payload)
    from app.providers.api_ninjas import get_earnings_transcript

    result = get_earnings_transcript("AAPL", year=2026, quarter=1)
    assert result is not None
    assert result["ticker"] == "AAPL"
    assert result["year"] == 2026
    assert captured["url"].endswith("/earningstranscript")
    assert captured["headers"] == {"X-Api-Key": "fake-key-for-test"}
    assert captured["params"] == {"ticker": "AAPL", "year": 2026, "quarter": 1}


def test_fetch_without_year_quarter_omits_params(monkeypatch):
    monkeypatch.setenv("API_NINJAS_API_KEY", "fake-key-for-test")
    captured = _stub_requests(
        monkeypatch, status=200,
        payload={"ticker": "MSFT", "year": 2026, "quarter": 1, "transcript": "x" * 600},
    )
    from app.providers.api_ninjas import get_earnings_transcript

    get_earnings_transcript("msft")  # lowercase should be normalized
    assert captured["params"] == {"ticker": "MSFT"}


def test_empty_transcript_returns_none(monkeypatch):
    """Empty dict response → None, not a crash."""
    monkeypatch.setenv("API_NINJAS_API_KEY", "k")
    _stub_requests(monkeypatch, status=200, payload={})
    from app.providers.api_ninjas import get_earnings_transcript

    assert get_earnings_transcript("FAKE") is None


def test_missing_transcript_field_returns_none(monkeypatch):
    """Response with no transcript text → None."""
    monkeypatch.setenv("API_NINJAS_API_KEY", "k")
    _stub_requests(monkeypatch, status=200, payload={"ticker": "AAPL", "year": 2026})
    from app.providers.api_ninjas import get_earnings_transcript

    assert get_earnings_transcript("AAPL") is None


def test_http_error_returns_none_and_increments_breaker(monkeypatch):
    monkeypatch.setenv("API_NINJAS_API_KEY", "k")
    _stub_requests(monkeypatch, status=500, payload={})
    from app.providers.api_ninjas import get_earnings_transcript
    import app.providers.api_ninjas as mod

    assert get_earnings_transcript("AAPL") is None
    assert mod._consecutive_failures == 1


def test_401_trips_circuit_breaker(monkeypatch):
    """Invalid key should trip the breaker immediately for the session."""
    monkeypatch.setenv("API_NINJAS_API_KEY", "bad")
    _stub_requests(monkeypatch, status=401, payload={})
    from app.providers.api_ninjas import get_earnings_transcript
    import app.providers.api_ninjas as mod

    assert get_earnings_transcript("AAPL") is None
    assert mod._consecutive_failures >= mod._MAX_CONSECUTIVE_FAILURES


def test_request_exception_returns_none(monkeypatch):
    monkeypatch.setenv("API_NINJAS_API_KEY", "k")
    _stub_requests(monkeypatch, raises=ConnectionError("network down"))
    from app.providers.api_ninjas import get_earnings_transcript

    assert get_earnings_transcript("AAPL") is None


def test_get_recent_transcripts_walks_backwards(monkeypatch):
    """Without year+quarter, first call fetches latest. Subsequent
    calls step backwards through quarters. Returns N quarterly rows
    newest-first."""
    monkeypatch.setenv("API_NINJAS_API_KEY", "k")
    import app.providers.api_ninjas as mod

    calls = []

    def fake_fetch(ticker, year=None, quarter=None):
        calls.append((ticker, year, quarter))
        # Simulate latest being 2026 Q1
        if year is None and quarter is None:
            return {"ticker": ticker, "year": 2026, "quarter": 1, "transcript": "x" * 600}
        # Return valid payloads for prior quarters 2025Q4 and 2025Q3
        if (year, quarter) in [(2025, 4), (2025, 3)]:
            return {"ticker": ticker, "year": year, "quarter": quarter, "transcript": "x" * 600}
        return None

    monkeypatch.setattr(mod, "get_earnings_transcript", fake_fetch)
    from app.providers.api_ninjas import get_recent_transcripts

    out = get_recent_transcripts("AAPL", n_quarters=4)
    assert len(out) == 3  # 2026Q1 + 2025Q4 + 2025Q3 (2025Q2 returned None)
    assert [t["quarter"] for t in out] == [1, 4, 3]

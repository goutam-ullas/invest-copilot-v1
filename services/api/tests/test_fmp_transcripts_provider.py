"""Offline tests for FMP transcript provider and provider router."""
from __future__ import annotations

from app.providers import fmp_transcripts


def test_fmp_transcript_fetch_uses_stable_then_normalizes(monkeypatch):
    calls: list[tuple[str, dict]] = []

    def fake_get(path, params=None):
        calls.append((path, params or {}))
        return [{
            "symbol": "NVDA",
            "year": 2026,
            "quarter": 2,
            "date": "2026-08-27",
            "content": "Prepared remarks. " * 80,
        }]

    monkeypatch.setattr(fmp_transcripts.fmp, "_api_key", lambda: "k")
    monkeypatch.setattr(fmp_transcripts.fmp, "_get", fake_get)

    out = fmp_transcripts.get_earnings_transcript("nvda", year=2026, quarter=2)

    assert out and out["provider"] == "Financial Modeling Prep"
    assert out["source_ref"] == "fmp:2026Q2"
    assert out["transcript"].startswith("Prepared remarks")
    assert calls == [("earning-call-transcript", {"symbol": "NVDA", "year": 2026, "quarter": 2})]


def test_fmp_transcript_fetch_falls_back_to_legacy(monkeypatch):
    legacy_calls: list[tuple[str, dict]] = []

    monkeypatch.setattr(fmp_transcripts.fmp, "_api_key", lambda: "k")
    monkeypatch.setattr(fmp_transcripts.fmp, "_get", lambda *_args, **_kwargs: None)

    def fake_legacy(path, params=None):
        legacy_calls.append((path, params or {}))
        return [{
            "symbol": "UBER",
            "year": 2025,
            "quarter": "Q4",
            "date": "2026-02-06",
            "transcript": "Legacy transcript text. " * 80,
        }]

    monkeypatch.setattr(fmp_transcripts.fmp, "_get_legacy", fake_legacy)

    out = fmp_transcripts.get_earnings_transcript("UBER", year=2025, quarter=4)

    assert out and out["source_ref"] == "fmp:2025Q4"
    assert legacy_calls[0][0] == "v3/earning_call_transcript/UBER"


def test_fmp_latest_uses_transcript_dates(monkeypatch):
    monkeypatch.setattr(fmp_transcripts.fmp, "_api_key", lambda: "k")

    def fake_get(path, params=None):
        if path == "earning-call-transcript-dates":
            return [
                {"year": 2025, "quarter": 4, "date": "2026-02-06"},
                {"year": 2026, "quarter": 1, "date": "2026-05-05"},
            ]
        if path == "earning-call-transcript":
            return [{
                "year": params["year"],
                "quarter": params["quarter"],
                "date": "2026-05-05",
                "content": "Latest transcript. " * 80,
            }]
        return None

    monkeypatch.setattr(fmp_transcripts.fmp, "_get", fake_get)

    out = fmp_transcripts.get_earnings_transcript("AAPL")

    assert out and out["year"] == 2026 and out["quarter"] == 1
    assert out["source_ref"] == "fmp:2026Q1"


def test_transcript_router_prefers_fmp(monkeypatch):
    from app.providers import transcripts

    monkeypatch.setenv("TRANSCRIPT_PROVIDER_ORDER", "fmp,api_ninjas")
    monkeypatch.setattr(
        fmp_transcripts,
        "get_earnings_transcript",
        lambda *a, **k: {"year": 2026, "quarter": 2, "transcript": "x" * 600},
    )
    import app.providers.api_ninjas as api_ninjas

    monkeypatch.setattr(
        api_ninjas,
        "get_earnings_transcript",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("fallback should not be called")),
    )

    out = transcripts.get_earnings_transcript("NVDA", year=2026, quarter=2)

    assert out and out["provider"] == "Financial Modeling Prep"
    assert out["source_ref"] == "fmp:2026Q2"


def test_transcript_router_defaults_to_fmp_only(monkeypatch):
    from app.providers import transcripts

    monkeypatch.delenv("TRANSCRIPT_PROVIDER_ORDER", raising=False)
    monkeypatch.delenv("DRIVER_TRANSCRIPT_PROVIDERS", raising=False)

    assert transcripts.provider_order() == ["fmp"]

"""Tests for transcript_extraction — offline only, no LLM calls.

Covers the normalization layer (string-encoded JSON, missing fields),
flag-off no-op semantics, and the quarter-label canonicalization.
"""
from __future__ import annotations

import pytest

pytestmark = pytest.mark.unit


# ---------------------------------------------------------------------------
# _normalize_response
# ---------------------------------------------------------------------------

def test_normalize_response_accepts_clean_dict():
    from app.engines.transcript_extraction import _normalize_response

    raw = {
        "forward_guidance": {
            "revenue_direction": "raised",
            "margin_direction": "maintained",
            "capex_direction": "maintained",
            "guidance_horizon": "FY",
            "key_guidance_quote": "We are raising our full-year revenue outlook to $X-$Y billion.",
        },
        "qna_concerns": [
            {"topic": "AI competition", "analyst_concern": "Are you losing share to X?",
             "management_response": "We see strong retention.", "response_quality": "direct"},
        ],
        "secular_narrative": [
            {"theme": "AI platform investment", "thesis": "TAM expansion via generative AI.",
             "supporting_quote": "We expect AI to drive material revenue contribution.",
             "time_horizon": "3-5yr"},
        ],
        "confidence_signals": {
            "hedging_count": 5,
            "dont_know_count": 1,
            "deflection_count": 0,
            "tone": "confident",
        },
        "raised_topics": ["Project Atlas", "EU AI Act exposure"],
        "summary": "Strong quarter; guidance raised; AI investments ramping.",
    }
    out = _normalize_response(raw)
    assert out["forward_guidance"]["revenue_direction"] == "raised"
    assert len(out["qna_concerns"]) == 1
    assert len(out["secular_narrative"]) == 1
    assert out["confidence_signals"]["tone"] == "confident"
    assert out["raised_topics"] == ["Project Atlas", "EU AI Act exposure"]


def test_normalize_response_parses_string_encoded_fields():
    """Haiku with schema_hint sometimes stringifies list/object fields."""
    from app.engines.transcript_extraction import _normalize_response

    raw = {
        "forward_guidance": '{"revenue_direction": "lowered", "margin_direction": "lowered"}',
        "qna_concerns": '[{"topic": "demand softness", "analyst_concern": "Q", "management_response": "A", "response_quality": "partial"}]',
        "secular_narrative": "not-json",  # unparseable → empty list
        "confidence_signals": '{"tone": "cautious"}',
        "raised_topics": '["GLP-1 headwinds"]',
    }
    out = _normalize_response(raw)
    assert out["forward_guidance"]["revenue_direction"] == "lowered"
    assert len(out["qna_concerns"]) == 1
    assert out["secular_narrative"] == []  # unparseable defaults empty
    assert out["confidence_signals"]["tone"] == "cautious"
    assert out["raised_topics"] == ["GLP-1 headwinds"]


def test_normalize_response_caps_list_lengths():
    """qna_concerns capped at 5, secular at 4, raised at 6."""
    from app.engines.transcript_extraction import _normalize_response

    raw = {
        "qna_concerns": [{"topic": f"t{i}"} for i in range(20)],
        "secular_narrative": [{"theme": f"s{i}"} for i in range(20)],
        "raised_topics": [f"topic{i}" for i in range(20)],
    }
    out = _normalize_response(raw)
    assert len(out["qna_concerns"]) == 5
    assert len(out["secular_narrative"]) == 4
    assert len(out["raised_topics"]) == 6


def test_normalize_response_fills_defaults_on_empty_input():
    from app.engines.transcript_extraction import _normalize_response

    out = _normalize_response({})
    assert out["forward_guidance"] == {}
    assert out["qna_concerns"] == []
    assert out["secular_narrative"] == []
    assert out["confidence_signals"] == {}
    assert out["raised_topics"] == []
    assert out["summary"] == ""


# ---------------------------------------------------------------------------
# Quarter label helper
# ---------------------------------------------------------------------------

def test_quarter_label_format():
    from app.engines.transcript_extraction import _quarter_label

    assert _quarter_label(2026, 1) == "2026Q1"
    assert _quarter_label(2025, 4) == "2025Q4"
    # Accept string-castable values (Haiku sometimes emits strings)
    assert _quarter_label("2026", "3") == "2026Q3"


# ---------------------------------------------------------------------------
# Flag-off guarantees
# ---------------------------------------------------------------------------

def test_extract_transcript_signals_noop_when_flag_off(monkeypatch):
    import app.engines.transcript_extraction as te

    monkeypatch.setattr(te, "TRANSCRIPTS_ENABLED", False)
    result = te.extract_transcript_signals("AAPL")
    assert result == {"ok": False, "symbol": "AAPL", "persisted": False, "reason": "flag_off"}


def test_run_transcript_refresh_noop_when_flag_off(monkeypatch):
    import app.engines.transcript_extraction as te

    monkeypatch.setattr(te, "TRANSCRIPTS_ENABLED", False)
    result = te.run_transcript_refresh()
    assert result == {"ok": True, "skipped": True, "reason": "flag_off"}


def test_run_transcript_refresh_noop_without_api_key(monkeypatch):
    """Flag on but no provider key → still skips cleanly."""
    import app.engines.transcript_extraction as te

    monkeypatch.setattr(te, "TRANSCRIPTS_ENABLED", True)
    monkeypatch.setenv("TRANSCRIPT_PROVIDER_ORDER", "fmp")
    monkeypatch.delenv("FMP_API_KEY", raising=False)
    monkeypatch.delenv("API_NINJAS_API_KEY", raising=False)
    import app.providers.fmp_transcripts as fmp_transcripts
    monkeypatch.setattr(fmp_transcripts.fmp, "_api_key", lambda: "")
    result = te.run_transcript_refresh()
    assert result == {"ok": True, "skipped": True, "reason": "no_transcript_provider"}


# ---------------------------------------------------------------------------
# Hash helper
# ---------------------------------------------------------------------------

def test_content_hash_stable_and_bounded():
    from app.engines.transcript_extraction import _content_hash

    h1 = _content_hash("hello world")
    h2 = _content_hash("hello world")
    h3 = _content_hash("different text")
    assert h1 == h2
    assert h1 != h3
    assert len(h1) == 32  # truncated sha256

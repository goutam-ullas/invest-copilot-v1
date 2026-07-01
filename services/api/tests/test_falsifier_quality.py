"""Tests for app.evals.falsifier_quality."""
from __future__ import annotations

import pytest

from app.evals.falsifier_quality import score_caveat, _extract_caveat_texts


# ── Score levels ──────────────────────────────────────────────────────────


def test_score_vague_zero():
    """No number, no direction, no time → 0."""
    assert score_caveat("Macroeconomic headwinds may pressure the thesis.") == 0


def test_score_directional_one():
    """Direction word but no specific threshold → 1."""
    assert score_caveat("Margins compress as competition increases") == 1


def test_score_threshold_two():
    """Direction + numeric threshold → 2."""
    assert score_caveat("Rev growth declines below 5% triggers a downgrade") >= 2


def test_score_full_three():
    """Direction + threshold + temporal/specific signal → 3."""
    s = score_caveat("Rev growth below 5% for 2 consecutive quarters indicates miss")
    assert s == 3


def test_real_aapl_caveat_scores_well():
    """Real production caveat should score 2 or 3."""
    s = score_caveat(
        "Forward P/E 31.7x sits ~6 turns above 5-year average ~26x — "
        "multiple-compression risk if AI narrative disappoints"
    )
    assert s >= 2


def test_real_tsla_caveat_scores_well():
    s = score_caveat(
        "Negative 3m (-7.6%) and 6m (-12.6%) price momentum signals active "
        "multiple compression; 12m +23% gain unwinding."
    )
    assert s >= 2


def test_empty_returns_zero():
    assert score_caveat("") == 0
    assert score_caveat("   ") == 0


def test_capped_at_three():
    """Even with multiple numbers + directions + temporals, cap at 3."""
    s = score_caveat(
        "Rev growth below 5% for 2 quarters; margins compress 200bps annually; "
        "P/E above 35x by Q3 2026"
    )
    assert s == 3


# ── Synthetic-caveat exclusion (grade authoring, not the fallback) ─────────


def test_extract_excludes_synthetic_caveats():
    """Server-synthesized caveats (adversarial_synthesis) are excluded and counted."""
    checklist = {
        "caveats": [
            {"description": "Rev growth below 5% for 2 quarters", "signal_source": "agent"},
            {"description": "Competition intensifies in data-center GPUs over time",
             "signal_source": "adversarial_synthesis"},
            {"description": "FCF margin drops below 22% by Q3 2026"},  # no source = authored
        ]
    }
    texts, excluded = _extract_caveat_texts(checklist)
    assert excluded == 1
    assert len(texts) == 2
    assert all("Competition intensifies" not in t for t in texts)


def test_extract_handles_all_synthetic():
    checklist = {"caveats": [
        {"description": "vague bear prose", "signal_source": "adversarial_synthesis"},
        {"description": "more vague prose", "signal_source": "adversarial_synthesis"},
    ]}
    texts, excluded = _extract_caveat_texts(checklist)
    assert texts == []
    assert excluded == 2


def test_extract_plain_string_caveats_kept():
    texts, excluded = _extract_caveat_texts({"caveats": ["P/E above 35x by Q3 2026"]})
    assert texts == ["P/E above 35x by Q3 2026"]
    assert excluded == 0

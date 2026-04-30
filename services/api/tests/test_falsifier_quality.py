"""Tests for app.evals.falsifier_quality."""
from __future__ import annotations

import pytest

from app.evals.falsifier_quality import score_caveat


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

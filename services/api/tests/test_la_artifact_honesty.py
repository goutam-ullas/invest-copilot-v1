"""Phase 1 of the LA remediation plan — the artifact must not misstate itself.

Covers F13 (a consensus beat rate labelled as management credibility), F10 (target
ranges built by sorting an incoherent scenario set, and NEUTRAL rows published with
large upside to their own target). Neither changes what the model concludes; both
stop the published artifact from claiming more than the data supports.
"""
from __future__ import annotations

import pytest

from app.engines import analyst_tools as at


# ---------------------------------------------------------------------------
# F10 — inverted triads
# ---------------------------------------------------------------------------

def _triad(bear, base, bull):
    return {
        "bear": {"implied_price": bear},
        "base": {"implied_price": base},
        "bull": {"implied_price": bull},
    }


def test_a_materially_inverted_triad_is_refused_not_sorted():
    """The core F10 fix. bear=$150 > bull=$80 is a broken scenario set; sorting it
    produced a tidy-looking $80/$110/$150 range and published it as a target."""
    out = at._canonical_triad("aggregate_dcf", _triad(150.0, 110.0, 80.0))
    assert out is None


def test_a_rounding_wobble_is_still_sorted():
    """Scenario prices are rounded and independently computed, so exact ordering is
    not guaranteed even for a sound triad. A sub-1% wobble is arithmetic, not
    incoherence — refusing it would drop good rows."""
    out = at._canonical_triad("aggregate_dcf", _triad(100.05, 100.0, 120.0))
    assert out is not None
    assert out["target_low"] == 100.0 and out["target_high"] == 120.0


def test_an_ordered_triad_is_unchanged():
    out = at._canonical_triad("aggregate_dcf", _triad(80.0, 110.0, 150.0))
    assert out == {"target_low": 80.0, "target_base": 110.0,
                   "target_high": 150.0, "source": "aggregate_dcf"}


def test_malformed_triads_return_none_rather_than_raising():
    assert at._canonical_triad("x", {}) is None
    assert at._canonical_triad("x", _triad(None, 1.0, 2.0)) is None
    assert at._canonical_triad("x", _triad(-1.0, 1.0, 2.0)) is None


# ---------------------------------------------------------------------------
# The divergence guard — pinning what it ACTUALLY does
# ---------------------------------------------------------------------------

def test_the_divergence_guard_is_not_blind_when_expected_price_is_absent():
    """Recorded so the next reader does not repeat my mis-diagnosis. I assumed the
    guard went blind on rows with no expected_price (the ENOV/ENVX/SE/SPCX shape).
    It does not: _prob_weighted_expected_price already falls back to target_base.
    The reason those rows published incoherent is that the guard is ADVISORY by
    design — it annotates and never flips the view."""
    d = at._compute_view_target_divergence({"view": "NEUTRAL", "target_base": 198.0}, 100.0)
    assert d is not None, "guard sees the row via the target_base fallback"
    assert d["expected_return_pct"] == pytest.approx(0.98, abs=0.01)
    assert "the view is not changed" in d["reason"]


def test_a_coherent_neutral_row_is_not_flagged():
    assert at._compute_view_target_divergence(
        {"view": "NEUTRAL", "target_base": 103.0}, 100.0) is None


def test_a_positive_view_with_deep_downside_is_flagged():
    d = at._compute_view_target_divergence(
        {"view": "POSITIVE", "target_base": 50.0}, 100.0)
    assert d is not None and d["direction"] == "downside"


def test_divergence_guard_never_raises_on_junk():
    for price in (None, 0, -5, "x"):
        assert at._compute_view_target_divergence({"view": "NEUTRAL"}, price) is None
    assert at._compute_view_target_divergence({}, 100.0) is None


# ---------------------------------------------------------------------------
# F13 — the guidance category error
# ---------------------------------------------------------------------------

def test_the_block_declares_what_it_actually_compares():
    """`earnings_actuals.estimated_eps` is the ANALYST CONSENSUS estimate, written
    by consensus_engine — not company guidance. The key names say "guidance
    credibility", so the payload has to state the real comparison or a consumer
    will keep inferring management provenance from it."""
    from app.engines import quant_briefing as qb
    import inspect
    src = inspect.getsource(qb.get_guidance_track_record)
    assert '"measures": "actual_eps_vs_analyst_consensus_estimate"' in src
    assert '"not_measured": "management_guidance_vs_delivery"' in src


def test_the_prompt_no_longer_claims_management_provenance():
    """The reasoning distortion was the prompt, not the numbers: a chronic
    sandbagger who guides low and beats every quarter scored as a maximally
    CREDIBLE guider, and the model was told to widen its response accordingly."""
    from app.engines import lead_analyst as la
    import inspect
    src = inspect.getsource(la)
    assert "MANAGEMENT GUIDANCE TRACK RECORD" not in src
    assert "CONSENSUS BEAT RATE" in src
    # and it must warn about the sandbagger reading rather than just relabel
    assert "conservative guidance" in src


def test_the_prompt_does_not_tell_the_model_to_widen_on_beat_rate():
    from app.engines import lead_analyst as la
    import inspect
    src = inspect.getsource(la)
    assert "credible guiders deserve a wider response" not in src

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


# ---------------------------------------------------------------------------
# F9 — undated targets
# ---------------------------------------------------------------------------

def _m(name, weight):
    return {"method": name, "price": 100.0, "weight": weight, "contribution": 0.0}


def test_the_default_blend_is_reported_as_mixed_horizon():
    """The core F9 finding, made checkable. The shipped default weights blend a DCF
    present value (30%) with ~12-month forward prices (55%) and a peer leg whose
    horizon is undefined (15%). That number was published to the cent with no date,
    had a +-10% band applied to pick the view, and sat next to a ~50-day
    time_to_catalyst."""
    h = at.summarize_blend_horizon([
        _m("dcf", 0.30), _m("forward_pe", 0.25),
        _m("consensus_pt", 0.30), _m("peer", 0.15),
    ])
    assert h["mixed"] is True
    assert h["horizon_months"] is None, "a mixed blend must not claim a single date"
    assert h["composition_by_months"]["0"] == pytest.approx(0.30)
    assert h["composition_by_months"]["12"] == pytest.approx(0.55)
    assert h["unknown_horizon_weight"] == pytest.approx(0.15)


def test_a_single_horizon_blend_reports_that_horizon():
    """When the DCF leg is gated out — the documented method_limits=[{dcf}] case —
    the remaining legs genuinely agree, and the target IS a 12-month price."""
    h = at.summarize_blend_horizon([_m("forward_pe", 0.25), _m("consensus_pt", 0.30)])
    assert h["mixed"] is False
    assert h["horizon_months"] == 12


def test_a_pure_dcf_blend_is_a_present_value_not_a_forward_price():
    h = at.summarize_blend_horizon([_m("dcf", 1.0)])
    assert h["mixed"] is False and h["horizon_months"] == 0


def test_an_unknown_horizon_leg_alone_never_claims_a_date():
    h = at.summarize_blend_horizon([_m("peer", 1.0)])
    assert h["horizon_months"] is None and h["mixed"] is True
    assert h["unknown_horizon_weight"] == pytest.approx(1.0)


def test_horizon_summary_is_safe_on_empty_and_zero_weight_input():
    for arg in ([], None, [_m("dcf", 0.0)]):
        h = at.summarize_blend_horizon(arg)
        assert h["horizon_months"] is None and h["mixed"] is False


def test_every_horizon_path_returns_the_same_shape():
    """One contract, whichever branch produced it. The zero-weight early return
    used to emit `composition` while every other path emits
    `composition_by_months`, so a consumer reading the documented field got None
    on exactly the case it was least likely to have handled. Asserted across ALL
    THREE producers because the earlier check only compared the two populated
    ones and the odd branch out went unnoticed."""
    populated = at.summarize_blend_horizon([_m("dcf", 1.0)])
    empty = at.summarize_blend_horizon([])
    pure_pv = at._pure_present_value_horizon("aggregate_dcf")
    assert set(empty) == set(populated) == set(pure_pv)
    assert empty["composition_by_months"] == {}
    assert empty["unknown_horizon_weight"] == 0.0


def test_the_blend_attaches_its_horizon_without_moving_the_price():
    """Additive: F9 records what was already happening, it does not reprice."""
    r = at._blend_scenario_valuations(
        {"dcf": 100.0, "forward_pe": 120.0, "consensus_pt": 130.0, "peer": 110.0})
    assert r["blended_price"] == pytest.approx(115.5, abs=0.01)
    assert r["horizon"]["mixed"] is True


def test_every_weighted_method_has_a_declared_horizon():
    """A method that can carry weight but has no horizon entry would silently land
    in `unknown` and dilute the signal this field exists to give."""
    for name, w in at._DEFAULT_METHOD_WEIGHTS.items():
        if w > 0:
            assert name in at.METHOD_HORIZON_MONTHS, f"{name} has weight but no horizon"


# ---------------------------------------------------------------------------
# F15 — the freshness numbers are different ON PURPOSE
# ---------------------------------------------------------------------------

def test_the_display_flag_and_the_read_gate_are_documented_as_distinct():
    """These were recorded as 'drift' to be reconciled. They are not: 30 days is a
    real SQL read gate, 7 days is a display flag, and a row can legitimately be
    servable while flagged old. What was wrong was the comment claiming they were
    one window — which invited a 'make them agree' change that would have silently
    widened or narrowed one of them."""
    from app.engines import reasoning_artifact as ra
    from app.core.config import settings
    import inspect
    assert ra.FRESHNESS_DAYS == 7
    assert settings.LEAD_ANALYST_OPPORTUNITY_LOOKBACK_DAYS >= ra.FRESHNESS_DAYS

    src = inspect.getsource(ra)
    # Assert on a single token, not on wrapped prose: the comment must NAME the
    # read-gate setting so the two windows are visibly different things. (Matching
    # sentences here is brittle — the correction quotes the old wrong claim, and
    # comment text wraps across `# ` line prefixes.)
    assert "LEAD_ANALYST_OPPORTUNITY_LOOKBACK_DAYS" in src, (
        "the display flag must point at the read gate it is NOT")
    # And the module must still apply no freshness SQL of its own.
    assert "interval" not in src.lower()


def test_every_canonical_target_source_states_a_horizon():
    """F9 completeness. The blended path got a horizon first; segment_weighted and
    aggregate_dcf did not, and a MISSING horizon is indistinguishable from an
    undated target — the exact ambiguity F9 exists to remove. Both are DCF all the
    way down, so unlike the blend they can state one."""
    for src in ("segment_weighted", "aggregate_dcf"):
        h = at._pure_present_value_horizon(src)
        assert h["horizon_months"] == 0 and h["mixed"] is False
        assert h["composition_by_months"] == {"0": 1.0}
        # same contract as the blended path, so consumers read one shape
        blended = at.summarize_blend_horizon([_m("dcf", 1.0)])
        assert set(h) == set(blended)


def test_f10_second_half_is_still_open_by_design():
    """Guards the RECORD, not the code. The Phase 1 commit message reads as if F10
    is closed; only the inverted-triad half is. A NEUTRAL row with large upside to
    its own target still publishes, because the divergence guard is advisory BY
    DESIGN — it annotates and never flips a view the reconciler derived
    server-side. Whether such a row should publish at all is a product decision,
    and the divergence-flag rate should be measured first (same reasoning as F5).

    If someone later makes the guard binding, this test should fail and be
    deleted deliberately — not silently."""
    d = at._compute_view_target_divergence({"view": "NEUTRAL", "target_base": 198.0}, 100.0)
    assert d is not None, "the tension is detected"
    assert "the view is not changed" in d["reason"], "and deliberately not acted on"

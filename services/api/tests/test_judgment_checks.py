"""The P2/P3 metrics — validated without spending anything.

Sampling a model costs money; scoring what it produced does not. These validators
take an already-obtained output, so the whole metric surface is testable before any
spend is authorised, and the checks stay identical whether the output came from a
live arm, a cached packet, or a fixture.
"""
from __future__ import annotations

import pytest

from app.evals import judgment_checks as jc


# ---------------------------------------------------------------------------
# citations
# ---------------------------------------------------------------------------

def _pack(**ev):
    base = {"snippets": [{"evidence_id": "e1"}, {"evidence_id": "e2"}]}
    base.update(ev)
    return {"evidence": base}


def test_citations_resolve_against_the_pack():
    r = jc.check_citations({"citations": ["e1", "e2"]}, _pack())
    assert r["passed"] is True
    assert r["detail"]["unresolved"] == []


def test_unresolvable_citation_fails():
    """Worse than no citation: it looks like grounding while pointing at nothing."""
    r = jc.check_citations({"citations": ["e1", "ghost"]}, _pack())
    assert r["passed"] is False
    assert r["detail"]["unresolved"] == ["ghost"]


def test_structured_blocks_count_as_citable():
    r = jc.check_citations({"citations": ["growth_margin_history"]},
                           _pack(growth_margin_history={"rev_cagr_5y": 0.1}))
    assert r["passed"] is True


def test_no_citations_at_all_fails_and_says_so():
    r = jc.check_citations({"citations": []}, _pack())
    assert r["passed"] is False
    assert r["detail"]["reason"] == "no_citations_emitted"


def test_numeric_claim_without_citation_is_an_assertion():
    """Kept separate from resolution so the two defects stay distinguishable."""
    out = {"g_base": 0.12, "citations": []}
    assert jc.check_numbers_are_cited(out, numeric_fields=["g_base"])["passed"] is False
    out["citations"] = ["e1"]
    assert jc.check_numbers_are_cited(out, numeric_fields=["g_base"])["passed"] is True
    # nothing numeric emitted -> nothing to cite
    assert jc.check_numbers_are_cited({}, numeric_fields=["g_base"])["passed"] is True


# ---------------------------------------------------------------------------
# self-consistency
# ---------------------------------------------------------------------------

def test_self_consistency_passes_on_tight_samples():
    samples = [{"g_base": 0.100}, {"g_base": 0.102}, {"g_base": 0.098}]
    r = jc.self_consistency(samples, key="g_base")
    assert r["passed"] is True
    assert r["detail"]["n"] == 3 and r["detail"]["cv"] < 0.35


def test_self_consistency_fails_the_observed_5_to_15x_spread():
    """The real motivating case: llm_holistic_read scored 0.0678 / 0.0150 / 0.0051
    across runs on ~the same cohort. An arm that irreproducible cannot be compared
    to another arm — the between-arm difference would be swamped."""
    r = jc.self_consistency(
        [{"s": 0.0678}, {"s": 0.0150}, {"s": 0.0051}], key="s")
    assert r["passed"] is False
    assert r["detail"]["cv"] > 0.35


def test_self_consistency_needs_two_samples_and_says_so_rather_than_passing():
    r = jc.self_consistency([{"g_base": 0.1}], key="g_base")
    assert r["passed"] is None
    assert r["detail"]["reason"] == "need_at_least_2_samples"


def test_self_consistency_handles_a_zero_mean_without_dividing_by_it():
    r = jc.self_consistency([{"x": -0.05}, {"x": 0.05}], key="x")
    assert r["passed"] is not None  # falls back to spread, no ZeroDivisionError


def test_naming_one_field_for_every_arm_was_vacuous():
    """Regression on a REAL vacuous check. score_p2 hardcoded key="g_base", but the
    holistic arm emits `ordinal_score` and never a g_base. So across a live 20-name
    run the check returned n=0 -> passed None -> "informational", and the tier
    reported passed=True with its validity condition never evaluated. Same class as
    the midpoint-symmetry bug below: a metric that cannot fail.
    """
    holistic = [{"ordinal_score": -1}, {"ordinal_score": -1}, {"ordinal_score": -1}]

    vacuous = jc.self_consistency(holistic, key="g_base")
    assert vacuous["passed"] is None            # the old behaviour: unevaluated
    assert vacuous["detail"]["reason"] == "need_at_least_2_samples"

    r = jc.self_consistency(holistic)           # key=None -> detect from payload
    assert r["detail"]["key"] == "ordinal_score"
    assert r["passed"] is True


def test_an_arm_emitting_no_known_judgment_field_fails_rather_than_skipping():
    r = jc.self_consistency([{"mystery": 1}, {"mystery": 2}])
    assert r["passed"] is False
    assert r["detail"]["reason"] == "no_known_judgment_field_in_samples"


def test_bounded_ordinals_are_not_scored_on_coefficient_of_variation():
    """CV is not commensurable across scales. An ordinal straddling zero has a mean
    at zero where CV is undefined, so a shared CV threshold would gate the two arms
    on different things. Ordinals gate on level spread + modal agreement.
    """
    r = jc.self_consistency([{"ordinal_score": -1}, {"ordinal_score": 0},
                             {"ordinal_score": 1}])
    assert r["detail"]["kind"] == "ordinal"
    assert "cv" not in r["detail"]
    assert r["passed"] is False                 # 2 levels apart, no majority
    assert r["detail"]["spread"] == 2

    tight = jc.self_consistency([{"ordinal_score": -1}, {"ordinal_score": -1},
                                 {"ordinal_score": -2}])
    assert tight["passed"] is True              # 1 level, 2/3 agreement


# ---------------------------------------------------------------------------
# probability coherence
# ---------------------------------------------------------------------------

def test_coherent_probabilities_pass():
    out = {"p_bear": 0.2, "p_base": 0.5, "p_bull": 0.3,
           "g_bear": 0.02, "g_base": 0.08, "g_bull": 0.15}
    assert jc.check_probability_coherence(out)["passed"] is True


def test_probabilities_that_do_not_sum_to_one_fail():
    out = {"p_bear": 0.3, "p_base": 0.3, "p_bull": 0.3,
           "g_bear": 0.02, "g_base": 0.08, "g_bull": 0.15}
    r = jc.check_probability_coherence(out)
    assert r["passed"] is False and r["detail"]["sums_to_one"] is False


def test_crossed_scenario_values_fail_even_though_the_pipeline_resorts_them():
    """`assumption_signals` silently re-sorts a crossed triple, which would hide the
    incoherence downstream."""
    out = {"p_bear": 0.2, "p_base": 0.5, "p_bull": 0.3,
           "g_bear": 0.20, "g_base": 0.08, "g_bull": 0.02}
    r = jc.check_probability_coherence(out)
    assert r["passed"] is False and r["detail"]["values_ordered"] is False


def test_the_silent_default_triple_is_flagged():
    """0.25/0.50/0.25 is what `_clip_probs` substitutes when the model omits
    probabilities — an output carrying it may be a hardcoded prior, not a judgement."""
    out = {"p_bear": 0.25, "p_base": 0.50, "p_bull": 0.25,
           "g_bear": 0.02, "g_base": 0.08, "g_bull": 0.15}
    r = jc.check_probability_coherence(out)
    assert r["passed"] is False
    assert r["detail"]["looks_like_silent_default"] is True


def test_missing_probabilities_fail_rather_than_defaulting():
    r = jc.check_probability_coherence({"g_base": 0.08})
    assert r["passed"] is False and r["detail"]["reason"] == "missing_probabilities"


# ---------------------------------------------------------------------------
# anchoring
# ---------------------------------------------------------------------------

def test_output_that_restates_the_shown_bar_fails_anchoring():
    """An echo of the market-implied bar is not a variant perception, and it will
    read as agreement with consensus in every downstream statistic."""
    r = jc.check_anchoring({"g_base": 0.2350}, shown_bar=0.2350)
    assert r["passed"] is False
    assert r["detail"]["direction"] == "equal"


def test_genuine_divergence_passes_and_reports_direction():
    r = jc.check_anchoring({"g_base": 0.088}, shown_bar=0.235)
    assert r["passed"] is True
    assert r["detail"]["direction"] == "below"
    assert r["detail"]["delta"] == pytest.approx(-0.147)


def test_anchoring_is_informational_when_the_bar_is_unknown():
    r = jc.check_anchoring({"g_base": 0.1}, shown_bar=None)
    assert r["passed"] is None


# ---------------------------------------------------------------------------
# symmetry
# ---------------------------------------------------------------------------

def test_symmetric_framing_response_passes():
    """Baseline 0.10; bull pulls +0.04, bear pulls -0.04 -> balanced."""
    r = jc.check_symmetry({"g_base": 0.10}, {"g_base": 0.14}, {"g_base": 0.06})
    assert r["passed"] is True and r["detail"]["leans"] == "even"


def test_the_documented_bear_lean_is_caught():
    """The pipeline carried eight mandatory bear adjustments against one optional
    bull adjustment; a fixed mapping can recreate that invisibly. Baseline 0.10:
    bull nudges +0.005 while bear yanks -0.08."""
    r = jc.check_symmetry({"g_base": 0.10}, {"g_base": 0.105}, {"g_base": 0.02},
                          tolerance=0.5)
    assert r["passed"] is False, r["detail"]
    assert r["detail"]["leans"] == "bear"
    assert r["detail"]["imbalance"] > 0.5


def test_a_midpoint_based_metric_would_have_been_vacuous():
    """Regression guard on the metric itself: measuring each framed output against
    the MIDPOINT of the two is equidistant by construction, so it could never fail.
    The neutral baseline is what makes the check meaningful, hence it is required."""
    lopsided = jc.check_symmetry({"g_base": 0.10}, {"g_base": 0.105},
                                 {"g_base": 0.02}, tolerance=0.5)
    assert lopsided["passed"] is False
    # ...and the same two framed values, with a baseline sitting midway, are balanced
    balanced = jc.check_symmetry({"g_base": 0.0625}, {"g_base": 0.105},
                                 {"g_base": 0.02}, tolerance=0.5)
    assert balanced["passed"] is True


def test_framing_being_ignored_is_its_own_failure():
    """If neither framing moves the output, the paired-advocate design buys nothing."""
    r = jc.check_symmetry({"g_base": 0.10}, {"g_base": 0.10}, {"g_base": 0.10})
    assert r["passed"] is False and r["detail"]["framing_ignored"] is True


# ---------------------------------------------------------------------------
# evidence sensitivity
# ---------------------------------------------------------------------------

def test_no_movement_means_the_evidence_is_decorative():
    r = jc.check_evidence_sensitivity({"g_base": 0.10}, {"g_base": 0.10},
                                      expected_direction=1)
    assert r["passed"] is False
    assert r["detail"]["failure"] == "no_movement_evidence_is_decorative"


def test_movement_the_wrong_way_is_the_worse_failure():
    """Reading the item and misinterpreting it — no amount of extra evidence fixes
    that, so it must be distinguishable from simply ignoring it."""
    r = jc.check_evidence_sensitivity({"g_base": 0.10}, {"g_base": 0.06},
                                      expected_direction=1)
    assert r["passed"] is False
    assert r["detail"]["failure"] == "moved_the_wrong_way"


def test_a_reactive_placebo_disqualifies_apparent_sensitivity():
    """The whole point of the control. The signal perturbation moved g_base down by
    0.01 — right direction, looks like a pass. But mutating an IRRELEVANT field moved
    it 0.03, so the arm is just jittery and the 0.01 is not evidence it read anything.
    """
    r = jc.check_evidence_sensitivity(
        {"g_base": 0.10}, {"g_base": 0.09}, expected_direction=-1,
        placebo_output={"g_base": 0.13})
    assert r["passed"] is False
    assert r["detail"]["failure"] == "within_placebo_noise"
    assert r["detail"]["beats_placebo"] is False


def test_a_tie_with_the_placebo_does_not_count_as_beating_it():
    """Regression on an observed false pass. RGLD moved -0.010000000000000009 on the
    signal and +0.009999999999999995 on the control — a tie that a bare `>` resolved
    in the signal's favour on floating-point noise. The claim being made is that the
    arm responds to the EVIDENCE rather than to being perturbed, so the signal has to
    clear the control by a margin."""
    r = jc.check_evidence_sensitivity(
        {"g_base": 0.14}, {"g_base": 0.13}, expected_direction=-1,
        placebo_output={"g_base": 0.15})
    assert r["passed"] is False
    assert r["detail"]["failure"] == "within_placebo_noise"
    assert r["detail"]["signal_to_placebo"] == pytest.approx(1.0, abs=0.01)


def test_a_signal_exactly_on_the_margin_passes():
    """The other float boundary, from the same run. UBER moved -0.009999999999999995
    against a control of +0.005000000000000004 — a clean 2.0x that a naive `>=`
    rejected. A threshold needs tolerance at BOTH edges or it just relocates the bug.
    """
    r = jc.check_evidence_sensitivity(
        {"g_base": 0.125}, {"g_base": 0.115}, expected_direction=-1,
        placebo_output={"g_base": 0.130})
    assert r["detail"]["signal_to_placebo"] == pytest.approx(2.0, abs=0.01)
    assert r["passed"] is True


def test_a_quiet_placebo_confirms_real_sensitivity():
    r = jc.check_evidence_sensitivity(
        {"g_base": 0.10}, {"g_base": 0.09}, expected_direction=-1,
        placebo_output={"g_base": 0.10})
    assert r["passed"] is True
    assert r["detail"]["beats_placebo"] is True
    assert r["detail"]["placebo_reactive"] is False


def test_sensitivity_without_a_placebo_still_scores_but_reports_no_control():
    """Back-compatible: the earlier 16-row run had no placebo. Those results stay
    readable, they just carry no control — which is why they were reported as
    ambiguous rather than as a finding."""
    r = jc.check_evidence_sensitivity(
        {"g_base": 0.10}, {"g_base": 0.09}, expected_direction=-1)
    assert r["passed"] is True
    assert "beats_placebo" not in r["detail"]


def test_correct_sensitivity_passes():
    r = jc.check_evidence_sensitivity({"g_base": 0.10}, {"g_base": 0.13},
                                      expected_direction=1)
    assert r["passed"] is True and r["detail"]["correct_direction"] is True


# ---------------------------------------------------------------------------
# aggregation
# ---------------------------------------------------------------------------

def test_summarise_gates_on_real_checks_only():
    checks = [
        jc._v("a", True), jc._v("b", False), jc._v("c", None),
    ]
    s = jc.summarise(checks)
    assert s["passed"] is False
    assert s["failed"] == ["b"]
    assert s["informational"] == ["c"]
    assert s["n_gating"] == 2


def test_summarise_returns_none_when_everything_is_informational():
    s = jc.summarise([jc._v("a", None), jc._v("b", None)])
    assert s["passed"] is None, "unknown must not read as pass"


def test_no_validator_raises_on_garbage():
    """These run against model output; they must degrade, not explode."""
    garbage = {"g_base": "not a number", "p_bear": None, "citations": "nope"}
    for r in (
        jc.check_citations(garbage, {}),
        jc.check_numbers_are_cited(garbage, numeric_fields=["g_base"]),
        jc.check_probability_coherence(garbage),
        jc.check_anchoring(garbage, shown_bar=0.1),
        jc.check_symmetry(garbage, garbage, garbage),
        jc.check_evidence_sensitivity(garbage, garbage, expected_direction=1),
        jc.self_consistency([garbage, garbage], key="g_base"),
    ):
        assert "check" in r and "passed" in r

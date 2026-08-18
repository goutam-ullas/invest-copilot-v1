from __future__ import annotations

import copy
import json
import random
from fractions import Fraction

import pytest

from app.fund_policy import transition_aware_allocation_t0 as t0
from app.fund_policy import v6_frontier_decision_kit as frontier


pytestmark = pytest.mark.unit


def _contract():
    return json.loads(t0.DEFAULT_PATH.read_text(encoding="ascii"))


def test_checked_in_t0_contract_is_valid_and_has_no_capital_authority():
    assert t0.load_and_validate() == {
        "valid": True,
        "state_count": 4,
        "claim_count": 4,
        "feature_candidate_count": 11,
        "frontier_point_count": 7,
        "historical_outcome_access": False,
        "allocation": False,
        "trades": False,
    }


@pytest.mark.parametrize(
    "mutation,match",
    [
        (lambda c: c["state_contract"]["state_order"].reverse(), "state partition"),
        (lambda c: c["state_contract"].update(mece=False), "MECE"),
        (lambda c: c["transition_contract"].update(hazard_horizon_observation_months=12), "transition horizon"),
        (lambda c: c["transition_contract"].update(fixed_resolution_cutoff="month_9"), "transition resolution"),
        (lambda c: c["transition_contract"].update(training_eligibility="all_prior_origins"), "training chronology"),
        (lambda c: c["transition_contract"].update(overlapping_d6_narratives_are_state_partition=True), "D6 narratives"),
        (lambda c: c["claims"].pop(), "claim family"),
        (lambda c: c["feature_admission"].update(selection_may_use_outcomes=True), "outcome-selected"),
        (lambda c: c["feature_admission"].update(final_vintage_substitution_permitted=True), "final-vintage"),
        (lambda c: c["feature_admission"].update(missing_data_rule="median_impute"), "missing-data"),
        (lambda c: c["model_contract"].update(hyperparameter_search_permitted=True), "hyperparameter"),
        (lambda c: c["model_contract"].update(llm_probability_setting_permitted=True), "LLM"),
        (lambda c: c["model_contract"].update(solver="provider_default"), "solver"),
        (lambda c: c["portfolio_mapping"].update(maximum_total_absolute_deviation=0.20), "overlay deviation"),
        (lambda c: c["portfolio_mapping"]["state_tilts"]["growth_rising__inflation_falling"].__setitem__(0, 0.13), "fully funded"),
        (lambda c: c["portfolio_mapping"]["state_tilts"]["growth_rising__inflation_falling"].__setitem__(slice(0, 2), [0.02, 0.03]), "frozen state tilt"),
        (lambda c: c["portfolio_mapping"].update(expected_destination_probability="invalid_vector_addition"), "expected-destination propagation"),
        (lambda c: c["portfolio_mapping"].update(feasibility_projection="clip_negative_weights"), "feasibility projection"),
        (lambda c: c["portfolio_mapping"].update(monthly_step_projection="clip_each_sleeve_independently"), "monthly step projection"),
        (lambda c: c["inference_and_power"].update(overlapping_months_may_be_reported_as_independent=True), "overlapping"),
        (lambda c: c["inference_and_power"].update(portfolio_family_gate="none"), "portfolio gate"),
        (lambda c: c["stop_rules"].update(parameter_or_feature_rescue=True), "rescue"),
        (lambda c: c["authority"].update(historical_outcome_access=True), "authority"),
        (lambda c: c["authority"].update(allocation=True), "authority"),
        (lambda c: c["authority"].update(trades=True), "authority"),
        (lambda c: c["issuance_contract"].update(missed_issue="BACKFILL"), "canonical T0 contract"),
        (lambda c: c["issuance_contract"].update(later_published_information_permitted=True), "later information"),
        (lambda c: c["feature_admission"]["ordered_candidates"].append({"feature_id": "future_return", "source_ids": ["SPY"], "transform": "next_6_month_return"}), "feature registry"),
        (lambda c: c["model_contract"].update(probability_floor=0.25), "canonical T0 contract"),
        (lambda c: c["portfolio_mapping"].update(raw_overlay="candidate_tilt_only"), "canonical T0 contract"),
        (lambda c: c["portfolio_mapping"].update(minimum_same_direction_issuances=0), "canonical T0 contract"),
        (lambda c: c["portfolio_mapping"].update(costs_required=[]), "deducted costs"),
        (lambda c: c["portfolio_mapping"].update(costs_required=["spread", "provisional_tax"]), "deducted costs"),
        (lambda c: c["portfolio_mapping"].update(volatility_comparison="signed_target_minus_anchor"), "volatility comparison"),
        (lambda c: c["portfolio_mapping"]["static_recurrence_binding"].update(sha256="0" * 64), "static recurrence binding"),
        (lambda c: c["model_contract"].update(minimum_successor_training_rows=0), "successor estimability"),
        (lambda c: c["inference_and_power"].update(bootstrap_interval="studentized"), "bootstrap interval"),
        (lambda c: c["inference_and_power"].update(portfolio_Holm_decision="seven_unadjusted_tests"), "Holm decision"),
        (lambda c: c["stop_rules"].update(historical_primary_claim_failure="retry"), "canonical T0 contract"),
    ],
)
def test_material_contract_mutations_fail_closed(mutation, match):
    contract = copy.deepcopy(_contract())
    mutation(contract)
    with pytest.raises(ValueError, match=match):
        t0.validate_contract(contract)


def test_each_state_tilt_is_fully_funded_and_within_five_percent_two_way_budget():
    mapping = _contract()["portfolio_mapping"]
    for tilt in mapping["state_tilts"].values():
        assert sum(tilt) == pytest.approx(0.0, abs=1e-12)
        assert sum(value for value in tilt if value > 0) <= 0.05 + 1e-12
        assert sum(abs(value) for value in tilt) <= 0.10 + 1e-12


def test_identical_candidate_and_climatology_probabilities_produce_no_overlay():
    state_tilts = list(_contract()["portfolio_mapping"]["state_tilts"].values())
    probability = [0.20, 0.30, 0.10, 0.40]
    candidate = [sum(probability[state] * state_tilts[state][sleeve] for state in range(4)) for sleeve in range(6)]
    climatology = [sum(probability[state] * state_tilts[state][sleeve] for state in range(4)) for sleeve in range(6)]
    overlay = [0.5 * (value - null) for value, null in zip(candidate, climatology, strict=True)]
    assert overlay == pytest.approx([0.0] * 6)


def _anchors():
    return {
        point: tuple(float(Fraction(value)) for value in weights)
        for point, weights in frontier.RATIONAL_WEIGHT_STRINGS.items()
    }


def test_projection_keeps_every_anchor_state_pair_long_only_and_fully_funded():
    tilts = _contract()["portfolio_mapping"]["state_tilts"]
    for anchor in _anchors().values():
        for candidate in tilts.values():
            for null in tilts.values():
                raw = [0.5 * (left - right) for left, right in zip(candidate, null, strict=True)]
                target = t0.project_overlay_target(anchor, raw)
                assert sum(target) == pytest.approx(1.0, abs=1e-12)
                assert min(target) >= -1e-12
                assert sum(abs(value - base) for value, base in zip(target, anchor, strict=True)) <= 0.10 + 1e-12


def test_monthly_step_preserves_funding_long_only_and_two_point_cap_at_r16():
    anchor = _anchors()["R16"]
    raw = (-0.04, 0.01, -0.01, 0.02, -0.01, 0.03)
    target = t0.project_overlay_target(anchor, raw)
    updated = t0.apply_monthly_step(anchor, target)

    assert sum(updated) == pytest.approx(1.0, abs=1e-12)
    assert min(updated) >= -1e-12
    assert max(abs(value - base) for value, base in zip(updated, anchor, strict=True)) <= 0.02 + 1e-12


@pytest.mark.parametrize("point_id", ["R14", "R16"])
def test_repeated_edge_steps_remain_feasible_and_converge(point_id):
    anchor = _anchors()[point_id]
    raw = (-0.04, 0.01, -0.01, 0.02, -0.01, 0.03)
    target = t0.project_overlay_target(anchor, raw)
    current = anchor

    for _ in range(12):
        previous = current
        current = t0.apply_monthly_step(current, target)
        assert sum(current) == pytest.approx(1.0, abs=1e-12)
        assert min(current) >= -1e-12
        assert max(abs(value - base) for value, base in zip(current, previous, strict=True)) <= 0.02 + 1e-12
        assert sum(abs(value - base) for value, base in zip(current, anchor, strict=True)) <= 0.10 + 1e-12

    assert current == pytest.approx(target, abs=1e-12)


def test_randomized_projection_and_step_invariants():
    rng = random.Random(20260816)
    for _ in range(250):
        raw_anchor = [rng.random() for _ in range(6)]
        anchor = tuple(value / sum(raw_anchor) for value in raw_anchor)
        raw = [rng.uniform(-0.10, 0.10) for _ in range(5)]
        raw.append(-sum(raw))
        target = t0.project_overlay_target(anchor, raw)
        updated = t0.apply_monthly_step(anchor, target)
        assert sum(target) == pytest.approx(1.0, abs=1e-12)
        assert sum(updated) == pytest.approx(1.0, abs=1e-12)
        assert min(target) >= -1e-12
        assert min(updated) >= -1e-12
        assert sum(abs(value - base) for value, base in zip(target, anchor, strict=True)) <= 0.10 + 1e-12
        assert max(abs(value - base) for value, base in zip(updated, anchor, strict=True)) <= 0.02 + 1e-12


@pytest.mark.parametrize(
    "call,match",
    [
        (lambda: t0.project_overlay_target([0.5, 0.5], [0.0, 0.0]), "overlay width"),
        (lambda: t0.project_overlay_target([0.2] * 6, [0.0] * 6), "fully funded"),
        (lambda: t0.project_overlay_target([1 / 6] * 6, [0.1] * 6), "sum to zero"),
        (lambda: t0.project_overlay_target([1 / 6] * 6, [0.0] * 6, maximum_l1=-0.1), "maximum L1"),
        (lambda: t0.project_overlay_target([1 / 6] * 6, [0.0] * 6, maximum_l1=float("nan")), "maximum L1"),
        (lambda: t0.project_overlay_target([1 / 6] * 6, [0.0] * 6, maximum_l1=float("inf")), "maximum L1"),
        (lambda: t0.apply_monthly_step([0.2] * 6, [1 / 6] * 6), "fully funded"),
        (lambda: t0.apply_monthly_step([1 / 6] * 6, [-0.1, 0.3, 0.2, 0.2, 0.2, 0.2]), "long only"),
        (lambda: t0.apply_monthly_step([1 / 6] * 6, [1 / 6] * 6, sleeve_cap=-0.1), "sleeve cap"),
        (lambda: t0.apply_monthly_step([1 / 6] * 6, [1 / 6] * 6, sleeve_cap=float("nan")), "sleeve cap"),
        (lambda: t0.apply_monthly_step([1 / 6] * 6, [1 / 6] * 6, sleeve_cap=float("inf")), "sleeve cap"),
    ],
)
def test_projection_rejects_malformed_inputs(call, match):
    with pytest.raises(ValueError, match=match):
        call()

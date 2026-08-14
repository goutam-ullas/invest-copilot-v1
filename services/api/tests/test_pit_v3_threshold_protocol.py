import copy
import json
import math

import pytest

from app.fund_policy import pit_v3_threshold_protocol as protocol
from app.fund_policy.pit_v3_threshold_protocol import (
    DEFAULT_PATH,
    HYPOTHESES,
    LOSS_BUDGETS,
    assess_loss_budget,
    exact_binomial_upper_tail,
    exact_power_floor,
    holm_bonferroni,
    load_and_validate_pit_v3_threshold_protocol,
    validate_pit_v3_threshold_protocol,
)


def _payload():
    return json.loads(DEFAULT_PATH.read_text(encoding="utf-8"))


def _semantic_mutation(monkeypatch, mutate, message):
    payload = copy.deepcopy(_payload())
    mutate(payload)
    monkeypatch.setattr(protocol, "CANONICAL_SHA256", protocol.canonical_hash(payload))
    with pytest.raises(ValueError, match=message):
        validate_pit_v3_threshold_protocol(payload)


def test_repository_protocol_validates_without_outcome_access():
    assert load_and_validate_pit_v3_threshold_protocol() == {
        "valid": True,
        "status": "candidate_pending_review_and_owner_acceptance",
        "minimum_effective_clusters_per_hypothesis": 58,
        "minimum_aggregate_effective_clusters": 232,
        "hypotheses": 4,
        "loss_dimensions": 6,
        "outcome_access_authorized": False,
        "trades_authorized": False,
    }


def test_rejects_any_unfrozen_content_mutation():
    payload = _payload()
    payload["loss_budget_contract"]["aggregate_upper_confidence_budget"] = 0.051
    with pytest.raises(ValueError, match="differs from frozen content"):
        validate_pit_v3_threshold_protocol(payload)


@pytest.mark.parametrize(("mutate", "message"), [
    (lambda p: p.update(owner_profile_id="another_owner"), "identity contract differs"),
    (lambda p: p["bindings"].pop("pit_v3_clean_independent_review"), "bindings differs"),
    (lambda p: p["results_blind_boundary"].update(outcome_values_accessed=0), "results-blind boundary differs"),
    (lambda p: p["power_contract"].update(minimum_effective_non_tied_clusters_per_hypothesis=57), "power contract differs"),
    (lambda p: p["holm_contract"].update(ordered_hypothesis_ids=list(reversed(HYPOTHESES))), "hypothesis order differs"),
    (lambda p: p["holm_contract"].update(partial_family_pass_permitted=True), "partial-family authority differs"),
    (lambda p: p["loss_budget_contract"]["dimension_upper_confidence_budgets"].update(cash=0.1), "dimension loss budgets differs"),
    (lambda p: p["loss_budget_contract"].update(dimension_or_aggregate_netting_permitted=True), "loss netting differs"),
    (lambda p: p["confidence_interval_and_equivalence_contract"].update(interval_family_size=6), "interval family size differs"),
    (lambda p: p["confidence_interval_and_equivalence_contract"].update(rounding_before_comparison_permitted=True), "interval rounding rule differs"),
    (lambda p: p["completion_gates"].update(owner_protocol_acceptance_complete=True), "completion gates differs"),
    (lambda p: p["authority"].update(outcome_value_access_authorized=True), "authority differs"),
    (lambda p: p["authority"].update(trades_authorized=0), "authority differs"),
])
def test_semantic_rebinding_remains_fail_closed(monkeypatch, mutate, message):
    _semantic_mutation(monkeypatch, mutate, message)


def test_exact_power_floor_reproduces_frozen_design():
    result = exact_power_floor()
    assert result["minimum_effective_clusters"] == 58
    assert result["critical_positive_clusters"] == 38
    assert result["null_tail"] == pytest.approx(0.012373017921220399, abs=1e-16)
    assert result["power"] == pytest.approx(0.8139118179380292, abs=1e-16)


def test_largest_insufficient_sample_does_not_reach_power_target():
    critical = next(
        k for k in range(58)
        if exact_binomial_upper_tail(57, k, 0.5) <= 0.0125
    )
    assert critical == 38
    assert exact_binomial_upper_tail(57, critical, 0.7) == pytest.approx(
        0.7590799907070409, abs=1e-16
    )


@pytest.mark.parametrize(("n", "k", "probability"), [
    (True, 1, 0.5),
    (5, False, 0.5),
    (5, 6, 0.5),
    (5, 2, float("nan")),
    (5, 2, 1.1),
])
def test_exact_binomial_rejects_invalid_or_boolean_inputs(n, k, probability):
    with pytest.raises(ValueError):
        exact_binomial_upper_tail(n, k, probability)


def test_holm_all_pass_and_adjusted_values_are_deterministic():
    p_values = dict(zip(HYPOTHESES, (0.001, 0.002, 0.003, 0.004)))
    result = holm_bonferroni(p_values)
    assert result["ordered_hypotheses"] == list(HYPOTHESES)
    assert result["adjusted_p_values"] == {
        HYPOTHESES[0]: 0.004,
        HYPOTHESES[1]: 0.006,
        HYPOTHESES[2]: 0.006,
        HYPOTHESES[3]: 0.006,
    }
    assert result["all_rejected"] is True


def test_holm_uses_bound_order_for_exact_ties():
    result = holm_bonferroni({hypothesis: 0.01 for hypothesis in HYPOTHESES})
    assert result["ordered_hypotheses"] == list(HYPOTHESES)
    assert result["all_rejected"] is True


def test_holm_stops_rejecting_after_first_failed_rank():
    result = holm_bonferroni(dict(zip(HYPOTHESES, (0.001, 0.02, 0.021, 0.022))))
    assert result["rejected"] == {
        HYPOTHESES[0]: True,
        HYPOTHESES[1]: False,
        HYPOTHESES[2]: False,
        HYPOTHESES[3]: False,
    }
    assert result["all_rejected"] is False


@pytest.mark.parametrize("bad_value", [True, -0.01, 1.01, float("inf"), float("nan")])
def test_holm_rejects_invalid_p_values(bad_value):
    values = {hypothesis: 0.01 for hypothesis in HYPOTHESES}
    values[HYPOTHESES[0]] = bad_value
    with pytest.raises(ValueError):
        holm_bonferroni(values)


def test_loss_budget_requires_all_six_dimensions_and_aggregate():
    result = assess_loss_budget(LOSS_BUDGETS)
    assert result["all_passed"] is True
    assert all(result["passed"].values())


def test_loss_budget_has_no_cross_dimension_netting():
    bounds = {dimension: -10.0 for dimension in LOSS_BUDGETS}
    bounds["cash"] = LOSS_BUDGETS["cash"] + 1e-12
    result = assess_loss_budget(bounds)
    assert result["passed"]["cash"] is False
    assert result["all_passed"] is False


def test_loss_budget_rejects_missing_or_nonfinite_values():
    missing = dict(LOSS_BUDGETS)
    missing.pop("gold")
    with pytest.raises(ValueError, match="exactly six dimensions and aggregate"):
        assess_loss_budget(missing)

    nonfinite = dict(LOSS_BUDGETS)
    nonfinite["gold"] = math.nan
    with pytest.raises(ValueError, match="finite number"):
        assess_loss_budget(nonfinite)


def test_proposal_keeps_every_value_and_authority_gate_closed():
    payload = _payload()
    assert payload["results_blind_boundary"]["outcome_values_accessed"] is False
    assert payload["results_blind_boundary"]["database_rows_read"] is False
    assert payload["completion_gates"]["owner_acceptance_pending"] is True
    assert payload["completion_gates"]["outcome_access_gate_complete"] is False
    assert payload["authority"]["calibration_authorized"] is False
    assert payload["authority"]["capital_deployment_authorized"] is False
    assert payload["authority"]["orders_authorized"] is False
    assert payload["authority"]["trades_authorized"] is False

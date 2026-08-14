import copy
import json

import pytest

from app.fund_policy import pit_v3_power_feasibility as feasibility
from app.fund_policy.pit_v3_power_feasibility import DEFAULT_PATH, load_and_validate_power_feasibility, theoretical_cluster_upper_bound, validate_power_feasibility


def _payload():
    return json.loads(DEFAULT_PATH.read_text(encoding="utf-8"))


def test_repository_feasibility_precheck_validates():
    assert load_and_validate_power_feasibility() == {"valid": True, "structurally_feasible": False, "maximum_clusters": 15, "required_per_hypothesis": 58, "required_aggregate": 232, "outcome_access_authorized": False}


def test_cluster_upper_bound_is_results_independent():
    assert theoretical_cluster_upper_bound(170, 12) == 15
    with pytest.raises(ValueError):
        theoretical_cluster_upper_bound(True, 12)


def test_canonical_mutation_rejected():
    payload = _payload(); payload["structural_upper_bounds"]["maximum_temporally_independent_clusters_across_entire_timeline"] = 16
    with pytest.raises(ValueError, match="frozen content"):
        validate_power_feasibility(payload)


@pytest.mark.parametrize("mutate,message", [
    (lambda p: p.update(owner_profile_id="other"), "identity differs"),
    (lambda p: p["bindings"].update(threshold_candidate=p["bindings"]["market_lineage_inventory"]), "bindings differ"),
    (lambda p: p["results_blind_inputs"].update(overlapping_12_month_window_count=170.0), "inputs differ"),
    (lambda p: p["frozen_power_requirements"].update(effective_non_tied_clusters_required_per_hypothesis=15), "requirements differ"),
    (lambda p: p["conclusion"].update(current_four_scenario_power_protocol_feasible=True), "conclusion differs"),
    (lambda p: p["non_data_mined_paths"].pop(), "power feasibility paths differ"),
    (lambda p: p["next_governance_effect"].update(outcome_access_authorized=True), "governance differs"),
])
def test_semantic_rebinding_stays_fail_closed(monkeypatch, mutate, message):
    payload = copy.deepcopy(_payload()); mutate(payload)
    monkeypatch.setattr(feasibility, "CANONICAL_SHA256", feasibility.canonical_hash(payload))
    with pytest.raises(ValueError, match=message):
        validate_power_feasibility(payload)

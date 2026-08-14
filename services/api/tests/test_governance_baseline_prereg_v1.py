from __future__ import annotations

import copy
import json

import pytest

from app.fund_policy import governance_baseline_prereg_v1 as policy


def _payload():
    return json.loads(policy.DEFAULT_PATH.read_text(encoding="ascii"))


def test_repository_prereg_is_valid_results_blind_and_unallocated():
    result = policy.load_and_validate()
    assert result["candidate_count"] == 7
    assert result["primary_candidate"] == "baseline_balanced_prior"
    assert result["outcome_access_authorized"] is False
    assert result["allocation_authorized"] is False
    assert min(result["stress_losses"]["baseline_balanced_prior"].values()) >= -0.20


@pytest.mark.parametrize("mutation", [
    lambda p: p["authority"].update(outcome_access_authorized=True),
    lambda p: p["authority"].update(policy_weights_approved=True),
    lambda p: p["authority"].update(trades_authorized=True),
    lambda p: p["design"].update(backtest_winner_switching_permitted=True),
    lambda p: p["fixed_candidate_grid"]["baseline_balanced_prior"].update(global_public_equity=0.70),
    lambda p: p["fixed_candidate_grid"]["baseline_balanced_prior"].update(gold=0.11),
    lambda p: p["stress_contract"].update(maximum_candidate_loss=-0.30),
])
def test_authority_selection_weight_or_stress_mutation_fails(mutation):
    payload = copy.deepcopy(_payload())
    mutation(payload)
    with pytest.raises(ValueError):
        policy.validate_raw(json.dumps(payload, sort_keys=True).encode("ascii"))

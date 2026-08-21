from copy import deepcopy

import pytest

from app.fund_policy.forward_regime_foundation_v1 import (
    build_foundation_contract,
    joint_state_ids,
    validate_foundation_contract,
)


def _contract():
    return build_foundation_contract({
        "master_plan_v11": "a" * 64,
        "frontier_kit_v9": "b" * 64,
        "scenario_contract_d6": "c" * 64,
        "pmo1_terminal_disposition": "d" * 64,
    })


def test_foundation_has_exact_exhaustive_joint_state_space():
    contract = _contract()
    validate_foundation_contract(contract)
    assert len(contract["joint_states"]) == 24
    assert tuple(row["state_id"] for row in contract["joint_states"]) == joint_state_ids()


@pytest.mark.parametrize("authority", [
    "economic_value_access", "model_fitting", "frontier_selection", "tactical_tilts",
    "allocation", "deployment", "orders", "trades",
])
def test_foundation_rejects_expanded_authority(authority):
    contract = _contract()
    contract["authority"][authority] = True
    with pytest.raises(ValueError, match="authority exceeds"):
        validate_foundation_contract(contract)


def test_foundation_rejects_missing_or_reordered_state():
    contract = _contract()
    contract["joint_states"] = contract["joint_states"][1:]
    with pytest.raises(ValueError, match="joint state space differs"):
        validate_foundation_contract(contract)


def test_foundation_rejects_outcome_tuned_taxonomy():
    contract = _contract()
    contract["taxonomy_rule"] = "may_change_after_outcome_review"
    with pytest.raises(ValueError, match="outcome blind"):
        validate_foundation_contract(contract)


def test_foundation_rejects_missing_baseline():
    contract = _contract()
    contract["required_baselines"].pop()
    with pytest.raises(ValueError, match="baseline set differs"):
        validate_foundation_contract(contract)


def test_foundation_rejects_missing_semantic_sanity_control():
    contract = deepcopy(_contract())
    contract["source_admission_content_sanity"]["required"] = False
    with pytest.raises(ValueError, match="content sanity"):
        validate_foundation_contract(contract)


def test_foundation_rejects_unreconciled_return_conventions():
    contract = _contract()
    contract["return_convention_reconciliation"][
        "required_before_cross_source_publication"
    ] = False
    with pytest.raises(ValueError, match="return conventions"):
        validate_foundation_contract(contract)


def test_builder_requires_exact_source_bindings():
    with pytest.raises(ValueError, match="source binding set differs"):
        build_foundation_contract({"master_plan_v11": "a" * 64})

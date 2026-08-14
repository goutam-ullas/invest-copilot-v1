from __future__ import annotations

import json

import pytest

from app.fund_policy import hybrid_foundation_manifest_v4 as policy


def test_complete_v4_foundation_is_bound_and_real_authority_closed():
    assert policy.load_and_validate() == {
        "valid": True,
        "bound_file_count": 25,
        "synthetic_method_execution_authorized": True,
        "real_outcome_access_authorized": False,
        "owner_consideration_authorized": False,
    }


@pytest.mark.parametrize("key", [
    "real_outcome_access_authorized",
    "real_prior_access_authorized",
    "real_optimizer_execution_authorized",
    "owner_consideration_authorized",
    "policy_weights_approved",
    "active_overlay_approved",
    "allocation_authorized",
    "trades_authorized",
])
def test_real_or_capital_authority_mutation_fails(key):
    payload = json.loads(policy.DEFAULT_PATH.read_text(encoding="ascii"))
    payload["authority_vocabulary"][key] = True
    with pytest.raises(ValueError):
        policy.validate_raw(json.dumps(payload, sort_keys=True).encode("ascii"))

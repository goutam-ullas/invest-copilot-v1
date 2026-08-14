from __future__ import annotations

import json

import pytest

from app.fund_policy import hybrid_foundation_manifest_v3 as policy


def test_complete_hybrid_foundation_is_bound_and_closed():
    assert policy.load_and_validate() == {"valid": True, "bound_file_count": 18, "owner_consideration_authorized": False, "outcome_access_authorized": False}


@pytest.mark.parametrize(("section", "key", "value"), [
    ("authority", "owner_consideration_authorized", True),
    ("authority", "outcome_access_authorized", True),
    ("authority", "optimizer_execution_authorized", True),
    ("authority", "active_overlay_approved", True),
    ("authority", "trades_authorized", True),
    ("pre_outcome_gate", "real_outcome_or_prior_access_before_both", True),
])
def test_authority_or_gate_mutation_fails(section, key, value):
    payload = json.loads(policy.DEFAULT_PATH.read_text(encoding="ascii"))
    payload[section][key] = value
    with pytest.raises(ValueError):
        policy.validate_raw(json.dumps(payload, sort_keys=True).encode("ascii"))

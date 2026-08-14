from __future__ import annotations

import json

import pytest

from app.fund_policy import hybrid_architecture_owner_direction as policy


def test_owner_direction_withdraws_v1_and_opens_only_remediation():
    assert policy.load_and_validate() == {
        "valid": True,
        "v1_withdrawn": True,
        "hybrid_remediation_authorized": True,
        "outcome_access_authorized": False,
    }


@pytest.mark.parametrize(("section", "key", "value"), [
    ("decision", "single_baseline_v1_owner_consideration_withdrawn", False),
    ("decision", "all_foundational_methods_must_be_frozen_before_outcome_access", False),
    ("authority", "outcome_access_authorized", True),
    ("authority", "optimizer_execution_authorized", True),
    ("authority", "allocation_authorized", True),
    ("authority", "trades_authorized", True),
])
def test_mutation_fails_exact_byte_gate(section, key, value):
    payload = json.loads(policy.DEFAULT_PATH.read_text(encoding="ascii"))
    payload[section][key] = value
    with pytest.raises(ValueError):
        policy.validate_raw(json.dumps(payload, sort_keys=True).encode("ascii"))

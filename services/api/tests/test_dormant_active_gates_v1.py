from __future__ import annotations

import json

import pytest

from app.fund_policy import dormant_active_gates_v1 as policy


def test_all_three_dormant_gates_are_exact_and_zero_weight():
    assert policy.load_and_validate() == {"valid": True, "gate_count": 3, "all_current_capital_weights_zero": True}


@pytest.mark.parametrize(("section", "key", "value"), [
    ("authority", "regime_tilt_authorized", True),
    ("authority", "valuation_tilt_authorized", True),
    ("authority", "managed_futures_weight_authorized", True),
    ("authority", "trades_authorized", True),
    ("transition_rule", "passing_research_gate_alone_grants_capital_weight", True),
])
def test_authority_mutation_fails(section, key, value):
    payload = json.loads(policy.DEFAULT_PATH.read_text(encoding="ascii"))
    payload[section][key] = value
    with pytest.raises(ValueError):
        policy.validate_raw(json.dumps(payload, sort_keys=True).encode("ascii"))

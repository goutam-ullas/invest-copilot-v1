from __future__ import annotations

import json

import pytest

from app.fund_policy import static_risk_budget_frontier_v1 as policy


def test_repository_static_frontier_is_ordered_but_uncalibrated():
    assert policy.load_and_validate() == {"valid": True, "anchor_count": 5, "mandate_eligibility_established": False, "outcome_access_authorized": False}


@pytest.mark.parametrize(("section", "key", "value"), [
    ("interpretation", "candidate_order_is_expected_volatility_claim", True),
    ("interpretation", "historical_outcomes_used", True),
    ("mandate_classification_rule", "historical_realized_volatility_alone_may_establish_eligibility", True),
    ("mandate_classification_rule", "candidate_label_may_establish_eligibility", True),
    ("authority", "outcome_access_authorized", True),
    ("authority", "policy_weights_approved", True),
    ("authority", "trades_authorized", True),
])
def test_mutation_fails_exact_byte_gate(section, key, value):
    payload = json.loads(policy.DEFAULT_PATH.read_text(encoding="ascii"))
    payload[section][key] = value
    with pytest.raises(ValueError):
        policy.validate_raw(json.dumps(payload, sort_keys=True).encode("ascii"))

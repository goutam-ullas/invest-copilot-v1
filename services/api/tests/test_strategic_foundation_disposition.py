from __future__ import annotations

import copy
import json

import pytest

from app.fund_policy import strategic_foundation_disposition as policy


def _payload():
    return json.loads(policy.DEFAULT_PATH.read_text(encoding="ascii"))


def test_repository_disposition_is_valid_and_zero_authority():
    result = policy.load_and_validate()
    assert result["power_program_closed"] is True
    assert result["tournament_role"] == "shadow_research_only"
    assert result["next_program"] == "governance_baseline_policy_portfolio"
    assert not any(_payload()["authority"].values())


@pytest.mark.parametrize(
    "mutation",
    [
        lambda value: value["disposition"].update(capacity_pilot_authorized=True),
        lambda value: value["disposition"].update(empirical_tournament_authorized=True),
        lambda value: value["disposition"].update(tournament_role="capital_policy"),
        lambda value: value["next_program"].update(shadow_tournament_may_change_baseline=True),
        lambda value: value["authority"].update(allocation_authorized=True),
        lambda value: value["rejected_power_chain"].pop(),
    ],
)
def test_material_semantic_mutations_fail(mutation):
    payload = copy.deepcopy(_payload())
    mutation(payload)
    with pytest.raises(ValueError):
        policy.validate(payload)

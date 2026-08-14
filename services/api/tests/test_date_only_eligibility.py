import copy
import json

import pytest

from app.fund_policy import date_only_eligibility as policy
from app.fund_policy.date_only_eligibility import (
    DEFAULT_PATH,
    load_and_validate_date_only_eligibility,
    validate_date_only_eligibility,
)


def _payload():
    return json.loads(DEFAULT_PATH.read_text(encoding="utf-8"))


def test_repository_date_only_ceiling_validates_and_remains_closed():
    assert load_and_validate_date_only_eligibility() == {
        "valid": True,
        "status": "metadata_only_upper_bound",
        "potential_common_months": 182,
        "pit_v4_complete_outer_blocks_upper_bound": 2,
        "strategic_v2_feasible": False,
        "outcome_access_authorized": False,
    }


def test_canonical_mutation_is_rejected():
    payload = _payload()
    payload["calendar_convention"]["potential_full_common_months_inclusive"] = 183
    with pytest.raises(ValueError, match="content differs"):
        validate_date_only_eligibility(payload)


@pytest.mark.parametrize(
    "mutate,message",
    [
        (lambda p: p["research_boundary"].update(observation_values_read=True), "research boundary"),
        (lambda p: p["calendar_convention"].update(twelve_month_forward_outcome_upper_bound=172), "calendar ceiling"),
        (lambda p: p["pit_v4_assessment"].update(minimum_three_outer_blocks_supported=True), "PIT v4 feasibility"),
        (lambda p: p["strategic_tournament_v2_assessment"].update(shortfall_to_approximate_requirement_before_missingness=0), "strategic tournament feasibility"),
        (lambda p: p["authority"].update(outcome_value_access_authorized=True), "authority differs"),
    ],
)
def test_semantic_rebinding_fails_closed(monkeypatch, mutate, message):
    payload = copy.deepcopy(_payload())
    mutate(payload)
    monkeypatch.setattr(policy, "CANONICAL_SHA256", policy.canonical_hash(payload))
    with pytest.raises(ValueError, match=message):
        validate_date_only_eligibility(payload)

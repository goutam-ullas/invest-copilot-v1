from __future__ import annotations

import json

import pytest

from app.fund_policy import hybrid_foundation_v6_owner_acceptance as policy


def test_owner_acceptance_opens_only_evidence_construction():
    assert policy.load_and_validate() == {
        "valid": True,
        "evidence_construction_authorized": True,
        "independent_evidence_review_authorized": True,
        "real_evidence_consumption_for_inference_authorized": False,
        "policy_weights_approved": False,
        "trades_authorized": False,
    }


@pytest.mark.parametrize("key", sorted(policy.PROHIBITED_AUTHORITY_KEYS))
def test_owner_acceptance_cannot_open_downstream_authority(key):
    payload = json.loads(policy.DEFAULT_PATH.read_text(encoding="ascii"))
    payload["authority"][key] = True
    with pytest.raises(ValueError):
        policy.validate_raw(json.dumps(payload, sort_keys=True).encode("ascii"))


def test_owner_acceptance_is_bound_to_exact_v6_and_clean_review():
    payload = json.loads(policy.DEFAULT_PATH.read_text(encoding="ascii"))
    payload["accepted_foundation"]["sha256"] = "0" * 64
    with pytest.raises(ValueError):
        policy.validate_raw(json.dumps(payload, sort_keys=True).encode("ascii"))

    payload = json.loads(policy.DEFAULT_PATH.read_text(encoding="ascii"))
    payload["accepted_independent_review"]["P1_findings"] = 1
    with pytest.raises(ValueError):
        policy.validate_raw(json.dumps(payload, sort_keys=True).encode("ascii"))

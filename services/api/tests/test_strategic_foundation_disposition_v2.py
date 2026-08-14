from __future__ import annotations

import copy
import hashlib
import json

import pytest

from app.fund_policy import strategic_foundation_disposition_v2 as policy


def _payload():
    return json.loads(policy.DEFAULT_PATH.read_text(encoding="ascii"))


def test_repository_v2_is_hash_closed_and_opens_development_only():
    result = policy.load_and_validate()
    assert result == {"valid": True, "baseline_development_authorized": True, "weights_authorized": False, "power_program_closed": True}


@pytest.mark.parametrize("mutation", [
    lambda p: p.update(weights={"equity": 1}),
    lambda p: p["authority"].pop("trades_authorized"),
    lambda p: p["authority"].update(allocation_authorized=True),
    lambda p: p["baseline_program"].update(weights_declared_by_this_artifact=True),
    lambda p: p["baseline_program"]["forbidden_claims"].pop(),
    lambda p: p["disposition"].update(tournament_capital_policy_role="primary"),
    lambda p: p["bindings"]["accepted_v10_review"].update(path="../../outside.json"),
])
def test_semantic_or_schema_mutation_fails(mutation):
    payload = copy.deepcopy(_payload())
    mutation(payload)
    raw = json.dumps(payload, sort_keys=True).encode()
    with pytest.raises(ValueError):
        policy.validate(payload, raw_sha256=hashlib.sha256(raw).hexdigest())

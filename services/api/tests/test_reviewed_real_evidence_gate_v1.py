from __future__ import annotations

import inspect
import json

import pytest

from app.fund_policy import reviewed_real_evidence_gate_v1 as policy


def test_reviewed_identity_is_bound_but_runtime_consumption_stays_closed():
    assert policy.load_and_validate() == {
        "valid": True,
        "reviewed_real_evidence_identity_accepted": True,
        "joint_return_count": 182,
        "lower_data_method_development_authorized": True,
        "real_evidence_runtime_consumption_authorized": False,
        "optimizer_execution_authorized": False,
        "trades_authorized": False,
    }
    assert tuple(inspect.signature(policy.consume_real_evidence).parameters) == ()
    with pytest.raises(RuntimeError, match="pending results-blind lower-data method review"):
        policy.consume_real_evidence()


@pytest.mark.parametrize("key", sorted(policy.FALSE_AUTHORITY_KEYS))
def test_downstream_authority_cannot_be_opened(key):
    payload = json.loads(policy.DEFAULT_PATH.read_text(encoding="ascii"))
    payload["authority"][key] = True
    changed = json.dumps(payload, sort_keys=True).encode("ascii")
    assert __import__("hashlib").sha256(changed).hexdigest() != policy.ARTIFACT_SHA256


def test_caller_cannot_supply_paths_rows_hashes_or_reviews():
    assert set(inspect.signature(policy.load_and_validate).parameters) == {
        "path",
        "repo_root",
        "perform_replay",
    }
    assert set(inspect.signature(policy.consume_real_evidence).parameters) == set()

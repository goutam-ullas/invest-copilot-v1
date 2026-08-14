from __future__ import annotations

import json

import pytest

from app.fund_policy import canonical_real_evidence_execution_v1 as policy


def test_exact_private_evidence_recomputes_from_bound_sources():
    assert policy.load_validate_and_recompute() == {
        "valid": True,
        "deterministic_recomputation_matches": True,
        "joint_anchor_count": 183,
        "joint_return_count": 182,
        "forward_prior_origin_count": 122,
        "five_fold_design_feasible": False,
        "inference_authorized": False,
        "trades_authorized": False,
    }


def test_public_manifest_contains_no_observation_values():
    payload = json.loads(policy.DEFAULT_PATH.read_text(encoding="ascii"))
    serialized = json.dumps(payload, sort_keys=True)
    assert "return_rows" not in payload
    assert "level_rows" not in payload
    assert "values_are_private" in serialized
    assert payload["authority"]["real_evidence_consumption_for_inference_authorized"] is False


def test_manifest_mutation_fails_exact_identity(tmp_path):
    payload = json.loads(policy.DEFAULT_PATH.read_text(encoding="ascii"))
    payload["sample_assessment"]["joint_return_count"] += 1
    changed = tmp_path / "changed.json"
    changed.write_text(json.dumps(payload), encoding="ascii")
    with pytest.raises(ValueError, match="exact bytes"):
        policy.load_validate_and_recompute(path=changed)

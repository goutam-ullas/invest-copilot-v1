from __future__ import annotations

import json

import pytest

from app.fund_policy import hybrid_foundation_manifest_v5 as policy


def test_v5_foundation_is_exact_bound_and_real_authority_closed():
    result = policy.load_and_validate()
    assert result == {
        "valid": True,
        "bound_file_count": 25,
        "structured_packages_recursively_scanned": 9,
        "synthetic_method_execution_authorized": True,
        "real_outcome_access_authorized": False,
        "owner_consideration_authorized": False,
    }


def test_v5_replaces_disputed_real_consumption_packages():
    payload = json.loads(policy.DEFAULT_PATH.read_text(encoding="ascii"))
    paths = {binding["path"] for binding in payload["packages"].values()}
    assert "docs/fund/stage4-active-evidence-consumption-prereg-v2-2026-08-08.json" in paths
    assert "docs/fund/stage4-active-joint-inference-prereg-v3-2026-08-08.json" in paths
    assert "docs/fund/stage4-pareto-owner-options-prereg-v3-2026-08-08.json" in paths
    assert "services/api/app/fund_policy/active_return_lineage_v1.py" not in paths
    assert "services/api/app/fund_policy/active_joint_inference_v2.py" not in paths
    assert "services/api/app/fund_policy/pareto_owner_options_v2.py" not in paths


@pytest.mark.parametrize("key", sorted(policy.REAL_AUTHORITY_KEYS))
def test_real_or_capital_authority_mutation_fails(key):
    payload = json.loads(policy.DEFAULT_PATH.read_text(encoding="ascii"))
    payload["authority_vocabulary"][key] = True
    with pytest.raises(ValueError):
        policy.validate_raw(json.dumps(payload, sort_keys=True).encode("ascii"))


def test_recursive_scanner_rejects_nested_or_list_grants():
    assert policy._true_grant_keys(
        {"deep": [{"authority": {"trades_authorized": True}}]}
    ) == {"trades_authorized"}
    assert policy._true_grant_keys(
        {"gate": {"separate_derivatives_approval_required": True}}
    ) == set()


def test_manifest_mutation_and_duplicate_keys_fail():
    payload = json.loads(policy.DEFAULT_PATH.read_text(encoding="ascii"))
    payload["pre_outcome_gate"]["real_outcomes_or_real_priors_before_both"] = True
    with pytest.raises(ValueError):
        policy.validate_raw(json.dumps(payload, sort_keys=True).encode("ascii"))
    with pytest.raises(ValueError, match="duplicate JSON key"):
        policy._strict_json(b'{"authority":{},"authority":{}}')

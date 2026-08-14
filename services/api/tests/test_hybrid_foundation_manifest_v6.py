from __future__ import annotations

import json

import pytest

from app.fund_policy import hybrid_foundation_manifest_v6 as policy


def test_v6_closes_all_transitive_synthetic_runtime_hashes():
    assert policy.load_and_validate() == {
        "valid": True,
        "bound_file_count": 31,
        "transitive_synthetic_runtime_closed": True,
        "structured_packages_recursively_scanned": 11,
        "synthetic_method_execution_authorized": True,
        "real_outcome_access_authorized": False,
        "owner_consideration_authorized": False,
    }


def test_exact_legacy_runtime_dependency_set_is_bound():
    payload = json.loads(policy.DEFAULT_PATH.read_text(encoding="ascii"))
    assert policy.REQUIRED_TRANSITIVE_RUNTIME_KEYS <= set(payload["packages"])
    assert payload["packages"]["legacy_lineage_runtime"] == {
        "path": "services/api/app/fund_policy/active_return_lineage_v1.py",
        "sha256": "404cf231098e6801398fd94a2c7b93045208608d68f7fa57e353ff5d942d6933",
    }
    assert payload["packages"]["legacy_joint_v2_runtime"] == {
        "path": "services/api/app/fund_policy/active_joint_inference_v2.py",
        "sha256": "cf67f3584e43660b9dd176bc7886adfcb7cdcc936ba465db3479a8131fb06f19",
    }


def test_recursive_scanner_catches_authority_and_permit_aliases():
    assert policy._true_grant_keys({"nested": [{"capital_authority": True}]}) == {"capital_authority"}
    assert policy._true_grant_keys({"nested": {"deployment_permitted": True}}) == {"deployment_permitted"}
    assert policy._true_grant_keys({"approval_required": True}) == set()


@pytest.mark.parametrize("key", sorted(policy.REAL_AUTHORITY_KEYS))
def test_real_or_capital_authority_cannot_be_opened(key):
    payload = json.loads(policy.DEFAULT_PATH.read_text(encoding="ascii"))
    payload["authority_vocabulary"][key] = True
    with pytest.raises(ValueError):
        policy.validate_raw(json.dumps(payload, sort_keys=True).encode("ascii"))

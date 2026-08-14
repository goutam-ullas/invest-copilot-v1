from __future__ import annotations

import copy
import json
import os

import pytest

from app.fund_policy import strategic_foundation_disposition_v3 as policy


def _raw_and_payload():
    raw = policy.DEFAULT_PATH.read_bytes()
    return raw, json.loads(raw.decode("ascii"))


def test_repository_v3_opens_development_only():
    assert policy.load_and_validate() == {"valid": True, "baseline_development_authorized": True, "weights_authorized": False, "power_program_closed": True}


@pytest.mark.parametrize("mutation", [
    lambda p: p.update(owner_profile_id="another_owner"),
    lambda p: p.update(as_of_date="2099-01-01"),
    lambda p: p.update(weights={"equity": 1}),
    lambda p: p["authority"].update(allocation_authorized=True),
    lambda p: p["authority"].pop("trades_authorized"),
    lambda p: p["baseline_program"].update(weights_declared_by_this_artifact=True),
    lambda p: p["disposition"].update(tournament_capital_policy_role="primary"),
    lambda p: p["bindings"]["accepted_v10_review"].update(path="../../outside.json"),
    lambda p: p["package_bindings"].pop("tests"),
])
def test_raw_semantic_mutation_fails(mutation):
    _, payload = _raw_and_payload()
    mutation(payload)
    with pytest.raises(ValueError):
        policy.validate_raw(json.dumps(payload, sort_keys=True).encode("ascii"))


def test_non_regular_bound_file_fails(tmp_path):
    (tmp_path / "docs/fund").mkdir(parents=True)
    os.mkfifo(tmp_path / "docs/fund/stage4-strategic-foundation-disposition-v3-2026-08-08.json")
    with pytest.raises(ValueError):
        policy.load_and_validate(tmp_path / "docs/fund/stage4-strategic-foundation-disposition-v3-2026-08-08.json", repo_root=tmp_path)


def test_complete_verdict_substitution_fails(tmp_path):
    raw, payload = _raw_and_payload()
    source = policy.REPO_ROOT / policy.UPSTREAM["accepted_v10_review"][0]
    review = json.loads(source.read_text(encoding="ascii"))
    review["verdict"]["operational_or_capital_authority_granted"] = True
    assert review["verdict"]["v10_exact_package_accepted_as_synthetic_executor_foundation"] is True
    assert raw and payload
    assert review["verdict"] != policy.UPSTREAM["accepted_v10_review"][2]

from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path

import pytest

from app.fund_policy.managed_futures_acceptance import (
    validate_managed_futures_refresh_acceptance,
)
from app.fund_policy.market_data_rebind import (
    validate_market_data_rebind_authorization,
)


REPO_ROOT = Path(__file__).resolve().parents[3]
OWNER_ID = "pilot_project_owner_personal_fund"
ACCEPTANCE = REPO_ROOT / (
    "docs/fund/"
    "stage2-managed-futures-paper-only-evidence-refresh-owner-acceptance-2026-08-05.json"
)
REBIND_AUTHORIZATION = REPO_ROOT / (
    "docs/fund/"
    "v22-layer1-rank3-market-data-recovery-rebind-owner-authorization-v1-2026-08-20.json"
)


def _rebind_authorization():
    return validate_market_data_rebind_authorization(
        REBIND_AUTHORIZATION, repo_root=REPO_ROOT, owner_profile_id=OWNER_ID,
    )


def test_current_managed_futures_refresh_acceptance_is_bound_and_zero_weight():
    acceptance = validate_managed_futures_refresh_acceptance(
        ACCEPTANCE, repo_root=REPO_ROOT, owner_profile_id=OWNER_ID,
        market_data_rebind_authorization=_rebind_authorization(),
    )
    assert all(item["deployable_weight"] == 0 for item in acceptance["candidate_disposition"])
    assert acceptance["controls"]["candidate_admission_granted"] is False
    assert acceptance["controls"]["capital_deployment_authorized"] is False


@pytest.mark.parametrize(
    ("keys", "value", "message"),
    (
        (("accepted_proposal_sha256",), "0" * 64, "hash mismatch"),
        (("prior_owner_identity_evidence", "sha256"), "0" * 64, "hash mismatch"),
        (("superseded_acceptance_sha256",), "0" * 64, "hash mismatch"),
        (("accepted_at",), "2020-01-01T12:00:00+01:00", "event timestamp"),
        (("candidate_disposition", 0, "deployable_weight"), 0.01, "zero-weight"),
        (("candidate_disposition", 0, "deployable_weight"), False, "zero-weight"),
        (("candidate_disposition", 0, "status"), "paper_only_admitted_and_allocation_approved", "zero-weight"),
        (("controls", "candidate_admission_granted"), True, "controls"),
        (("controls", "capital_deployment_authorized"), True, "controls"),
    ),
)
def test_managed_futures_refresh_acceptance_rejects_tampering(
    tmp_path, keys, value, message
):
    payload = deepcopy(json.loads(ACCEPTANCE.read_text()))
    target = payload
    for key in keys[:-1]:
        target = target[key]
    target[keys[-1]] = value
    path = tmp_path / "acceptance.json"
    path.write_text(json.dumps(payload))
    with pytest.raises(ValueError, match=message):
        validate_managed_futures_refresh_acceptance(
            path, repo_root=REPO_ROOT, owner_profile_id=OWNER_ID,
            market_data_rebind_authorization=_rebind_authorization(),
        )


@pytest.mark.parametrize(
    "container",
    ("controls", "owner_decision_source", "prior_owner_identity_evidence"),
)
def test_managed_futures_refresh_acceptance_rejects_unknown_authority(
    tmp_path, container
):
    payload = json.loads(ACCEPTANCE.read_text())
    payload[container]["portfolio_management_authorized"] = True
    path = tmp_path / "acceptance.json"
    path.write_text(json.dumps(payload))
    with pytest.raises(ValueError, match="controls|provenance|unknown fields"):
        validate_managed_futures_refresh_acceptance(
            path, repo_root=REPO_ROOT, owner_profile_id=OWNER_ID,
            market_data_rebind_authorization=_rebind_authorization(),
        )

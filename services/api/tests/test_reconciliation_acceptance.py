from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path

import pytest

from app.fund_policy.reconciliation_acceptance import (
    validate_methodology_development_acceptance,
)


REPO_ROOT = Path(__file__).resolve().parents[3]
OWNER_ID = "pilot_project_owner_personal_fund"
ACCEPTANCE = REPO_ROOT / (
    "docs/fund/"
    "stage2-reconciliation-methodology-development-owner-acceptance-2026-08-05.json"
)


def test_current_methodology_development_acceptance_is_bound_and_nonoperative():
    acceptance = validate_methodology_development_acceptance(
        ACCEPTANCE, repo_root=REPO_ROOT, owner_profile_id=OWNER_ID
    )
    assert acceptance["temporal_boundary"]["first_complete_session_not_before_date"] == "2026-08-06"
    assert acceptance["controls"]["methodology_development_accepted"] is True
    assert acceptance["controls"]["threshold_protocol_accepted"] is False
    assert acceptance["controls"]["candidate_admission_granted"] is False
    assert acceptance["controls"]["capital_deployment_authorized"] is False


@pytest.mark.parametrize(
    ("keys", "value", "message"),
    (
        (("accepted_proposal_sha256",), "0" * 64, "hash mismatch"),
        (("temporal_boundary", "first_complete_session_not_before_date"), "2026-08-05", "boundary"),
        (("controls", "threshold_protocol_accepted"), True, "controls"),
        (("controls", "candidate_admission_granted"), True, "controls"),
        (("controls", "capital_deployment_authorized"), True, "controls"),
        (("accepted_at",), "2020-01-01T12:00:00+01:00", "predates"),
    ),
)
def test_methodology_development_acceptance_rejects_tampering(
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
        validate_methodology_development_acceptance(
            path, repo_root=REPO_ROOT, owner_profile_id=OWNER_ID
        )


def test_methodology_development_acceptance_requires_timezone(tmp_path):
    payload = json.loads(ACCEPTANCE.read_text())
    payload["accepted_at"] = "2026-08-05T18:49:40"
    path = tmp_path / "acceptance.json"
    path.write_text(json.dumps(payload))
    with pytest.raises(ValueError, match="timezone-aware"):
        validate_methodology_development_acceptance(
            path, repo_root=REPO_ROOT, owner_profile_id=OWNER_ID
        )


def test_methodology_development_acceptance_rejects_unknown_authority(tmp_path):
    payload = json.loads(ACCEPTANCE.read_text())
    payload["controls"]["portfolio_management_authorized"] = True
    path = tmp_path / "acceptance.json"
    path.write_text(json.dumps(payload))
    with pytest.raises(ValueError, match="controls"):
        validate_methodology_development_acceptance(
            path, repo_root=REPO_ROOT, owner_profile_id=OWNER_ID
        )


@pytest.mark.parametrize(
    "container",
    ("prior_owner_identity_evidence", "temporal_boundary"),
)
def test_methodology_development_acceptance_rejects_nested_unknown_authority(
    tmp_path, container
):
    payload = json.loads(ACCEPTANCE.read_text())
    payload[container]["capital_deployment_authorized"] = True
    path = tmp_path / "acceptance.json"
    path.write_text(json.dumps(payload))
    with pytest.raises(ValueError, match="unknown fields|boundary"):
        validate_methodology_development_acceptance(
            path, repo_root=REPO_ROOT, owner_profile_id=OWNER_ID
        )

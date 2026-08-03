from __future__ import annotations

import json

from app.fund_policy.account_exceptions import validate_exception_register


def _register(tmp_path, exceptions):
    path = tmp_path / "exceptions.json"
    payload = {
        "schema_version": "1.1",
        "artifact": "stage_1_account_truth_exception_register",
        "owner_profile_id": "pilot_project_owner_personal_fund",
        "status": "open" if exceptions else "closed",
        "blocking_exception_count": sum(
            item["status"] == "open" and item["severity"] == "blocking"
            for item in exceptions
        ),
        "exceptions": exceptions,
    }
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path, payload


def _exception(**overrides):
    item = {
        "id": "S1-E01",
        "domain": "cash",
        "severity": "blocking",
        "status": "open",
        "owner": "reconciliation",
        "issue": "Cash is not reconciled.",
        "cause": "Broker evidence is absent.",
        "quantified_exposure": None,
        "disposition": None,
        "closure_evidence_sha256": None,
        "owner_accepted": False,
        "closure_test": "Cash roll matches by currency.",
    }
    item.update(overrides)
    return item


def test_open_register_is_valid_but_incomplete(tmp_path):
    path, _ = _register(tmp_path, [_exception()])

    result = validate_exception_register(path, expected_profile_id="pilot_project_owner_personal_fund")

    assert result.status == "open"
    assert result.complete is False
    assert result.blockers == ()
    assert result.summary["open_blocking_ids"] == ["S1-E01"]


def test_closed_exception_requires_evidence_disposition_and_acceptance(tmp_path):
    item = _exception(status="closed")
    path, payload = _register(tmp_path, [item])
    payload["status"] = "closed"
    path.write_text(json.dumps(payload), encoding="utf-8")

    result = validate_exception_register(path, expected_profile_id="pilot_project_owner_personal_fund")

    assert "S1-E01_closure_disposition_required" in result.blockers
    assert "S1-E01_closure_evidence_required" in result.blockers
    assert "S1-E01_owner_acceptance_required" in result.blockers
    assert "S1-E01_quantified_exposure_required_for_closure" in result.blockers


def test_register_rejects_owner_count_and_duplicate_ids(tmp_path):
    path, payload = _register(tmp_path, [_exception(), _exception()])
    payload["owner_profile_id"] = "another_owner"
    payload["blocking_exception_count"] = 1
    path.write_text(json.dumps(payload), encoding="utf-8")

    result = validate_exception_register(path, expected_profile_id="pilot_project_owner_personal_fund")

    assert "exception_register_owner_profile_mismatch" in result.blockers
    assert "blocking_exception_count_mismatch" in result.blockers
    assert "duplicate_exception_id:S1-E01" in result.blockers

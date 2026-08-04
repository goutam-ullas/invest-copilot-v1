from __future__ import annotations

import json
import hashlib

from app.fund_policy.account_exceptions import MANDATORY_EXCEPTIONS, validate_exception_register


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


def _exception(exception_id="S1-E01", domain="source_evidence", **overrides):
    item = {
        "id": exception_id,
        "domain": domain,
        "severity": "blocking",
        "status": "open",
        "owner": "reconciliation",
        "issue": "Cash is not reconciled.",
        "cause": "Broker evidence is absent.",
        "quantified_exposure": None,
        "disposition": None,
        "closure_evidence_sha256": None,
        "closure_evidence_path": None,
        "owner_acceptance": None,
        "closure_test": "Cash roll matches by currency.",
    }
    item.update(overrides)
    return item


def _all_open():
    return [_exception(exception_id, domain) for exception_id, domain in MANDATORY_EXCEPTIONS.items()]


def test_open_register_is_valid_but_incomplete(tmp_path):
    path, _ = _register(tmp_path, _all_open())

    result = validate_exception_register(path, expected_profile_id="pilot_project_owner_personal_fund")

    assert result.status == "open"
    assert result.complete is False
    assert result.blockers == ()
    assert result.summary["open_blocking_ids"] == sorted(MANDATORY_EXCEPTIONS)


def test_closed_exception_requires_evidence_disposition_and_acceptance(tmp_path):
    exceptions = _all_open()
    exceptions[0]["status"] = "closed"
    path, payload = _register(tmp_path, exceptions)
    path.write_text(json.dumps(payload), encoding="utf-8")

    result = validate_exception_register(path, expected_profile_id="pilot_project_owner_personal_fund")

    assert "S1-E01_closure_disposition_required" in result.blockers
    assert "S1-E01_closure_evidence_required" in result.blockers
    assert "S1-E01_owner_acceptance_required" in result.blockers
    assert "S1-E01_quantified_exposure_required_for_closure" in result.blockers
    assert "S1-E01_closure_evidence_unreadable" in result.blockers


def test_register_rejects_owner_count_and_duplicate_ids(tmp_path):
    exceptions = _all_open() + [_exception()]
    path, payload = _register(tmp_path, exceptions)
    payload["owner_profile_id"] = "another_owner"
    payload["blocking_exception_count"] = 1
    path.write_text(json.dumps(payload), encoding="utf-8")

    result = validate_exception_register(path, expected_profile_id="pilot_project_owner_personal_fund")

    assert "exception_register_owner_profile_mismatch" in result.blockers
    assert "blocking_exception_count_mismatch" in result.blockers
    assert "duplicate_exception_id:S1-E01" in result.blockers


def test_register_rejects_deleted_mandatory_inventory(tmp_path):
    path, _ = _register(tmp_path, [])

    result = validate_exception_register(path, expected_profile_id="pilot_project_owner_personal_fund")

    assert result.complete is False
    assert "missing_mandatory_exception:S1-E01" in result.blockers


def test_closed_exception_binds_real_evidence_and_acceptance(tmp_path):
    evidence = tmp_path / "closure.json"
    evidence.write_text('{"reconciled": true}\n', encoding="utf-8")
    digest = hashlib.sha256(evidence.read_bytes()).hexdigest()
    acceptance_evidence = tmp_path / "owner-acceptance.json"
    acceptance_evidence.write_text(json.dumps({
        "schema_version": "1.0",
        "artifact": "stage_1_exception_owner_acceptance",
        "exception_id": "S1-E01",
        "owner_profile_id": "pilot_project_owner_personal_fund",
        "decision": "accepted",
        "accepted_at": "2026-08-03T12:00:00+00:00",
    }), encoding="utf-8")
    acceptance_digest = hashlib.sha256(acceptance_evidence.read_bytes()).hexdigest()
    exceptions = _all_open()
    exceptions[0].update({
        "status": "closed",
        "quantified_exposure": {"value": 0, "unit": "EUR"},
        "disposition": "Broker evidence received and validated.",
        "closure_evidence_path": evidence.name,
        "closure_evidence_sha256": digest,
        "owner_acceptance": {
            "accepted": True,
            "accepted_at": "2026-08-03T12:00:00+00:00",
            "accepted_by_profile_id": "pilot_project_owner_personal_fund",
            "closure_evidence_sha256": digest,
            "evidence_path": acceptance_evidence.name,
            "evidence_sha256": acceptance_digest,
        },
    })
    path, _ = _register(tmp_path, exceptions)

    result = validate_exception_register(path, expected_profile_id="pilot_project_owner_personal_fund")

    assert result.blockers == ()
    assert result.summary["closed_count"] == 1
    assert result.summary["closed_ids"] == ["S1-E01"]


def test_owner_acceptance_evidence_must_be_distinct_from_closure(tmp_path):
    evidence = tmp_path / "closure.json"
    evidence.write_text('{"reconciled": true}\n', encoding="utf-8")
    digest = hashlib.sha256(evidence.read_bytes()).hexdigest()
    exceptions = _all_open()
    exceptions[0].update({
        "status": "closed",
        "quantified_exposure": {"value": 0, "unit": "EUR"},
        "disposition": "Closed.",
        "closure_evidence_path": evidence.name,
        "closure_evidence_sha256": digest,
        "owner_acceptance": {
            "accepted": True,
            "accepted_at": "2026-08-03T12:00:00+00:00",
            "accepted_by_profile_id": "pilot_project_owner_personal_fund",
            "closure_evidence_sha256": digest,
            "evidence_path": evidence.name,
            "evidence_sha256": digest,
        },
    })
    path, _ = _register(tmp_path, exceptions)

    result = validate_exception_register(path, expected_profile_id="pilot_project_owner_personal_fund")

    assert "S1-E01_owner_acceptance_evidence_not_distinct" in result.blockers

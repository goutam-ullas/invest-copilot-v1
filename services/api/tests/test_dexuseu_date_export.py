import hashlib
import json
import stat

import pytest

from app.fund_policy import dexuseu_date_export as policy


def test_query_projects_only_dates_and_filters_values_in_sql():
    selected = policy.DATE_QUERY.split("FROM", 1)[0].lower()
    assert "observation_date" in selected
    assert "value" not in selected
    assert "value is not null" in policy.DATE_QUERY.lower()
    assert "nan" in policy.DATE_QUERY.lower()
    assert "infinity" in policy.DATE_QUERY.lower()


def test_date_payload_is_canonical_rfc4180():
    payload = policy.date_payload(("2026-01-30", "2026-02-27"))
    assert payload == b"observation_date\r\n2026-01-30\r\n2026-02-27\r\n"


def test_secure_write_requires_private_truth_and_mode_600(tmp_path):
    root = tmp_path / ".fund-account-truth" / "owner"
    target = root / "market-data" / "dates.csv"
    policy._secure_write(target, b"observation_date\r\n", private_root=root)
    assert stat.S_IMODE(target.stat().st_mode) == 0o600
    assert stat.S_IMODE(target.parent.stat().st_mode) == 0o700
    with pytest.raises(ValueError, match="private fund truth"):
        policy._secure_write(tmp_path / "public.csv", b"x", private_root=root)


def test_manifest_validation_rejects_wrong_hash():
    payload = {
        "artifact": "fund_macro_vintage_manifest",
        "source_id": "fred_alfred",
        "series_ids": ["DEXUSEU"],
        "archive_class": "normalized_baseline",
        "manifest_hash": "0" * 64,
    }
    with pytest.raises(ValueError, match="manifest hash"):
        policy._validate_manifest(payload)


def test_attestation_validator_fails_when_binding_changes(tmp_path):
    bound = tmp_path / "bound.txt"
    bound.write_text("a")
    private_root = tmp_path / "services/api/.fund-account-truth/pilot_project_owner_personal_fund"
    private_path = private_root / "market-data/dates.csv"
    private_path.parent.mkdir(parents=True)
    private_path.write_bytes(b"observation_date\r\n2026-01-30\r\n")
    private_path.chmod(0o600)
    payload = {
        "schema_version": "1.0", "artifact": "stage3_dexuseu_date_export_attestation",
        "as_of_date": "2026-08-08", "owner_profile_id": "pilot_project_owner_personal_fund",
        "status": "complete", "purpose": "test",
        "bindings": {"x": {"path": "bound.txt", "sha256": hashlib.sha256(b"a").hexdigest()}},
        "database_identity": {},
        "source_scope": {"manifest_hash": policy.MANIFEST_HASH, "series_id": "DEXUSEU"},
        "extraction_contract": {"query_version": policy.QUERY_VERSION, "query_sha256": policy.query_sha256(), "SQL_returns_value_column": False, "filtering_occurs_inside_SQL": True},
        "private_payload": {"path": str(private_path.relative_to(tmp_path)), "sha256": hashlib.sha256(private_path.read_bytes()).hexdigest(), "row_count": 1},
        "verification": {"repeat_read_match": True},
        "authority": {"value_access_authorized": False},
    }
    assert policy.validate_attestation(payload, repo_root=tmp_path)["valid"] is True
    bound.write_text("changed")
    with pytest.raises(ValueError, match="binding differs"):
        policy.validate_attestation(payload, repo_root=tmp_path)


def test_repository_attestation_validates():
    payload = json.loads((
        policy.REPO_ROOT / "docs/fund/stage3-dexuseu-date-export-attestation-2026-08-08.json"
    ).read_text())
    result = policy.validate_attestation(payload)
    assert result["date_row_count"] == 3096
    assert result["payload_sha256"] == "f90e5a2b1bd382ce4bf8bb0f37caaa0210b381257fd026c96254a62a41a4515d"

from __future__ import annotations

import csv
import hashlib
import json

import pytest

from app.fund_policy.account_evidence import (
    REQUIRED_COLUMN_GROUPS,
    REQUIRED_SECTIONS,
    validate_evidence_manifest,
)


def _headers(section: str) -> list[str]:
    return [alternatives[0] for alternatives in REQUIRED_COLUMN_GROUPS[section]]


def _bundle(tmp_path):
    files = []
    for section in sorted(REQUIRED_SECTIONS):
        path = tmp_path / f"{section}.csv"
        headers = _headers(section)
        row = {header: "value" for header in headers}
        if "accountid" in row:
            row["accountid"] = "private-account-1"
        for field in ("reportdate", "tradedate", "date", "todate"):
            if field in row:
                row[field] = "2026-07-31"
        if "fromdate" in row:
            row["fromdate"] = "2024-01-01"
        with path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=headers)
            writer.writeheader()
            writer.writerow(row)
        files.append({
            "section": section,
            "path": path.name,
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        })
    manifest = {
        "schema_version": "1.0",
        "owner_profile_id": "pilot_project_owner_personal_fund",
        "source_provider": "IBKR Ireland",
        "account_inception_date": "2024-01-01",
        "coverage_start": "2024-01-01",
        "coverage_end": "2026-07-31",
        "complete_since_account_inception": True,
        "expected_account_count": 1,
        "files": files,
    }
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    return manifest_path, manifest


def test_complete_evidence_bundle_returns_redacted_lineage(tmp_path):
    manifest_path, _ = _bundle(tmp_path)

    result = validate_evidence_manifest(
        manifest_path, expected_profile_id="pilot_project_owner_personal_fund"
    )
    rendered = json.dumps(result.to_dict())

    assert result.complete is True
    assert result.status == "validated"
    assert result.blockers == ()
    assert result.summary["section_count"] == len(REQUIRED_SECTIONS)
    assert result.summary["raw_records_included"] is False
    assert result.summary["account_ids_included"] is False
    assert "private-account-1" not in rendered


def test_manifest_rejects_owner_hash_and_section_failures(tmp_path):
    manifest_path, manifest = _bundle(tmp_path)
    manifest["files"] = manifest["files"][:-1]
    manifest["files"][0]["sha256"] = "0" * 64
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    result = validate_evidence_manifest(manifest_path, expected_profile_id="another_owner")

    assert result.complete is False
    assert "evidence_owner_profile_mismatch" in result.blockers
    assert any(item.startswith("missing_evidence_section:") for item in result.blockers)
    assert any(item.endswith("_sha256_mismatch") for item in result.blockers)


def test_manifest_rejects_path_escape_and_symlink(tmp_path):
    manifest_path, manifest = _bundle(tmp_path)
    first = manifest["files"][0]
    first["path"] = "../outside.csv"
    second = manifest["files"][1]
    target = tmp_path / second["path"]
    link = tmp_path / "linked.csv"
    try:
        link.symlink_to(target)
    except OSError:
        pytest.skip("symlinks unavailable")
    second["path"] = link.name
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    result = validate_evidence_manifest(
        manifest_path, expected_profile_id="pilot_project_owner_personal_fund"
    )

    assert any(item.endswith("_path_outside_manifest_directory") for item in result.blockers)
    assert any(item.endswith("_file_missing_or_symlinked") for item in result.blockers)


def test_manifest_rejects_missing_required_csv_columns(tmp_path):
    manifest_path, manifest = _bundle(tmp_path)
    item = next(entry for entry in manifest["files"] if entry["section"] == "open_positions_lots")
    path = tmp_path / item["path"]
    path.write_text("accountid,reportdate\nprivate-account-1,2026-07-31\n", encoding="utf-8")
    item["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    result = validate_evidence_manifest(
        manifest_path, expected_profile_id="pilot_project_owner_personal_fund"
    )

    assert result.complete is False
    assert any(item.startswith("open_positions_lots_missing_column:") for item in result.blockers)

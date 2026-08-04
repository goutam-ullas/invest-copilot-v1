from __future__ import annotations

import csv
import hashlib
import json
from datetime import date, datetime, timezone
from pathlib import Path

import pytest

from app.fund_policy.account_evidence import (
    REQUIRED_COLUMN_GROUPS,
    REQUIRED_SECTIONS,
    _validate_csv_bytes,
    validate_evidence_manifest as _validate_evidence_manifest,
)
from app.fund_policy.provider_identity import ProviderIdentityValidation
from app.integrations.ibkr.activity_csv import REQUIRED_ARCHIVE_SECTIONS

IBKR_FIXTURES = Path(__file__).parent / "fixtures" / "ibkr"
TEST_PROVIDER_IDENTITY = ProviderIdentityValidation(
    verified=True,
    retrieved_at=datetime(2026, 7, 31, 17, 0, tzinfo=timezone.utc),
    account_authorization_pairs=frozenset({("provider-account-1", "authorization-1")}),
    canonical_brokerage_ids=frozenset({"ibkr-provider-id"}),
    blockers=(),
    native_account_numbers=frozenset({"private-account-1"}),
)


def validate_evidence_manifest(manifest_path, **kwargs):
    kwargs.setdefault("expected_owner_email", "contact@example.com")
    kwargs.setdefault(
        "expected_connection_pairs", [("provider-account-1", "authorization-1")]
    )
    kwargs.setdefault("provider_identity", TEST_PROVIDER_IDENTITY)
    kwargs.setdefault("audit_as_of", "2026-08-03T12:00:00+00:00")
    return _validate_evidence_manifest(manifest_path, **kwargs)


def _headers(section: str) -> list[str]:
    return [alternatives[0] for alternatives in REQUIRED_COLUMN_GROUPS[section]]


def test_required_headers_track_current_ibkr_flex_field_names():
    assert set(_headers("account_information")) == {
        "accountid", "currency", "dateopened",
    }
    assert set(_headers("fx_rates")) == {"datetime", "fromcurrency", "tocurrency", "rate"}
    assert {
        "fromdate", "todate", "interestaccrual", "accrualreversal",
    }.issubset(_headers("interest_accruals"))
    assert {
        "datetime", "settledate", "tradeamount", "transactionid",
    }.issubset(_headers("unbooked_trades"))
    assert {
        "stage", "tradedate", "targetsettlement", "tradeamount",
    }.issubset(_headers("unsettled_transfers"))
    assert {"ibcommission", "taxes"}.issubset(_headers("trades"))
    assert {"totalrealizedpnl", "totalunrealizedpnl", "totalfifopnl"}.issubset(
        _headers("realized_performance")
    )


def _value(header: str) -> str:
    if header == "accountid":
        return "private-account-1"
    if header == "dateopened":
        return "2024-01-01"
    if header in {
        "reportdate", "tradedate", "settledatetarget", "todate", "datetime",
        "settledate", "targetsettlement", "exdate", "paydate",
    }:
        return "2026-07-31"
    if header == "fromdate":
        return "2024-01-01"
    if header == "opendatetime":
        return "2025-01-01"
    if "currency" in header:
        return "EUR" if header != "fromcurrency" else "USD"
    if header in {"buysell"}:
        return "BUY"
    if header == "opencloseindicator":
        return "OPEN"
    if header == "side":
        return "LONG"
    if header == "levelofdetail":
        return "LOT"
    if header == "direction":
        return "IN"
    if header in {"symbol"}:
        return "TEST"
    if header in {"conid", "tradeid", "transactionid"}:
        return "123"
    if header in {"assetclass", "type", "description", "activitydescription", "isin"}:
        return "TEST"
    return "1"


def _bundle(tmp_path):
    files = []
    for section in sorted(REQUIRED_SECTIONS):
        path = tmp_path / f"{section}.csv"
        headers = _headers(section)
        row = {header: _value(header) for header in headers}
        headers.append("evidencesection")
        row["evidencesection"] = section
        with path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=headers)
            writer.writeheader()
            writer.writerow(row)
        files.append({
            "section": section,
            "path": path.name,
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        })
    provider = {
        "schema_version": "1.0",
        "source_provider": "SnapTrade",
        "canonical_brokerage_ids": ["ibkr-provider-id"],
        "native_account_numbers": ["private-account-1"],
        "retrieved_at": "2026-07-31T18:00:00+00:00",
        "account_authorization_pairs": [{
            "provider_account_id": "provider-account-1",
            "authorization_id": "authorization-1",
        }],
    }
    provider_path = tmp_path / "snaptrade_scope.json"
    provider_path.write_text(json.dumps(provider), encoding="utf-8")
    provider_digest = hashlib.sha256(provider_path.read_bytes()).hexdigest()
    owner_confirmation = {
        "schema_version": "1.0",
        "owner_profile_id": "pilot_project_owner_personal_fund",
        "accepted_by_profile_id": "pilot_project_owner_personal_fund",
        "accepted_at": "2026-07-31T19:00:00+00:00",
        "canonical_brokerage_id": "interactive_brokers",
        "legal_custodian": "Interactive Brokers Ireland Limited",
        "account_ids": ["private-account-1"],
        "provider_evidence_sha256": provider_digest,
    }
    owner_path = tmp_path / "owner_scope_confirmation.json"
    owner_path.write_text(json.dumps(owner_confirmation), encoding="utf-8")
    manifest = {
        "schema_version": "1.1",
        "owner_profile_id": "pilot_project_owner_personal_fund",
        "source_provider": "IBKR Ireland",
        "account_inception_date": "2024-01-01",
        "coverage_start": "2024-01-01",
        "coverage_end": "2026-07-31",
        "complete_since_account_inception": True,
        "expected_account_count": 1,
        "account_scope_evidence": {
            "provider_path": provider_path.name,
            "provider_sha256": provider_digest,
            "owner_confirmation_path": owner_path.name,
            "owner_confirmation_sha256": hashlib.sha256(owner_path.read_bytes()).hexdigest(),
        },
        "files": files,
    }
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    return manifest_path, manifest


def test_complete_evidence_bundle_returns_redacted_lineage(tmp_path):
    manifest_path, _ = _bundle(tmp_path)

    result = validate_evidence_manifest(
        manifest_path,
        expected_profile_id="pilot_project_owner_personal_fund",
        expected_account_ids=["private-account-1"],
    )
    rendered = json.dumps(result.to_dict())

    assert result.complete is True
    assert result.status == "intake_validated"
    assert result.blockers == ()
    assert result.summary["section_count"] == len(REQUIRED_SECTIONS)
    assert result.summary["raw_records_included"] is False
    assert result.summary["account_ids_included"] is False
    assert "private-account-1" not in rendered
    assert "account_fingerprints" not in rendered


def test_manifest_rejects_owner_hash_and_section_failures(tmp_path):
    manifest_path, manifest = _bundle(tmp_path)
    manifest["files"] = manifest["files"][:-1]
    manifest["files"][0]["sha256"] = "0" * 64
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    result = validate_evidence_manifest(
        manifest_path,
        expected_profile_id="another_owner",
        expected_account_ids=["private-account-1"],
    )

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
        manifest_path,
        expected_profile_id="pilot_project_owner_personal_fund",
        expected_account_ids=["private-account-1"],
    )

    assert any(item.endswith("_unsafe_relative_path") for item in result.blockers)
    assert any(item.endswith("_file_missing_or_unsafe") for item in result.blockers)


def test_manifest_rejects_missing_required_csv_columns(tmp_path):
    manifest_path, manifest = _bundle(tmp_path)
    item = next(entry for entry in manifest["files"] if entry["section"] == "open_positions_lots")
    path = tmp_path / item["path"]
    path.write_text("accountid,reportdate\nprivate-account-1,2026-07-31\n", encoding="utf-8")
    item["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    result = validate_evidence_manifest(
        manifest_path,
        expected_profile_id="pilot_project_owner_personal_fund",
        expected_account_ids=["private-account-1"],
    )

    assert result.complete is False
    assert any(item.startswith("open_positions_lots_missing_column:") for item in result.blockers)


def test_manifest_rejects_wrong_account_scope_and_header_only_sections(tmp_path):
    manifest_path, manifest = _bundle(tmp_path)
    wrong_item = next(entry for entry in manifest["files"] if entry["section"] == "trades")
    wrong_path = tmp_path / wrong_item["path"]
    wrong_path.write_text(
        wrong_path.read_text(encoding="utf-8").replace("private-account-1", "other-account"),
        encoding="utf-8",
    )
    wrong_item["sha256"] = hashlib.sha256(wrong_path.read_bytes()).hexdigest()
    empty_item = next(entry for entry in manifest["files"] if entry["section"] == "cash_transactions")
    empty_path = tmp_path / empty_item["path"]
    empty_path.write_text(empty_path.read_text(encoding="utf-8").splitlines()[0] + "\n", encoding="utf-8")
    empty_item["sha256"] = hashlib.sha256(empty_path.read_bytes()).hexdigest()
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    result = validate_evidence_manifest(
        manifest_path,
        expected_profile_id="pilot_project_owner_personal_fund",
        expected_account_ids=["private-account-1"],
    )

    assert "trades_account_scope_mismatch" in result.blockers
    assert "cash_transactions_broker_rows_required_for_scope_or_no_activity_evidence" in result.blockers
    assert "cash_transactions_account_scope_mismatch" in result.blockers


def test_manifest_accepts_hashed_broker_native_no_activity_evidence(tmp_path):
    manifest_path, manifest = _bundle(tmp_path)
    section = "transfers"
    item = next(entry for entry in manifest["files"] if entry["section"] == section)
    csv_path = tmp_path / item["path"]
    csv_path.write_text(",".join(_headers(section)) + "\n", encoding="utf-8")
    item["sha256"] = hashlib.sha256(csv_path.read_bytes()).hexdigest()
    xml = b"""<FlexQueryResponse><FlexStatements>
      <FlexStatement accountId="private-account-1" fromDate="20240101" toDate="20260731">
        <Transfers />
      </FlexStatement>
    </FlexStatements></FlexQueryResponse>"""
    xml_path = tmp_path / "activity.xml"
    xml_path.write_bytes(xml)
    manifest["broker_native_no_activity_evidence"] = [{
        "section": section,
        "container_tag": "Transfers",
        "row_tag": "Transfer",
        "sources": [{
            "path": xml_path.name,
            "sha256": hashlib.sha256(xml).hexdigest(),
        }],
    }]
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    result = validate_evidence_manifest(
        manifest_path,
        expected_profile_id="pilot_project_owner_personal_fund",
        expected_account_ids=["private-account-1"],
    )

    assert result.complete is True
    assert not any(blocker.startswith("transfers_") for blocker in result.blockers)


def test_manifest_accepts_owner_confirmed_archive_identifier_lineage(tmp_path):
    manifest_path, manifest = _bundle(tmp_path)
    current, historical = "U1234567", "U7654321"
    for item in manifest["files"]:
        path = tmp_path / item["path"]
        path.write_text(
            path.read_text(encoding="utf-8")
            .replace("private-account-1", current)
            .replace("2024-01-01", "2023-01-08"),
            encoding="utf-8",
        )
        item["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    provider_path = tmp_path / manifest["account_scope_evidence"]["provider_path"]
    provider = json.loads(provider_path.read_text(encoding="utf-8"))
    provider["native_account_numbers"] = [current]
    provider_path.write_text(json.dumps(provider), encoding="utf-8")
    provider_digest = hashlib.sha256(provider_path.read_bytes()).hexdigest()
    manifest["account_scope_evidence"]["provider_sha256"] = provider_digest
    owner_path = tmp_path / manifest["account_scope_evidence"]["owner_confirmation_path"]
    owner = json.loads(owner_path.read_text(encoding="utf-8"))
    owner["account_ids"] = [current]
    owner["account_identifier_lineage"] = [{
        "current_account_id": current,
        "historical_account_ids": [historical],
        "relationship": "broker_technical_identifier_change",
        "owner_confirmed": True,
    }]
    owner["provider_evidence_sha256"] = provider_digest
    owner_path.write_text(json.dumps(owner), encoding="utf-8")
    manifest["account_scope_evidence"]["owner_confirmation_sha256"] = hashlib.sha256(
        owner_path.read_bytes()
    ).hexdigest()
    archive_path = tmp_path / "annual.csv"
    with archive_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        for section in sorted(REQUIRED_ARCHIVE_SECTIONS):
            if section in {"Account Information", "Statement"}:
                writer.writerow([section, "Header", "Field Name", "Field Value"])
                if section == "Account Information":
                    writer.writerow([section, "Data", "Accounts Included", f"{current}, {historical}"])
                else:
                    writer.writerow([section, "Data", "Period", "January 1, 2023 - December 31, 2023"])
            else:
                writer.writerow([section, "Header", "Account"])
                writer.writerow([section, "Data", current])
    manifest.update({
        "account_inception_date": "2023-01-08",
        "coverage_start": "2023-01-08",
        "online_coverage_start": "2024-01-01",
        "broker_native_archive_evidence": {
            "format": "ibkr_activity_statement_csv",
            "path": archive_path.name,
            "sha256": hashlib.sha256(archive_path.read_bytes()).hexdigest(),
            "required_start": "2023-01-08",
            "required_end": "2023-12-31",
        },
    })
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    result = validate_evidence_manifest(
        manifest_path,
        expected_profile_id="pilot_project_owner_personal_fund",
        expected_account_ids=[current],
        provider_identity=ProviderIdentityValidation(
            verified=True,
            retrieved_at=TEST_PROVIDER_IDENTITY.retrieved_at,
            account_authorization_pairs=TEST_PROVIDER_IDENTITY.account_authorization_pairs,
            canonical_brokerage_ids=TEST_PROVIDER_IDENTITY.canonical_brokerage_ids,
            blockers=(),
            native_account_numbers=frozenset({current}),
        ),
    )

    assert result.complete is True
    assert result.summary["archive_bridge"]["account_scope_count"] == 2
    assert current not in json.dumps(result.to_dict())
    assert historical not in json.dumps(result.to_dict())


def test_manifest_rejects_no_activity_claim_when_broker_xml_contains_row(tmp_path):
    manifest_path, manifest = _bundle(tmp_path)
    section = "transfers"
    item = next(entry for entry in manifest["files"] if entry["section"] == section)
    csv_path = tmp_path / item["path"]
    csv_path.write_text(",".join(_headers(section)) + "\n", encoding="utf-8")
    item["sha256"] = hashlib.sha256(csv_path.read_bytes()).hexdigest()
    xml = b"""<FlexQueryResponse><FlexStatements>
      <FlexStatement accountId="private-account-1" fromDate="20240101" toDate="20260731">
        <Transfers><Transfer accountId="private-account-1" /></Transfers>
      </FlexStatement>
    </FlexStatements></FlexQueryResponse>"""
    xml_path = tmp_path / "activity.xml"
    xml_path.write_bytes(xml)
    manifest["broker_native_no_activity_evidence"] = [{
        "section": section,
        "container_tag": "Transfers",
        "row_tag": "Transfer",
        "sources": [{
            "path": xml_path.name,
            "sha256": hashlib.sha256(xml).hexdigest(),
        }],
    }]
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    result = validate_evidence_manifest(
        manifest_path,
        expected_profile_id="pilot_project_owner_personal_fund",
        expected_account_ids=["private-account-1"],
    )

    assert "transfers_broker_native_no_activity_not_proven" in result.blockers
    assert "transfers_broker_rows_required_for_scope_or_no_activity_evidence" in result.blockers


def test_manifest_rejects_duplicate_path_and_duplicate_content(tmp_path):
    manifest_path, manifest = _bundle(tmp_path)
    first, second, third = manifest["files"][:3]
    second["path"] = first["path"]
    second["sha256"] = first["sha256"]
    third_path = tmp_path / third["path"]
    first_path = tmp_path / first["path"]
    third_path.write_bytes(first_path.read_bytes())
    third["sha256"] = first["sha256"]
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    result = validate_evidence_manifest(
        manifest_path,
        expected_profile_id="pilot_project_owner_personal_fund",
        expected_account_ids=["private-account-1"],
    )

    assert any(item.endswith("_duplicate_evidence_path") for item in result.blockers)
    assert any(item.endswith("_duplicate_evidence_content") for item in result.blockers)


def test_manifest_rejects_bad_dates_numbers_and_utf8(tmp_path):
    manifest_path, manifest = _bundle(tmp_path)
    nav_item = next(entry for entry in manifest["files"] if entry["section"] == "nav_summary")
    nav_path = tmp_path / nav_item["path"]
    content = nav_path.read_text(encoding="utf-8").replace("2026-07-31", "2026-08-01", 1)
    content = content.replace(",1,", ",not-a-number,", 1)
    nav_path.write_text(content, encoding="utf-8")
    nav_item["sha256"] = hashlib.sha256(nav_path.read_bytes()).hexdigest()
    trades_item = next(entry for entry in manifest["files"] if entry["section"] == "trades")
    trades_path = tmp_path / trades_item["path"]
    trades_path.write_bytes(b"\xff\xfe")
    trades_item["sha256"] = hashlib.sha256(trades_path.read_bytes()).hexdigest()
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    result = validate_evidence_manifest(
        manifest_path,
        expected_profile_id="pilot_project_owner_personal_fund",
        expected_account_ids=["private-account-1"],
    )

    assert "nav_summary_date_outside_manifest_coverage" in result.blockers
    assert any(item.startswith("nav_summary_invalid_number:") for item in result.blockers)
    assert "trades_invalid_utf8" in result.blockers


def test_manifest_rejects_oversized_files(tmp_path, monkeypatch):
    manifest_path, _ = _bundle(tmp_path)
    import app.fund_policy.account_evidence as evidence_module
    monkeypatch.setattr(evidence_module, "MAX_EVIDENCE_FILE_BYTES", 32)

    result = validate_evidence_manifest(
        manifest_path,
        expected_profile_id="pilot_project_owner_personal_fund",
        expected_account_ids=["private-account-1"],
    )

    assert any(item.endswith("_file_size_limit_exceeded") for item in result.blockers)


def test_manifest_rejects_declared_coverage_not_proven_by_account_information(tmp_path):
    manifest_path, manifest = _bundle(tmp_path)
    item = next(entry for entry in manifest["files"] if entry["section"] == "account_information")
    path = tmp_path / item["path"]
    path.write_text(
        path.read_text(encoding="utf-8").replace("2024-01-01", "2025-01-01"),
        encoding="utf-8",
    )
    item["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    result = validate_evidence_manifest(
        manifest_path,
        expected_profile_id="pilot_project_owner_personal_fund",
        expected_account_ids=["private-account-1"],
    )

    assert "account_information_coverage_mismatch" in result.blockers


def test_manifest_rejects_mixed_unscoped_or_partial_rows(tmp_path):
    manifest_path, manifest = _bundle(tmp_path)
    item = next(entry for entry in manifest["files"] if entry["section"] == "trades")
    path = tmp_path / item["path"]
    with path.open("r", encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
        headers = list(rows[0])
    second = dict(rows[0])
    second["accountid"] = ""
    second["tradeid"] = ""
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=headers)
        writer.writeheader()
        writer.writerows([rows[0], second])
    item["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    result = validate_evidence_manifest(
        manifest_path,
        expected_profile_id="pilot_project_owner_personal_fund",
        expected_account_ids=["private-account-1"],
    )

    assert "trades_required_value_missing:accountid" in result.blockers
    assert "trades_required_value_missing:tradeid" in result.blockers


def test_manifest_rejects_invalid_economic_ranges_and_duplicate_headers(tmp_path):
    manifest_path, manifest = _bundle(tmp_path)
    item = next(entry for entry in manifest["files"] if entry["section"] == "fx_rates")
    path = tmp_path / item["path"]
    path.write_text(
        path.read_text(encoding="utf-8").replace(",1,fx_rates", ",-1,fx_rates"),
        encoding="utf-8",
    )
    item["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    nav_item = next(entry for entry in manifest["files"] if entry["section"] == "nav_summary")
    nav_path = tmp_path / nav_item["path"]
    lines = nav_path.read_text(encoding="utf-8").splitlines()
    lines[0] += ",Total"
    lines[1] += ",1"
    nav_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    nav_item["sha256"] = hashlib.sha256(nav_path.read_bytes()).hexdigest()
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    result = validate_evidence_manifest(
        manifest_path,
        expected_profile_id="pilot_project_owner_personal_fund",
        expected_account_ids=["private-account-1"],
    )

    assert "fx_rates_invalid_economic_range:rate" in result.blockers
    assert "nav_summary_duplicate_normalized_header" in result.blockers


def test_future_pay_and_settlement_dates_are_valid_effective_dates(tmp_path):
    manifest_path, manifest = _bundle(tmp_path)
    for section, field in (
        ("open_dividend_accruals", "paydate"),
        ("unsettled_transfers", "targetsettlement"),
    ):
        item = next(entry for entry in manifest["files"] if entry["section"] == section)
        path = tmp_path / item["path"]
        with path.open("r", encoding="utf-8", newline="") as handle:
            rows = list(csv.DictReader(handle))
            headers = list(rows[0])
        rows[0][field] = "2026-08-05"
        with path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=headers)
            writer.writeheader()
            writer.writerows(rows)
        item["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    result = validate_evidence_manifest(
        manifest_path,
        expected_profile_id="pilot_project_owner_personal_fund",
        expected_account_ids=["private-account-1"],
    )

    assert not any("date_outside_manifest_coverage" in item for item in result.blockers)


def test_sanitized_current_ibkr_trade_and_performance_headers_validate(tmp_path):
    manifest_path, manifest = _bundle(tmp_path)
    replacements = {
        "trades": {
            "ibcommission": "IB Commission",
            "taxes": "Taxes",
            "settledatetarget": "Settle Date Target",
            "opencloseindicator": "Open/Close Indicator",
        },
        "realized_performance": {
            "realizedshorttermprofit": "Realized Short Term Profit",
            "realizedshorttermloss": "Realized Short Term Loss",
            "realizedlongtermprofit": "Realized Long Term Profit",
            "realizedlongtermloss": "Realized Long Term Loss",
            "totalrealizedpnl": "Total Realized PNL",
            "totalunrealizedpnl": "Total Unrealized PNL",
            "totalfifopnl": "Total FIFO PNL",
        },
    }
    for section, aliases in replacements.items():
        item = next(entry for entry in manifest["files"] if entry["section"] == section)
        path = tmp_path / item["path"]
        with path.open("r", encoding="utf-8", newline="") as handle:
            rows = list(csv.DictReader(handle))
        headers = [aliases.get(header, header) for header in rows[0]]
        rendered_row = {aliases.get(key, key): value for key, value in rows[0].items()}
        with path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=headers)
            writer.writeheader()
            writer.writerow(rendered_row)
        item["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    result = validate_evidence_manifest(
        manifest_path,
        expected_profile_id="pilot_project_owner_personal_fund",
        expected_account_ids=["private-account-1"],
    )

    assert result.complete is True


def test_cash_trade_does_not_require_open_close_indicator(tmp_path):
    manifest_path, manifest = _bundle(tmp_path)
    item = next(entry for entry in manifest["files"] if entry["section"] == "trades")
    path = tmp_path / item["path"]
    with path.open("r", encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
        headers = list(rows[0])
    rows[0]["assetclass"] = "CASH"
    rows[0]["opencloseindicator"] = ""
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=headers)
        writer.writeheader()
        writer.writerows(rows)
    item["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    result = validate_evidence_manifest(
        manifest_path,
        expected_profile_id="pilot_project_owner_personal_fund",
        expected_account_ids=["private-account-1"],
    )

    assert result.complete is True


def test_checked_in_ibkr_conditional_row_fixtures_validate():
    fixtures = {
        "account_information": "account_information_ibie.csv",
        "statement_of_funds": "statement_of_funds_credit.csv",
        "trades": "opening_trade.csv",
        "open_positions_lots": "acats_open_position.csv",
        "transfers": "cash_transfer.csv",
    }
    for section, filename in fixtures.items():
        _summary, accounts, blockers = _validate_csv_bytes(
            (IBKR_FIXTURES / filename).read_bytes(),
            section,
            {"private-account-1"},
            date(2024, 1, 1),
            date(2026, 7, 31),
            "contact@example.com",
        )
        assert accounts == {"private-account-1"}
        assert blockers == [], (section, blockers)


def test_malformed_iso_prefix_is_not_accepted_as_a_date(tmp_path):
    manifest_path, manifest = _bundle(tmp_path)
    item = next(entry for entry in manifest["files"] if entry["section"] == "nav_summary")
    path = tmp_path / item["path"]
    path.write_text(
        path.read_text(encoding="utf-8").replace(
            "2026-07-31", "2026-07-31-not-a-valid-IBKR-time", 1
        ),
        encoding="utf-8",
    )
    item["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    result = validate_evidence_manifest(
        manifest_path,
        expected_profile_id="pilot_project_owner_personal_fund",
        expected_account_ids=["private-account-1"],
    )

    assert "nav_summary_invalid_date:reportdate" in result.blockers


def test_scope_requires_provider_identity_authorization_and_owner_hash_binding(tmp_path):
    manifest_path, manifest = _bundle(tmp_path)
    scope = manifest["account_scope_evidence"]
    provider_path = tmp_path / scope["provider_path"]
    provider = json.loads(provider_path.read_text(encoding="utf-8"))
    provider["canonical_brokerage_ids"] = ["mislabeled-broker"]
    provider["account_authorization_pairs"] = [{
        "provider_account_id": "provider-account-1",
        "authorization_id": "wrong-authorization",
    }]
    provider_path.write_text(json.dumps(provider), encoding="utf-8")
    scope["provider_sha256"] = hashlib.sha256(provider_path.read_bytes()).hexdigest()
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    result = validate_evidence_manifest(
        manifest_path,
        expected_profile_id="pilot_project_owner_personal_fund",
        expected_account_ids=["private-account-1"],
        expected_connection_pairs=[("provider-account-1", "active-authorization")],
    )

    assert "account_scope_provider_brokerage_mismatch" in result.blockers
    assert "account_scope_provider_connection_pairs_mismatch" in result.blockers
    assert "account_scope_owner_provider_hash_mismatch" in result.blockers


def test_scope_rejects_provider_and_owner_timestamps_after_audit(tmp_path):
    manifest_path, manifest = _bundle(tmp_path)
    scope = manifest["account_scope_evidence"]
    provider_path = tmp_path / scope["provider_path"]
    provider = json.loads(provider_path.read_text(encoding="utf-8"))
    provider["retrieved_at"] = "2027-01-01T10:00:00+00:00"
    provider_path.write_text(json.dumps(provider), encoding="utf-8")
    provider_digest = hashlib.sha256(provider_path.read_bytes()).hexdigest()
    scope["provider_sha256"] = provider_digest
    owner_path = tmp_path / scope["owner_confirmation_path"]
    owner = json.loads(owner_path.read_text(encoding="utf-8"))
    owner["accepted_at"] = "2027-01-01T11:00:00+00:00"
    owner["provider_evidence_sha256"] = provider_digest
    owner_path.write_text(json.dumps(owner), encoding="utf-8")
    scope["owner_confirmation_sha256"] = hashlib.sha256(owner_path.read_bytes()).hexdigest()
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    future_identity = ProviderIdentityValidation(
        verified=True,
        retrieved_at=datetime(2027, 1, 1, 9, 0, tzinfo=timezone.utc),
        account_authorization_pairs=TEST_PROVIDER_IDENTITY.account_authorization_pairs,
        canonical_brokerage_ids=TEST_PROVIDER_IDENTITY.canonical_brokerage_ids,
        blockers=(),
        native_account_numbers=TEST_PROVIDER_IDENTITY.native_account_numbers,
    )

    result = validate_evidence_manifest(
        manifest_path,
        expected_profile_id="pilot_project_owner_personal_fund",
        expected_account_ids=["private-account-1"],
        provider_identity=future_identity,
    )

    assert "authenticated_snaptrade_identity_time_invalid" in result.blockers
    assert "account_scope_provider_evidence_stale_or_undated" in result.blockers
    assert "account_scope_owner_acceptance_invalid" in result.blockers

"""Fail-closed intake validation for private Stage 1 broker evidence.

Raw statements remain outside git. This module verifies a versioned manifest,
file containment, hashes, CSV headers, account scope, and declared coverage. It
returns redacted lineage only and never returns statement rows or account IDs.
"""

from __future__ import annotations

import csv
import hashlib
import json
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Mapping


EVIDENCE_SCHEMA_VERSION = "1.0"
REQUIRED_SECTIONS = {
    "account_information",
    "nav_summary",
    "cash_report",
    "open_positions_lots",
    "trades",
    "cash_transactions",
    "corporate_actions",
    "transfers",
    "realized_performance",
    "fx_rates",
}
REQUIRED_COLUMN_GROUPS: dict[str, tuple[tuple[str, ...], ...]] = {
    "account_information": (("accountid",), ("basecurrency",), ("fromdate",), ("todate",)),
    "nav_summary": (("accountid",), ("reportdate",), ("total", "totalnav", "netassetvalue")),
    "cash_report": (("accountid",), ("currency",), ("endingcash", "endingsettledcash")),
    "open_positions_lots": (
        ("accountid",), ("reportdate",), ("currency",), ("symbol",), ("quantity",),
        ("markprice",), ("positionvalue",), ("costbasismoney",), ("levelofdetail",),
    ),
    "trades": (
        ("accountid",), ("currency",), ("symbol",), ("tradeid",), ("tradedate",),
        ("quantity",), ("tradeprice",), ("proceeds",), ("netcash",), ("buysell",),
    ),
    "cash_transactions": (("accountid",), ("currency",), ("reportdate",), ("type",), ("amount",)),
    "corporate_actions": (
        ("accountid",), ("currency",), ("reportdate",), ("description",),
        ("quantity",), ("proceeds",), ("realizedpl", "realizedpnl"),
    ),
    "transfers": (
        ("accountid",), ("currency",), ("reportdate",), ("type",),
        ("quantity", "cashtransfer", "amount"),
    ),
    "realized_performance": (
        ("accountid",), ("currency",), ("symbol",), ("reportdate",),
        ("realizedpl", "realizedpnl"),
    ),
    "fx_rates": (("reportdate",), ("fromcurrency",), ("tocurrency",), ("rate",)),
}
_DATE_COLUMNS = ("reportdate", "tradedate", "date", "todate")


def _normalized(value: str) -> str:
    return re.sub(r"[^a-z0-9]", "", str(value).strip().lower())


def _parse_date(value: Any) -> date | None:
    raw = str(value or "").strip()
    if not raw:
        return None
    for candidate in (raw[:10], raw[:8]):
        try:
            if len(candidate) == 8 and candidate.isdigit():
                return date(int(candidate[:4]), int(candidate[4:6]), int(candidate[6:8]))
            return date.fromisoformat(candidate)
        except ValueError:
            continue
    return None


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _account_fingerprint(profile_id: str, account_id: str) -> str:
    return hashlib.sha256(f"{profile_id}|{account_id}".encode("utf-8")).hexdigest()[:16]


@dataclass(frozen=True)
class EvidenceValidation:
    status: str
    complete: bool
    blockers: tuple[str, ...]
    summary: Mapping[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "complete": self.complete,
            "blockers": list(self.blockers),
            "summary": dict(self.summary),
        }


def _validate_csv(
    path: Path, section: str, profile_id: str
) -> tuple[dict[str, Any], list[str]]:
    blockers: list[str] = []
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        headers = {_normalized(value) for value in (reader.fieldnames or [])}
        for alternatives in REQUIRED_COLUMN_GROUPS[section]:
            if not any(column in headers for column in alternatives):
                blockers.append(f"{section}_missing_column:" + "|".join(alternatives))
        rows = list(reader)

    account_ids: set[str] = set()
    observed_dates: list[date] = []
    for row in rows:
        normalized_row = {_normalized(key): value for key, value in row.items() if key is not None}
        account_id = str(normalized_row.get("accountid") or "").strip()
        if account_id:
            account_ids.add(account_id)
        for column in _DATE_COLUMNS:
            parsed = _parse_date(normalized_row.get(column))
            if parsed is not None:
                observed_dates.append(parsed)
                break
    if section != "fx_rates" and rows and not account_ids:
        blockers.append(f"{section}_account_scope_missing")
    return {
        "row_count": len(rows),
        "header_count": len(headers),
        "account_fingerprints": sorted(
            _account_fingerprint(profile_id, account_id) for account_id in account_ids
        ),
        "first_observed_date": min(observed_dates).isoformat() if observed_dates else None,
        "last_observed_date": max(observed_dates).isoformat() if observed_dates else None,
    }, blockers


def validate_evidence_manifest(
    manifest_path: str | Path, *, expected_profile_id: str
) -> EvidenceValidation:
    """Validate private evidence without exposing raw records or account IDs."""
    source = Path(manifest_path).expanduser().resolve()
    blockers: list[str] = []
    if not source.is_file():
        return EvidenceValidation(
            "blocked", False, ("evidence_manifest_not_found",), {"manifest_path": str(source)}
        )
    try:
        payload = json.loads(source.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return EvidenceValidation("blocked", False, ("evidence_manifest_invalid_json",), {})
    if not isinstance(payload, Mapping):
        return EvidenceValidation("blocked", False, ("evidence_manifest_object_required",), {})
    if payload.get("schema_version") != EVIDENCE_SCHEMA_VERSION:
        blockers.append("unsupported_evidence_schema_version")
    if payload.get("owner_profile_id") != expected_profile_id:
        blockers.append("evidence_owner_profile_mismatch")
    if payload.get("source_provider") != "IBKR Ireland":
        blockers.append("unexpected_evidence_provider")
    if payload.get("complete_since_account_inception") is not True:
        blockers.append("complete_since_account_inception_not_confirmed")
    coverage_start = _parse_date(payload.get("coverage_start"))
    coverage_end = _parse_date(payload.get("coverage_end"))
    inception = _parse_date(payload.get("account_inception_date"))
    if not coverage_start or not coverage_end or coverage_start > coverage_end:
        blockers.append("invalid_manifest_coverage_dates")
    if not inception or (coverage_start and inception != coverage_start):
        blockers.append("coverage_must_start_at_account_inception")

    files = payload.get("files")
    if not isinstance(files, list):
        files = []
        blockers.append("evidence_files_list_required")
    sections = [item.get("section") for item in files if isinstance(item, Mapping)]
    missing_sections = REQUIRED_SECTIONS - set(sections)
    extra_sections = set(sections) - REQUIRED_SECTIONS
    duplicate_sections = {section for section in sections if sections.count(section) > 1}
    blockers.extend(f"missing_evidence_section:{section}" for section in sorted(missing_sections))
    blockers.extend(f"unexpected_evidence_section:{section}" for section in sorted(extra_sections))
    blockers.extend(f"duplicate_evidence_section:{section}" for section in sorted(duplicate_sections))

    root = source.parent.resolve()
    section_summaries: dict[str, Any] = {}
    all_fingerprints: set[str] = set()
    for item in files:
        if not isinstance(item, Mapping):
            blockers.append("evidence_file_entry_object_required")
            continue
        section = item.get("section")
        if section not in REQUIRED_SECTIONS or section in section_summaries:
            continue
        relative = item.get("path")
        expected_hash = str(item.get("sha256") or "").lower()
        if not isinstance(relative, str) or not relative.strip():
            blockers.append(f"{section}_path_required")
            continue
        unresolved_candidate = root / relative
        if unresolved_candidate.is_symlink():
            blockers.append(f"{section}_file_missing_or_symlinked")
            continue
        candidate = unresolved_candidate.resolve()
        try:
            candidate.relative_to(root)
        except ValueError:
            blockers.append(f"{section}_path_outside_manifest_directory")
            continue
        if not candidate.is_file():
            blockers.append(f"{section}_file_missing_or_symlinked")
            continue
        actual_hash = _sha256(candidate)
        if not re.fullmatch(r"[0-9a-f]{64}", expected_hash) or actual_hash != expected_hash:
            blockers.append(f"{section}_sha256_mismatch")
        if candidate.suffix.lower() != ".csv":
            blockers.append(f"{section}_csv_required")
            continue
        summary, csv_blockers = _validate_csv(candidate, section, expected_profile_id)
        blockers.extend(csv_blockers)
        all_fingerprints.update(summary["account_fingerprints"])
        section_summaries[section] = {
            **summary,
            "sha256": actual_hash,
            "relative_path": relative,
        }

    expected_account_count = payload.get("expected_account_count")
    if not isinstance(expected_account_count, int) or isinstance(expected_account_count, bool) or expected_account_count <= 0:
        blockers.append("invalid_expected_account_count")
    elif len(all_fingerprints) != expected_account_count:
        blockers.append("account_scope_count_mismatch")
    blockers = sorted(set(blockers))
    return EvidenceValidation(
        status="validated" if not blockers else "blocked",
        complete=not blockers,
        blockers=tuple(blockers),
        summary={
            "schema_version": payload.get("schema_version"),
            "owner_profile_id": payload.get("owner_profile_id"),
            "source_provider": payload.get("source_provider"),
            "coverage_start": coverage_start.isoformat() if coverage_start else None,
            "coverage_end": coverage_end.isoformat() if coverage_end else None,
            "complete_since_account_inception": payload.get("complete_since_account_inception") is True,
            "section_count": len(section_summaries),
            "required_section_count": len(REQUIRED_SECTIONS),
            "account_fingerprints": sorted(all_fingerprints),
            "sections": section_summaries,
            "raw_records_included": False,
            "account_ids_included": False,
        },
    )

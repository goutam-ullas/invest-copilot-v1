"""Fail-closed validation for the Stage 1 reconciliation exception register."""

from __future__ import annotations

import hashlib
import json
import math
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Mapping

from app.fund_policy.account_evidence import MAX_MANIFEST_BYTES, _read_bounded_regular_file


EXCEPTION_SCHEMA_VERSION = "1.1"
ALLOWED_SEVERITIES = {"blocking", "non_blocking"}
ALLOWED_STATUSES = {"open", "closed"}
REQUIRED_TEXT_FIELDS = {"id", "domain", "owner", "issue", "cause", "closure_test"}
MANDATORY_EXCEPTIONS = {
    "S1-E01": "source_evidence",
    "S1-E02": "positions",
    "S1-E03": "cash",
    "S1-E04": "liabilities_and_settlement",
    "S1-E05": "transactions_and_activity",
    "S1-E06": "tax_lots_and_realized_results",
    "S1-E07": "marks_and_fx",
    "S1-E08": "deployable_capital",
}


@dataclass(frozen=True)
class ExceptionRegisterValidation:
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


def validate_exception_register(
    register_path: str | Path, *, expected_profile_id: str
) -> ExceptionRegisterValidation:
    source = Path(register_path).expanduser().absolute()
    data, read_error = _read_bounded_regular_file(source.parent, source.name, MAX_MANIFEST_BYTES)
    if read_error or data is None:
        return ExceptionRegisterValidation(
            "invalid", False, (f"exception_register_{read_error}",), {}
        )
    try:
        payload = json.loads(data.decode("utf-8", errors="strict"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return ExceptionRegisterValidation(
            "invalid", False, ("exception_register_invalid_json",), {}
        )
    if not isinstance(payload, Mapping):
        return ExceptionRegisterValidation(
            "invalid", False, ("exception_register_object_required",), {}
        )

    blockers: list[str] = []
    if payload.get("schema_version") != EXCEPTION_SCHEMA_VERSION:
        blockers.append("unsupported_exception_register_schema_version")
    if payload.get("artifact") != "stage_1_account_truth_exception_register":
        blockers.append("unexpected_exception_register_artifact")
    if payload.get("owner_profile_id") != expected_profile_id:
        blockers.append("exception_register_owner_profile_mismatch")
    exceptions = payload.get("exceptions")
    if not isinstance(exceptions, list):
        exceptions = []
        blockers.append("exception_register_list_required")

    ids: set[str] = set()
    open_blocking_ids: list[str] = []
    closed_ids: list[str] = []
    closed_count = 0
    for index, item in enumerate(exceptions):
        prefix = f"exception_{index + 1}"
        if not isinstance(item, Mapping):
            blockers.append(f"{prefix}_object_required")
            continue
        exception_id = str(item.get("id") or "").strip()
        if not re.fullmatch(r"S1-E\d{2,}", exception_id):
            blockers.append(f"{prefix}_invalid_id")
        elif exception_id in ids:
            blockers.append(f"duplicate_exception_id:{exception_id}")
        ids.add(exception_id)
        expected_domain = MANDATORY_EXCEPTIONS.get(exception_id)
        if expected_domain and item.get("domain") != expected_domain:
            blockers.append(f"{exception_id}_canonical_domain_mismatch")
        for field in REQUIRED_TEXT_FIELDS:
            if not isinstance(item.get(field), str) or not item[field].strip():
                blockers.append(f"{exception_id or prefix}_missing_{field}")
        severity = item.get("severity")
        status = item.get("status")
        if severity not in ALLOWED_SEVERITIES:
            blockers.append(f"{exception_id or prefix}_invalid_severity")
        if status not in ALLOWED_STATUSES:
            blockers.append(f"{exception_id or prefix}_invalid_status")
        if "quantified_exposure" not in item:
            blockers.append(f"{exception_id or prefix}_quantified_exposure_required")
        elif item.get("quantified_exposure") is not None and not isinstance(
            item.get("quantified_exposure"), Mapping
        ):
            blockers.append(f"{exception_id or prefix}_invalid_quantified_exposure")
        if status == "open" and severity == "blocking" and exception_id:
            open_blocking_ids.append(exception_id)
        if status == "closed":
            closed_count += 1
            if exception_id:
                closed_ids.append(exception_id)
            exposure = item.get("quantified_exposure")
            if not isinstance(exposure, Mapping) or not exposure:
                blockers.append(f"{exception_id or prefix}_quantified_exposure_required_for_closure")
            else:
                value = exposure.get("value")
                unit = exposure.get("unit")
                if (
                    not isinstance(value, (int, float))
                    or isinstance(value, bool)
                    or not math.isfinite(float(value))
                    or not isinstance(unit, str)
                    or not unit.strip()
                ):
                    blockers.append(f"{exception_id or prefix}_invalid_closure_exposure")
            if not isinstance(item.get("disposition"), str) or not item["disposition"].strip():
                blockers.append(f"{exception_id or prefix}_closure_disposition_required")
            digest = str(item.get("closure_evidence_sha256") or "").lower()
            if not re.fullmatch(r"[0-9a-f]{64}", digest):
                blockers.append(f"{exception_id or prefix}_closure_evidence_required")
            evidence_path = item.get("closure_evidence_path")
            evidence_data, evidence_error = _read_bounded_regular_file(
                source.parent, evidence_path, MAX_MANIFEST_BYTES
            )
            if evidence_error or evidence_data is None:
                blockers.append(f"{exception_id or prefix}_closure_evidence_unreadable")
            elif hashlib.sha256(evidence_data).hexdigest() != digest:
                blockers.append(f"{exception_id or prefix}_closure_evidence_hash_mismatch")
            acceptance = item.get("owner_acceptance")
            if not isinstance(acceptance, Mapping):
                blockers.append(f"{exception_id or prefix}_owner_acceptance_required")
            else:
                accepted_at = str(acceptance.get("accepted_at") or "")
                try:
                    accepted_timestamp = datetime.fromisoformat(accepted_at.replace("Z", "+00:00"))
                except ValueError:
                    blockers.append(f"{exception_id or prefix}_owner_acceptance_timestamp_invalid")
                else:
                    if accepted_timestamp.tzinfo is None:
                        blockers.append(f"{exception_id or prefix}_owner_acceptance_timestamp_invalid")
                if (
                    acceptance.get("accepted") is not True
                    or acceptance.get("accepted_by_profile_id") != expected_profile_id
                    or acceptance.get("closure_evidence_sha256") != digest
                ):
                    blockers.append(f"{exception_id or prefix}_owner_acceptance_invalid")
                acceptance_digest = str(acceptance.get("evidence_sha256") or "").lower()
                if (
                    acceptance.get("evidence_path") == evidence_path
                    or acceptance_digest == digest
                ):
                    blockers.append(f"{exception_id or prefix}_owner_acceptance_evidence_not_distinct")
                acceptance_data, acceptance_error = _read_bounded_regular_file(
                    source.parent, acceptance.get("evidence_path"), MAX_MANIFEST_BYTES
                )
                if acceptance_error or acceptance_data is None:
                    blockers.append(f"{exception_id or prefix}_owner_acceptance_evidence_unreadable")
                elif (
                    not re.fullmatch(r"[0-9a-f]{64}", acceptance_digest)
                    or hashlib.sha256(acceptance_data).hexdigest() != acceptance_digest
                ):
                    blockers.append(f"{exception_id or prefix}_owner_acceptance_evidence_hash_mismatch")
                else:
                    try:
                        acceptance_document = json.loads(
                            acceptance_data.decode("utf-8", errors="strict")
                        )
                    except (UnicodeDecodeError, json.JSONDecodeError):
                        blockers.append(f"{exception_id or prefix}_owner_acceptance_evidence_invalid")
                    else:
                        if not isinstance(acceptance_document, Mapping) or (
                            acceptance_document.get("schema_version") != "1.0"
                            or acceptance_document.get("artifact")
                            != "stage_1_exception_owner_acceptance"
                            or acceptance_document.get("exception_id") != exception_id
                            or acceptance_document.get("owner_profile_id") != expected_profile_id
                            or acceptance_document.get("decision") != "accepted"
                            or acceptance_document.get("accepted_at") != accepted_at
                        ):
                            blockers.append(f"{exception_id or prefix}_owner_acceptance_evidence_invalid")

    missing_mandatory = set(MANDATORY_EXCEPTIONS) - ids
    unexpected_ids = ids - set(MANDATORY_EXCEPTIONS)
    blockers.extend(f"missing_mandatory_exception:{item}" for item in sorted(missing_mandatory))
    blockers.extend(f"unexpected_exception_id:{item}" for item in sorted(unexpected_ids))

    declared = payload.get("blocking_exception_count")
    if declared != len(open_blocking_ids):
        blockers.append("blocking_exception_count_mismatch")
    declared_status = payload.get("status")
    expected_status = "open" if open_blocking_ids else "closed"
    if declared_status != expected_status:
        blockers.append("exception_register_status_mismatch")

    blockers = sorted(set(blockers))
    structurally_valid = not blockers
    return ExceptionRegisterValidation(
        status="open" if structurally_valid and open_blocking_ids else (
            "closed" if structurally_valid else "invalid"
        ),
        complete=structurally_valid and not open_blocking_ids,
        blockers=tuple(blockers),
        summary={
            "schema_version": payload.get("schema_version"),
            "owner_profile_id": payload.get("owner_profile_id"),
            "exception_count": len(exceptions),
            "open_blocking_count": len(open_blocking_ids),
            "open_blocking_ids": sorted(open_blocking_ids),
            "closed_ids": sorted(closed_ids),
            "closed_count": closed_count,
            "raw_account_records_included": False,
        },
    )

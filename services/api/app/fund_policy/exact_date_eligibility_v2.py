"""Hash-closed seven-source exact-date eligibility using opaque RFC 4180 parsing."""

from __future__ import annotations

import calendar
import hashlib
import json
import os
from datetime import date, datetime
from pathlib import Path
from typing import Any, Iterable, Iterator, Mapping

from app.fund_policy.calendar_fold_contract_v4 import pit_fold_count, strategic_fold_count
from app.fund_policy.dexuseu_date_export import file_hash, validate_attestation


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / "docs/fund/stage3-stage4-exact-date-eligibility-v2-2026-08-08.json"
DEFAULT_ATTESTATION = REPO_ROOT / "docs/fund/stage3-dexuseu-date-export-attestation-2026-08-08.json"
DEFAULT_PRIVATE_ROOT = REPO_ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund"
DEFAULT_OUTCOME_MANIFEST = REPO_ROOT / "docs/fund/stage3-existing-outcome-source-manifest-2026-08-06.json"
SLEEVES = (
    "broad_commodities", "cash", "global_equity", "gold",
    "inflation_linked_bonds", "nominal_government_bonds",
)
ALLOWED_DATE_FIELDS = frozenset({"date", "datetime", "observation_date", "timestamp"})

PIT_PARAMETERS = {
    "horizon": 12, "minimum_mature_labels": 120, "validation_origins": 12,
    "step_origins": 12, "holdout_quantity": 24, "holdout_unit": "forecast_origins",
    "label_overlap_purge": 0, "publication_gap": 0, "pre_holdout_seal": 0,
}
STRATEGIC_PARAMETERS = {
    "effective_lookback": 60, "inner_folds": 2, "inner_validation": 6,
    "outer_validation": 12, "outer_step": 12, "holdout_return_months": 36,
    "inner_label_overlap_purge": 1, "inner_publication_gap": 1,
    "outer_label_overlap_purge": 1, "outer_publication_gap": 1,
    "pre_holdout_seal": 0,
}


def canonical_hash(payload: Any) -> str:
    encoded = json.dumps(
        payload, allow_nan=False, ensure_ascii=True, sort_keys=True, separators=(",", ":")
    ).encode("ascii")
    return hashlib.sha256(encoded).hexdigest()


def _logical_csv_records(handle) -> Iterator[list[bytes]]:
    """Parse RFC 4180 records as bytes; callers decode only the selected date field."""
    fields: list[bytes] = []
    field = bytearray()
    quoted = False
    at_field_start = True
    pending_quote = False
    saw_any = False
    while True:
        block = handle.read(64 * 1024)
        if not block:
            break
        for byte in block:
            saw_any = True
            if quoted:
                if pending_quote:
                    if byte == 34:
                        field.append(34)
                        pending_quote = False
                    elif byte == 44:
                        fields.append(bytes(field)); field.clear()
                        quoted = False; pending_quote = False; at_field_start = True
                    elif byte in (10, 13):
                        quoted = False; pending_quote = False
                        if byte == 10:
                            fields.append(bytes(field)); field.clear()
                            yield fields; fields = []; at_field_start = True
                    else:
                        raise ValueError("invalid characters after closing CSV quote")
                elif byte == 34:
                    pending_quote = True
                else:
                    field.append(byte)
                continue
            if byte == 34:
                if not at_field_start:
                    raise ValueError("CSV quote appears inside an unquoted field")
                quoted = True; at_field_start = False
            elif byte == 44:
                fields.append(bytes(field)); field.clear(); at_field_start = True
            elif byte == 10:
                fields.append(bytes(field)); field.clear()
                yield fields; fields = []; at_field_start = True
            elif byte == 13:
                continue
            else:
                field.append(byte); at_field_start = False
    if quoted and not pending_quote:
        raise ValueError("unterminated quoted CSV field")
    if pending_quote:
        quoted = False
    if fields or field or (saw_any and not at_field_start):
        fields.append(bytes(field))
        yield fields


def _open_verified(path: Path, expected_sha256: str):
    flags = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(path, flags)
    handle = os.fdopen(descriptor, "rb", closefd=True)
    before = os.fstat(handle.fileno())
    digest = hashlib.sha256()
    for block in iter(lambda: handle.read(1024 * 1024), b""):
        digest.update(block)
    after = os.fstat(handle.fileno())
    if (before.st_dev, before.st_ino, before.st_size) != (after.st_dev, after.st_ino, after.st_size):
        handle.close()
        raise ValueError("date source changed during verification")
    if digest.hexdigest() != expected_sha256:
        handle.close()
        raise ValueError("date source byte hash differs")
    handle.seek(0)
    return handle


def scan_date_column(path: Path, *, expected_sha256: str, projected_field: str) -> frozenset[date]:
    projected = projected_field.strip().lower()
    if projected not in ALLOWED_DATE_FIELDS:
        raise PermissionError("only governed date-field projection is permitted")
    with _open_verified(path, expected_sha256) as handle:
        records = _logical_csv_records(handle)
        try:
            raw_header = next(records)
        except StopIteration as exc:
            raise ValueError("CSV is empty") from exc
        try:
            header = [value.decode("ascii").strip().lower() for value in raw_header]
        except UnicodeDecodeError as exc:
            raise ValueError("CSV header must be ASCII") from exc
        if not header or len(set(header)) != len(header):
            raise ValueError("CSV headers collide after normalization")
        if projected not in header:
            raise ValueError("projected date field is absent")
        target = header.index(projected)
        dates: set[date] = set()
        for record_number, record in enumerate(records, start=2):
            if len(record) != len(header):
                raise ValueError(f"CSV record {record_number} has the wrong field count")
            try:
                text_value = record[target].decode("ascii").strip()
                parsed = datetime.fromisoformat(text_value.replace("Z", "+00:00")).date()
            except (UnicodeDecodeError, ValueError) as exc:
                raise ValueError(f"invalid projected date at CSV record {record_number}") from exc
            dates.add(parsed)
    if not dates:
        raise ValueError("date source contains no dates")
    return frozenset(dates)


def _safe_private_path(root: Path, relative_path: str) -> Path:
    relative = Path(relative_path)
    if relative.is_absolute() or ".." in relative.parts:
        raise ValueError("private date path is unsafe")
    path = root / relative
    resolved_root = root.resolve()
    if path.is_symlink() or not path.is_file() or resolved_root not in path.resolve().parents:
        raise ValueError("private date source is missing or unsafe")
    return path


def monthly_anchors(source_dates: Mapping[str, Iterable[date]]) -> tuple[date, ...]:
    required = (*SLEEVES, "DEXUSEU")
    if set(source_dates) != set(required):
        raise ValueError("exact seven-source date set is required")
    common = set(source_dates[required[0]])
    for source_id in required[1:]:
        common.intersection_update(source_dates[source_id])
    selected: dict[tuple[int, int], date] = {}
    for value in common:
        month_end = date(value.year, value.month, calendar.monthrange(value.year, value.month)[1])
        if month_end <= date(2026, 7, 31) and 0 <= (month_end - value).days <= 7:
            key = (value.year, value.month)
            selected[key] = max(value, selected.get(key, value))
    return tuple(selected[key] for key in sorted(selected))


def longest_contiguous(values: Iterable[date]) -> tuple[date, ...]:
    best: list[date] = []
    current: list[date] = []
    for value in sorted(set(values)):
        index = value.year * 12 + value.month
        prior = current[-1].year * 12 + current[-1].month if current else None
        if prior is None or index == prior + 1:
            current.append(value)
        else:
            if len(current) > len(best):
                best = current
            current = [value]
    return tuple(current if len(current) > len(best) else best)


def assess(source_dates: Mapping[str, Iterable[date]]) -> dict[str, Any]:
    anchors = monthly_anchors(source_dates)
    run = longest_contiguous(anchors)
    n_returns = max(0, len(run) - 1)
    return {
        "joint_anchor_count": len(anchors),
        "longest_contiguous_anchor_count": len(run),
        "first_anchor": run[0].isoformat() if run else None,
        "last_anchor": run[-1].isoformat() if run else None,
        "exact_eligible_return_months": n_returns,
        "strategic_v4_date_only_outer_folds": strategic_fold_count(
            n_returns=n_returns, **STRATEGIC_PARAMETERS
        ),
        "pit_v4_date_only_outer_folds": pit_fold_count(n_returns=n_returns, **PIT_PARAMETERS),
    }


def execute(
    *, outcome_manifest_path: Path = DEFAULT_OUTCOME_MANIFEST,
    attestation_path: Path = DEFAULT_ATTESTATION,
    private_root: Path = DEFAULT_PRIVATE_ROOT,
) -> dict[str, Any]:
    attestation = json.loads(attestation_path.read_text(encoding="ascii"))
    validate_attestation(attestation)
    outcome = json.loads(outcome_manifest_path.read_text(encoding="ascii"))
    series = outcome["series"]
    if {item["sleeve"] for item in series} != set(SLEEVES):
        raise ValueError("outcome manifest does not bind the exact sleeve set")
    dates: dict[str, frozenset[date]] = {}
    for item in series:
        normalized = item["normalized"]
        path = _safe_private_path(private_root / "issuer-market-data", normalized["path"])
        dates[item["sleeve"]] = scan_date_column(
            path, expected_sha256=normalized["sha256"], projected_field="date"
        )
    private = attestation["private_payload"]
    fx_path = _safe_private_path(private_root, str(Path(private["path"]).relative_to(
        "services/api/.fund-account-truth/pilot_project_owner_personal_fund"
    )))
    dates["DEXUSEU"] = scan_date_column(
        fx_path, expected_sha256=private["sha256"], projected_field="observation_date"
    )
    return assess(dates)


def validate_result(payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT) -> dict[str, Any]:
    required = {
        "schema_version", "artifact", "as_of_date", "owner_profile_id", "status", "purpose",
        "bindings", "source_payload_bindings", "parser_contract", "monthly_eligibility_contract",
        "execution", "feasibility_disposition", "authority",
    }
    if set(payload) != required:
        raise ValueError("exact-date v2 top-level schema differs")
    if payload.get("artifact") != "stage3_stage4_exact_date_eligibility_v2":
        raise ValueError("exact-date v2 artifact differs")
    for binding in payload["bindings"].values():
        path = repo_root / binding["path"]
        if not path.is_file() or path.is_symlink() or file_hash(path) != binding["sha256"]:
            raise ValueError(f"exact-date v2 binding differs: {binding['path']}")
    for binding in payload["source_payload_bindings"].values():
        path = repo_root / binding["path"]
        if not path.is_file() or path.is_symlink() or file_hash(path) != binding["sha256"]:
            raise ValueError(f"exact-date v2 source payload differs: {binding['path']}")
    expected_parser = {
        "same_open_file_descriptor_used_for_hash_and_parse": True,
        "logical_RFC4180_records_supported": True,
        "quoted_newlines_in_opaque_fields_supported": True,
        "headers_normalized_before_duplicate_rejection": True,
        "only_selected_date_field_decoded": True,
        "nonprojected_fields_remain_opaque_bytes": True,
        "price_NAV_return_or_FX_value_projection_permitted": False,
    }
    if payload["parser_contract"] != expected_parser:
        raise ValueError("exact-date v2 parser contract differs")
    execution = payload["execution"]
    if execution["price_NAV_return_or_FX_values_deserialized"] is not False:
        raise ValueError("exact-date v2 value boundary differs")
    if execution["joint_exact_preflight_completed"] is not True:
        raise ValueError("exact-date v2 execution is incomplete")
    assessment = execution["exact_assessment"]
    expected_assessment = {
        "longest_contiguous_anchor_count": 149,
        "first_anchor": "2014-03-31",
        "last_anchor": "2026-07-31",
        "exact_eligible_return_months": 148,
        "strategic_v4_date_only_outer_folds": strategic_fold_count(
            n_returns=148, **STRATEGIC_PARAMETERS
        ),
        "pit_v4_date_only_outer_folds": pit_fold_count(n_returns=148, **PIT_PARAMETERS),
    }
    if execution["joint_anchor_count"] != 149 or assessment != expected_assessment:
        raise ValueError("exact-date v2 recorded assessment differs")
    disposition = payload["feasibility_disposition"]
    if (
        disposition["strategic_v4_required_outer_folds"] != 5
        or disposition["strategic_v4_available_outer_folds"] != 3
        or disposition["strategic_v4_date_only_feasible"] is not False
        or disposition["PIT_v4_required_outer_folds"] != 3
        or disposition["PIT_v4_available_outer_folds"] != 0
        or disposition["PIT_v4_date_only_feasible"] is not False
        or disposition["minimum_additional_eligible_return_months_for_strategic_v4_calendar_target"] != 24
        or disposition["minimum_additional_eligible_return_months_for_PIT_v4_calendar_target"] != 65
    ):
        raise ValueError("exact-date v2 feasibility disposition differs")
    if any(payload["authority"].values()):
        raise ValueError("exact-date v2 opens downstream authority")
    return {
        "valid": True,
        "exact_eligible_return_months": execution["exact_assessment"]["exact_eligible_return_months"],
        "strategic_outer_folds": execution["exact_assessment"]["strategic_v4_date_only_outer_folds"],
        "pit_outer_folds": execution["exact_assessment"]["pit_v4_date_only_outer_folds"],
    }


def load_and_validate(path: Path = DEFAULT_PATH, *, reexecute: bool = True) -> dict[str, Any]:
    validated = validate_result(json.loads(path.read_text(encoding="ascii")))
    if reexecute:
        rerun = execute()
        expected = {
            "longest_contiguous_anchor_count": rerun["longest_contiguous_anchor_count"],
            "first_anchor": rerun["first_anchor"],
            "last_anchor": rerun["last_anchor"],
            "exact_eligible_return_months": rerun["exact_eligible_return_months"],
            "strategic_v4_date_only_outer_folds": rerun["strategic_v4_date_only_outer_folds"],
            "pit_v4_date_only_outer_folds": rerun["pit_v4_date_only_outer_folds"],
        }
        recorded = json.loads(path.read_text(encoding="ascii"))["execution"]
        if recorded["joint_anchor_count"] != rerun["joint_anchor_count"] or recorded["exact_assessment"] != expected:
            raise ValueError("exact-date v2 private date-only rerun differs")
    return validated

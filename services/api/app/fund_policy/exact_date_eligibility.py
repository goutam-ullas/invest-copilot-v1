"""Date-only eligibility preflight with opaque outcome-value handling."""

from __future__ import annotations

import calendar
import csv
import hashlib
import io
import json
from datetime import date, datetime
from pathlib import Path
from typing import Any, Iterable, Mapping

from app.fund_policy.calendar_fold_contract_v4 import pit_fold_count, strategic_fold_count


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / "docs/fund/stage3-stage4-exact-date-eligibility-preflight-2026-08-08.json"
DEFAULT_PRIVATE_ROOT = REPO_ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund"
DEFAULT_OUTCOME_MANIFEST = REPO_ROOT / "docs/fund/stage3-existing-outcome-source-manifest-2026-08-06.json"
OUTCOME_MANIFEST_SHA256 = "18ea77633ddff8d2a6f8e0ea42ed0b4401900e8632b18b26c916ca6a141e55e9"
CANONICAL_SHA256 = "92620547f8eceec1ad81b6ec1a9497e45dd08571cf7c733d8a247298b6161ba4"

ALLOWED_PROJECTIONS = frozenset({"date", "observation_date", "timestamp", "datetime"})
FORBIDDEN_VALUE_FIELDS = frozenset({
    "adjusted_close", "adjusted_last", "ask", "bid", "close", "fx", "level", "nav",
    "open", "price", "return", "returns", "total_return", "value", "volume",
})
SLEEVES = (
    "broad_commodities", "cash", "global_equity", "gold",
    "inflation_linked_bonds", "nominal_government_bonds",
)

PIT_V4_PARAMETERS = {
    "horizon": 12,
    "minimum_mature_labels": 120,
    "validation_origins": 12,
    "step_origins": 12,
    "holdout_quantity": 24,
    "holdout_unit": "forecast_origins",
    "label_overlap_purge": 0,
    "publication_gap": 0,
    "pre_holdout_seal": 0,
}
STRATEGIC_V3_PARAMETERS = {
    "effective_lookback": 60,
    "inner_folds": 2,
    "inner_validation": 6,
    "outer_validation": 12,
    "outer_step": 12,
    "holdout_return_months": 36,
    "inner_label_overlap_purge": 1,
    "inner_publication_gap": 1,
    "outer_label_overlap_purge": 1,
    "outer_publication_gap": 1,
    "pre_holdout_seal": 0,
}


def canonical_hash(payload: Any) -> str:
    encoded = json.dumps(
        payload, allow_nan=False, ensure_ascii=True, sort_keys=True, separators=(",", ":")
    ).encode("ascii")
    return hashlib.sha256(encoded).hexdigest()


def file_hash(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _safe_file(root: Path, relative_name: str, expected_sha256: str) -> Path:
    relative = Path(relative_name)
    if relative.is_absolute() or ".." in relative.parts:
        raise ValueError("date source path is unsafe")
    path = root / relative
    resolved_root = root.resolve()
    if (
        path.is_symlink()
        or resolved_root not in path.resolve().parents
        or not path.is_file()
        or file_hash(path) != expected_sha256
    ):
        raise ValueError(f"date source is missing or changed: {relative_name}")
    return path


def _header_fields(first_line: bytes) -> list[str]:
    try:
        decoded = first_line.decode("ascii")
        rows = list(csv.reader(io.StringIO(decoded), strict=True))
    except (UnicodeDecodeError, csv.Error) as exc:
        raise ValueError("CSV header is not strict ASCII CSV") from exc
    if len(rows) != 1 or not rows[0] or len(set(rows[0])) != len(rows[0]):
        raise ValueError("CSV header is empty or ambiguous")
    return [field.strip().lower() for field in rows[0]]


def _project_csv_field(line: bytes, target_index: int) -> bytes:
    """Return one CSV field while keeping all non-target field payloads opaque bytes."""
    fields: list[tuple[int, int, bool]] = []
    start = 0
    quoted = False
    index = 0
    while index < len(line):
        byte = line[index]
        if byte == 34:  # quote; scan structure without decoding payload
            if quoted and index + 1 < len(line) and line[index + 1] == 34:
                index += 2
                continue
            quoted = not quoted
        elif byte == 44 and not quoted:
            fields.append((start, index, line[start:start + 1] == b'"'))
            start = index + 1
        index += 1
    if quoted:
        raise ValueError("CSV row has an unterminated quoted field")
    fields.append((start, len(line), line[start:start + 1] == b'"'))
    if target_index >= len(fields):
        raise ValueError("CSV row has fewer fields than its header")
    start, end, was_quoted = fields[target_index]
    selected = line[start:end]
    if was_quoted:
        if len(selected) < 2 or selected[-1:] != b'"':
            raise ValueError("projected CSV field has invalid quoting")
        selected = selected[1:-1].replace(b'""', b'"')
    return selected.strip()


def scan_date_column(
    path: Path,
    *,
    expected_sha256: str,
    projected_field: str = "date",
) -> frozenset[date]:
    """Verify bytes first, then decode only one explicitly allowed date field."""
    projected = projected_field.strip().lower()
    if projected not in ALLOWED_PROJECTIONS:
        if projected in FORBIDDEN_VALUE_FIELDS:
            raise PermissionError(f"value-field access forbidden: {projected}")
        raise PermissionError(f"non-date projection forbidden: {projected}")
    if file_hash(path) != expected_sha256:
        raise ValueError("date source byte hash differs")
    dates: set[date] = set()
    with path.open("rb") as handle:
        header = handle.readline().rstrip(b"\r\n")
        fields = _header_fields(header)
        if projected not in fields:
            raise ValueError(f"projected date field is absent: {projected}")
        target = fields.index(projected)
        for line_number, raw in enumerate(handle, start=2):
            line = raw.rstrip(b"\r\n")
            if not line:
                continue
            selected = _project_csv_field(line, target)
            try:
                text = selected.decode("ascii")
                parsed = datetime.fromisoformat(text.replace("Z", "+00:00")).date()
            except (UnicodeDecodeError, ValueError) as exc:
                raise ValueError(f"invalid projected date at line {line_number}") from exc
            dates.add(parsed)
    if not dates:
        raise ValueError("date source contains no projected dates")
    return frozenset(dates)


def monthly_common_anchors(
    source_dates: Mapping[str, Iterable[date]],
    *,
    required_source_ids: Iterable[str],
    maximum_age_days: int = 7,
    latest_month_end: date = date(2026, 7, 31),
) -> tuple[date, ...]:
    required = tuple(required_source_ids)
    if not required or set(source_dates) != set(required):
        raise ValueError("exact required date-source set is not present")
    if type(maximum_age_days) is not int or maximum_age_days < 0:
        raise ValueError("maximum_age_days must be a nonnegative integer")
    common = set(source_dates[required[0]])
    for source_id in required[1:]:
        common.intersection_update(source_dates[source_id])
    selected: dict[tuple[int, int], date] = {}
    for candidate in common:
        month_end = date(candidate.year, candidate.month, calendar.monthrange(candidate.year, candidate.month)[1])
        if month_end <= latest_month_end and 0 <= (month_end - candidate).days <= maximum_age_days:
            key = (candidate.year, candidate.month)
            selected[key] = max(candidate, selected.get(key, candidate))
    return tuple(selected[key] for key in sorted(selected))


def _month_index(value: date) -> int:
    return value.year * 12 + value.month


def longest_contiguous_anchor_run(anchors: Iterable[date]) -> tuple[date, ...]:
    ordered = tuple(sorted(set(anchors)))
    best: tuple[date, ...] = ()
    current: list[date] = []
    for anchor in ordered:
        if not current or _month_index(anchor) == _month_index(current[-1]) + 1:
            current.append(anchor)
        else:
            if len(current) > len(best):
                best = tuple(current)
            current = [anchor]
    if len(current) > len(best):
        best = tuple(current)
    return best


def assess_exact_eligibility(source_dates: Mapping[str, Iterable[date]]) -> dict[str, Any]:
    required = (*SLEEVES, "DEXUSEU")
    anchors = monthly_common_anchors(source_dates, required_source_ids=required)
    run = longest_contiguous_anchor_run(anchors)
    n_returns = max(0, len(run) - 1)
    return {
        "eligible_anchor_count": len(anchors),
        "longest_contiguous_anchor_count": len(run),
        "longest_contiguous_first_anchor": run[0].isoformat() if run else None,
        "longest_contiguous_last_anchor": run[-1].isoformat() if run else None,
        "exact_contiguous_return_months": n_returns,
        "strategic_v3_complete_outer_folds": strategic_fold_count(
            n_returns=n_returns, **STRATEGIC_V3_PARAMETERS
        ),
        "pit_v4_complete_outer_folds": pit_fold_count(n_returns=n_returns, **PIT_V4_PARAMETERS),
    }


def scan_bound_sources(
    source_specs: Mapping[str, Mapping[str, str]], *, private_root: Path
) -> dict[str, frozenset[date]]:
    dates: dict[str, frozenset[date]] = {}
    for source_id, spec in source_specs.items():
        path = _safe_file(private_root, spec["path"], spec["sha256"])
        dates[source_id] = scan_date_column(
            path, expected_sha256=spec["sha256"], projected_field=spec["date_field"]
        )
    return dates


def execute_date_only_preflight(
    *,
    outcome_manifest_path: Path = DEFAULT_OUTCOME_MANIFEST,
    outcome_manifest_sha256: str = OUTCOME_MANIFEST_SHA256,
    issuer_root: Path = DEFAULT_PRIVATE_ROOT / "issuer-market-data",
    fx_spec: Mapping[str, str] | None = None,
    fx_root: Path | None = None,
) -> dict[str, Any]:
    """Execute the governed scan, returning no exact count unless sealed FX dates are supplied."""
    if file_hash(outcome_manifest_path) != outcome_manifest_sha256:
        raise ValueError("outcome manifest byte hash differs")
    manifest = json.loads(outcome_manifest_path.read_text(encoding="utf-8"))
    series = manifest.get("series")
    if not isinstance(series, list) or {item.get("sleeve") for item in series} != set(SLEEVES):
        raise ValueError("outcome manifest does not contain the exact six-sleeve universe")
    specs = {
        item["sleeve"]: {
            "path": item["normalized"]["path"],
            "sha256": item["normalized"]["sha256"],
            "date_field": "date",
        }
        for item in series
    }
    issuer_dates = scan_bound_sources(specs, private_root=issuer_root)
    issuer_anchors = monthly_common_anchors(issuer_dates, required_source_ids=SLEEVES)
    partial = {
        "issuer_series_scan": {
            sleeve: {
                "date_count": len(dates),
                "first_date": min(dates).isoformat(),
                "last_date": max(dates).isoformat(),
            }
            for sleeve, dates in sorted(issuer_dates.items())
        },
        "issuer_only_common_anchor_summary": {
            "anchor_count": len(issuer_anchors),
            "first_anchor": issuer_anchors[0].isoformat() if issuer_anchors else None,
            "last_anchor": issuer_anchors[-1].isoformat() if issuer_anchors else None,
            "potential_consecutive_return_months_before_FX_filter": max(
                0, len(longest_contiguous_anchor_run(issuer_anchors)) - 1
            ),
            "classification": "verified_issuer_only_partial_result_not_joint_eligibility",
        },
    }
    if fx_spec is None:
        return {
            **partial,
            "joint_exact_preflight_completed": False,
            "blocker": "sealed_file_backed_DEXUSEU_date_source_absent_database_rows_not_authorized",
            "exact_assessment": None,
        }
    if fx_root is None:
        raise ValueError("fx_root is required with fx_spec")
    fx_dates = scan_bound_sources({"DEXUSEU": fx_spec}, private_root=fx_root)["DEXUSEU"]
    return {
        **partial,
        "joint_exact_preflight_completed": True,
        "blocker": None,
        "exact_assessment": assess_exact_eligibility({**issuer_dates, "DEXUSEU": fx_dates}),
    }


def _verify_binding(binding: Mapping[str, str], repo_root: Path) -> None:
    relative = Path(binding["path"])
    if relative.is_absolute() or ".." in relative.parts:
        raise ValueError("repository binding path is unsafe")
    path = repo_root / relative
    if not path.is_file() or path.is_symlink() or file_hash(path) != binding["sha256"]:
        raise ValueError(f"repository binding is missing or changed: {relative}")


def validate_preflight(payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT) -> dict[str, Any]:
    expected = {
        "schema_version", "artifact", "as_of_date", "owner_profile_id", "status", "purpose",
        "bindings", "parser_contract", "monthly_eligibility_contract", "execution",
        "metadata_ceiling", "fold_parameters", "authority",
    }
    if not isinstance(payload, Mapping) or set(payload) != expected:
        raise ValueError("exact-date preflight fields differ")
    if canonical_hash(payload) != CANONICAL_SHA256:
        raise ValueError("exact-date preflight content differs")
    identity = {
        "schema_version": "1.0",
        "artifact": "stage3_stage4_exact_date_eligibility_preflight",
        "as_of_date": "2026-08-08",
        "owner_profile_id": "pilot_project_owner_personal_fund",
        "status": "issuer_date_scan_complete_joint_exact_preflight_blocked_missing_sealed_file_FX_dates",
        "purpose": "establish_exact_common_monthly_date_eligibility_and_fold_v4_counts_without_deserializing_prices_NAVs_returns_or_values",
    }
    if any(payload[key] != value for key, value in identity.items()):
        raise ValueError("exact-date preflight identity differs")
    for binding in payload["bindings"].values():
        _verify_binding(binding, repo_root)
    parser = payload["parser_contract"]
    if parser != {
        "source_bytes_verified_before_scan": True,
        "permitted_projected_fields": sorted(ALLOWED_PROJECTIONS),
        "header_names_may_identify_but_must_not_decode_value_columns": True,
        "nonprojected_field_payloads_remain_opaque_bytes": True,
        "price_NAV_return_value_deserialization_permitted": False,
        "value_field_projection_attempt": "raise_PermissionError",
    }:
        raise ValueError("exact-date parser contract differs")
    if payload["monthly_eligibility_contract"] != {
        "required_sources": [*SLEEVES, "DEXUSEU"],
        "anchor_rule": "latest_exact_date_shared_by_all_seven_sources_within_seven_calendar_days_of_month_end",
        "latest_eligible_month_end": "2026-07-31",
        "carry_forward_interpolation_or_nearest_date_permitted": False,
        "return_cell_rule": "one_return_cell_requires_two_anchors_in_consecutive_calendar_months",
        "fold_input_rule": "use_only_the_longest_contiguous_run_of_joint_eligible_anchors_minus_one",
        "missing_required_source_rule": "fail_closed_without_exact_count",
    }:
        raise ValueError("monthly eligibility contract differs")
    execution = payload["execution"]
    if execution["joint_exact_preflight_completed"] is not False:
        raise ValueError("blocked preflight cannot claim exact completion")
    if execution["blocker"] != "sealed_file_backed_DEXUSEU_date_source_absent_database_rows_not_authorized":
        raise ValueError("exact-date blocker differs")
    if execution["exact_eligible_return_months"] is not None or execution["fold_v4_counts"] is not None:
        raise ValueError("blocked preflight cannot fabricate counts")
    if (
        execution["issuer_source_bytes_verified"] is not True
        or execution["issuer_date_scan_completed"] is not True
        or execution["DEXUSEU_file_scan_completed"] is not False
        or execution["database_rows_accessed"] is not False
        or execution["provider_endpoints_accessed"] is not False
        or execution["observation_price_NAV_return_or_value_columns_deserialized"] is not False
        or execution["issuer_only_common_anchor_summary"] != {
            "anchor_count": 183,
            "first_anchor": "2011-05-31",
            "last_anchor": "2026-07-31",
            "potential_consecutive_return_months_before_FX_filter": 182,
            "classification": "verified_issuer_only_partial_result_not_joint_eligibility",
        }
    ):
        raise ValueError("date-only partial execution evidence differs")
    if payload["metadata_ceiling"] != {
        "potential_full_common_return_months": 182,
        "classification": "upper_bound_only_not_exact_eligibility",
    }:
        raise ValueError("metadata ceiling differs")
    if payload["fold_parameters"] != {
        "strategic_v3": {
            key: value for key, value in STRATEGIC_V3_PARAMETERS.items()
            if key not in {"pre_holdout_seal"}
        },
        "PIT_v4": {
            key: value for key, value in PIT_V4_PARAMETERS.items()
            if key not in {"label_overlap_purge", "publication_gap", "pre_holdout_seal"}
        },
    }:
        raise ValueError("fold parameters differ")
    authority = payload["authority"]
    if authority["date_only_methodology_and_scan_authorized"] is not True or any(
        value is not False
        for key, value in authority.items()
        if key != "date_only_methodology_and_scan_authorized"
    ):
        raise ValueError("exact-date authority differs")
    return {
        "valid": True,
        "status": payload["status"],
        "issuer_date_scan_completed": execution["issuer_date_scan_completed"],
        "joint_exact_preflight_completed": False,
        "exact_eligible_return_months": None,
        "metadata_ceiling_return_months": 182,
        "blocker": execution["blocker"],
        "outcome_access_authorized": False,
    }


def load_and_validate_preflight(path: Path = DEFAULT_PATH) -> dict[str, Any]:
    return validate_preflight(json.loads(path.read_text(encoding="utf-8")))

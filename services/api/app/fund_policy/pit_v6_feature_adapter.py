"""Results-blind sealed forecast-feature adapter candidate for PIT v6."""

from __future__ import annotations

import calendar
import hashlib
import json
import math
import re
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation, localcontext
from pathlib import Path
from typing import Any, Iterable, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / "docs/fund/stage3-pit-v6-sealed-feature-adapter-2026-08-07.json"
CANONICAL_SHA256 = "c9d287e90581e112cb913da129061b102722f4d4b50d69fc907b1c64dcee6d15"
OWNER_PROFILE_ID = "pilot_project_owner_personal_fund"
RESEARCH_PROFILE_ID = "account_independent_v1"
SUPPORTED_SERIES = ("BAMLH0A0HYM2", "CPIAUCSL", "DGS10", "INDPRO", "T10YIE")
FEATURE_SERIES = {
    "credit_spreads": ("BAMLH0A0HYM2",),
    "growth": ("INDPRO",),
    "inflation": ("CPIAUCSL",),
    "real_yield": ("DGS10", "T10YIE"),
}
CURRENT_REVISION_STATES = {
    "BAMLH0A0HYM2": "blocked_revision_completeness_unverified",
    "INDPRO": "blocked_initial_release_only",
    "CPIAUCSL": "blocked_revision_completeness_unverified",
    "DGS10": "blocked_current_history_only",
    "T10YIE": "blocked_current_history_only",
}
ALLOWED_REVISION_STATES = {
    "admitted_complete",
    "blocked_initial_release_only",
    "blocked_revision_completeness_unverified",
    "blocked_current_history_only",
}
ROW_FIELDS = (
    "research_profile_id", "source_registry_hash", "source_id", "series_id",
    "observation_date", "available_at", "retrieved_at", "release_id",
    "revision_id", "value", "source_payload_hash",
)
IMMUTABLE_FIELDS = tuple(field for field in ROW_FIELDS if field != "retrieved_at")
DESCRIPTOR_FIELDS = (
    "schema_version", "descriptor_version", "owner_profile_id", "research_profile_id",
    "source_id", "source_registry_hash", "manifest_hash", "dataset_hash",
    "archive_file_sha256", "allowed_source_payload_hashes", "allowed_series_ids",
    "exact_row_schema", "revision_admission_by_series", "row_count", "rows_sha256",
    "data_class", "sealed_at_date", "descriptor_sha256",
)
HASH_RE = re.compile(r"^[0-9a-f]{64}$")
PLAIN_NUMBER_RE = re.compile(r"^-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?$")
FORBIDDEN_COLUMN_TOKENS = ("outcome", "label", "return", "target", "pnl")
MAX_INPUT = Decimal("1000000000000")
MAX_FEATURE = Decimal("1000000")

EXPECTED_BINDINGS = {
    "pit_v5_independent_review": ("docs/fund/stage3-pit-v5-feature-contract-independent-review-2026-08-07.json", "1659abf2821ef9e1f0208d10b6db03d2bc80578857bdebfa568754f9aaddde8a", "rejection_and_complete_required_remediation"),
    "pit_v5_contract": ("docs/fund/stage3-pit-v5-forecast-origin-feature-contract-2026-08-07.json", "94a97f15c009ff46cab19fbe421836d6dd38ae76e33d4d07a839e96f87adb81a", "rejected_predecessor_feature_formulas_only"),
    "successor_factor_binding_v3": ("services/api/config/fund_factor_bindings/pilot_project_owner_personal_fund-successor-v3.json", "ab1c46afea5ed2be5b4aa3db8e30e7264fe7509d07a2bc734c8e60d1f03db640", "series_identity_predecessor_without_admission_authority"),
    "vintage_foundation_status": ("docs/fund/stage3-pit-vintage-foundation-status-2026-08-06.json", "207b0fbd84a9190fa9cfbac717a18aa2dd7daedd496d5ee20ae5c10832dea34c", "current_sealed_manifest_inventory_and_closed_authority"),
    "vintage_foundation_prior_review": ("docs/fund/stage3-pit-vintage-foundation-independent-review-2026-08-06.json", "7265f88029aa16122c7cee594eb8d2f3b54694989f7c1dd4b08e4e3fc11f3a8f", "stale_prior_review_disclosed_not_current_bundle_approval"),
    "fred_alfred_ingestion_inventory": ("docs/fund/fred-alfred-vintage-ingestion-2026-08-04.json", "23a3b558004f8bcbe1ee56ad75f4636fd96b695514d1d2aae1be119166455cdd", "metadata_only_series_revision_coverage_evidence"),
    "macro_vintage_manifest": ("services/api/app/fund_policy/macro_vintage_manifest.py", "c0fc4f737e2660b9b097db0f5e249b3f3a52c2e4e1995111abb11c2c3d28bb5f", "governed_row_schema_numeric_and_immutable_content_predecessor"),
    "fred_vintage_ingestion": ("services/api/app/fund_policy/fred_vintages.py", "3c9231d26a0687e336faf745cd6c642713aa5740cd7cf9e8accebe2dbed4eebc", "date_only_availability_and_revision_ingestion_limitation"),
}


def _canonical_bytes(value: Any) -> bytes:
    return json.dumps(value, allow_nan=False, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("ascii")


def canonical_hash(value: Any) -> str:
    return hashlib.sha256(_canonical_bytes(value)).hexdigest()


def _require_hash(value: Any, field: str) -> str:
    if not isinstance(value, str) or not HASH_RE.fullmatch(value):
        raise ValueError(f"{field} must be a lowercase SHA-256 hash")
    return value


def _parse_date(value: Any, field: str) -> date:
    if not isinstance(value, str) or len(value) != 10:
        raise ValueError(f"{field} must be an ISO calendar date")
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"{field} must be an ISO calendar date") from exc


def _date_from_governed_timestamp(value: Any, field: str) -> date:
    if not isinstance(value, str):
        raise ValueError(f"{field} must be a timezone-aware ISO timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{field} must be a timezone-aware ISO timestamp") from exc
    if parsed.tzinfo is None:
        raise ValueError(f"{field} must be a timezone-aware ISO timestamp")
    return parsed.astimezone(timezone.utc).date()


def canonical_number(value: Any) -> tuple[Decimal, str]:
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal, str)):
        raise ValueError("value must be a governed finite decimal")
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError("value must be a governed finite decimal")
    raw = value if isinstance(value, str) else str(value)
    if isinstance(value, str) and not PLAIN_NUMBER_RE.fullmatch(raw):
        raise ValueError("value must be a plain finite decimal without exponent or whitespace")
    try:
        number = Decimal(raw)
    except InvalidOperation as exc:
        raise ValueError("value must be a governed finite decimal") from exc
    if not number.is_finite() or abs(number) > MAX_INPUT:
        raise ValueError("value is nonfinite or outside the frozen input bound")
    if number == 0:
        return Decimal(0), "0"
    rendered = format(number.normalize(), "f")
    rendered = rendered.rstrip("0").rstrip(".") if "." in rendered else rendered
    return number, rendered


def _canonical_row(row: Mapping[str, Any], descriptor: Mapping[str, Any]) -> dict[str, Any]:
    if not isinstance(row, Mapping) or set(row) != set(ROW_FIELDS):
        extra = set(row) - set(ROW_FIELDS) if isinstance(row, Mapping) else set()
        if any(token in field.lower() for field in extra for token in FORBIDDEN_COLUMN_TOKENS):
            raise ValueError("outcome label return target and pnl columns are prohibited")
        raise ValueError("row schema must exactly equal the governed schema")
    for field in ("research_profile_id", "source_registry_hash", "source_id"):
        if row[field] != descriptor[field]:
            raise ValueError(f"row {field} differs from sealed descriptor")
    if row["series_id"] not in SUPPORTED_SERIES:
        raise ValueError("row series_id is not in the exact supported series set")
    observed = _parse_date(row["observation_date"], "observation_date")
    available = _date_from_governed_timestamp(row["available_at"], "available_at")
    retrieved = _date_from_governed_timestamp(row["retrieved_at"], "retrieved_at")
    if observed > available or available > retrieved:
        raise ValueError("row violates observation available retrieved temporal order")
    for field in ("release_id", "revision_id"):
        if not isinstance(row[field], str) or not row[field]:
            raise ValueError(f"{field} must be non-empty text")
    payload_hash = _require_hash(row["source_payload_hash"], "source_payload_hash")
    if payload_hash not in descriptor["allowed_source_payload_hashes"]:
        raise ValueError("row payload hash is outside the sealed descriptor allowlist")
    number, rendered = canonical_number(row["value"])
    normalized = {field: row[field] for field in ROW_FIELDS}
    normalized.update({
        "observation_date": observed.isoformat(),
        "available_at": available.isoformat(),
        "retrieved_at": retrieved.isoformat(),
        "value": rendered,
        "_number": number,
    })
    return normalized


def _rows_hash(rows: Iterable[Mapping[str, Any]]) -> str:
    serializable = [{field: row[field] for field in ROW_FIELDS} for row in rows]
    serializable.sort(key=lambda row: tuple(str(row[field]) for field in ROW_FIELDS))
    return canonical_hash(serializable)


def seal_synthetic_descriptor(rows: Iterable[Mapping[str, Any]], *, source_id: str = "fred_alfred", source_registry_hash: str, manifest_hash: str, archive_file_sha256: str, sealed_at_date: str = "2026-08-07") -> dict[str, Any]:
    """Seal caller-owned synthetic rows; this helper performs no external access."""
    rows = list(rows)
    payload_hashes = sorted({str(row.get("source_payload_hash")) for row in rows})
    provisional = {
        "schema_version": "1.0", "descriptor_version": "pit-v6-sealed-dataset:v1",
        "owner_profile_id": OWNER_PROFILE_ID, "research_profile_id": RESEARCH_PROFILE_ID,
        "source_id": source_id, "source_registry_hash": source_registry_hash,
        "manifest_hash": manifest_hash, "dataset_hash": "0" * 64,
        "archive_file_sha256": archive_file_sha256,
        "allowed_source_payload_hashes": payload_hashes,
        "allowed_series_ids": list(SUPPORTED_SERIES), "exact_row_schema": list(ROW_FIELDS),
        "revision_admission_by_series": dict(CURRENT_REVISION_STATES),
        "row_count": len(rows), "rows_sha256": "0" * 64,
        "data_class": "synthetic_adversarial_fixture", "sealed_at_date": sealed_at_date,
    }
    normalized = [_canonical_row(row, provisional) for row in rows]
    rows_sha = _rows_hash(normalized)
    provisional["rows_sha256"] = rows_sha
    provisional["dataset_hash"] = rows_sha
    provisional["descriptor_sha256"] = canonical_hash(provisional)
    return provisional


def validate_sealed_descriptor(descriptor: Mapping[str, Any], rows: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    rows = list(rows)
    if not isinstance(descriptor, Mapping) or set(descriptor) != set(DESCRIPTOR_FIELDS):
        raise ValueError("sealed descriptor fields differ")
    if descriptor["schema_version"] != "1.0" or descriptor["descriptor_version"] != "pit-v6-sealed-dataset:v1":
        raise ValueError("sealed descriptor identity differs")
    if descriptor["owner_profile_id"] != OWNER_PROFILE_ID or descriptor["research_profile_id"] != RESEARCH_PROFILE_ID:
        raise ValueError("sealed descriptor owner or research profile differs")
    if not isinstance(descriptor["source_id"], str) or not descriptor["source_id"]:
        raise ValueError("sealed descriptor source_id is invalid")
    for field in ("source_registry_hash", "manifest_hash", "dataset_hash", "archive_file_sha256", "rows_sha256", "descriptor_sha256"):
        _require_hash(descriptor[field], field)
    payloads = descriptor["allowed_source_payload_hashes"]
    if not isinstance(payloads, list) or not payloads or payloads != sorted(set(payloads)):
        raise ValueError("payload hash allowlist must be non-empty sorted and unique")
    for item in payloads:
        _require_hash(item, "allowed_source_payload_hashes item")
    if descriptor["allowed_series_ids"] != list(SUPPORTED_SERIES) or descriptor["exact_row_schema"] != list(ROW_FIELDS):
        raise ValueError("sealed descriptor schema or series differs")
    if descriptor["revision_admission_by_series"] != CURRENT_REVISION_STATES or any(state not in ALLOWED_REVISION_STATES for state in descriptor["revision_admission_by_series"].values()):
        raise ValueError("sealed descriptor revision admission differs")
    if descriptor["data_class"] != "synthetic_adversarial_fixture":
        raise ValueError("only synthetic fixtures are authorized by the current contract")
    _parse_date(descriptor["sealed_at_date"], "sealed_at_date")
    body = {key: descriptor[key] for key in DESCRIPTOR_FIELDS if key != "descriptor_sha256"}
    if canonical_hash(body) != descriptor["descriptor_sha256"]:
        raise ValueError("sealed descriptor hash differs")
    if descriptor["row_count"] != len(rows):
        raise ValueError("sealed descriptor row count differs")

    normalized = [_canonical_row(row, descriptor) for row in rows]
    if _rows_hash(normalized) != descriptor["rows_sha256"] or descriptor["dataset_hash"] != descriptor["rows_sha256"]:
        raise ValueError("sealed dataset row or dataset hash differs")
    used_payloads = sorted({row["source_payload_hash"] for row in normalized})
    if used_payloads != payloads:
        raise ValueError("sealed payload allowlist is not exact")

    deduped: dict[tuple[str, str, str, str], tuple[str, dict[str, Any]]] = {}
    for row in normalized:
        key = (row["series_id"], row["observation_date"], row["available_at"], row["revision_id"])
        immutable = {field: row[field] for field in IMMUTABLE_FIELDS}
        content_hash = canonical_hash(immutable)
        current = deduped.get(key)
        if current is not None and current[0] != content_hash:
            raise ValueError("conflicting exact duplicate key in sealed dataset")
        if current is None or row["retrieved_at"] < current[1]["retrieved_at"]:
            deduped[key] = (content_hash, row)
    return [item[1] for item in sorted(deduped.values(), key=lambda item: tuple(str(item[1][field]) for field in ROW_FIELDS))]


def _shift_month(year: int, month: int, offset: int) -> tuple[int, int]:
    absolute = year * 12 + month - 1 + offset
    return absolute // 12, absolute % 12 + 1


def _safe_feature(value: Decimal) -> float:
    if not value.is_finite() or abs(value) > MAX_FEATURE:
        raise ValueError("computed feature is nonfinite or outside the frozen bound")
    converted = float(value)
    if not math.isfinite(converted):
        raise ValueError("computed feature is not safely representable")
    return converted


def _abstain(reason: str) -> dict[str, Any]:
    return {"candidate_calculated": False, "candidate_value": None, "model_admitted": False, "reason": reason, "observation_dates": []}


def _candidate(value: Decimal, dates: list[str], admission_reason: str) -> dict[str, Any]:
    return {"candidate_calculated": True, "candidate_value": _safe_feature(value), "model_admitted": False, "reason": admission_reason, "observation_dates": dates}


def _latest(rows: Mapping[date, Mapping[str, Any]], multiplier: Decimal, reason: str) -> dict[str, Any]:
    if not rows:
        return _abstain("no_eligible_vintage")
    observed = max(rows)
    return _candidate(multiplier * rows[observed]["_number"], [observed.isoformat()], reason)


def _acceleration(rows: Mapping[date, Mapping[str, Any]], reason: str) -> dict[str, Any]:
    by_month: dict[tuple[int, int], tuple[date, Mapping[str, Any]]] = {}
    for observed, row in rows.items():
        key = (observed.year, observed.month)
        if key not in by_month or observed > by_month[key][0]:
            by_month[key] = (observed, row)
    for current in sorted(by_month, reverse=True):
        keys = [current, _shift_month(*current, -1), _shift_month(*current, -12), _shift_month(*current, -13)]
        if not all(key in by_month for key in keys):
            continue
        values = [by_month[key][1]["_number"] for key in keys]
        if values[2] <= 0 or values[3] <= 0:
            return _abstain("nonpositive_yoy_denominator")
        with localcontext() as context:
            context.prec = 50
            result = Decimal(100) * (values[0] / values[2] - 1) - Decimal(100) * (values[1] / values[3] - 1)
        return _candidate(result, [by_month[key][0].isoformat() for key in keys], reason)
    return _abstain("insufficient_contiguous_known_vintage_history")


def _real_yield(left: Mapping[date, Mapping[str, Any]], right: Mapping[date, Mapping[str, Any]], reason: str) -> dict[str, Any]:
    common = set(left) & set(right)
    if not common:
        return _abstain("no_common_eligible_observation_date")
    observed = max(common)
    return _candidate(Decimal(100) * (left[observed]["_number"] - right[observed]["_number"]), [observed.isoformat()], reason)


def construct_sealed_forecast_features(descriptor: Mapping[str, Any], rows: Iterable[Mapping[str, Any]], *, origin: str) -> dict[str, Any]:
    cutoff = _parse_date(origin, "origin")
    if cutoff.day != calendar.monthrange(cutoff.year, cutoff.month)[1]:
        raise ValueError("origin must be a calendar month-end date")
    governed_rows = validate_sealed_descriptor(descriptor, rows)
    selected: dict[str, dict[date, tuple[date, str, Mapping[str, Any]]]] = {series: {} for series in SUPPORTED_SERIES}
    for row in governed_rows:
        observed = date.fromisoformat(row["observation_date"])
        available = date.fromisoformat(row["available_at"])
        if observed > cutoff or available > cutoff:
            continue
        candidate = (available, row["revision_id"], row)
        current = selected[row["series_id"]].get(observed)
        if current is None or candidate[:2] > current[:2]:
            selected[row["series_id"]][observed] = candidate
    eligible = {series: {observed: item[2] for observed, item in values.items()} for series, values in selected.items()}
    reasons = {feature: "revision_admission_blocked:" + ",".join(f"{series}={CURRENT_REVISION_STATES[series]}" for series in series_ids) for feature, series_ids in FEATURE_SERIES.items()}
    features = {
        "credit_spreads": _latest(eligible["BAMLH0A0HYM2"], Decimal(100), reasons["credit_spreads"]),
        "growth": _acceleration(eligible["INDPRO"], reasons["growth"]),
        "inflation": _acceleration(eligible["CPIAUCSL"], reasons["inflation"]),
        "real_yield": _real_yield(eligible["DGS10"], eligible["T10YIE"], reasons["real_yield"]),
    }
    return {
        "origin": cutoff.isoformat(), "ordered_features": features,
        "candidate_vector_complete": all(item["candidate_calculated"] for item in features.values()),
        "features_admitted": 0, "model_use_authorized": False,
        "calibration_authorized": False, "allocation_authorized": False, "trades_authorized": False,
    }


def validate_pit_v6_contract(payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT) -> dict[str, Any]:
    expected_fields = {"schema_version", "artifact", "contract_version", "as_of_date", "owner_profile_id", "research_profile_id", "status", "purpose", "bindings", "stale_review_disclosure", "sealed_dataset_descriptor_contract", "row_contract", "forecast_origin_contract", "revision_admission", "feature_contract", "results_blind_boundary", "authority"}
    if not isinstance(payload, Mapping) or set(payload) != expected_fields:
        raise ValueError("PIT v6 top-level fields differ")
    if canonical_hash(payload) != CANONICAL_SHA256:
        raise ValueError("PIT v6 canonical content differs")
    identity = (payload["schema_version"], payload["artifact"], payload["contract_version"], payload["as_of_date"], payload["owner_profile_id"], payload["research_profile_id"], payload["status"])
    expected_identity = ("1.0", "stage3_pit_v6_sealed_feature_adapter", "stage3-pit-sealed-feature-adapter:v6-candidate", "2026-08-07", OWNER_PROFILE_ID, RESEARCH_PROFILE_ID, "results_blind_successor_candidate_withheld_pending_exact_bundle_review")
    if identity != expected_identity:
        raise ValueError("PIT v6 identity differs")
    if set(payload["bindings"]) != set(EXPECTED_BINDINGS):
        raise ValueError("PIT v6 binding registry differs")
    for name, (path_text, sha, role) in EXPECTED_BINDINGS.items():
        if payload["bindings"][name] != {"path": path_text, "sha256": sha, "role": role}:
            raise ValueError(f"PIT v6 binding identity differs: {name}")
        path = repo_root / path_text
        if not path.is_file() or path.is_symlink() or hashlib.sha256(path.read_bytes()).hexdigest() != sha:
            raise ValueError(f"PIT v6 binding missing or changed: {name}")
    if payload["stale_review_disclosure"]["prior_review_is_current_bundle_approval"] is not False or "exact_v6" not in payload["stale_review_disclosure"]["required_next_review"]:
        raise ValueError("PIT v6 stale-review disclosure differs")
    descriptor = payload["sealed_dataset_descriptor_contract"]
    if descriptor["exact_fields"] != list(DESCRIPTOR_FIELDS) or "synthetic_adversarial_fixture" not in descriptor["synthetic_rule"] or "successor_authority_change" not in descriptor["production_rule"]:
        raise ValueError("PIT v6 descriptor contract differs")
    row = payload["row_contract"]
    if row["exact_allowed_schema"] != list(ROW_FIELDS) or row["immutable_content_excludes"] != ["retrieved_at"] or "prohibited_exactly" not in row["outcome_column_policy"] or "discard_intraday_time" not in row["availability_precision"]:
        raise ValueError("PIT v6 row contract differs")
    origin = payload["forecast_origin_contract"]
    if origin["origin"] != "ISO_calendar_month_end_date" or origin["latest_revised_fallback"] is not False or origin["one_leg_fallback"] is not False or origin["t_plus_h_input"] is not False or "malformed_schema" not in origin["future_row_invariance_excludes"]:
        raise ValueError("PIT v6 origin contract differs")
    revision = payload["revision_admission"]
    if set(revision["allowed_states"]) != ALLOWED_REVISION_STATES or revision["current_by_series"] != CURRENT_REVISION_STATES or revision["all_four_features_currently_abstain"] is not True:
        raise ValueError("PIT v6 revision admission differs")
    feature = payload["feature_contract"]
    if feature["ordered_features"] != list(FEATURE_SERIES) or feature["source_series"] != {key: list(value) for key, value in FEATURE_SERIES.items()} or feature["calculation_bounds"] != {"maximum_absolute_input": "1000000000000", "maximum_absolute_feature": "1000000", "post_operation_nonfinite_or_out_of_bounds": "hard_fail_entire_vector"} or feature["model_use_authorized"] is not False:
        raise ValueError("PIT v6 feature contract differs")
    if any(value is not False for payload in (payload["results_blind_boundary"],) for value in payload.values()):
        raise ValueError("PIT v6 results-blind boundary differs")
    authority = payload["authority"]
    if authority.get("adapter_candidate_complete") is not True or any(value is not False for key, value in authority.items() if key != "adapter_candidate_complete"):
        raise ValueError("PIT v6 authority differs")
    return {"valid": True, "status": "withheld_results_blind_candidate", "features": 4, "features_admitted": 0, "production_data_authorized": False, "allocation_authorized": False, "trades_authorized": False}


def load_and_validate_pit_v6_contract(path: Path = DEFAULT_PATH) -> dict[str, Any]:
    return validate_pit_v6_contract(json.loads(path.read_text(encoding="utf-8")))

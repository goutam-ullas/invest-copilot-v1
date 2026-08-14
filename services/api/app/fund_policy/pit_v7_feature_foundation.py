"""Results-blind PIT v7 trusted-manifest feature foundation.

The feature caller supplies only an opaque handle and a trusted resolver capability.
No production resolver or real-series admission is authorized by this module.
"""

from __future__ import annotations

import calendar
import copy
import hashlib
import hmac
import json
import math
import re
import weakref
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation, localcontext
from pathlib import Path
from typing import Any, Iterable, Mapping, Protocol, runtime_checkable


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / "docs/fund/stage3-pit-v7-trusted-manifest-feature-foundation-2026-08-07.json"
OWNER_PROFILE_ID = "pilot_project_owner_personal_fund"
RESEARCH_PROFILE_ID = "account_independent_v1"
CANONICAL_SHA256 = "59a22c00aa37035adfe4c600027750ed0e1cabd6f9bea4b4cecdce4160f12582"
HASH_RE = re.compile(r"[0-9a-f]{64}")
HANDLE_RE = re.compile(r"pitv7:synthetic:[0-9a-f]{64}")
PLAIN_NUMBER_RE = re.compile(r"-?(?:0|[1-9][0-9]{0,12})(?:\.[0-9]{1,12})?")
SUPPORTED_SERIES = ("BAMLH0A0HYM2", "INDPRO", "CPIAUCSL", "DGS10", "T10YIE")
FEATURE_SERIES = {
    "credit_spreads": ("BAMLH0A0HYM2",),
    "growth": ("INDPRO",),
    "inflation": ("CPIAUCSL",),
    "real_yield": ("DGS10", "T10YIE"),
}
ROW_FIELDS = (
    "series_id", "observation_date", "available_on", "retrieved_on",
    "release_id", "release_sequence", "value", "payload_id",
)
DESCRIPTOR_FIELDS = (
    "descriptor_version", "owner_profile_id", "research_profile_id", "source_id",
    "source_registry_hash", "manifest_hash", "archive_hash", "dataset_hash",
    "payload_hashes", "row_count", "manifest_as_of_date", "sealed_at_date",
    "source_date_semantics", "source_rules", "revision_evidence",
)
REVISION_EVIDENCE_FIELDS = (
    "coverage_start", "coverage_end", "releases_complete", "sequence_verified",
    "publication_calendar_verified", "independently_reviewed",
)
MAX_INPUT = Decimal("1000000000000")
MAX_FEATURE = Decimal("1000000")
MAX_SIGNIFICANT_DIGITS = 24
MAX_FRACTIONAL_DIGITS = 12
MAX_ABSOLUTE_EXPONENT = 12
MAX_INPUT_CHARACTERS = 64
FORBIDDEN_COLUMN_TOKENS = ("outcome", "label", "return", "target", "pnl", "future")
_TRUSTED_RESOLVERS: weakref.WeakSet[Any] = weakref.WeakSet()
EXPECTED_BINDINGS = {
    "pit_v6_contract": ("docs/fund/stage3-pit-v6-sealed-feature-adapter-2026-08-07.json", "83c3aabe8cb4e5fdc3a8691426c4354f6b0176097638a4170d569ec44038bfc9", "rejected_predecessor_contract"),
    "pit_v6_adapter": ("services/api/app/fund_policy/pit_v6_feature_adapter.py", "38100fe110e9e86abde3c959df34326411c233d0ea4cc3426412d9668168f1db", "rejected_predecessor_code_semantics"),
    "pit_v6_tests": ("services/api/tests/test_pit_v6_feature_adapter.py", "fc32631d9fb803eab38e9f12337cbd093a8d1dd2131d714c6ef8051f3865c61a", "predecessor_attack_baseline"),
    "pit_v6_independent_review": ("docs/fund/stage3-pit-v6-sealed-feature-adapter-independent-review-2026-08-07.json", "f677d6ef1aeabf52b9060b0ef51dcb2ea6b83abfb33f38cc8a7e4fc84b33d471", "binding_rejection_and_v7_threat_model"),
    "successor_factor_binding_v3": ("services/api/config/fund_factor_bindings/pilot_project_owner_personal_fund-successor-v3.json", "ab1c46afea5ed2be5b4aa3db8e30e7264fe7509d07a2bc734c8e60d1f03db640", "series_identity_predecessor_without_admission_authority"),
    "vintage_foundation_status": ("docs/fund/stage3-pit-vintage-foundation-status-2026-08-06.json", "207b0fbd84a9190fa9cfbac717a18aa2dd7daedd496d5ee20ae5c10832dea34c", "current_manifest_inventory_and_closed_authority"),
    "macro_vintage_manifest": ("services/api/app/fund_policy/macro_vintage_manifest.py", "c0fc4f737e2660b9b097db0f5e249b3f3a52c2e4e1995111abb11c2c3d28bb5f", "upstream_manifest_semantics_requiring_trusted_resolution_bridge"),
    "fred_vintage_ingestion": ("services/api/app/fund_policy/fred_vintages.py", "3c9231d26a0687e336faf745cd6c642713aa5740cd7cf9e8accebe2dbed4eebc", "upstream_date_and_revision_limitations"),
}


def _canonical_bytes(value: Any) -> bytes:
    return json.dumps(value, allow_nan=False, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("ascii")


def canonical_hash(value: Any) -> str:
    return hashlib.sha256(_canonical_bytes(value)).hexdigest()


def _parse_date(value: Any, field: str) -> date:
    if not isinstance(value, str) or len(value) != 10:
        raise ValueError(f"{field} must be an ISO source-local calendar date")
    try:
        parsed = date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"{field} must be an ISO source-local calendar date") from exc
    if parsed.isoformat() != value:
        raise ValueError(f"{field} must be an ISO source-local calendar date")
    return parsed


def _require_hash(value: Any, field: str) -> str:
    if not isinstance(value, str) or not HASH_RE.fullmatch(value):
        raise ValueError(f"{field} must be a lowercase SHA-256 hash")
    return value


def canonical_number(value: Any) -> tuple[Decimal, str]:
    """Canonicalize only bounded plain decimals before any expansive rendering."""
    if isinstance(value, bool) or isinstance(value, float) or not isinstance(value, (int, Decimal, str)):
        raise ValueError("value must be a bounded plain decimal, Decimal, or integer")
    if isinstance(value, int):
        if value.bit_length() > 44:
            raise ValueError("value exceeds the frozen integer size")
        raw = str(value)
    elif isinstance(value, Decimal):
        if not value.is_finite():
            raise ValueError("value must be finite")
        sign, digits, exponent = value.as_tuple()
        del sign
        if len(digits) > MAX_SIGNIFICANT_DIGITS or abs(exponent) > MAX_ABSOLUTE_EXPONENT:
            raise ValueError("value exceeds frozen precision or exponent bounds")
        if exponent < -MAX_FRACTIONAL_DIGITS:
            raise ValueError("value exceeds frozen fractional digit bounds")
        raw = format(value, "f")
    else:
        raw = value
    if len(raw) > MAX_INPUT_CHARACTERS or not PLAIN_NUMBER_RE.fullmatch(raw):
        raise ValueError("value must be a bounded plain decimal without exponent or whitespace")
    try:
        number = Decimal(raw)
    except InvalidOperation as exc:
        raise ValueError("value must be a governed finite decimal") from exc
    digits = len(number.as_tuple().digits)
    fractional = max(0, -number.as_tuple().exponent)
    if digits > MAX_SIGNIFICANT_DIGITS or fractional > MAX_FRACTIONAL_DIGITS or abs(number) > MAX_INPUT:
        raise ValueError("value exceeds frozen precision, scale, or magnitude")
    if number == 0:
        return Decimal(0), "0"
    rendered = format(number.normalize(), "f")
    if "." in rendered:
        rendered = rendered.rstrip("0").rstrip(".")
    return number, rendered


@dataclass(frozen=True)
class PayloadEvidence:
    payload_id: str
    payload_bytes: bytes
    retrieved_on: str


@dataclass(frozen=True)
class TrustedResolution:
    immutable_handle: str
    descriptor: Mapping[str, Any]
    rows: tuple[Mapping[str, Any], ...]
    payload_evidence: tuple[PayloadEvidence, ...]
    resolver_attestation: str


@runtime_checkable
class TrustedManifestResolver(Protocol):
    def resolve(self, immutable_handle: str) -> TrustedResolution: ...
    def verify(self, resolution: TrustedResolution) -> bool: ...


class TrustedInMemoryManifestStore:
    """Explicit synthetic-only resolver; its private trust root owns fixture identity."""

    def __init__(self, *, trust_root: bytes) -> None:
        if not isinstance(trust_root, bytes) or len(trust_root) < 32:
            raise ValueError("synthetic trust_root must contain at least 32 bytes")
        self.__trust_root = bytes(trust_root)
        self.__records: dict[str, TrustedResolution] = {}
        _TRUSTED_RESOLVERS.add(self)

    def install_synthetic_fixture(
        self, *, rows: Iterable[Mapping[str, Any]], payloads: Mapping[str, tuple[bytes, str]],
        source_registry_hash: str, manifest_hash: str, archive_hash: str,
        manifest_as_of_date: str, sealed_at_date: str,
        source_rules: Mapping[str, Mapping[str, int]],
        revision_evidence: Mapping[str, Mapping[str, Any]],
    ) -> str:
        rows_list = [_normalize_fixture_row(row) for row in rows]
        evidence = tuple(sorted(
            (PayloadEvidence(key, bytes(value[0]), value[1]) for key, value in payloads.items()),
            key=lambda item: item.payload_id,
        ))
        payload_hashes = {item.payload_id: hashlib.sha256(item.payload_bytes).hexdigest() for item in evidence}
        descriptor = {
            "descriptor_version": "pit-v7-trusted-dataset:v1",
            "owner_profile_id": OWNER_PROFILE_ID,
            "research_profile_id": RESEARCH_PROFILE_ID,
            "source_id": "fred_alfred",
            "source_registry_hash": _require_hash(source_registry_hash, "source_registry_hash"),
            "manifest_hash": _require_hash(manifest_hash, "manifest_hash"),
            "archive_hash": _require_hash(archive_hash, "archive_hash"),
            "dataset_hash": _rows_hash(rows_list),
            "payload_hashes": payload_hashes,
            "row_count": len(rows_list),
            "manifest_as_of_date": manifest_as_of_date,
            "sealed_at_date": sealed_at_date,
            "source_date_semantics": "source_local_calendar_date_no_timezone_conversion",
            "source_rules": copy.deepcopy(source_rules),
            "revision_evidence": copy.deepcopy(revision_evidence),
        }
        body = _resolution_body(descriptor, rows_list, evidence)
        handle_digest = hmac.new(self.__trust_root, b"handle:" + _canonical_bytes(body), hashlib.sha256).hexdigest()
        handle = f"pitv7:synthetic:{handle_digest}"
        attestation = hmac.new(self.__trust_root, b"attest:" + _canonical_bytes(body), hashlib.sha256).hexdigest()
        self.__records[handle] = TrustedResolution(handle, copy.deepcopy(descriptor), tuple(copy.deepcopy(rows_list)), evidence, attestation)
        return handle

    def resolve(self, immutable_handle: str) -> TrustedResolution:
        if not isinstance(immutable_handle, str) or not HANDLE_RE.fullmatch(immutable_handle):
            raise ValueError("immutable dataset handle is invalid")
        try:
            resolution = self.__records[immutable_handle]
        except KeyError as exc:
            raise ValueError("immutable dataset handle is not in the trusted store") from exc
        return copy.deepcopy(resolution)

    def verify(self, resolution: TrustedResolution) -> bool:
        if not isinstance(resolution, TrustedResolution) or resolution.immutable_handle not in self.__records:
            return False
        expected_record = self.__records[resolution.immutable_handle]
        body = _resolution_body(resolution.descriptor, resolution.rows, resolution.payload_evidence)
        expected_attestation = hmac.new(self.__trust_root, b"attest:" + _canonical_bytes(body), hashlib.sha256).hexdigest()
        return hmac.compare_digest(expected_attestation, resolution.resolver_attestation) and resolution == expected_record


def _normalize_fixture_row(row: Mapping[str, Any]) -> dict[str, Any]:
    if not isinstance(row, Mapping) or set(row) != set(ROW_FIELDS):
        extra = set(row) - set(ROW_FIELDS) if isinstance(row, Mapping) else set()
        if any(token in str(field).lower() for field in extra for token in FORBIDDEN_COLUMN_TOKENS):
            raise ValueError("outcome-like columns are prohibited")
        raise ValueError("row schema must exactly equal the trusted schema")
    normalized = dict(row)
    for field in ("observation_date", "available_on", "retrieved_on"):
        normalized[field] = _parse_date(row[field], field).isoformat()
    if row["series_id"] not in SUPPORTED_SERIES:
        raise ValueError("series_id is unsupported")
    for field in ("release_id", "payload_id"):
        if not isinstance(row[field], str) or not row[field]:
            raise ValueError(f"{field} must be non-empty text")
    if isinstance(row["release_sequence"], bool) or not isinstance(row["release_sequence"], int) or row["release_sequence"] <= 0:
        raise ValueError("release_sequence must be a positive integer")
    _, normalized["value"] = canonical_number(row["value"])
    return normalized


def _rows_hash(rows: Iterable[Mapping[str, Any]]) -> str:
    ordered = sorted((dict(row) for row in rows), key=lambda row: tuple(str(row[field]) for field in ROW_FIELDS))
    return canonical_hash(ordered)


def _resolution_body(descriptor: Mapping[str, Any], rows: Iterable[Mapping[str, Any]], evidence: Iterable[PayloadEvidence]) -> dict[str, Any]:
    return {
        "descriptor": descriptor,
        "rows": list(rows),
        "payload_evidence": [
            {"payload_id": item.payload_id, "sha256": hashlib.sha256(item.payload_bytes).hexdigest(), "retrieved_on": item.retrieved_on}
            for item in evidence
        ],
    }


def _validate_trusted_resolution(resolver: TrustedManifestResolver, resolution: TrustedResolution) -> list[dict[str, Any]]:
    if resolver not in _TRUSTED_RESOLVERS:
        raise ValueError("resolver lacks the constructor-controlled trust capability")
    if not isinstance(resolver, TrustedManifestResolver) or not resolver.verify(resolution):
        raise ValueError("trusted resolver attestation verification failed")
    descriptor = resolution.descriptor
    if not isinstance(descriptor, Mapping) or set(descriptor) != set(DESCRIPTOR_FIELDS):
        raise ValueError("trusted descriptor fields differ")
    if descriptor["descriptor_version"] != "pit-v7-trusted-dataset:v1" or descriptor["owner_profile_id"] != OWNER_PROFILE_ID or descriptor["research_profile_id"] != RESEARCH_PROFILE_ID or descriptor["source_id"] != "fred_alfred":
        raise ValueError("trusted descriptor identity differs")
    for field in ("source_registry_hash", "manifest_hash", "archive_hash", "dataset_hash"):
        _require_hash(descriptor[field], field)
    if descriptor["source_date_semantics"] != "source_local_calendar_date_no_timezone_conversion":
        raise ValueError("source-local date semantics differ")
    manifest_as_of = _parse_date(descriptor["manifest_as_of_date"], "manifest_as_of_date")
    sealed_at = _parse_date(descriptor["sealed_at_date"], "sealed_at_date")
    if manifest_as_of > sealed_at:
        raise ValueError("seal predates manifest as-of date")
    rules = descriptor["source_rules"]
    revisions = descriptor["revision_evidence"]
    if not isinstance(rules, Mapping) or set(rules) != set(SUPPORTED_SERIES) or not isinstance(revisions, Mapping) or set(revisions) != set(SUPPORTED_SERIES):
        raise ValueError("source rules or revision evidence coverage differs")
    for series in SUPPORTED_SERIES:
        rule = rules[series]
        if not isinstance(rule, Mapping) or set(rule) != {"minimum_publication_lag_days", "maximum_staleness_days"}:
            raise ValueError("source rule fields differ")
        if any(isinstance(value, bool) or not isinstance(value, int) or value < 0 for value in rule.values()) or rule["maximum_staleness_days"] == 0:
            raise ValueError("source rule values are invalid")
        revision = revisions[series]
        if not isinstance(revision, Mapping) or tuple(revision) != REVISION_EVIDENCE_FIELDS:
            raise ValueError("revision evidence fields differ")
        _parse_date(revision["coverage_start"], "coverage_start")
        _parse_date(revision["coverage_end"], "coverage_end")
        if any(revision[field] is not False for field in REVISION_EVIDENCE_FIELDS[2:]):
            raise ValueError("real series must remain unadmitted pending reviewed revision evidence")
    evidence_by_id: dict[str, PayloadEvidence] = {}
    for evidence in resolution.payload_evidence:
        if not isinstance(evidence, PayloadEvidence) or not evidence.payload_id or evidence.payload_id in evidence_by_id:
            raise ValueError("payload evidence identity is invalid or duplicated")
        retrieved = _parse_date(evidence.retrieved_on, "payload retrieved_on")
        if retrieved > sealed_at:
            raise ValueError("seal predates payload retrieval")
        evidence_by_id[evidence.payload_id] = evidence
    if not evidence_by_id or descriptor["payload_hashes"] != {key: hashlib.sha256(item.payload_bytes).hexdigest() for key, item in sorted(evidence_by_id.items())}:
        raise ValueError("payload evidence differs from trusted descriptor")
    rows = [_normalize_fixture_row(row) for row in resolution.rows]
    if descriptor["row_count"] != len(rows) or descriptor["dataset_hash"] != _rows_hash(rows):
        raise ValueError("trusted row count or dataset hash differs")
    used_payloads: set[str] = set()
    deduped: dict[tuple[str, str, str, int], tuple[str, dict[str, Any]]] = {}
    for row in rows:
        observed = _parse_date(row["observation_date"], "observation_date")
        available = _parse_date(row["available_on"], "available_on")
        retrieved = _parse_date(row["retrieved_on"], "retrieved_on")
        rule = rules[row["series_id"]]
        if available < observed + timedelta(days=rule["minimum_publication_lag_days"]) or available > retrieved or retrieved > sealed_at:
            raise ValueError("row violates source publication retrieval or seal chronology")
        if row["payload_id"] not in evidence_by_id:
            raise ValueError("row payload_id lacks independently stored payload evidence")
        used_payloads.add(row["payload_id"])
        key = (row["series_id"], row["observation_date"], row["available_on"], row["release_sequence"])
        content_hash = canonical_hash(row)
        current = deduped.get(key)
        if current is not None and current[0] != content_hash:
            raise ValueError("equal-date equal-sequence revision ambiguity")
        deduped.setdefault(key, (content_hash, row))
    if used_payloads != set(evidence_by_id):
        raise ValueError("declared payload evidence is not used exactly")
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


def _candidate(value: Decimal, dates: list[str], reason: str) -> dict[str, Any]:
    return {"candidate_calculated": True, "candidate_value": _safe_feature(value), "model_admitted": False, "reason": reason, "observation_dates": dates}


def _latest(rows: Mapping[date, Mapping[str, Any]], cutoff: date, max_age: int, multiplier: Decimal, reason: str) -> dict[str, Any]:
    if not rows:
        return _abstain("no_eligible_trusted_vintage")
    observed = max(rows)
    if (cutoff - observed).days > max_age:
        return _abstain("source_staleness_gate_failed")
    number, _ = canonical_number(rows[observed]["value"])
    return _candidate(multiplier * number, [observed.isoformat()], reason)


def _acceleration(rows: Mapping[date, Mapping[str, Any]], cutoff: date, max_age: int, reason: str) -> dict[str, Any]:
    by_month: dict[tuple[int, int], tuple[date, Mapping[str, Any]]] = {}
    for observed, row in rows.items():
        key = (observed.year, observed.month)
        if key not in by_month or observed > by_month[key][0]:
            by_month[key] = (observed, row)
    for current in sorted(by_month, reverse=True):
        latest_date = by_month[current][0]
        if (cutoff - latest_date).days > max_age:
            return _abstain("source_staleness_gate_failed")
        keys = [current, _shift_month(*current, -1), _shift_month(*current, -12), _shift_month(*current, -13)]
        if not all(key in by_month for key in keys):
            continue
        values = [canonical_number(by_month[key][1]["value"])[0] for key in keys]
        if values[2] <= 0 or values[3] <= 0:
            return _abstain("nonpositive_yoy_denominator")
        with localcontext() as context:
            context.prec = 50
            result = Decimal(100) * (values[0] / values[2] - 1) - Decimal(100) * (values[1] / values[3] - 1)
        return _candidate(result, [by_month[key][0].isoformat() for key in keys], reason)
    return _abstain("insufficient_contiguous_known_vintage_history")


def _real_yield(left: Mapping[date, Mapping[str, Any]], right: Mapping[date, Mapping[str, Any]], cutoff: date, max_age: int, reason: str) -> dict[str, Any]:
    common = set(left) & set(right)
    if not common:
        return _abstain("no_common_eligible_observation_date")
    observed = max(common)
    if (cutoff - observed).days > max_age:
        return _abstain("source_staleness_gate_failed")
    left_value = canonical_number(left[observed]["value"])[0]
    right_value = canonical_number(right[observed]["value"])[0]
    return _candidate(Decimal(100) * (left_value - right_value), [observed.isoformat()], reason)


def construct_trusted_forecast_features(*, immutable_dataset_handle: str, trusted_resolver: TrustedManifestResolver, origin: str) -> dict[str, Any]:
    """Resolve a trusted synthetic fixture and calculate non-admitted candidates."""
    cutoff = _parse_date(origin, "origin")
    if cutoff.day != calendar.monthrange(cutoff.year, cutoff.month)[1]:
        raise ValueError("origin must be a calendar month-end date")
    if not isinstance(immutable_dataset_handle, str) or not HANDLE_RE.fullmatch(immutable_dataset_handle):
        raise ValueError("immutable dataset handle is invalid")
    if trusted_resolver not in _TRUSTED_RESOLVERS:
        raise ValueError("resolver lacks the constructor-controlled trust capability")
    resolution = trusted_resolver.resolve(immutable_dataset_handle)
    if resolution.immutable_handle != immutable_dataset_handle:
        raise ValueError("resolver returned a different immutable handle")
    rows = _validate_trusted_resolution(trusted_resolver, resolution)
    descriptor = resolution.descriptor
    selected: dict[str, dict[date, tuple[date, int, Mapping[str, Any]]]] = {series: {} for series in SUPPORTED_SERIES}
    for row in rows:
        observed = date.fromisoformat(row["observation_date"])
        available = date.fromisoformat(row["available_on"])
        if observed > cutoff or available > cutoff:
            continue
        candidate = (available, row["release_sequence"], row)
        current = selected[row["series_id"]].get(observed)
        if current is None or candidate[:2] > current[:2]:
            selected[row["series_id"]][observed] = candidate
    eligible = {series: {observed: item[2] for observed, item in values.items()} for series, values in selected.items()}
    reason = "trusted_revision_evidence_unadmitted"
    rules = descriptor["source_rules"]
    features = {
        "credit_spreads": _latest(eligible["BAMLH0A0HYM2"], cutoff, rules["BAMLH0A0HYM2"]["maximum_staleness_days"], Decimal(100), reason),
        "growth": _acceleration(eligible["INDPRO"], cutoff, rules["INDPRO"]["maximum_staleness_days"], reason),
        "inflation": _acceleration(eligible["CPIAUCSL"], cutoff, rules["CPIAUCSL"]["maximum_staleness_days"], reason),
        "real_yield": _real_yield(eligible["DGS10"], eligible["T10YIE"], cutoff, min(rules["DGS10"]["maximum_staleness_days"], rules["T10YIE"]["maximum_staleness_days"]), reason),
    }
    calculated_complete = all(item["candidate_calculated"] for item in features.values())
    admitted_complete = all(item["model_admitted"] for item in features.values())
    return {
        "origin": cutoff.isoformat(),
        "immutable_dataset_handle": immutable_dataset_handle,
        "ordered_features": features,
        "candidate_vector_calculated_complete": calculated_complete,
        "admitted_vector_complete": admitted_complete,
        "features_calculated": sum(item["candidate_calculated"] for item in features.values()),
        "features_admitted": sum(item["model_admitted"] for item in features.values()),
        "model_use_authorized": False,
        "calibration_authorized": False,
        "allocation_authorized": False,
        "trades_authorized": False,
    }


EXPECTED_TRUSTED_RESOLUTION = {
    "caller_input_exactly": ["immutable_dataset_handle", "trusted_resolver"],
    "caller_supplied_descriptor_lineage_or_rows_authorized": False,
    "resolver_returns_exactly": ["immutable_handle", "descriptor", "rows", "payload_evidence", "resolver_attestation"],
    "trust_rule": "resolver_is_an_injected_object_capability_whose_independent_store_owns_descriptor_rows_payload_evidence_and_attestation; feature_callers_cannot_supply_or_override_lineage_identity",
    "repository_fixture_rule": "explicit_trusted_in_memory_fixture_only; constructor_computes_descriptor_payload_and_dataset_hashes_and_keyed_attestation_from_constructor_owned_trust_root",
    "production_rule": "no_production_resolver_is_authorized; a_separate_reviewed_store_adapter_and_acceptance_artifact_are_required",
}
EXPECTED_DESCRIPTOR_CONTRACT = {
    "exact_fields": list(DESCRIPTOR_FIELDS),
    "chronology_rule": "sealed_at_date_is_on_or_after_manifest_as_of_all_row_retrieval_dates_and_all_payload_retrieval_dates",
    "date_rule": "availability_is_a_source_local_calendar_date; timezone_bearing_or_datetime_values_are_rejected_and_no_UTC_conversion_can_move_availability_earlier",
    "release_rule": "release_sequence_is_a_positive_integer_and_orders_same_available_date_revisions; equal_date_equal_sequence_conflicts_fail_closed",
    "payload_rule": "every_row_payload_id_resolves_to_independently_stored_payload_bytes_whose_SHA256_matches_descriptor_evidence_and_every_declared_payload_is_used",
}
EXPECTED_ROW_CONTRACT = {
    "exact_fields": list(ROW_FIELDS),
    "outcome_like_extra_columns": "hard_fail",
    "temporal_rule": "observation_date_not_after_available_on_not_after_retrieved_on_not_after_sealed_at_date",
    "numeric_rule": "accept_only_non_boolean_integer_plain_decimal_string_or_Decimal; maximum_24_significant_digits_12_fractional_digits_absolute_exponent_12_input_magnitude_1e12_and_64_input_characters_before_plain_rendering; float_and_exponent_string_rejected",
    "duplicate_rule": "identical_duplicates_deduplicate_deterministically; same_series_observation_available_and_release_sequence_with_conflicting_content_hard_fails",
}
EXPECTED_SOURCE_GATE = {
    "supported_source": "fred_alfred",
    "publication_rule": "available_on_must_not_precede_observation_date_and_each_series_uses_the_exact_descriptor_minimum_publication_lag_days",
    "staleness_rule": "candidate_calculation_requires_age_at_origin_not_above_the_exact_descriptor_series_maximum_staleness_days",
    "revision_rule": "model_admission_is_derived_only_from_trusted_series_evidence_fields coverage_start coverage_end releases_complete sequence_verified publication_calendar_verified and independently_reviewed",
    "current_real_series_state": "all_supported_real_series_unadmitted_and_no_runtime_or_contract_path_may_promote_them",
}
EXPECTED_FEATURE_CONTRACT = {
    "origin": "ISO_calendar_month_end_date",
    "ordered_features": list(FEATURE_SERIES),
    "source_series": {key: list(value) for key, value in FEATURE_SERIES.items()},
    "formulas": {
        "credit_spreads": "100_times_latest_eligible_level",
        "growth": "100_times_current_over_t_minus_12_minus_1_less_100_times_t_minus_1_over_t_minus_13_minus_1",
        "inflation": "100_times_current_over_t_minus_12_minus_1_less_100_times_t_minus_1_over_t_minus_13_minus_1",
        "real_yield": "100_times_nominal_10y_less_10y_inflation_expectation_on_latest_common_observation_date",
    },
    "future_or_t_plus_h_inputs": False,
    "latest_revised_fallback": False,
    "one_leg_real_yield_fallback": False,
    "maximum_absolute_feature": "1000000",
    "candidate_completeness_field": "candidate_vector_calculated_complete",
    "admission_completeness_field": "admitted_vector_complete",
    "candidate_and_admission_completeness_are_distinct": True,
}
EXPECTED_BUNDLE_CLOSURE = {
    "this_json_binds_upstream_contract_code_tests_and_rejection_review": True,
    "runtime_semantics_are_exactly_validated_independently_of_canonical_hash": True,
    "successor_json_code_tests_and_new_independent_review_must_be_bound_by_additive_review_before_acceptance": True,
    "current_bundle_accepted": False,
}
RESULTS_BLIND_KEYS = {
    "real_predictor_values_accessed", "outcome_values_accessed", "database_rows_accessed",
    "provider_endpoints_accessed", "private_payloads_accessed", "calibration_run", "backtest_run", "allocation_run",
}
AUTHORITY_KEYS = {
    "trusted_fixture_candidate_complete", "foundation_accepted", "production_resolver_authorized",
    "production_data_consumption_authorized", "predictor_value_access_authorized", "outcome_value_access_authorized",
    "feature_or_model_admission_authorized", "model_specification_authorized", "calibration_authorized",
    "backtest_authorized", "live_prediction_authorized", "allocation_authorized", "capital_deployment_authorized",
    "orders_authorized", "trades_authorized",
}


def validate_pit_v7_contract(payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT) -> dict[str, Any]:
    expected_fields = {
        "schema_version", "artifact", "contract_version", "as_of_date", "owner_profile_id", "research_profile_id",
        "status", "purpose", "bindings", "trusted_resolution_contract", "trusted_descriptor_contract", "row_contract",
        "source_gate_contract", "forecast_feature_contract", "bundle_closure", "results_blind_boundary", "authority",
    }
    if not isinstance(payload, Mapping) or set(payload) != expected_fields:
        raise ValueError("PIT v7 top-level fields differ")
    if canonical_hash(payload) != CANONICAL_SHA256:
        raise ValueError("PIT v7 canonical content differs")
    identity = tuple(payload[key] for key in ("schema_version", "artifact", "contract_version", "as_of_date", "owner_profile_id", "research_profile_id", "status", "purpose"))
    expected_identity = (
        "1.0", "stage3_pit_v7_trusted_manifest_feature_foundation", "stage3-pit-trusted-manifest-feature-foundation:v7-candidate",
        "2026-08-07", OWNER_PROFILE_ID, RESEARCH_PROFILE_ID,
        "results_blind_successor_candidate_withheld_pending_exact_bundle_independent_review",
        "replace_rejected_v6_with_a_trusted_manifest_resolved_results_blind_feature_foundation_without_opening_real_data_or_investment_authority",
    )
    if identity != expected_identity:
        raise ValueError("PIT v7 identity or purpose differs")
    if set(payload["bindings"]) != set(EXPECTED_BINDINGS):
        raise ValueError("PIT v7 binding registry differs")
    for name, (path_text, sha, role) in EXPECTED_BINDINGS.items():
        if payload["bindings"][name] != {"path": path_text, "sha256": sha, "role": role}:
            raise ValueError(f"PIT v7 binding semantics differ: {name}")
        path = repo_root / path_text
        if not path.is_file() or path.is_symlink() or hashlib.sha256(path.read_bytes()).hexdigest() != sha:
            raise ValueError(f"PIT v7 bound file missing or changed: {name}")
    exact_sections = (
        ("trusted_resolution_contract", EXPECTED_TRUSTED_RESOLUTION),
        ("trusted_descriptor_contract", EXPECTED_DESCRIPTOR_CONTRACT),
        ("row_contract", EXPECTED_ROW_CONTRACT),
        ("source_gate_contract", EXPECTED_SOURCE_GATE),
        ("forecast_feature_contract", EXPECTED_FEATURE_CONTRACT),
        ("bundle_closure", EXPECTED_BUNDLE_CLOSURE),
    )
    for name, expected in exact_sections:
        if payload[name] != expected:
            raise ValueError(f"PIT v7 {name} semantics differ")
    boundary = payload["results_blind_boundary"]
    if set(boundary) != RESULTS_BLIND_KEYS or any(value is not False for value in boundary.values()):
        raise ValueError("PIT v7 results-blind boundary differs")
    authority = payload["authority"]
    if set(authority) != AUTHORITY_KEYS or authority["trusted_fixture_candidate_complete"] is not True or any(value is not False for key, value in authority.items() if key != "trusted_fixture_candidate_complete"):
        raise ValueError("PIT v7 authority differs")
    return {
        "valid": True,
        "status": "withheld_results_blind_candidate",
        "features": 4,
        "real_series_admitted": 0,
        "production_resolver_authorized": False,
        "allocation_authorized": False,
        "trades_authorized": False,
    }


def load_and_validate_pit_v7_contract(path: Path = DEFAULT_PATH) -> dict[str, Any]:
    return validate_pit_v7_contract(json.loads(path.read_text(encoding="utf-8")))

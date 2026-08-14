"""Value-blind ALFRED point-in-time admission primitives for macro features.

The module accepts already supplied bytes and has no filesystem, environment,
database, network, strategy-outcome, allocation, order, or trade capability.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal, DivisionByZero, InvalidOperation, Overflow, ROUND_HALF_EVEN, localcontext
from typing import Any, Callable, Mapping, Sequence
from urllib.parse import parse_qsl, urlsplit


class MacroPITAdmissionError(ValueError):
    """Base failure for the fail-closed admission workflow."""


class LineageValidationError(MacroPITAdmissionError):
    """A hash, sidecar, bundle, or payload identity binding failed."""


class SourceAdmissionError(MacroPITAdmissionError):
    """A source failed its exact metadata or parser admission contract."""


class FeatureEvaluationError(MacroPITAdmissionError):
    """A bound value cannot be evaluated under the decimal contract."""


CONTRACT_CHAIN = (
    ("docs/fund/macro-pit-feature-admission-contract-v2-2026-08-11.json", "e7447fbea81b0b591c6775882e34e293ddc097981a0945752232138ff2618c33"),
    ("docs/fund/macro-pit-feature-admission-contract-v3-final-remediation-2026-08-11.json", "c0e8c589a00cac5d0cbb61ec0c67af36c3cb58abb79b28fa03d6db3b2bead77b"),
    ("docs/fund/macro-pit-feature-admission-contract-v4-terminal-remediation-2026-08-11.json", "3bccd58302e884b7f3a68c26b805948ac792a27f47a92cbf3adec08dfb4d4c90"),
    ("docs/fund/macro-pit-feature-admission-contract-v5-precedence-closure-2026-08-11.json", "7613a11c6f9827da734a90039fa2b256b939cbaef58005f2dc3ea46dbf49dc16"),
    ("docs/fund/macro-pit-feature-admission-contract-v6-terminal-chain-2026-08-11.json", "8c604ee8b42eecad0cf270c170483fc7bca0a7bf99a6fe65a5c0552d0a8f904e"),
)
CONTRACT_REVIEW = (
    "docs/fund/macro-pit-feature-admission-contract-v6-independent-review-2026-08-11.json",
    "f640ff2fb57f97081eb2d40ccce90e12ac755458a47293f97a8b47953261500f",
)
PRIVATE_BUNDLE_PATH = "services/api/.fund-account-truth/pilot_project_owner_personal_fund/alfred-v4-failure-diagnostic/stage4-alfred-v4-predecessor-provenance-bundle.json"
PRIVATE_BUNDLE_SHA256 = "7b4042a0cd2949a78ad4a41a3aaadb72d3d8aa1a8151369ca49131a62a23c2aa"
PRIVATE_BUNDLE_INTERNAL_SHA256 = "eb78fd198507eaf8ce91875a9874b7f0cfd1a94003c9fb92d5a3c14dd2ccf2cc"
SOURCE_ROOT = "services/api/.fund-account-truth/pilot_project_owner_personal_fund/macro-pit-source-v1"

SOURCE_CONTRACT = {
    "BAMLH0A0HYM2": {"frequency": "Daily", "units": "Percent", "seasonal_adjustment": "Not Seasonally Adjusted"},
    "CPIAUCSL": {"frequency": "Monthly", "units": "Index 1982-1984=100", "seasonal_adjustment": "Seasonally Adjusted"},
    "DGS10": {"frequency": "Daily", "units": "Percent", "seasonal_adjustment": "Not Seasonally Adjusted"},
    "INDPRO": {"frequency": "Monthly", "units": "Index 2017=100", "seasonal_adjustment": "Seasonally Adjusted"},
    "T10YIE": {"frequency": "Daily", "units": "Percent", "seasonal_adjustment": "Not Seasonally Adjusted"},
}
APPROVED_BUNDLE_SERIES = (
    "BAA10Y", "BAMLH0A0HYM2", "CPIAUCSL", "DEXUSEU", "DGS10",
    "FEDFUNDS", "INDPRO", "T10Y2Y", "T10YIE", "VIXCLS",
)
FEATURE_SOURCES = {
    "credit_spreads": ("BAMLH0A0HYM2",),
    "growth": ("INDPRO",),
    "inflation": ("CPIAUCSL",),
    "real_yield": ("DGS10", "T10YIE"),
}
FEATURE_UNITS = {
    "credit_spreads": "percentage_points",
    "growth": "percentage_points_of_year_over_year_growth_acceleration",
    "inflation": "percentage_points_of_year_over_year_inflation_acceleration",
    "real_yield": "percentage_points",
}
ABSTAIN_REASONS = {
    "source_rejected", "no_active_revision", "explicit_missing_value",
    "insufficient_required_history", "nonpositive_denominator",
    "no_common_observation_date", "stale_observation",
}
AUTHORITY_CLOSURE = {
    "strategy_or_asset_outcome_access": False,
    "feature_outcome_relationships": False,
    "calibration_or_macro_timing": False,
    "candidate_ranking_or_selection": False,
    "allocation_deployment_orders_or_trades": False,
}

_HASH_RE = re.compile(r"[0-9a-f]{64}")
_DATE_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_VALUE_RE = re.compile(r"-?(0|[1-9][0-9]{0,6})(\.[0-9]{1,12})?")
_OUTPUT_FIELDS = {"count", "file_type", "limit", "observations", "offset", "order_by", "output_type", "sort_order", "units"}
_OBSERVATION_FIELDS = {"realtime_start", "realtime_end", "date", "value"}
_SIDEcar_FIELDS = {"logical_payload_name", "canonical_url", "retrieved_at", "response_metadata"}
_ALLOWED_HEADERS = {"content-type", "content-encoding", "content-length", "date", "etag", "last-modified"}


@dataclass(frozen=True)
class PayloadBinding:
    series_id: str
    pass_number: int
    class_id: str
    logical_name: str
    body_sha256: str
    content_length: int
    sidecar_name: str
    sidecar_sha256: str


@dataclass(frozen=True)
class LineagePlan:
    bundle_sha256: str
    bindings: tuple[PayloadBinding, ...]
    input_hashes: tuple[tuple[str, str], ...]


@dataclass(frozen=True)
class RawObservation:
    realtime_start: date
    realtime_end: date
    observation_date: date
    raw_value: str


@dataclass(frozen=True)
class SelectedValue:
    value: Decimal | None
    observation_date: date
    realtime_start: date


def canonical_bytes(value: Any) -> bytes:
    """Canonical newline-terminated UTF-8 JSON used by every durable artifact."""

    try:
        return json.dumps(value, allow_nan=False, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("ascii") + b"\n"
    except (TypeError, ValueError, OverflowError) as exc:
        raise MacroPITAdmissionError("value is not canonically serializable") from exc


def sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def canonical_decimal(value: Decimal) -> str:
    if not isinstance(value, Decimal) or not value.is_finite() or abs(value) > Decimal("1000000"):
        raise FeatureEvaluationError("feature output is nonfinite or out of range")
    try:
        with localcontext() as context:
            context.prec = 50
            context.rounding = ROUND_HALF_EVEN
            context.traps[InvalidOperation] = True
            context.traps[DivisionByZero] = True
            context.traps[Overflow] = True
            rounded = value.quantize(Decimal("0.000000000001"))
    except (InvalidOperation, DivisionByZero, Overflow) as exc:
        raise FeatureEvaluationError("feature output cannot be represented") from exc
    if rounded == 0:
        return "0"
    return format(rounded, "f").rstrip("0").rstrip(".")


def parse_decimal(raw: str) -> Decimal:
    if not isinstance(raw, str) or _VALUE_RE.fullmatch(raw) is None:
        raise FeatureEvaluationError("source value violates the decimal grammar")
    try:
        with localcontext() as context:
            context.prec = 50
            context.rounding = ROUND_HALF_EVEN
            context.traps[InvalidOperation] = True
            context.traps[DivisionByZero] = True
            context.traps[Overflow] = True
            value = Decimal(raw)
    except (InvalidOperation, DivisionByZero, Overflow) as exc:
        raise FeatureEvaluationError("source value is not a finite decimal") from exc
    if not value.is_finite() or abs(value) > Decimal("1000000"):
        raise FeatureEvaluationError("source value is out of range")
    return Decimal(0) if value == 0 else value


def _parse_date(raw: Any, *, allow_open_end: bool = False) -> date:
    if not isinstance(raw, str) or _DATE_RE.fullmatch(raw) is None:
        raise SourceAdmissionError("source date grammar differs")
    if allow_open_end and raw == "9999-12-31":
        return date.max
    if raw == "9999-12-31":
        raise SourceAdmissionError("open-ended date is permitted only for realtime_end")
    try:
        parsed = date.fromisoformat(raw)
    except ValueError as exc:
        raise SourceAdmissionError("source date is invalid") from exc
    if parsed.isoformat() != raw:
        raise SourceAdmissionError("source date is noncanonical")
    return parsed


def _json_object(raw: bytes, label: str) -> dict[str, Any]:
    try:
        value = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise SourceAdmissionError(f"{label} is not JSON") from exc
    if not isinstance(value, dict):
        raise SourceAdmissionError(f"{label} is not an object")
    return value


def _canonical_url_identity(url: Any, *, series_id: str, class_id: str, payload: Mapping[str, Any]) -> None:
    if not isinstance(url, str) or not url.isascii():
        raise LineageValidationError("sidecar canonical URL differs")
    parsed = urlsplit(url)
    if parsed.scheme != "https" or parsed.netloc != "api.stlouisfed.org" or parsed.fragment or parsed.username or parsed.password:
        raise LineageValidationError("sidecar canonical URL differs")
    pairs = parse_qsl(parsed.query, keep_blank_values=True, strict_parsing=True)
    if len(pairs) != len(dict(pairs)):
        raise LineageValidationError("sidecar canonical URL has duplicate parameters")
    query = dict(pairs)
    if query.get("series_id") != series_id or query.get("file_type") != "json":
        raise LineageValidationError("sidecar series identity differs")
    if class_id == "metadata":
        if (
            parsed.path != "/fred/series"
            or set(query) != {"series_id", "file_type", "realtime_start", "realtime_end"}
        ):
            raise LineageValidationError("metadata canonical URL differs")
        _parse_date(query["realtime_start"])
        _parse_date(query["realtime_end"])
        return
    if class_id != "output_type_1" or parsed.path != "/fred/series/observations":
        return
    expected_keys = {"series_id", "observation_start", "units", "sort_order", "observation_end", "output_type", "realtime_start", "realtime_end", "limit", "offset", "file_type"}
    if set(query) != expected_keys or query["units"] != "lin" or query["sort_order"] != "asc" or query["output_type"] != "1":
        raise LineageValidationError("output-1 canonical URL differs")
    if query["limit"] != str(payload["limit"]) or query["offset"] != str(payload["offset"]):
        raise LineageValidationError("output-1 URL pagination differs")
    for key in ("observation_start", "observation_end", "realtime_start", "realtime_end"):
        _parse_date(query[key])


def _validate_sidecar(raw: bytes, binding: PayloadBinding, body: bytes, payload: Mapping[str, Any]) -> None:
    sidecar = _json_object(raw, "sidecar")
    if set(sidecar) != _SIDEcar_FIELDS or sidecar["logical_payload_name"] != binding.logical_name:
        raise LineageValidationError("sidecar schema or body identity differs")
    response = sidecar.get("response_metadata")
    if not isinstance(response, dict) or set(response) != {"status_code", "headers", "content_sha256"}:
        raise LineageValidationError("sidecar response metadata differs")
    headers = response["headers"]
    if (
        response["status_code"] != 200
        or response["content_sha256"] != binding.body_sha256
        or response["content_sha256"] != sha256_bytes(body)
        or not isinstance(headers, dict)
        or len(headers) > 6
        or not set(headers).issubset(_ALLOWED_HEADERS)
        or any(not isinstance(item, str) or len(item.encode("utf-8")) > 8192 for item in headers.values())
        or str(headers.get("content-encoding", "")).lower() not in {"", "identity"}
    ):
        raise LineageValidationError("sidecar success proof differs")
    retrieved_at = sidecar.get("retrieved_at")
    if not isinstance(retrieved_at, str) or not retrieved_at.isascii() or len(retrieved_at) > 128:
        raise LineageValidationError("sidecar retrieval identity differs")
    _canonical_url_identity(sidecar["canonical_url"], series_id=binding.series_id, class_id=binding.class_id, payload=payload)


def _validate_bound_bundle_object(bundle: Mapping[str, Any]) -> None:
    supplied = dict(bundle)
    internal = supplied.pop("internal_bundle_sha256", None)
    if internal != PRIVATE_BUNDLE_INTERNAL_SHA256 or sha256_bytes(canonical_bytes(supplied)[:-1]) != internal:
        raise LineageValidationError("private bundle internal hash differs")
    if (
        bundle.get("schema_version") != "2.0"
        or bundle.get("artifact") != "stage4_alfred_v4_predecessor_provenance_bundle"
        or bundle.get("owner_profile_id") != "pilot_project_owner_personal_fund"
        or bundle.get("approved_series") != list(APPROVED_BUNDLE_SERIES)
        or bundle.get("complete_v3_archive_verified") is not True
        or bundle.get("consumer_authority") is not False
        or bundle.get("economic_values_materialized_compared_or_emitted") is not False
    ):
        raise LineageValidationError("private bundle binding differs")
    evidence = bundle.get("series_evidence")
    if not isinstance(evidence, list) or [item.get("series_id") for item in evidence if isinstance(item, dict)] != list(APPROVED_BUNDLE_SERIES):
        raise LineageValidationError("private bundle series inventory differs")


def _bindings_from_bundle(bundle: Mapping[str, Any]) -> tuple[PayloadBinding, ...]:
    output: list[PayloadBinding] = []
    by_series = {item["series_id"]: item for item in bundle["series_evidence"]}
    for series_id in SOURCE_CONTRACT:
        row = by_series[series_id]
        if row.get("selected_pagination_pass_pair_match") is not True or not isinstance(row.get("passes"), list) or len(row["passes"]) != 2:
            raise LineageValidationError("private bundle pass proof differs")
        normalized: list[dict[tuple[str, str], tuple[str, int]]] = []
        for expected_pass, pass_row in zip((1, 2), row["passes"], strict=True):
            if not isinstance(pass_row, dict) or pass_row.get("pass") != expected_pass or not isinstance(pass_row.get("classes"), dict):
                raise LineageValidationError("private bundle pass schema differs")
            classes = pass_row["classes"]
            if set(classes) != {"metadata", "release", "vintage_dates", "output_type_1"}:
                raise LineageValidationError("private bundle class universe differs")
            pass_normalized: dict[tuple[str, str], tuple[str, int]] = {}
            for class_id, items in classes.items():
                if not isinstance(items, list) or not items:
                    raise LineageValidationError("private bundle class is empty")
                for item in items:
                    required = {"logical_payload_name", "archive_entry_hash", "payload_sha256", "content_length", "sidecar_logical_payload_name", "sidecar_archive_entry_hash", "sidecar_payload_sha256"}
                    if class_id in {"vintage_dates", "output_type_1"}:
                        required.add("page")
                    if not isinstance(item, dict) or set(item) != required:
                        raise LineageValidationError("private bundle payload schema differs")
                    name = item["logical_payload_name"]
                    neutral = re.sub(r"pass-[12]\.", "pass-N.", name, count=1)
                    for key in ("archive_entry_hash", "payload_sha256", "sidecar_archive_entry_hash", "sidecar_payload_sha256"):
                        if not isinstance(item[key], str) or _HASH_RE.fullmatch(item[key]) is None:
                            raise LineageValidationError("private bundle payload hash differs")
                    if (
                        not isinstance(item["content_length"], int)
                        or isinstance(item["content_length"], bool)
                        or item["content_length"] < 0
                        or item["sidecar_logical_payload_name"] != name + ".metadata.json"
                    ):
                        raise LineageValidationError("private bundle payload binding differs")
                    pass_normalized[(class_id, neutral)] = (
                        item["payload_sha256"], item["content_length"]
                    )
                    output.append(PayloadBinding(series_id, expected_pass, class_id, name, item["payload_sha256"], item["content_length"], item["sidecar_logical_payload_name"], item["sidecar_payload_sha256"]))
            normalized.append(pass_normalized)
        if normalized[0] != normalized[1]:
            raise LineageValidationError("canonical and verification pass bodies differ")
    names = [item.logical_name for item in output] + [item.sidecar_name for item in output]
    if len(names) != len(set(names)):
        raise LineageValidationError("private bundle payload names are not unique")
    return tuple(output)


def load_bound_lineage_plan(bundle_bytes: bytes) -> LineagePlan:
    """Validate the exact fixed private bundle without reading source values."""

    if sha256_bytes(bundle_bytes) != PRIVATE_BUNDLE_SHA256:
        raise LineageValidationError("private bundle file hash differs")
    bundle = _json_object(bundle_bytes, "private bundle")
    if bundle_bytes != canonical_bytes(bundle):
        raise LineageValidationError("private bundle serialization differs")
    _validate_bound_bundle_object(bundle)
    verified_bindings = _bindings_from_bundle(bundle)
    bindings = tuple(
        item for item in verified_bindings if item.class_id in {"metadata", "output_type_1"}
    )
    input_hashes = [(PRIVATE_BUNDLE_PATH, PRIVATE_BUNDLE_SHA256)]
    for item in bindings:
        input_hashes.extend(((f"{SOURCE_ROOT}/{item.logical_name}", item.body_sha256), (f"{SOURCE_ROOT}/{item.sidecar_name}", item.sidecar_sha256)))
    input_hashes.sort(key=lambda item: item[0].encode("utf-8"))
    if len(input_hashes) != len({path for path, _sha in input_hashes}):
        raise LineageValidationError("run input paths are not unique")
    return LineagePlan(PRIVATE_BUNDLE_SHA256, bindings, tuple(input_hashes))


def synthetic_lineage_plan(bindings: Sequence[PayloadBinding]) -> LineagePlan:
    """Construct an explicitly synthetic plan; never accepted by the private runner."""

    if not bindings or any(not item.logical_name.startswith("synthetic.") for item in bindings):
        raise LineageValidationError("synthetic lineage identities differ")
    inputs: list[tuple[str, str]] = []
    for item in bindings:
        inputs.extend(((item.logical_name, item.body_sha256), (item.sidecar_name, item.sidecar_sha256)))
    inputs.sort(key=lambda item: item[0].encode("utf-8"))
    return LineagePlan("synthetic", tuple(bindings), tuple(inputs))


def parse_metadata_payload(raw: bytes, series_id: str) -> None:
    payload = _json_object(raw, "series metadata")
    rows = payload.get("seriess")
    if not isinstance(rows, list) or len(rows) != 1 or not isinstance(rows[0], dict):
        raise SourceAdmissionError("series metadata cardinality differs")
    row = rows[0]
    expected = {"id": series_id, **SOURCE_CONTRACT[series_id]}
    if any(row.get(key) != value for key, value in expected.items()):
        raise SourceAdmissionError("series metadata contract differs")


def parse_output_type_1(raw: bytes) -> tuple[RawObservation, ...]:
    payload = _json_object(raw, "output-type-1 payload")
    if set(payload) != _OUTPUT_FIELDS:
        raise SourceAdmissionError("output-type-1 schema differs")
    observations = payload["observations"]
    if (
        payload["file_type"] != "json"
        or payload["limit"] != 100000
        or not isinstance(payload["offset"], int)
        or isinstance(payload["offset"], bool)
        or payload["offset"] < 0
        or payload["order_by"] != "observation_date"
        or payload["output_type"] != 1
        or payload["sort_order"] != "asc"
        or payload["units"] != "lin"
        or not isinstance(observations, list)
        or payload["count"] != len(observations)
    ):
        raise SourceAdmissionError("output-type-1 response metadata differs")
    result: list[RawObservation] = []
    for row in observations:
        if not isinstance(row, dict) or set(row) != _OBSERVATION_FIELDS or not isinstance(row["value"], str):
            raise SourceAdmissionError("output-type-1 observation schema differs")
        realtime_start = _parse_date(row["realtime_start"])
        realtime_end = _parse_date(row["realtime_end"], allow_open_end=True)
        observation_date = _parse_date(row["date"])
        if realtime_start > realtime_end:
            raise SourceAdmissionError("realtime interval is inverted")
        result.append(RawObservation(realtime_start, realtime_end, observation_date, row["value"]))
    return tuple(result)


def consume_lineage(plan: LineagePlan, loader: Callable[[str], bytes]) -> tuple[dict[str, str], dict[str, tuple[RawObservation, ...]]]:
    """Hash all planned bytes, validate sidecars, and parse canonical-pass sources."""

    states = {series: "ADMITTED_PIT_SOURCE" for series in SOURCE_CONTRACT}
    rows: dict[str, list[RawObservation]] = {series: [] for series in SOURCE_CONTRACT}
    canonical_hashes: dict[tuple[str, str], str] = {}
    for binding in plan.bindings:
        body = loader(binding.logical_name)
        sidecar = loader(binding.sidecar_name)
        if len(body) != binding.content_length or sha256_bytes(body) != binding.body_sha256 or sha256_bytes(sidecar) != binding.sidecar_sha256:
            raise LineageValidationError("source body or sidecar hash differs")
        payload = _json_object(body, "bound source payload")
        _validate_sidecar(sidecar, binding, body, payload)
        neutral = (binding.class_id, re.sub(r"pass-[12]\.", "pass-N.", binding.logical_name, count=1))
        if binding.pass_number == 1:
            canonical_hashes[neutral] = binding.body_sha256
        elif canonical_hashes.get(neutral) != binding.body_sha256:
            raise LineageValidationError("canonical and verification body hashes differ")
        if binding.pass_number != 1:
            continue
        try:
            if binding.class_id == "metadata":
                parse_metadata_payload(body, binding.series_id)
            elif binding.class_id == "output_type_1":
                rows[binding.series_id].extend(parse_output_type_1(body))
        except SourceAdmissionError:
            states[binding.series_id] = "REJECTED_SOURCE"
    output: dict[str, tuple[RawObservation, ...]] = {}
    for series, items in rows.items():
        deduplicated: dict[tuple[date, date, date], str] = {}
        for item in items:
            key = (item.observation_date, item.realtime_start, item.realtime_end)
            prior = deduplicated.get(key)
            if prior is not None and prior != item.raw_value:
                states[series] = "REJECTED_SOURCE"
            deduplicated[key] = item.raw_value
        output[series] = tuple(
            RawObservation(key[1], key[2], key[0], value)
            for key, value in sorted(deduplicated.items())
        )
    return states, output


def _month_end(value: date) -> date:
    next_month = date(value.year + (value.month == 12), 1 if value.month == 12 else value.month + 1, 1)
    return next_month - timedelta(days=1)


def forecast_origins() -> tuple[date, ...]:
    output: list[date] = []
    year, month = 2007, 9
    while (year, month) <= (2026, 7):
        output.append(_month_end(date(year, month, 1)))
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    if len(output) != 227:
        raise MacroPITAdmissionError("forecast-origin count differs")
    return tuple(output)


def _selected_by_observation(rows: Sequence[RawObservation], origin: date) -> dict[date, SelectedValue]:
    active: dict[date, list[RawObservation]] = {}
    for row in rows:
        known_by = row.realtime_start + timedelta(days=1)
        if row.observation_date > origin or known_by > origin or row.realtime_end < origin:
            continue
        active.setdefault(row.observation_date, []).append(row)
    selected: dict[date, SelectedValue] = {}
    for observation_date, candidates in active.items():
        if len(candidates) != 1:
            raise FeatureEvaluationError("multiple active revisions conflict")
        row = candidates[0]
        value = None if row.raw_value == "." else parse_decimal(row.raw_value)
        selected[observation_date] = SelectedValue(value, observation_date, row.realtime_start)
    return selected


def _abstain(origin: date, feature_id: str, reason: str) -> dict[str, Any]:
    if reason not in ABSTAIN_REASONS:
        raise MacroPITAdmissionError("abstain reason differs")
    return {
        "origin": origin.isoformat(), "feature_id": feature_id, "status": "ABSTAIN",
        "value_or_null": None, "output_units": FEATURE_UNITS[feature_id],
        "component_observation_dates": [], "component_realtime_starts": [],
        "age_days_or_null": None, "abstain_reason_or_null": reason,
    }


def _available(origin: date, feature_id: str, value: Decimal, components: Sequence[SelectedValue], age_days: int) -> dict[str, Any]:
    return {
        "origin": origin.isoformat(), "feature_id": feature_id, "status": "AVAILABLE",
        "value_or_null": canonical_decimal(value), "output_units": FEATURE_UNITS[feature_id],
        "component_observation_dates": [item.observation_date.isoformat() for item in components],
        "component_realtime_starts": [item.realtime_start.isoformat() for item in components],
        "age_days_or_null": age_days, "abstain_reason_or_null": None,
    }


def _daily_feature(origin: date, feature_id: str, selected: Mapping[date, SelectedValue]) -> dict[str, Any]:
    if not selected:
        return _abstain(origin, feature_id, "no_active_revision")
    item = selected[max(selected)]
    if item.value is None:
        return _abstain(origin, feature_id, "explicit_missing_value")
    age = (origin - item.observation_date).days
    if age > 7:
        return _abstain(origin, feature_id, "stale_observation")
    return _available(origin, feature_id, item.value, (item,), age)


def _shift_month(year: int, month: int, offset: int) -> tuple[int, int]:
    value = year * 12 + month - 1 + offset
    return value // 12, value % 12 + 1


def _monthly_acceleration(origin: date, feature_id: str, selected: Mapping[date, SelectedValue]) -> dict[str, Any]:
    if not selected:
        return _abstain(origin, feature_id, "no_active_revision")
    by_month: dict[tuple[int, int], SelectedValue] = {}
    for key, item in selected.items():
        month_key = (key.year, key.month)
        if month_key in by_month:
            raise FeatureEvaluationError("multiple selected observations share a month")
        by_month[month_key] = item
    saw_missing = False
    saw_nonpositive = False
    for year, month in sorted(by_month, reverse=True):
        period_end = _month_end(date(year, month, 1))
        if period_end > origin:
            continue
        keys = [_shift_month(year, month, offset) for offset in (0, -1, -12, -13)]
        if not all(key in by_month for key in keys):
            continue
        components = [by_month[key] for key in keys]
        if any(item.value is None for item in components):
            saw_missing = True
            continue
        values = [item.value for item in components]
        if any(value is None or value <= 0 for value in values):
            saw_nonpositive = True
            continue
        age = (origin - period_end).days
        if age > 62:
            return _abstain(origin, feature_id, "stale_observation")
        with localcontext() as context:
            context.prec = 50
            context.rounding = ROUND_HALF_EVEN
            context.traps[InvalidOperation] = True
            context.traps[DivisionByZero] = True
            context.traps[Overflow] = True
            value = Decimal(100) * ((values[0] / values[2] - 1) - (values[1] / values[3] - 1))
        return _available(origin, feature_id, value, components, age)
    reason = "explicit_missing_value" if saw_missing else ("nonpositive_denominator" if saw_nonpositive else "insufficient_required_history")
    return _abstain(origin, feature_id, reason)


def _real_yield(origin: date, nominal: Mapping[date, SelectedValue], breakeven: Mapping[date, SelectedValue]) -> dict[str, Any]:
    if not nominal or not breakeven:
        return _abstain(origin, "real_yield", "no_active_revision")
    common = set(nominal).intersection(breakeven)
    if not common:
        return _abstain(origin, "real_yield", "no_common_observation_date")
    observation_date = max(common)
    components = (nominal[observation_date], breakeven[observation_date])
    if any(item.value is None for item in components):
        return _abstain(origin, "real_yield", "explicit_missing_value")
    age = (origin - observation_date).days
    if age > 7:
        return _abstain(origin, "real_yield", "stale_observation")
    return _available(origin, "real_yield", components[0].value - components[1].value, components, age)


def evaluate_panel(series_states: Mapping[str, str], observations: Mapping[str, Sequence[RawObservation]]) -> list[dict[str, Any]]:
    if set(series_states) != set(SOURCE_CONTRACT) or set(observations) != set(SOURCE_CONTRACT):
        raise MacroPITAdmissionError("series evaluation universe differs")
    if any(value not in {"ADMITTED_PIT_SOURCE", "REJECTED_SOURCE"} for value in series_states.values()):
        raise MacroPITAdmissionError("series admission state differs")
    panel: list[dict[str, Any]] = []
    for origin in forecast_origins():
        selected = {
            series: _selected_by_observation(observations[series], origin)
            for series in SOURCE_CONTRACT
            if series_states[series] == "ADMITTED_PIT_SOURCE"
        }
        for feature_id, sources in FEATURE_SOURCES.items():
            if any(series_states[source] == "REJECTED_SOURCE" for source in sources):
                panel.append(_abstain(origin, feature_id, "source_rejected"))
            elif feature_id == "credit_spreads":
                panel.append(_daily_feature(origin, feature_id, selected[sources[0]]))
            elif feature_id in {"growth", "inflation"}:
                panel.append(_monthly_acceleration(origin, feature_id, selected[sources[0]]))
            else:
                panel.append(_real_yield(origin, selected[sources[0]], selected[sources[1]]))
    if len(panel) != 227 * 4:
        raise MacroPITAdmissionError("private panel row count differs")
    return panel


def public_ledger_summary(panel: Sequence[Mapping[str, Any]], series_states: Mapping[str, str]) -> dict[str, Any]:
    if len(panel) != 908:
        raise MacroPITAdmissionError("public ledger panel cardinality differs")
    counts: dict[str, dict[str, int]] = {}
    boundaries: dict[str, dict[str, str | None]] = {}
    by_origin: dict[str, set[str]] = {}
    for feature_id in FEATURE_SOURCES:
        rows = [row for row in panel if row.get("feature_id") == feature_id]
        if len(rows) != 227:
            raise MacroPITAdmissionError("public ledger feature cardinality differs")
        available = [row for row in rows if row.get("status") == "AVAILABLE"]
        abstain = [row for row in rows if row.get("status") == "ABSTAIN"]
        if len(available) + len(abstain) != 227:
            raise MacroPITAdmissionError("public ledger status differs")
        counts[feature_id] = {"AVAILABLE": len(available), "ABSTAIN": len(abstain)}
        boundaries[feature_id] = {
            "first_available_origin": available[0]["origin"] if available else None,
            "last_available_origin": available[-1]["origin"] if available else None,
        }
        for row in available:
            by_origin.setdefault(row["origin"], set()).add(feature_id)
    origin_strings = [item.isoformat() for item in forecast_origins()]
    complete = [len(by_origin.get(origin, set())) == 4 for origin in origin_strings]
    maximum_run = run = 0
    for is_complete in complete:
        run = 0 if is_complete else run + 1
        maximum_run = max(maximum_run, run)
    all_four = sum(complete)
    sources_all_admitted = all(value == "ADMITTED_PIT_SOURCE" for value in series_states.values())
    eligible = sources_all_admitted and all_four >= 182 and maximum_run <= 6
    return {
        "series_admission_states": dict(sorted(series_states.items())),
        "per_feature_available_and_abstain_counts": counts,
        "first_and_last_available_origins": boundaries,
        "all_four_available_origin_count": all_four,
        "maximum_consecutive_incomplete_origins": maximum_run,
        "panel_eligibility": eligible,
    }


def canonical_run_identity(*, implementation_sha256: str, tests_sha256: str, inputs: Sequence[tuple[str, str]]) -> str:
    if _HASH_RE.fullmatch(implementation_sha256) is None or _HASH_RE.fullmatch(tests_sha256) is None:
        raise MacroPITAdmissionError("implementation or tests hash differs")
    ordered = sorted(inputs, key=lambda item: item[0].encode("utf-8"))
    if list(inputs) != ordered or len(ordered) != len({path for path, _sha in ordered}):
        raise MacroPITAdmissionError("run input order or uniqueness differs")
    if any(not isinstance(path, str) or not path or path.startswith("/") or _HASH_RE.fullmatch(sha) is None for path, sha in ordered):
        raise MacroPITAdmissionError("run input binding differs")
    preimage = {
        "contract_chain": [{"path": path, "sha256": sha} for path, sha in CONTRACT_CHAIN],
        "implementation_sha256": implementation_sha256,
        "inputs": [{"path": path, "sha256": sha} for path, sha in ordered],
        "tests_sha256": tests_sha256,
    }
    return sha256_bytes(canonical_bytes(preimage))


__all__ = (
    "ABSTAIN_REASONS", "AUTHORITY_CLOSURE", "CONTRACT_CHAIN", "CONTRACT_REVIEW",
    "FEATURE_SOURCES", "LineagePlan", "LineageValidationError", "MacroPITAdmissionError",
    "PayloadBinding", "PRIVATE_BUNDLE_PATH", "PRIVATE_BUNDLE_SHA256", "RawObservation",
    "SOURCE_CONTRACT", "SOURCE_ROOT", "SourceAdmissionError", "canonical_bytes",
    "canonical_decimal", "canonical_run_identity", "consume_lineage", "evaluate_panel",
    "forecast_origins", "load_bound_lineage_plan", "parse_decimal", "parse_output_type_1",
    "public_ledger_summary", "sha256_bytes", "synthetic_lineage_plan",
)

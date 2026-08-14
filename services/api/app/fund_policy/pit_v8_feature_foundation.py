"""Results-blind PIT v8 process-owned trust foundation.

Production feature calls accept only an opaque handle and an origin.  This
candidate intentionally has no production resolver installed.  Synthetic
tests use a separate factory whose resolver and keys remain closure-owned.
"""

from __future__ import annotations

import calendar
import hashlib
import hmac
import json
import math
import re
import secrets
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation, localcontext
from pathlib import Path
from types import MappingProxyType
from typing import Any, Callable, Iterable, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / "docs/fund/stage3-pit-v8-process-trust-feature-foundation-2026-08-07.json"
OWNER_PROFILE_ID = "pilot_project_owner_personal_fund"
RESEARCH_PROFILE_ID = "account_independent_v1"
CANONICAL_SHA256 = "4003eeab8397a5b3dc7845e91c56c9068ab14528cda18abd71b19ce6dfd38622"
HASH_RE = re.compile(r"[0-9a-f]{64}")
HANDLE_RE = re.compile(r"pitv8:(?:test|production):[A-Za-z0-9_-]{8,64}:[A-Za-z0-9_-]{8,64}:[0-9a-f]{64}")
PLAIN_NUMBER_RE = re.compile(r"-?(?:0|[1-9][0-9]{0,12})(?:\.[0-9]{1,12})?")
SUPPORTED_SERIES = ("BAMLH0A0HYM2", "INDPRO", "CPIAUCSL", "DGS10", "T10YIE")
FEATURE_SERIES = MappingProxyType({
    "credit_spreads": ("BAMLH0A0HYM2",),
    "growth": ("INDPRO",),
    "inflation": ("CPIAUCSL",),
    "real_yield": ("DGS10", "T10YIE"),
})
ROW_FIELDS = (
    "series_id", "observation_date", "available_on", "retrieved_on", "release_id",
    "release_sequence", "value", "payload_id", "payload_row_index",
)
REVISION_FIELDS = (
    "coverage_start", "coverage_end", "releases_complete", "sequence_verified",
    "publication_calendar_verified", "independently_reviewed", "evidence_hash",
)
MAX_INPUT = Decimal("1000000000000")
MAX_FEATURE = Decimal("1000000")
FORBIDDEN_COLUMN_TOKENS = ("outcome", "label", "return", "target", "pnl", "future")


def _freeze(value: Any) -> Any:
    if isinstance(value, Mapping):
        return MappingProxyType({str(k): _freeze(v) for k, v in value.items()})
    if isinstance(value, (list, tuple)):
        return tuple(_freeze(v) for v in value)
    return value


_SERIES_POLICY_REGISTRY = _freeze({
    "registry_id": "pit-v8-governed-series-policy:synthetic-candidate-v1",
    "registry_hash": "f" * 64,
    "source_id": "synthetic_fred_alfred_shape_only",
    "parser_recipe_id": "pit-v8-canonical-json-payload-rows:v1",
    "series": {
        "BAMLH0A0HYM2": {"minimum_publication_lag_days": 0, "maximum_staleness_days": 5, "frequency": "daily"},
        "INDPRO": {"minimum_publication_lag_days": 0, "maximum_staleness_days": 45, "frequency": "monthly"},
        "CPIAUCSL": {"minimum_publication_lag_days": 0, "maximum_staleness_days": 45, "frequency": "monthly"},
        "DGS10": {"minimum_publication_lag_days": 0, "maximum_staleness_days": 5, "frequency": "daily"},
        "T10YIE": {"minimum_publication_lag_days": 0, "maximum_staleness_days": 5, "frequency": "daily"},
    },
    "real_series_admitted": False,
})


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
    if isinstance(value, bool) or isinstance(value, float) or not isinstance(value, (int, Decimal, str)):
        raise ValueError("value must be a bounded plain decimal, Decimal, or integer")
    if isinstance(value, int):
        if value.bit_length() > 44:
            raise ValueError("value exceeds the frozen integer size")
        raw = str(value)
    elif isinstance(value, Decimal):
        if not value.is_finite() or len(value.as_tuple().digits) > 24 or abs(value.as_tuple().exponent) > 12:
            raise ValueError("value exceeds frozen precision or exponent bounds")
        raw = format(value, "f")
    else:
        raw = value
    if len(raw) > 64 or not PLAIN_NUMBER_RE.fullmatch(raw):
        raise ValueError("value must be a bounded plain decimal without exponent or whitespace")
    try:
        number = Decimal(raw)
    except InvalidOperation as exc:
        raise ValueError("value must be a governed finite decimal") from exc
    if len(number.as_tuple().digits) > 24 or max(0, -number.as_tuple().exponent) > 12 or abs(number) > MAX_INPUT:
        raise ValueError("value exceeds frozen precision, scale, or magnitude")
    if number == 0:
        return Decimal(0), "0"
    rendered = format(number.normalize(), "f")
    if "." in rendered:
        rendered = rendered.rstrip("0").rstrip(".")
    return number, rendered


@dataclass(frozen=True)
class _KeyState:
    key_id: str
    key: bytes
    activated_on: date
    retires_on: date
    revoked: bool = False


@dataclass(frozen=True)
class _Record:
    handle: str
    store_id: str
    key_id: str
    nonce: str
    issued_on: str
    expires_on: str
    descriptor: Mapping[str, Any]
    rows: tuple[Mapping[str, Any], ...]
    payloads: tuple[tuple[str, bytes, str], ...]
    attestation: str


class _FinalResolver:
    """Closure-owned implementation. Construction requires a closure token."""

    __slots__ = ("__resolve", "__consume", "__admin", "__weakref__")

    def __init_subclass__(cls, **kwargs: Any) -> None:
        del kwargs
        raise TypeError("process-owned resolver is final and cannot be subclassed")

    def __init__(self, token: object, expected: object, resolve: Callable[..., _Record], consume: Callable[..., None], admin: Callable[..., Any]) -> None:
        if token is not expected:
            raise TypeError("process-owned resolver construction is private")
        self.__resolve = resolve
        self.__consume = consume
        self.__admin = admin

    def _resolve_once(self, handle: str, origin: date) -> _Record:
        record = self.__resolve(handle, origin)
        self.__consume(record)
        return record

    def _admin_for_test(self, action: str, **kwargs: Any) -> Any:
        return self.__admin(action, **kwargs)


class SyntheticProcessHarness:
    """Final test-only facade; never accepted by the production entry point."""

    __slots__ = ("__resolver", "__install")

    def __init_subclass__(cls, **kwargs: Any) -> None:
        del kwargs
        raise TypeError("synthetic process harness is final")

    def __init__(self, resolver: _FinalResolver, install: Callable[..., str]) -> None:
        self.__resolver = resolver
        self.__install = install

    def install_synthetic_payloads(self, **kwargs: Any) -> str:
        return self.__install(**kwargs)

    def construct(self, *, immutable_dataset_handle: str, origin: str) -> dict[str, Any]:
        return _construct(self.__resolver, immutable_dataset_handle, origin)

    def rotate_key(self, *, key_id: str, key: bytes, activated_on: str, retires_on: str) -> None:
        self.__resolver._admin_for_test("rotate", key_id=key_id, key=key, activated_on=activated_on, retires_on=retires_on)

    def revoke_key(self, key_id: str) -> None:
        self.__resolver._admin_for_test("revoke_key", key_id=key_id)

    def revoke_handle(self, handle: str) -> None:
        self.__resolver._admin_for_test("revoke_handle", handle=handle)


def _normalize_row(row: Mapping[str, Any], payload_id: str, index: int) -> dict[str, Any]:
    payload_fields = set(ROW_FIELDS) - {"payload_id", "payload_row_index"}
    if not isinstance(row, Mapping) or set(row) != payload_fields:
        extra = set(row) - payload_fields if isinstance(row, Mapping) else set()
        if any(token in str(field).lower() for field in extra for token in FORBIDDEN_COLUMN_TOKENS):
            raise ValueError("outcome-like columns are prohibited")
        raise ValueError("payload row schema differs from governed parser recipe")
    result = dict(row)
    for field in ("observation_date", "available_on", "retrieved_on"):
        result[field] = _parse_date(row[field], field).isoformat()
    if row["series_id"] not in SUPPORTED_SERIES:
        raise ValueError("series_id is unsupported")
    if any(not isinstance(row[field], str) or not row[field] for field in ("release_id",)):
        raise ValueError("release_id must be non-empty text")
    if isinstance(row["release_sequence"], bool) or not isinstance(row["release_sequence"], int) or row["release_sequence"] <= 0:
        raise ValueError("release_sequence must be a positive integer")
    _, result["value"] = canonical_number(row["value"])
    result["payload_id"] = payload_id
    result["payload_row_index"] = index
    return result


def encode_synthetic_payload(rows: Iterable[Mapping[str, Any]]) -> bytes:
    """Encode test-only rows in the sole governed extraction format."""
    encoded_rows: list[Any] = []
    for row in rows:
        if isinstance(row, Mapping):
            item = dict(row)
            if isinstance(item.get("value"), Decimal):
                _, item["value"] = canonical_number(item["value"])
            encoded_rows.append(item)
        else:
            encoded_rows.append(row)
    body = {"schema": "pit-v8-canonical-json-payload-rows:v1", "rows": encoded_rows}
    return _canonical_bytes(body)


def _parse_payload(payload_id: str, payload_bytes: bytes) -> list[dict[str, Any]]:
    try:
        raw = json.loads(payload_bytes.decode("ascii"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("payload is not governed canonical JSON") from exc
    if _canonical_bytes(raw) != payload_bytes or not isinstance(raw, Mapping) or set(raw) != {"schema", "rows"}:
        raise ValueError("payload bytes are not canonical or schema differs")
    if raw["schema"] != "pit-v8-canonical-json-payload-rows:v1" or not isinstance(raw["rows"], list):
        raise ValueError("parser recipe differs")
    return [_normalize_row(row, payload_id, index) for index, row in enumerate(raw["rows"])]


def _record_body(record: _Record, *, include_attestation: bool = False) -> dict[str, Any]:
    body = {
        "handle": record.handle, "store_id": record.store_id, "key_id": record.key_id,
        "nonce": record.nonce, "issued_on": record.issued_on, "expires_on": record.expires_on,
        "descriptor": dict(record.descriptor), "rows": [dict(row) for row in record.rows],
        "payloads": [{"payload_id": p[0], "sha256": hashlib.sha256(p[1]).hexdigest(), "retrieved_on": p[2]} for p in record.payloads],
    }
    if include_attestation:
        body["attestation"] = record.attestation
    return body


_PROCESS_FACTORY_GUARD = object()


def _build_process_boundary(*, factory_guard: object, environment: str, initial_key_id: str, initial_key: bytes, activated_on: str, retires_on: str, today: Callable[[], date], store_id: str | None = None) -> tuple[_FinalResolver, Callable[..., str]]:
    if factory_guard is not _PROCESS_FACTORY_GUARD:
        raise TypeError("process boundary factory capability is invalid")
    token = object()
    actual_store_id = store_id or secrets.token_urlsafe(18)
    if not re.fullmatch(r"[A-Za-z0-9_-]{8,64}", actual_store_id):
        raise ValueError("store_id is invalid")
    keys: dict[str, _KeyState] = {}
    records: dict[str, _Record] = {}
    revoked_handles: set[str] = set()
    consumed_nonces: set[tuple[str, str]] = set()

    def add_key(key_id: str, key: bytes, active: str, retire: str) -> None:
        if not re.fullmatch(r"[A-Za-z0-9_-]{8,64}", key_id) or not isinstance(key, bytes) or len(key) < 32:
            raise ValueError("key identity or material is invalid")
        start, end = _parse_date(active, "activated_on"), _parse_date(retire, "retires_on")
        if start >= end or key_id in keys:
            raise ValueError("key lifecycle is invalid or duplicated")
        keys[key_id] = _KeyState(key_id, bytes(key), start, end)

    add_key(initial_key_id, initial_key, activated_on, retires_on)

    def install(*, payloads: Mapping[str, tuple[bytes, str]], source_registry_hash: str, manifest_hash: str,
                archive_hash: str, manifest_as_of_date: str, sealed_on: str, issued_on: str,
                expires_on: str, revision_evidence: Mapping[str, Mapping[str, Any]], key_id: str = initial_key_id,
                nonce: str | None = None) -> str:
        if key_id not in keys or keys[key_id].revoked:
            raise ValueError("signing key is unavailable")
        issued, expires, sealed = (_parse_date(issued_on, "issued_on"), _parse_date(expires_on, "expires_on"), _parse_date(sealed_on, "sealed_on"))
        key_state = keys[key_id]
        if not (key_state.activated_on <= issued < expires <= key_state.retires_on) or sealed > issued:
            raise ValueError("issuance expiry rotation or seal chronology is invalid")
        if not isinstance(payloads, Mapping) or not payloads:
            raise ValueError("at least one payload is required")
        normalized_payloads: list[tuple[str, bytes, str]] = []
        rows: list[dict[str, Any]] = []
        for payload_id, item in sorted(payloads.items()):
            if not isinstance(payload_id, str) or not payload_id or not isinstance(item, tuple) or len(item) != 2 or not isinstance(item[0], bytes):
                raise ValueError("payload entry is invalid")
            retrieved = _parse_date(item[1], "payload retrieved_on")
            if retrieved > sealed:
                raise ValueError("payload retrieval follows seal")
            normalized_payloads.append((payload_id, bytes(item[0]), retrieved.isoformat()))
            rows.extend(_parse_payload(payload_id, item[0]))
        if not rows:
            raise ValueError("payload extraction produced no rows")
        revisions = _validate_revision_evidence(revision_evidence, date.max)
        manifest_date = _parse_date(manifest_as_of_date, "manifest_as_of_date")
        if manifest_date > sealed:
            raise ValueError("manifest follows seal")
        for row in rows:
            observed = _parse_date(row["observation_date"], "observation_date")
            available = _parse_date(row["available_on"], "available_on")
            retrieved = _parse_date(row["retrieved_on"], "retrieved_on")
            payload_retrieved = _parse_date(dict((p[0], p[2]) for p in normalized_payloads)[row["payload_id"]], "payload retrieved_on")
            policy = _SERIES_POLICY_REGISTRY["series"][row["series_id"]]
            if available < observed + timedelta(days=policy["minimum_publication_lag_days"]):
                raise ValueError("row violates governed publication policy")
            if not (available <= payload_retrieved == retrieved <= sealed <= issued):
                raise ValueError("row payload retrieval seal and issuance chronology differs")
        ordered_rows = tuple(sorted(rows, key=lambda row: tuple(str(row[field]) for field in ROW_FIELDS)))
        dataset_hash = canonical_hash([dict(row) for row in ordered_rows])
        payload_hashes = {p[0]: hashlib.sha256(p[1]).hexdigest() for p in normalized_payloads}
        descriptor = {
            "descriptor_version": "pit-v8-process-dataset:v1", "environment": environment,
            "owner_profile_id": OWNER_PROFILE_ID, "research_profile_id": RESEARCH_PROFILE_ID,
            "store_id": actual_store_id, "series_policy_registry_id": _SERIES_POLICY_REGISTRY["registry_id"],
            "series_policy_registry_hash": _SERIES_POLICY_REGISTRY["registry_hash"],
            "parser_recipe_id": _SERIES_POLICY_REGISTRY["parser_recipe_id"],
            "source_registry_hash": _require_hash(source_registry_hash, "source_registry_hash"),
            "manifest_hash": _require_hash(manifest_hash, "manifest_hash"),
            "archive_hash": _require_hash(archive_hash, "archive_hash"), "dataset_hash": dataset_hash,
            "payload_hashes": payload_hashes, "row_canonical_hashes": [canonical_hash(dict(row)) for row in ordered_rows],
            "row_count": len(ordered_rows), "manifest_as_of_date": manifest_date.isoformat(),
            "sealed_on": sealed.isoformat(), "revision_evidence": revisions,
        }
        actual_nonce = nonce or secrets.token_urlsafe(18)
        if not re.fullmatch(r"[A-Za-z0-9_-]{8,64}", actual_nonce):
            raise ValueError("nonce is invalid")
        seed = {"store_id": actual_store_id, "key_id": key_id, "nonce": actual_nonce, "issued_on": issued.isoformat(), "expires_on": expires.isoformat(), "dataset_hash": dataset_hash}
        digest = hmac.new(key_state.key, b"handle:" + _canonical_bytes(seed), hashlib.sha256).hexdigest()
        handle = f"pitv8:{environment}:{actual_store_id}:{key_id}:{digest}"
        provisional = _Record(handle, actual_store_id, key_id, actual_nonce, issued.isoformat(), expires.isoformat(), descriptor, ordered_rows, tuple(normalized_payloads), "")
        attestation = hmac.new(key_state.key, b"attest:" + _canonical_bytes(_record_body(provisional)), hashlib.sha256).hexdigest()
        record = _Record(**{**provisional.__dict__, "attestation": attestation})
        if handle in records or (actual_store_id, actual_nonce) in {(r.store_id, r.nonce) for r in records.values()}:
            raise ValueError("handle or nonce replay at issuance")
        records[handle] = record
        return handle

    def resolve(handle: str, origin: date) -> _Record:
        if not isinstance(handle, str) or not HANDLE_RE.fullmatch(handle):
            raise ValueError("immutable dataset handle is invalid")
        if handle in revoked_handles or handle not in records:
            raise ValueError("handle is revoked or unknown to this process")
        record = records[handle]
        key_state = keys.get(record.key_id)
        current = today()
        if key_state is None or key_state.revoked or not (key_state.activated_on <= current < key_state.retires_on):
            raise ValueError("attestation key is inactive or revoked")
        if not (_parse_date(record.issued_on, "issued_on") <= current <= _parse_date(record.expires_on, "expires_on")):
            raise ValueError("handle is not currently valid")
        if origin > _parse_date(record.expires_on, "expires_on"):
            raise ValueError("forecast origin exceeds handle expiry")
        expected = hmac.new(key_state.key, b"attest:" + _canonical_bytes(_record_body(record)), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, record.attestation):
            raise ValueError("process attestation verification failed")
        return record

    def consume(record: _Record) -> None:
        replay_key = (record.store_id, record.nonce)
        if replay_key in consumed_nonces:
            raise ValueError("handle nonce replay rejected")
        consumed_nonces.add(replay_key)

    def admin(action: str, **kwargs: Any) -> Any:
        nonlocal keys
        if action == "rotate":
            add_key(kwargs["key_id"], kwargs["key"], kwargs["activated_on"], kwargs["retires_on"])
            return None
        if action == "revoke_key":
            key_id = kwargs["key_id"]
            if key_id not in keys:
                raise ValueError("unknown key")
            state = keys[key_id]
            keys[key_id] = _KeyState(state.key_id, state.key, state.activated_on, state.retires_on, True)
            return None
        if action == "revoke_handle":
            revoked_handles.add(kwargs["handle"])
            return None
        raise ValueError("unknown administration action")

    return _FinalResolver(token, token, resolve, consume, admin), install


def create_test_process_foundation(*, key: bytes, key_id: str = "test-key-001", store_id: str = "test-store-001",
                                   activated_on: str = "2019-01-01", retires_on: str = "2030-01-01",
                                   today: Callable[[], date] | None = None) -> SyntheticProcessHarness:
    """Explicit test-only factory; its capability is rejected by production API."""
    resolver, install = _build_process_boundary(
        factory_guard=_PROCESS_FACTORY_GUARD,
        environment="test", initial_key_id=key_id, initial_key=key,
        activated_on=activated_on, retires_on=retires_on,
        today=today or date.today, store_id=store_id,
    )
    return SyntheticProcessHarness(resolver, install)


def construct_process_trusted_forecast_features(*, immutable_dataset_handle: str, origin: str) -> dict[str, Any]:
    """Production API. No production resolver exists or is authorized in v8."""
    del immutable_dataset_handle, origin
    raise RuntimeError("PIT v8 has no authorized production process resolver")


def _validate_revision_evidence(value: Mapping[str, Mapping[str, Any]], origin: date) -> dict[str, dict[str, Any]]:
    if not isinstance(value, Mapping) or set(value) != set(SUPPORTED_SERIES):
        raise ValueError("revision evidence coverage differs")
    result: dict[str, dict[str, Any]] = {}
    for series in SUPPORTED_SERIES:
        item = value[series]
        if not isinstance(item, Mapping) or tuple(item) != REVISION_FIELDS:
            raise ValueError("revision evidence fields differ")
        start = _parse_date(item["coverage_start"], "coverage_start")
        end = _parse_date(item["coverage_end"], "coverage_end")
        _require_hash(item["evidence_hash"], "revision evidence_hash")
        if start > end or (origin != date.max and not (start <= origin <= end)):
            raise ValueError("revision coverage interval is invalid or excludes origin")
        if any(item[field] is not False for field in REVISION_FIELDS[2:-1]):
            raise ValueError("all real series remain unadmitted")
        result[series] = dict(item)
    return result


def _verify_record(record: _Record, origin: date) -> tuple[list[dict[str, Any]], Mapping[str, Any]]:
    descriptor = record.descriptor
    if descriptor["store_id"] != record.store_id or descriptor["environment"] != "test":
        raise ValueError("descriptor process identity differs")
    if descriptor["series_policy_registry_id"] != _SERIES_POLICY_REGISTRY["registry_id"] or descriptor["series_policy_registry_hash"] != _SERIES_POLICY_REGISTRY["registry_hash"]:
        raise ValueError("independently governed series policy differs")
    if descriptor["parser_recipe_id"] != _SERIES_POLICY_REGISTRY["parser_recipe_id"]:
        raise ValueError("parser extraction recipe differs")
    _validate_revision_evidence(descriptor["revision_evidence"], origin)
    payload_map = {p[0]: p for p in record.payloads}
    if descriptor["payload_hashes"] != {key: hashlib.sha256(item[1]).hexdigest() for key, item in sorted(payload_map.items())}:
        raise ValueError("payload bytes differ from descriptor")
    reparsed: list[dict[str, Any]] = []
    for payload_id, payload_bytes, retrieved_on in record.payloads:
        parsed = _parse_payload(payload_id, payload_bytes)
        if any(row["retrieved_on"] != retrieved_on for row in parsed):
            raise ValueError("row-to-payload retrieval provenance differs")
        reparsed.extend(parsed)
    ordered = sorted(reparsed, key=lambda row: tuple(str(row[field]) for field in ROW_FIELDS))
    if tuple(ordered) != record.rows:
        raise ValueError("rows do not equal governed payload extraction")
    if descriptor["row_canonical_hashes"] != [canonical_hash(dict(row)) for row in record.rows]:
        raise ValueError("exact row canonical bytes differ")
    if descriptor["dataset_hash"] != canonical_hash([dict(row) for row in record.rows]) or descriptor["row_count"] != len(record.rows):
        raise ValueError("dataset identity differs")
    seal = _parse_date(descriptor["sealed_on"], "sealed_on")
    issued = _parse_date(record.issued_on, "issued_on")
    if seal > issued:
        raise ValueError("seal follows issuance")
    deduped: dict[tuple[str, str, str, int], tuple[str, dict[str, Any]]] = {}
    for row in record.rows:
        observed = _parse_date(row["observation_date"], "observation_date")
        available = _parse_date(row["available_on"], "available_on")
        retrieved = _parse_date(row["retrieved_on"], "retrieved_on")
        payload_retrieved = _parse_date(payload_map[row["payload_id"]][2], "payload retrieved_on")
        if not (observed <= available <= retrieved == payload_retrieved <= seal <= issued):
            raise ValueError("row payload retrieval seal chronology differs")
        key = (row["series_id"], row["observation_date"], row["available_on"], row["release_sequence"])
        digest = canonical_hash(dict(row))
        prior = deduped.get(key)
        if prior is not None and prior[0] != digest:
            raise ValueError("release sequence ambiguity")
        deduped.setdefault(key, (digest, row))
    return [item[1] for item in sorted(deduped.values(), key=lambda item: tuple(str(item[1][field]) for field in ROW_FIELDS))], descriptor


def _safe_feature(value: Decimal) -> float:
    if not value.is_finite() or abs(value) > MAX_FEATURE:
        raise ValueError("computed feature is nonfinite or outside frozen bound")
    converted = float(value)
    if not math.isfinite(converted):
        raise ValueError("computed feature is not representable")
    return converted


def _abstain(reason: str) -> dict[str, Any]:
    return {"candidate_calculated": False, "candidate_value": None, "model_admitted": False, "reason": reason, "observation_dates": []}


def _candidate(value: Decimal, dates: list[str]) -> dict[str, Any]:
    return {"candidate_calculated": True, "candidate_value": _safe_feature(value), "model_admitted": False, "reason": "real_series_unadmitted", "observation_dates": dates}


def _shift_month(year: int, month: int, offset: int) -> tuple[int, int]:
    absolute = year * 12 + month - 1 + offset
    return absolute // 12, absolute % 12 + 1


def _latest(rows: Mapping[date, Mapping[str, Any]], cutoff: date, max_age: int, multiplier: Decimal) -> dict[str, Any]:
    if not rows:
        return _abstain("no_eligible_process_trusted_vintage")
    observed = max(rows)
    if (cutoff - observed).days > max_age:
        return _abstain("governed_staleness_gate_failed")
    return _candidate(multiplier * canonical_number(rows[observed]["value"])[0], [observed.isoformat()])


def _acceleration(rows: Mapping[date, Mapping[str, Any]], cutoff: date, max_age: int) -> dict[str, Any]:
    by_month: dict[tuple[int, int], tuple[date, Mapping[str, Any]]] = {}
    for observed, row in rows.items():
        key = (observed.year, observed.month)
        if key not in by_month or observed > by_month[key][0]:
            by_month[key] = (observed, row)
    for current in sorted(by_month, reverse=True):
        if (cutoff - by_month[current][0]).days > max_age:
            return _abstain("governed_staleness_gate_failed")
        keys = [current, _shift_month(*current, -1), _shift_month(*current, -12), _shift_month(*current, -13)]
        if not all(key in by_month for key in keys):
            continue
        values = [canonical_number(by_month[key][1]["value"])[0] for key in keys]
        if values[2] <= 0 or values[3] <= 0:
            return _abstain("nonpositive_yoy_denominator")
        with localcontext() as context:
            context.prec = 50
            result = Decimal(100) * (values[0] / values[2] - 1) - Decimal(100) * (values[1] / values[3] - 1)
        return _candidate(result, [by_month[key][0].isoformat() for key in keys])
    return _abstain("insufficient_contiguous_known_vintage_history")


def _real_yield(left: Mapping[date, Mapping[str, Any]], right: Mapping[date, Mapping[str, Any]], cutoff: date, max_age: int) -> dict[str, Any]:
    common = set(left) & set(right)
    if not common:
        return _abstain("no_common_eligible_observation_date")
    observed = max(common)
    if (cutoff - observed).days > max_age:
        return _abstain("governed_staleness_gate_failed")
    return _candidate(Decimal(100) * (canonical_number(left[observed]["value"])[0] - canonical_number(right[observed]["value"])[0]), [observed.isoformat()])


def _construct(resolver: _FinalResolver, handle: str, origin: str) -> dict[str, Any]:
    cutoff = _parse_date(origin, "origin")
    if cutoff.day != calendar.monthrange(cutoff.year, cutoff.month)[1]:
        raise ValueError("origin must be a calendar month-end")
    record = resolver._resolve_once(handle, cutoff)
    rows, _ = _verify_record(record, cutoff)
    selected: dict[str, dict[date, tuple[date, int, Mapping[str, Any]]]] = {series: {} for series in SUPPORTED_SERIES}
    for row in rows:
        observed, available = date.fromisoformat(row["observation_date"]), date.fromisoformat(row["available_on"])
        if observed > cutoff or available > cutoff:
            continue
        candidate = (available, row["release_sequence"], row)
        current = selected[row["series_id"]].get(observed)
        if current is None or candidate[:2] > current[:2]:
            selected[row["series_id"]][observed] = candidate
    eligible = {series: {day: item[2] for day, item in values.items()} for series, values in selected.items()}
    policies = _SERIES_POLICY_REGISTRY["series"]
    features = {
        "credit_spreads": _latest(eligible["BAMLH0A0HYM2"], cutoff, policies["BAMLH0A0HYM2"]["maximum_staleness_days"], Decimal(100)),
        "growth": _acceleration(eligible["INDPRO"], cutoff, policies["INDPRO"]["maximum_staleness_days"]),
        "inflation": _acceleration(eligible["CPIAUCSL"], cutoff, policies["CPIAUCSL"]["maximum_staleness_days"]),
        "real_yield": _real_yield(eligible["DGS10"], eligible["T10YIE"], cutoff, min(policies["DGS10"]["maximum_staleness_days"], policies["T10YIE"]["maximum_staleness_days"])),
    }
    return {
        "origin": cutoff.isoformat(), "immutable_dataset_handle": handle, "ordered_features": features,
        "candidate_vector_calculated_complete": all(v["candidate_calculated"] for v in features.values()),
        "admitted_vector_complete": False, "features_calculated": sum(v["candidate_calculated"] for v in features.values()),
        "features_admitted": 0, "model_use_authorized": False, "calibration_authorized": False,
        "allocation_authorized": False, "orders_authorized": False, "trades_authorized": False,
    }


EXPECTED_BINDINGS = {
    "pit_v7_contract": ("docs/fund/stage3-pit-v7-trusted-manifest-feature-foundation-2026-08-07.json", "8ba781310a1cd2aa26cc61bb1cf16b209c1c45e3ff18b1e854b9a8cf8ea6f326", "rejected_predecessor_contract"),
    "pit_v7_foundation": ("services/api/app/fund_policy/pit_v7_feature_foundation.py", "69bdb42327ef63943776ec67a8532832320b6d9bb0085e3bf0baef599575a382", "rejected_predecessor_code"),
    "pit_v7_tests": ("services/api/tests/test_pit_v7_feature_foundation.py", "1a42ecf0ba6a60ec2bff7e1e37b5ec84cfe9a82461fb6232bdc1c1fe23064510", "predecessor_attack_baseline"),
    "pit_v7_review": ("docs/fund/stage3-pit-v7-trusted-manifest-feature-foundation-independent-review-2026-08-07.json", "6f42efb093ddd528fb49a1597cfa51ea40435f8a2949c7be49f10d9943bc4603", "binding_rejection_and_v8_threat_model"),
}


def validate_pit_v8_contract(payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT) -> dict[str, Any]:
    expected_top = {"schema_version", "artifact", "contract_version", "as_of_date", "owner_profile_id", "research_profile_id", "status", "purpose", "bindings", "process_trust_contract", "key_lifecycle_contract", "provenance_contract", "governed_series_policy_contract", "revision_and_chronology_contract", "forecast_feature_contract", "self_bundle_declaration", "results_blind_boundary", "authority"}
    if not isinstance(payload, Mapping) or set(payload) != expected_top:
        raise ValueError("PIT v8 top-level fields differ")
    if canonical_hash(payload) != CANONICAL_SHA256:
        raise ValueError("PIT v8 canonical content differs")
    identity = tuple(payload[key] for key in ("schema_version", "artifact", "contract_version", "as_of_date", "owner_profile_id", "research_profile_id", "status", "purpose"))
    if identity != ("1.0", "stage3_pit_v8_process_trust_feature_foundation", "stage3-pit-process-trust-feature-foundation:v8-candidate", "2026-08-07", OWNER_PROFILE_ID, RESEARCH_PROFILE_ID, "results_blind_successor_candidate_withheld_pending_additive_independent_review", "replace_rejected_v7_with_process_owned_non_caller_mutable_trust_and_authenticated_payload_row_provenance_without_opening_data_or_investment_authority"):
        raise ValueError("PIT v8 identity or purpose differs")
    if set(payload["bindings"]) != set(EXPECTED_BINDINGS):
        raise ValueError("PIT v8 bindings differ")
    for name, (path_text, digest, role) in EXPECTED_BINDINGS.items():
        if payload["bindings"][name] != {"path": path_text, "sha256": digest, "role": role}:
            raise ValueError(f"PIT v8 binding semantics differ: {name}")
        path = repo_root / path_text
        if not path.is_file() or path.is_symlink() or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError(f"PIT v8 bound file changed: {name}")
    exact = {
        "process_trust_contract": {"production_caller_inputs_exactly": ["immutable_dataset_handle", "origin"], "resolver_selected_inside_process_boundary": True, "resolver_final_and_non_subclassable": True, "module_private_factory_guarded_by_object_identity": True, "mutable_global_resolver_registry": False, "caller_supplied_resolver_rows_descriptor_policy_or_key_authorized": False, "production_resolver_installed": False, "synthetic_factory_separate_from_production_api": True},
        "key_lifecycle_contract": {"required_identity_fields": ["store_id", "key_id", "nonce", "issued_on", "expires_on"], "rotation_and_retirement_enforced": True, "key_and_handle_revocation_enforced": True, "single_use_nonce_replay_ledger": True, "cross_store_replay_rejected": True},
        "provenance_contract": {"payload_format": "canonical_JSON_bytes_only", "parser_recipe_id": "pit-v8-canonical-json-payload-rows:v1", "caller_supplied_extracted_rows_authorized": False, "exact_row_canonical_hashes_bound": True, "payload_bytes_bound": True, "row_to_payload_id_and_index_bound": True, "retrieval_chronology_bound": True},
        "governed_series_policy_contract": {"registry_id": _SERIES_POLICY_REGISTRY["registry_id"], "registry_hash": _SERIES_POLICY_REGISTRY["registry_hash"], "policy_owned_outside_dataset_descriptor": True, "publication_staleness_frequency_and_revision_rules_bound": True, "fixture_supplied_policy_authorized": False, "all_real_series_admitted": False},
        "revision_and_chronology_contract": {"ordered_coverage_intervals_required": True, "origin_must_be_inside_revision_coverage": True, "positive_integer_release_sequence_required": True, "same_sequence_conflict_rejected": True, "required_order": "observation_on_or_before_available_on_or_before_payload_and_row_retrieved_on_or_before_sealed_on_or_before_issued_on_or_before_expires_on", "timezone_bearing_dates_rejected": True},
        "forecast_feature_contract": {"ordered_features": list(FEATURE_SERIES), "source_series": {k: list(v) for k, v in FEATURE_SERIES.items()}, "future_or_t_plus_h_inputs": False, "real_series_model_admission": False, "candidate_and_admission_completeness_distinct": True, "maximum_absolute_feature": "1000000"},
        "self_bundle_declaration": {"contract_path": "docs/fund/stage3-pit-v8-process-trust-feature-foundation-2026-08-07.json", "code_path": "services/api/app/fund_policy/pit_v8_feature_foundation.py", "tests_path": "services/api/tests/test_pit_v8_feature_foundation.py", "closure_rule": "additive_independent_review_must_bind_exact_SHA256_of_contract_code_tests_and_all_upstream_bindings", "current_bundle_hash_closed_by_additive_review": False, "current_bundle_accepted": False},
    }
    for key, expected in exact.items():
        if payload[key] != expected:
            raise ValueError(f"PIT v8 {key} semantics differ")
    if set(payload["results_blind_boundary"]) != {"real_predictor_values_accessed", "outcome_values_accessed", "database_rows_accessed", "provider_endpoints_accessed", "private_payloads_accessed", "calibration_run", "backtest_run", "allocation_run"} or any(payload["results_blind_boundary"].values()):
        raise ValueError("PIT v8 results-blind boundary differs")
    authority = payload["authority"]
    expected_authority = {"synthetic_trust_candidate_complete": True, "foundation_accepted": False, "production_resolver_authorized": False, "production_data_consumption_authorized": False, "predictor_value_access_authorized": False, "outcome_value_access_authorized": False, "feature_or_model_admission_authorized": False, "model_specification_authorized": False, "calibration_authorized": False, "backtest_authorized": False, "live_prediction_authorized": False, "allocation_authorized": False, "capital_deployment_authorized": False, "orders_authorized": False, "trades_authorized": False}
    if authority != expected_authority:
        raise ValueError("PIT v8 authority differs")
    return {"valid": True, "status": "withheld_results_blind_candidate", "features": 4, "real_series_admitted": 0, "production_resolver_authorized": False, "allocation_authorized": False, "trades_authorized": False}


def load_and_validate_pit_v8_contract(path: Path = DEFAULT_PATH) -> dict[str, Any]:
    return validate_pit_v8_contract(json.loads(path.read_text(encoding="utf-8")))

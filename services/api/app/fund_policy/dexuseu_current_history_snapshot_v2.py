"""Authenticated, transactional DEXUSEU current-history snapshot v2.

Production retrieval owns the HTTPS exchange. Callers cannot supply response
bytes. Tests may inject a transport only when the immutable configuration is
explicitly marked ``test_injected``.
"""

from __future__ import annotations

import base64
import csv
import errno
import hashlib
import io
import json
import os
import re
import secrets
import socket
import ssl
import stat
import time
from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Mapping, Protocol, Sequence
from urllib.parse import urlencode, urlsplit

from .raw_source_archive import (
    build_raw_source_manifest,
    build_raw_source_package,
    canonical_archive_entry,
    canonical_bytes,
    canonicalize_url,
    content_hash,
)


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_CONTRACT_PATH = REPO_ROOT / (
    "docs/fund/stage3-dexuseu-current-history-snapshot-contract-v2-2026-08-08.json"
)
V1_REVIEW_PATH = REPO_ROOT / (
    "docs/fund/stage3-dexuseu-current-history-snapshot-independent-review-2026-08-08.json"
)
V1_REVIEW_SHA256 = "44d3b0b738f3cc6c3ad929be70517c71aa43db44ac373b0823c66a8fcf4f9b78"
CONTRACT_FILE_SHA256 = "4ee0f20174a756696f16dc00cd12afa016676186ad82feeb09f1e8161db09904"
CONTRACT_VERSION = "dexuseu-current-history-snapshot:v2"
HOST = "api.stlouisfed.org"
SERIES_ID = "DEXUSEU"
OBSERVATION_START = "1999-01-04"
MAX_WIRE_BYTES = 16_777_216
MAX_BODY_BYTES = 12_582_912
MAX_RECORDS = 100_000
PROFILE_PATTERN = re.compile(r"[a-z0-9][a-z0-9_-]{1,63}")
BATCH_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")
ISO_DATE_PATTERN = re.compile(r"\d{4}-\d{2}-\d{2}")
HASH_PATTERN = re.compile(r"[0-9a-f]{64}")

AUTHORITY = {
    "live_retrieval_authorized_by_preregistration_alone": False,
    "historical_PIT_authorized": False,
    "macro_feature_authorized": False,
    "outcome_translation_authorized": False,
    "return_computation_authorized": False,
    "model_or_calibration_authorized": False,
    "holdout_access_authorized": False,
    "winner_selection_authorized": False,
    "allocation_authorized": False,
    "capital_deployment_authorized": False,
    "orders_authorized": False,
    "trades_authorized": False,
}

ENDPOINTS = {
    "series_metadata": "/fred/series",
    "series_release": "/fred/series/release",
    "observations": "/fred/series/observations",
}

_SERIES_TOP_KEYS = {"realtime_start", "realtime_end", "seriess"}
_SERIES_REQUIRED_KEYS = {
    "id", "realtime_start", "realtime_end", "title", "observation_start",
    "observation_end", "frequency", "frequency_short", "units", "units_short",
    "seasonal_adjustment", "seasonal_adjustment_short", "last_updated", "popularity",
}
_RELEASE_TOP_KEYS = {"realtime_start", "realtime_end", "releases"}
_RELEASE_REQUIRED_KEYS = {
    "id", "realtime_start", "realtime_end", "name", "press_release", "link",
}
_OBS_TOP_KEYS = {
    "realtime_start", "realtime_end", "observation_start", "observation_end",
    "units", "output_type", "file_type", "order_by", "sort_order", "count",
    "offset", "limit", "observations",
}
_OBS_KEYS = {"realtime_start", "realtime_end", "date", "value"}
_RECEIPT_KEYS = {
    "receipt_version", "endpoint_id", "canonical_public_url", "public_request_base64",
    "public_request_sha256", "actual_wire_request_sha256", "exact_wire_response_sha256",
    "response_header_sha256", "response_body_sha256", "http_status",
    "safe_response_headers", "request_started_at", "response_completed_at", "tls",
    "redaction_verified", "redirect_followed",
}


@dataclass(frozen=True)
class SnapshotConfig:
    owner_profile_id: str
    private_truth_base: Path
    snapshot_date: str
    retrieval_batch_id: str
    transport_mode: str = "production_https"

    def validate(self) -> "SnapshotConfig":
        if not PROFILE_PATTERN.fullmatch(self.owner_profile_id):
            raise ValueError("owner_profile_id is invalid")
        _iso_date(self.snapshot_date, "snapshot_date")
        if not BATCH_PATTERN.fullmatch(self.retrieval_batch_id):
            raise ValueError("retrieval_batch_id is invalid")
        if self.snapshot_date.replace("-", "") not in self.retrieval_batch_id:
            raise ValueError("retrieval_batch_id must include the frozen snapshot date")
        if self.transport_mode not in {"production_https", "test_injected"}:
            raise ValueError("transport_mode is invalid")
        base = self.private_truth_base
        if not base.is_absolute() or base.name != ".fund-account-truth" or ".." in base.parts:
            raise ValueError("private_truth_base must be an absolute .fund-account-truth directory")
        return self


@dataclass(frozen=True)
class RetrievalAuthorization:
    owner_profile_id: str
    independent_review_path: Path
    independent_review_sha256: str
    owner_approved: bool

    def validate(self, config: SnapshotConfig) -> None:
        if self.owner_profile_id != config.owner_profile_id or self.owner_approved is not True:
            raise ValueError("explicit owner retrieval authorization is absent")
        path = self.independent_review_path
        root = REPO_ROOT.resolve()
        resolved = path.resolve()
        if (
            not path.is_absolute()
            or path.is_symlink()
            or root not in resolved.parents
            or not resolved.is_file()
            or not HASH_PATTERN.fullmatch(self.independent_review_sha256)
            or hashlib.sha256(resolved.read_bytes()).hexdigest() != self.independent_review_sha256
        ):
            raise ValueError("independent v2 review binding is invalid")
        review = _parse_json(resolved.read_bytes(), "independent v2 review")
        contract_binding = review.get("bindings", {}).get("v2_contract", {})
        verdict = review.get("verdict", {})
        if (
            review.get("artifact")
            != "stage3_dexuseu_current_history_snapshot_v2_independent_review"
            or contract_binding.get("sha256") != CONTRACT_FILE_SHA256
            or verdict.get("provider_retrieval_execution_accepted") is not True
        ):
            raise ValueError("independent v2 review has not accepted retrieval execution")


@dataclass(frozen=True)
class TransportRequest:
    endpoint_id: str
    path: str
    public_parameters: tuple[tuple[str, str], ...]
    canonical_public_url: str
    public_request_bytes: bytes


@dataclass(frozen=True)
class TransportExchange:
    endpoint_id: str
    raw_response_bytes: bytes
    response_body_bytes: bytes
    receipt: Mapping[str, Any]


class SnapshotTransport(Protocol):
    test_transport: bool

    def fetch(self, request: TransportRequest, credential: str) -> TransportExchange: ...


def _iso_date(value: Any, field: str) -> str:
    if not isinstance(value, str) or not ISO_DATE_PATTERN.fullmatch(value):
        raise ValueError(f"{field} must be a canonical ISO date")
    try:
        if date.fromisoformat(value).isoformat() != value:
            raise ValueError
    except ValueError as exc:
        raise ValueError(f"{field} must be a canonical ISO date") from exc
    return value


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def _timestamp(value: Any, field: str) -> datetime:
    if not isinstance(value, str):
        raise ValueError(f"{field} must be a UTC timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{field} must be a UTC timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() != timezone.utc.utcoffset(parsed):
        raise ValueError(f"{field} must be a UTC timestamp")
    return parsed


def _no_duplicate_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def _reject_constant(value: str) -> None:
    raise ValueError(f"non-finite JSON constant is prohibited: {value}")


def _parse_json(raw: bytes, label: str) -> Mapping[str, Any]:
    if not isinstance(raw, bytes) or len(raw) > MAX_BODY_BYTES:
        raise ValueError(f"{label} body is not bounded exact bytes")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError(f"{label} body is not UTF-8") from exc
    if text.startswith("\ufeff"):
        raise ValueError(f"{label} body contains a BOM")
    try:
        payload = json.loads(
            text,
            object_pairs_hook=_no_duplicate_object,
            parse_constant=_reject_constant,
        )
    except json.JSONDecodeError as exc:
        raise ValueError(f"{label} body is invalid JSON") from exc
    if not isinstance(payload, Mapping):
        raise ValueError(f"{label} body must be a JSON object")
    return payload


def _exact_keys(
    payload: Mapping[str, Any], required: set[str], label: str, optional: set[str] | None = None
) -> None:
    optional = optional or set()
    keys = set(payload)
    if not required.issubset(keys) or not keys.issubset(required | optional):
        raise ValueError(f"{label} keys differ from the documented contract")


def load_and_validate_contract(path: Path = DEFAULT_CONTRACT_PATH) -> Mapping[str, Any]:
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != CONTRACT_FILE_SHA256:
        raise ValueError("DEXUSEU v2 contract exact bytes differ")
    payload = _parse_json(raw, "DEXUSEU v2 contract")
    if (
        payload.get("artifact") != "stage3_dexuseu_current_history_snapshot_contract_v2"
        or payload.get("contract_version") != CONTRACT_VERSION
        or payload.get("status")
        != "preregistered_live_retrieval_not_executed_independent_review_required"
        or payload.get("authority") != AUTHORITY
        or any(payload.get("authority", {}).values())
    ):
        raise ValueError("DEXUSEU v2 contract identity or authority differs")
    binding = payload.get("bindings", {}).get("v1_independent_review", {})
    if binding.get("path") != str(V1_REVIEW_PATH.relative_to(REPO_ROOT)) or binding.get(
        "sha256"
    ) != V1_REVIEW_SHA256:
        raise ValueError("DEXUSEU v2 review binding differs")
    if hashlib.sha256(V1_REVIEW_PATH.read_bytes()).hexdigest() != V1_REVIEW_SHA256:
        raise ValueError("bound DEXUSEU v1 independent review is missing or changed")
    return payload


def _public_request_bytes(path: str, parameters: Sequence[tuple[str, str]]) -> bytes:
    target = f"{path}?{urlencode(parameters)}"
    return (
        f"GET {target} HTTP/1.1\r\n"
        f"Host: {HOST}\r\n"
        "Accept: application/json\r\n"
        "Accept-Encoding: identity\r\n"
        "Connection: close\r\n"
        "User-Agent: invest-copilot-dexuseu-v2\r\n\r\n"
    ).encode("ascii")


def build_requests(snapshot_date: str) -> tuple[TransportRequest, ...]:
    snapshot = _iso_date(snapshot_date, "snapshot_date")
    common = {
        "file_type": "json",
        "realtime_end": snapshot,
        "realtime_start": snapshot,
        "series_id": SERIES_ID,
    }
    endpoint_parameters = {
        "series_metadata": common,
        "series_release": common,
        "observations": {
            "file_type": "json",
            "limit": "100000",
            "observation_end": snapshot,
            "observation_start": OBSERVATION_START,
            "offset": "0",
            "order_by": "observation_date",
            "output_type": "1",
            "realtime_end": snapshot,
            "realtime_start": snapshot,
            "series_id": SERIES_ID,
            "sort_order": "asc",
            "units": "lin",
        },
    }
    requests: list[TransportRequest] = []
    for endpoint_id in ("series_metadata", "series_release", "observations"):
        path = ENDPOINTS[endpoint_id]
        parameters = tuple(sorted(endpoint_parameters[endpoint_id].items()))
        public_url = canonicalize_url(f"https://{HOST}{path}?{urlencode(parameters)}")
        requests.append(
            TransportRequest(
                endpoint_id=endpoint_id,
                path=path,
                public_parameters=parameters,
                canonical_public_url=public_url,
                public_request_bytes=_public_request_bytes(path, parameters),
            )
        )
    return tuple(requests)


def _decode_chunked(value: bytes) -> bytes:
    output = bytearray()
    cursor = 0
    while True:
        line_end = value.find(b"\r\n", cursor)
        if line_end < 0:
            raise ValueError("chunked response framing is incomplete")
        size_token = value[cursor:line_end].split(b";", 1)[0]
        try:
            size = int(size_token, 16)
        except ValueError as exc:
            raise ValueError("chunked response size is invalid") from exc
        cursor = line_end + 2
        if size == 0:
            trailer_end = value.find(b"\r\n\r\n", cursor)
            if trailer_end < 0 and value[cursor:] != b"\r\n":
                raise ValueError("chunked response trailer is incomplete")
            return bytes(output)
        if cursor + size + 2 > len(value) or value[cursor + size : cursor + size + 2] != b"\r\n":
            raise ValueError("chunked response body is truncated")
        output.extend(value[cursor : cursor + size])
        if len(output) > MAX_BODY_BYTES:
            raise ValueError("decoded response body exceeds the byte limit")
        cursor += size + 2


def _parse_wire_response(raw: bytes) -> tuple[int, tuple[tuple[str, str], ...], bytes, bytes]:
    if len(raw) > MAX_WIRE_BYTES:
        raise ValueError("wire response exceeds the byte limit")
    boundary = raw.find(b"\r\n\r\n")
    if boundary < 0 or boundary > 65_536:
        raise ValueError("HTTP response headers are invalid or too large")
    header_bytes = raw[: boundary + 4]
    body_wire = raw[boundary + 4 :]
    lines = header_bytes[:-4].split(b"\r\n")
    try:
        protocol, status_text, _reason = lines[0].decode("ascii").split(" ", 2)
        status_code = int(status_text)
    except (UnicodeDecodeError, ValueError) as exc:
        raise ValueError("HTTP status line is invalid") from exc
    if protocol not in {"HTTP/1.0", "HTTP/1.1"}:
        raise ValueError("HTTP protocol is unsupported")
    headers: list[tuple[str, str]] = []
    for raw_line in lines[1:]:
        if raw_line.startswith((b" ", b"\t")) or b":" not in raw_line:
            raise ValueError("HTTP response header is malformed")
        name_raw, value_raw = raw_line.split(b":", 1)
        try:
            name = name_raw.decode("ascii").lower()
            value = value_raw.decode("latin-1").strip()
        except UnicodeDecodeError as exc:
            raise ValueError("HTTP response header name is invalid") from exc
        if not re.fullmatch(r"[a-z0-9!#$%&'*+.^_`|~-]+", name):
            raise ValueError("HTTP response header name is invalid")
        headers.append((name, value))
    header_map: dict[str, list[str]] = {}
    for name, value in headers:
        header_map.setdefault(name, []).append(value)
    if "content-encoding" in header_map and header_map["content-encoding"] != ["identity"]:
        raise ValueError("compressed response bodies are prohibited")
    transfer = ",".join(header_map.get("transfer-encoding", [])).lower()
    if transfer:
        if transfer != "chunked" or "content-length" in header_map:
            raise ValueError("ambiguous HTTP response framing")
        body = _decode_chunked(body_wire)
    else:
        lengths = header_map.get("content-length", [])
        if len(lengths) > 1:
            raise ValueError("duplicate Content-Length is prohibited")
        if lengths:
            try:
                declared = int(lengths[0])
            except ValueError as exc:
                raise ValueError("Content-Length is invalid") from exc
            if declared != len(body_wire):
                raise ValueError("Content-Length differs from exact body bytes")
        body = body_wire
    if len(body) > MAX_BODY_BYTES:
        raise ValueError("response body exceeds the byte limit")
    return status_code, tuple(headers), body, header_bytes


def _safe_headers(headers: Sequence[tuple[str, str]]) -> list[list[str]]:
    allowed = {
        "cache-control", "content-encoding", "content-length", "content-type", "date",
        "etag", "expires", "last-modified", "transfer-encoding",
    }
    return [[name, value] for name, value in headers if name in allowed]


def _receipt(
    request: TransportRequest,
    *,
    actual_wire_request: bytes,
    raw_response: bytes,
    response_body: bytes,
    header_bytes: bytes,
    status: int,
    headers: Sequence[tuple[str, str]],
    started_at: str,
    completed_at: str,
    tls_context: Mapping[str, Any],
) -> Mapping[str, Any]:
    return {
        "receipt_version": "fred-verified-https-receipt:v1",
        "endpoint_id": request.endpoint_id,
        "canonical_public_url": request.canonical_public_url,
        "public_request_base64": base64.b64encode(request.public_request_bytes).decode("ascii"),
        "public_request_sha256": hashlib.sha256(request.public_request_bytes).hexdigest(),
        "actual_wire_request_sha256": hashlib.sha256(actual_wire_request).hexdigest(),
        "exact_wire_response_sha256": hashlib.sha256(raw_response).hexdigest(),
        "response_header_sha256": hashlib.sha256(header_bytes).hexdigest(),
        "response_body_sha256": hashlib.sha256(response_body).hexdigest(),
        "http_status": status,
        "safe_response_headers": _safe_headers(headers),
        "request_started_at": started_at,
        "response_completed_at": completed_at,
        "tls": dict(tls_context),
        "redaction_verified": True,
        "redirect_followed": False,
    }


class VerifiedHttpsTransport:
    test_transport = False

    def __init__(self, *, timeout_seconds: float = 30.0):
        self.timeout_seconds = timeout_seconds

    def fetch(self, request: TransportRequest, credential: str) -> TransportExchange:
        if not isinstance(credential, str) or not credential or any(ord(c) < 33 for c in credential):
            raise ValueError("FRED credential is invalid")
        secret_parameters = tuple(sorted((*request.public_parameters, ("api_key", credential))))
        target = f"{request.path}?{urlencode(secret_parameters)}"
        wire_request = _public_request_bytes(request.path, secret_parameters)
        started_at = _utc_now()
        context = ssl.create_default_context()
        if context.verify_mode != ssl.CERT_REQUIRED or not context.check_hostname:
            raise ValueError("TLS context does not enforce certificate and hostname verification")
        with socket.create_connection((HOST, 443), timeout=self.timeout_seconds) as plain:
            with context.wrap_socket(plain, server_hostname=HOST) as secure:
                secure.sendall(wire_request)
                chunks: list[bytes] = []
                total = 0
                while True:
                    chunk = secure.recv(65_536)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > MAX_WIRE_BYTES:
                        raise ValueError("wire response exceeds the byte limit")
                    chunks.append(chunk)
                raw_response = b"".join(chunks)
                peer = secure.getpeercert(binary_form=True)
                cipher = secure.cipher()
                tls_context = {
                    "server_hostname": HOST,
                    "certificate_verified": True,
                    "hostname_verified": True,
                    "verify_mode": "CERT_REQUIRED",
                    "tls_version": secure.version(),
                    "cipher": cipher[0] if cipher else None,
                    "peer_certificate_sha256": hashlib.sha256(peer).hexdigest(),
                }
        completed_at = _utc_now()
        status, headers, body, header_bytes = _parse_wire_response(raw_response)
        receipt = _receipt(
            request,
            actual_wire_request=wire_request,
            raw_response=raw_response,
            response_body=body,
            header_bytes=header_bytes,
            status=status,
            headers=headers,
            started_at=started_at,
            completed_at=completed_at,
            tls_context=tls_context,
        )
        if target.encode("ascii") not in wire_request:
            raise ValueError("transport wire request does not bind its exact target")
        return TransportExchange(request.endpoint_id, raw_response, body, receipt)


def make_test_exchange(
    request: TransportRequest,
    body: bytes,
    *,
    snapshot_date: str,
    status: int = 200,
    content_type: str = "application/json",
) -> TransportExchange:
    """Create a synthetic exchange for test-injected transports only."""
    headers = (("content-type", content_type), ("content-length", str(len(body))))
    header_bytes = (
        f"HTTP/1.1 {status} OK\r\n"
        f"Content-Type: {content_type}\r\n"
        f"Content-Length: {len(body)}\r\n\r\n"
    ).encode("ascii")
    raw = header_bytes + body
    wire = request.public_request_bytes.replace(b"\r\n\r\n", b"X-Test-Credential: injected\r\n\r\n")
    timestamp = f"{snapshot_date}T12:00:00.000000Z"
    tls_context = {
        "server_hostname": HOST,
        "certificate_verified": True,
        "hostname_verified": True,
        "verify_mode": "CERT_REQUIRED",
        "tls_version": "TLSv1.3",
        "cipher": "TLS_AES_256_GCM_SHA384",
        "peer_certificate_sha256": "1" * 64,
    }
    return TransportExchange(
        endpoint_id=request.endpoint_id,
        raw_response_bytes=raw,
        response_body_bytes=body,
        receipt=_receipt(
            request,
            actual_wire_request=wire,
            raw_response=raw,
            response_body=body,
            header_bytes=header_bytes,
            status=status,
            headers=headers,
            started_at=timestamp,
            completed_at=timestamp,
            tls_context=tls_context,
        ),
    )


def _validate_receipt(
    request: TransportRequest, exchange: TransportExchange, snapshot_date: str
) -> Mapping[str, Any]:
    receipt = exchange.receipt
    if not isinstance(receipt, Mapping) or set(receipt) != _RECEIPT_KEYS:
        raise ValueError("transport receipt fields differ")
    if exchange.endpoint_id != request.endpoint_id or receipt["endpoint_id"] != request.endpoint_id:
        raise ValueError("transport endpoint identity differs")
    if len(exchange.raw_response_bytes) > MAX_WIRE_BYTES or len(exchange.response_body_bytes) > MAX_BODY_BYTES:
        raise ValueError("transport response exceeds resource bounds")
    status, headers, body, header_bytes = _parse_wire_response(exchange.raw_response_bytes)
    expected = {
        "canonical_public_url": request.canonical_public_url,
        "public_request_base64": base64.b64encode(request.public_request_bytes).decode("ascii"),
        "public_request_sha256": hashlib.sha256(request.public_request_bytes).hexdigest(),
        "exact_wire_response_sha256": hashlib.sha256(exchange.raw_response_bytes).hexdigest(),
        "response_header_sha256": hashlib.sha256(header_bytes).hexdigest(),
        "response_body_sha256": hashlib.sha256(exchange.response_body_bytes).hexdigest(),
        "http_status": status,
        "safe_response_headers": _safe_headers(headers),
        "redaction_verified": True,
        "redirect_followed": False,
    }
    if any(receipt[key] != value for key, value in expected.items()) or body != exchange.response_body_bytes:
        raise ValueError("transport receipt does not bind the exact exchange")
    if receipt["receipt_version"] != "fred-verified-https-receipt:v1":
        raise ValueError("transport receipt version differs")
    if not isinstance(receipt["actual_wire_request_sha256"], str) or not HASH_PATTERN.fullmatch(
        receipt["actual_wire_request_sha256"]
    ):
        raise ValueError("actual wire request hash is invalid")
    started = _timestamp(receipt["request_started_at"], "request_started_at")
    completed = _timestamp(receipt["response_completed_at"], "response_completed_at")
    if completed < started or started.date().isoformat() != snapshot_date:
        raise ValueError("transport timestamps differ from the frozen snapshot date")
    tls = receipt["tls"]
    expected_tls_keys = {
        "server_hostname", "certificate_verified", "hostname_verified", "verify_mode",
        "tls_version", "cipher", "peer_certificate_sha256",
    }
    if (
        not isinstance(tls, Mapping)
        or set(tls) != expected_tls_keys
        or tls["server_hostname"] != HOST
        or tls["certificate_verified"] is not True
        or tls["hostname_verified"] is not True
        or tls["verify_mode"] != "CERT_REQUIRED"
        or not isinstance(tls["tls_version"], str)
        or not isinstance(tls["cipher"], str)
        or not isinstance(tls["peer_certificate_sha256"], str)
        or not HASH_PATTERN.fullmatch(tls["peer_certificate_sha256"])
    ):
        raise ValueError("TLS verification context is invalid")
    content_types = [value for name, value in headers if name == "content-type"]
    if len(content_types) != 1 or content_types[0].split(";", 1)[0].strip().lower() != "application/json":
        raise ValueError("provider response content type must be application/json")
    if status != 200:
        raise ValueError("provider response status must be 200")
    encoded = canonical_bytes(receipt)
    if b"api_key" in encoded.lower() or b"authorization" in encoded.lower():
        raise ValueError("transport receipt contains credential-bearing material")
    return receipt


def _validate_realtime(payload: Mapping[str, Any], snapshot: str, label: str) -> None:
    if payload["realtime_start"] != snapshot or payload["realtime_end"] != snapshot:
        raise ValueError(f"{label} realtime period differs from frozen snapshot")


def validate_series(raw: bytes, snapshot: str) -> Mapping[str, Any]:
    payload = _parse_json(raw, "series metadata")
    _exact_keys(payload, _SERIES_TOP_KEYS, "series response")
    _validate_realtime(payload, snapshot, "series response")
    records = payload["seriess"]
    if not isinstance(records, list) or len(records) != 1 or not isinstance(records[0], Mapping):
        raise ValueError("series response must contain exactly one record")
    record = records[0]
    _exact_keys(record, _SERIES_REQUIRED_KEYS, "series record", {"notes"})
    if "notes" in record and not isinstance(record["notes"], str):
        raise ValueError("optional series notes must be a string")
    _validate_realtime(record, snapshot, "series record")
    expected = {
        "id": SERIES_ID,
        "title": "U.S. Dollars to Euro Spot Exchange Rate",
        "observation_start": OBSERVATION_START,
        "frequency": "Daily",
        "frequency_short": "D",
        "units": "U.S. Dollars to One Euro",
        "units_short": "U.S. $ to  1 Euro",
        "seasonal_adjustment": "Not Seasonally Adjusted",
        "seasonal_adjustment_short": "NSA",
    }
    if any(record[key] != value for key, value in expected.items()):
        raise ValueError("exact DEXUSEU series identity differs")
    observation_end = _iso_date(record["observation_end"], "series observation_end")
    if observation_end > snapshot:
        raise ValueError("series observation_end is after the frozen snapshot")
    return {"observation_end": observation_end}


def validate_release(raw: bytes, snapshot: str) -> None:
    payload = _parse_json(raw, "series release")
    _exact_keys(payload, _RELEASE_TOP_KEYS, "release response")
    _validate_realtime(payload, snapshot, "release response")
    records = payload["releases"]
    if not isinstance(records, list) or len(records) != 1 or not isinstance(records[0], Mapping):
        raise ValueError("release response must contain exactly one record")
    record = records[0]
    _exact_keys(record, _RELEASE_REQUIRED_KEYS, "release record", {"notes"})
    if "notes" in record and not isinstance(record["notes"], str):
        raise ValueError("optional release notes must be a string")
    _validate_realtime(record, snapshot, "release record")
    expected = {
        "id": 17,
        "name": "H.10 Foreign Exchange Rates",
        "press_release": True,
        "link": "https://www.federalreserve.gov/releases/h10/",
    }
    if any(record[key] != value for key, value in expected.items()):
        raise ValueError("exact DEXUSEU release identity differs")


def _positive_decimal(value: Any) -> None:
    if not isinstance(value, str) or not value or value.strip() != value:
        raise ValueError("DEXUSEU value must be a strict provider string")
    try:
        parsed = Decimal(value)
    except InvalidOperation as exc:
        raise ValueError("DEXUSEU value is not a strict decimal") from exc
    if not parsed.is_finite() or parsed <= 0:
        raise ValueError("DEXUSEU value must be finite and positive")


def validate_observations(raw: bytes, snapshot: str, metadata_end: str) -> Mapping[str, Any]:
    payload = _parse_json(raw, "observations")
    _exact_keys(payload, _OBS_TOP_KEYS, "observations response")
    _validate_realtime(payload, snapshot, "observations response")
    expected = {
        "observation_start": OBSERVATION_START,
        "units": "lin",
        "output_type": 1,
        "file_type": "json",
        "order_by": "observation_date",
        "sort_order": "asc",
        "offset": 0,
        "limit": MAX_RECORDS,
    }
    if any(payload[key] != value for key, value in expected.items()):
        raise ValueError("observations response semantics differ")
    observation_end = _iso_date(payload["observation_end"], "observations observation_end")
    if observation_end != snapshot:
        raise ValueError("observations observation_end differs from the frozen request boundary")
    records = payload["observations"]
    if not isinstance(records, list) or len(records) > MAX_RECORDS:
        raise ValueError("observation records exceed the bounded array contract")
    if type(payload["count"]) is not int or payload["count"] != len(records):
        raise ValueError("reported observation count differs")
    seen: set[str] = set()
    eligible: list[str] = []
    missing = 0
    previous: str | None = None
    for item in records:
        if not isinstance(item, Mapping):
            raise ValueError("observation record must be an object")
        _exact_keys(item, _OBS_KEYS, "observation record")
        _validate_realtime(item, snapshot, "observation record")
        item_date = _iso_date(item["date"], "observation date")
        if item_date < OBSERVATION_START or item_date > metadata_end or item_date > snapshot:
            raise ValueError("observation date is outside the frozen snapshot range")
        if item_date in seen:
            raise ValueError("duplicate observation date")
        if previous is not None and item_date <= previous:
            raise ValueError("observation dates are not strictly ascending")
        seen.add(item_date)
        previous = item_date
        if item["value"] == ".":
            missing += 1
        else:
            _positive_decimal(item["value"])
            eligible.append(item_date)
    if not records or previous != metadata_end:
        raise ValueError("series and observations ranges are not cross-bound")
    return {
        "eligible_observation_dates": tuple(eligible),
        "eligible_observation_count": len(eligible),
        "missing_observation_count": missing,
        "first_eligible_observation_date": eligible[0] if eligible else None,
        "last_eligible_observation_date": eligible[-1] if eligible else None,
    }


def _date_csv(dates: Sequence[str]) -> bytes:
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow(["observation_date"])
    writer.writerows((value,) for value in dates)
    return buffer.getvalue().encode("ascii")


def _open_dir_component(parent_fd: int, name: str, *, create: bool, secure_mode: bool) -> int:
    if not name or name in {".", ".."} or "/" in name:
        raise ValueError("unsafe directory component")
    if create:
        created = False
        try:
            os.mkdir(name, 0o700, dir_fd=parent_fd)
            created = True
        except FileExistsError:
            pass
        if created:
            os.fsync(parent_fd)
    flags = os.O_RDONLY | os.O_DIRECTORY | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(name, flags, dir_fd=parent_fd)
    info = os.fstat(fd)
    if not stat.S_ISDIR(info.st_mode):
        os.close(fd)
        raise ValueError("private path component is not a directory")
    if secure_mode:
        os.fchmod(fd, 0o700)
    return fd


def _open_existing_private_base(path: Path) -> int:
    path_text = os.path.abspath(os.fspath(path))
    parts = Path(path_text).parts
    fd = os.open("/", os.O_RDONLY | os.O_DIRECTORY)
    try:
        for component in parts[1:]:
            child = _open_dir_component(fd, component, create=False, secure_mode=False)
            os.close(fd)
            fd = child
        return fd
    except Exception:
        os.close(fd)
        raise


def _open_private_base(path: Path) -> int:
    path_text = os.path.abspath(os.fspath(path))
    parts = Path(path_text).parts
    fd = os.open("/", os.O_RDONLY | os.O_DIRECTORY)
    try:
        for index, component in enumerate(parts[1:], start=1):
            create = index == len(parts) - 1
            child = _open_dir_component(fd, component, create=create, secure_mode=create)
            os.close(fd)
            fd = child
        return fd
    except Exception:
        os.close(fd)
        raise


def _write_exclusive(directory_fd: int, name: str, payload: bytes) -> None:
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(name, flags, 0o600, dir_fd=directory_fd)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError("transaction output is not a regular file")
        view = memoryview(payload)
        while view:
            written = os.write(fd, view)
            if written <= 0:
                raise OSError("short transaction write")
            view = view[written:]
        os.fsync(fd)
    finally:
        os.close(fd)


def _read_regular(directory_fd: int, name: str, maximum: int = MAX_BODY_BYTES) -> bytes:
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(name, flags, dir_fd=directory_fd)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > maximum:
            raise ValueError("committed transaction file is invalid")
        chunks: list[bytes] = []
        remaining = info.st_size
        while remaining:
            chunk = os.read(fd, min(65_536, remaining))
            if not chunk:
                raise ValueError("committed transaction file is truncated")
            chunks.append(chunk)
            remaining -= len(chunk)
        return b"".join(chunks)
    finally:
        os.close(fd)


def _remove_tree(parent_fd: int, name: str) -> None:
    child_fd = _open_dir_component(parent_fd, name, create=False, secure_mode=False)
    try:
        for entry in os.listdir(child_fd):
            info = os.stat(entry, dir_fd=child_fd, follow_symlinks=False)
            if stat.S_ISDIR(info.st_mode):
                _remove_tree(child_fd, entry)
            elif stat.S_ISREG(info.st_mode):
                os.unlink(entry, dir_fd=child_fd)
            else:
                raise ValueError("transaction staging tree contains a non-regular object")
    finally:
        os.close(child_fd)
    os.rmdir(name, dir_fd=parent_fd)


def _verify_committed_transaction(
    directory_fd: int, expected_commit_bytes: bytes, expected_commit_hash: str
) -> None:
    expected_names = {
        "raw-source-package.json",
        "eligible-observation-dates.csv",
        "date-only-attestation.json",
        "COMMIT.json",
    }
    if set(os.listdir(directory_fd)) != expected_names:
        raise ValueError("committed transaction file set differs")
    commit_bytes = _read_regular(directory_fd, "COMMIT.json")
    if commit_bytes != expected_commit_bytes:
        raise ValueError("committed transaction marker bytes differ")
    commit = _parse_json(commit_bytes, "commit marker")
    if commit.get("commit_hash") != expected_commit_hash:
        raise ValueError("committed transaction hash differs")
    file_hashes = commit.get("file_sha256s")
    if not isinstance(file_hashes, Mapping) or set(file_hashes) != expected_names - {"COMMIT.json"}:
        raise ValueError("committed transaction file hashes differ")
    for name, expected_hash in file_hashes.items():
        if not isinstance(expected_hash, str) or not HASH_PATTERN.fullmatch(expected_hash):
            raise ValueError("committed transaction contains an invalid file hash")
        if hashlib.sha256(_read_regular(directory_fd, name)).hexdigest() != expected_hash:
            raise ValueError("committed transaction file bytes differ")


def _publish_transaction(
    config: SnapshotConfig, files: Mapping[str, bytes], commit_bytes: bytes, commit_hash: str
) -> str:
    base_fd = _open_private_base(config.private_truth_base)
    opened = [base_fd]
    stage_name = f"txn-{secrets.token_hex(16)}"
    try:
        owner_fd = _open_dir_component(base_fd, config.owner_profile_id, create=True, secure_mode=True)
        opened.append(owner_fd)
        market_fd = _open_dir_component(owner_fd, "market-data", create=True, secure_mode=True)
        opened.append(market_fd)
        product_fd = _open_dir_component(
            market_fd, "dexuseu-current-history-v2", create=True, secure_mode=True
        )
        opened.append(product_fd)
        os.mkdir(stage_name, 0o700, dir_fd=product_fd)
        stage_fd = _open_dir_component(product_fd, stage_name, create=False, secure_mode=True)
        opened.append(stage_fd)
        for name, payload in files.items():
            _write_exclusive(stage_fd, name, payload)
        _write_exclusive(stage_fd, "COMMIT.json", commit_bytes)
        os.fsync(stage_fd)
        try:
            os.rename(
                stage_name,
                config.retrieval_batch_id,
                src_dir_fd=product_fd,
                dst_dir_fd=product_fd,
            )
        except OSError as exc:
            if exc.errno not in {errno.EEXIST, errno.ENOTEMPTY}:
                raise
            existing_fd = _open_dir_component(
                product_fd, config.retrieval_batch_id, create=False, secure_mode=False
            )
            try:
                try:
                    _verify_committed_transaction(existing_fd, commit_bytes, commit_hash)
                except ValueError as verification_error:
                    raise ValueError(
                        "retrieval batch already has a different committed transaction"
                    ) from verification_error
            finally:
                os.close(existing_fd)
            _remove_tree(product_fd, stage_name)
        os.fsync(product_fd)
        final_fd = _open_dir_component(
            product_fd, config.retrieval_batch_id, create=False, secure_mode=False
        )
        try:
            _verify_committed_transaction(final_fd, commit_bytes, commit_hash)
        finally:
            os.close(final_fd)
        return f"{config.owner_profile_id}/market-data/dexuseu-current-history-v2/{config.retrieval_batch_id}"
    except Exception:
        try:
            if len(opened) >= 4 and stage_name in os.listdir(opened[3]):
                _remove_tree(opened[3], stage_name)
        except Exception:
            pass
        raise
    finally:
        for fd in reversed(opened):
            try:
                os.close(fd)
            except OSError:
                pass


def recover_incomplete_transactions(
    config: SnapshotConfig, *, minimum_age_seconds: int = 3600, now_epoch: float | None = None
) -> int:
    """Remove old, unpublished transaction directories using descriptor-only traversal."""
    config.validate()
    if type(minimum_age_seconds) is not int or minimum_age_seconds < 60:
        raise ValueError("minimum recovery age must be at least 60 seconds")
    now_value = time.time() if now_epoch is None else now_epoch
    if not isinstance(now_value, (int, float)):
        raise ValueError("recovery clock is invalid")
    try:
        base_fd = _open_existing_private_base(config.private_truth_base)
    except FileNotFoundError:
        return 0
    opened = [base_fd]
    try:
        try:
            owner_fd = _open_dir_component(
                base_fd, config.owner_profile_id, create=False, secure_mode=False
            )
            opened.append(owner_fd)
            market_fd = _open_dir_component(owner_fd, "market-data", create=False, secure_mode=False)
            opened.append(market_fd)
            product_fd = _open_dir_component(
                market_fd, "dexuseu-current-history-v2", create=False, secure_mode=False
            )
            opened.append(product_fd)
        except FileNotFoundError:
            return 0
        removed = 0
        for name in os.listdir(product_fd):
            if not re.fullmatch(r"txn-[0-9a-f]{32}", name):
                continue
            info = os.stat(name, dir_fd=product_fd, follow_symlinks=False)
            if not stat.S_ISDIR(info.st_mode):
                raise ValueError("staging namespace contains a non-directory object")
            if now_value - info.st_mtime < minimum_age_seconds:
                continue
            _remove_tree(product_fd, name)
            removed += 1
        if removed:
            os.fsync(product_fd)
        return removed
    finally:
        for fd in reversed(opened):
            try:
                os.close(fd)
            except OSError:
                pass


def _execute(
    config: SnapshotConfig, credential: str, transport: SnapshotTransport
) -> Mapping[str, Any]:
    requests = build_requests(config.snapshot_date)
    exchanges: dict[str, TransportExchange] = {}
    receipts: dict[str, Mapping[str, Any]] = {}
    for request in requests:
        exchange = transport.fetch(request, credential)
        secret_bytes = credential.encode("ascii")
        if secret_bytes in exchange.raw_response_bytes:
            raise ValueError("provider response echoed secret material")
        receipts[request.endpoint_id] = _validate_receipt(
            request, exchange, config.snapshot_date
        )
        if secret_bytes in canonical_bytes(receipts[request.endpoint_id]):
            raise ValueError("transport receipt contains secret material")
        exchanges[request.endpoint_id] = exchange

    metadata = validate_series(exchanges["series_metadata"].response_body_bytes, config.snapshot_date)
    validate_release(exchanges["series_release"].response_body_bytes, config.snapshot_date)
    outcome = validate_observations(
        exchanges["observations"].response_body_bytes,
        config.snapshot_date,
        metadata["observation_end"],
    )

    entries = []
    for request in requests:
        exchange = exchanges[request.endpoint_id]
        receipt_bytes = canonical_bytes(receipts[request.endpoint_id]) + b"\n"
        retrieved_at = receipts[request.endpoint_id]["response_completed_at"]
        entries.extend(
            [
                canonical_archive_entry(
                    exchange.raw_response_bytes,
                    source_id="fred_verified_https",
                    canonical_url=request.canonical_public_url,
                    retrieved_at=retrieved_at,
                    content_type="application/http; msgtype=response",
                    logical_payload_name=f"{request.endpoint_id}-exact-wire-response",
                    retrieval_batch_id=config.retrieval_batch_id,
                    research_profile_id=config.owner_profile_id,
                ),
                canonical_archive_entry(
                    receipt_bytes,
                    source_id="fred_verified_https_receipt",
                    canonical_url=request.canonical_public_url,
                    retrieved_at=retrieved_at,
                    content_type="application/json",
                    logical_payload_name=f"{request.endpoint_id}-transport-receipt",
                    retrieval_batch_id=config.retrieval_batch_id,
                    research_profile_id=config.owner_profile_id,
                ),
            ]
        )
    manifest = build_raw_source_manifest(entries)
    package = build_raw_source_package(manifest, entries)
    package_bytes = canonical_bytes(package) + b"\n"
    dates_bytes = _date_csv(outcome["eligible_observation_dates"])
    receipt_hashes = {
        key: hashlib.sha256(canonical_bytes(value) + b"\n").hexdigest()
        for key, value in receipts.items()
    }
    committed_directory = (
        f"{config.owner_profile_id}/market-data/dexuseu-current-history-v2/"
        f"{config.retrieval_batch_id}"
    )
    attestation = {
        "schema_version": "1.0",
        "artifact": "stage3_dexuseu_current_history_snapshot_v2_date_attestation",
        "contract_version": CONTRACT_VERSION,
        "status": "transaction_ready_downstream_authority_closed",
        "owner_profile_id": config.owner_profile_id,
        "snapshot_date": config.snapshot_date,
        "retrieval_batch_id": config.retrieval_batch_id,
        "source_identity_validation": {
            "provider": "Federal_Reserve_Bank_of_St_Louis_FRED",
            "series_id": SERIES_ID,
            "release_id": 17,
            "release_name": "H.10 Foreign Exchange Rates",
            "originating_source": "Board_of_Governors_of_the_Federal_Reserve_System",
            "validated": True,
        },
        **outcome,
        "transport_receipt_hashes": receipt_hashes,
        "raw_archive": {
            "manifest_hash": manifest["manifest_hash"],
            "package_payload_hash": package["package_payload_hash"],
            "package_file_sha256": hashlib.sha256(package_bytes).hexdigest(),
        },
        "date_payload_sha256": hashlib.sha256(dates_bytes).hexdigest(),
        "committed_relative_directory": committed_directory,
        "commit_marker_file": "COMMIT.json",
        "values_or_raw_bytes_outward": False,
        "historical_vintage_claim": False,
        "authority": dict(AUTHORITY),
    }
    attestation_bytes = canonical_bytes(attestation) + b"\n"
    file_hashes = {
        "raw-source-package.json": hashlib.sha256(package_bytes).hexdigest(),
        "eligible-observation-dates.csv": hashlib.sha256(dates_bytes).hexdigest(),
        "date-only-attestation.json": hashlib.sha256(attestation_bytes).hexdigest(),
    }
    commit_payload = {
        "schema_version": "1.0",
        "artifact": "dexuseu_current_history_v2_transaction_commit",
        "retrieval_batch_id": config.retrieval_batch_id,
        "snapshot_date": config.snapshot_date,
        "file_sha256s": file_hashes,
        "transport_receipt_hashes": receipt_hashes,
    }
    commit_hash = content_hash(commit_payload)
    commit_bytes = canonical_bytes({**commit_payload, "commit_hash": commit_hash}) + b"\n"
    published_directory = _publish_transaction(
        config,
        {
            "raw-source-package.json": package_bytes,
            "eligible-observation-dates.csv": dates_bytes,
            "date-only-attestation.json": attestation_bytes,
        },
        commit_bytes,
        commit_hash,
    )
    return {
        **attestation,
        "status": "transaction_committed_downstream_authority_closed",
        "committed_relative_directory": published_directory,
        "commit_hash": commit_hash,
    }


def retrieve_and_publish(
    config: SnapshotConfig,
    *,
    credential: str,
    transport: SnapshotTransport | None = None,
    authorization: RetrievalAuthorization | None = None,
) -> Mapping[str, Any]:
    """Retrieve and publish one snapshot; never accepts caller-supplied bytes."""
    config.validate()
    load_and_validate_contract()
    try:
        credential.encode("ascii")
    except (AttributeError, UnicodeEncodeError) as exc:
        raise ValueError("FRED credential must be nonempty printable ASCII") from exc
    if not credential or any(ord(character) < 33 or ord(character) > 126 for character in credential):
        raise ValueError("FRED credential must be nonempty printable ASCII")
    if config.transport_mode == "production_https":
        if transport is not None:
            raise ValueError("production retrieval prohibits injected transports")
        if authorization is None:
            raise ValueError("production retrieval requires accepted review and owner authorization")
        authorization.validate(config)
        selected: SnapshotTransport = VerifiedHttpsTransport()
    else:
        if transport is None or getattr(transport, "test_transport", False) is not True:
            raise ValueError("test_injected mode requires an explicitly marked test transport")
        selected = transport
    return _execute(config, credential, selected)

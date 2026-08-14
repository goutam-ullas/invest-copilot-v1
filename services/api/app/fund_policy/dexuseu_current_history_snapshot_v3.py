"""Bounded DEXUSEU current-history snapshot v3 successor.

The package freezes 2026-08-07, separates stable response content from
append-only retrieval attempts, and keeps production retrieval closed until a
canonical repository owner-acceptance artifact binds the exact v3 package.
"""

from __future__ import annotations

import base64
import errno
import hashlib
import json
import os
import re
import secrets
import socket
import ssl
import stat
import unicodedata
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Mapping, Protocol, Sequence
from urllib.parse import unquote_plus, unquote_to_bytes, urlencode

from . import dexuseu_current_history_snapshot_v2 as v2
from .raw_source_archive import (
    build_raw_source_manifest,
    build_raw_source_package,
    canonical_archive_entry,
    canonical_bytes,
    content_hash,
    verify_raw_source_package,
)


REPO_ROOT = Path(__file__).resolve().parents[4]
CONTRACT_PATH = REPO_ROOT / "docs/fund/stage3-dexuseu-current-history-snapshot-contract-v3-2026-08-08.json"
IMPLEMENTATION_PATH = REPO_ROOT / "services/api/app/fund_policy/dexuseu_current_history_snapshot_v3.py"
TESTS_PATH = REPO_ROOT / "services/api/tests/test_dexuseu_current_history_snapshot_v3.py"
V2_REVIEW_PATH = REPO_ROOT / "docs/fund/stage3-dexuseu-current-history-snapshot-v2-independent-review-2026-08-08.json"
V2_PATH = REPO_ROOT / "services/api/app/fund_policy/dexuseu_current_history_snapshot_v2.py"
RAW_ARCHIVE_PATH = REPO_ROOT / "services/api/app/fund_policy/raw_source_archive.py"

CONTRACT_SHA256 = "119a33b65344d91393ee738c2b6bceaae49a905223497f449464e30c93cae906"
V2_REVIEW_SHA256 = "6216fa9fc4b811dceb5c41b21c9bb12a27150a9569282a94718137bcf0251683"
V2_SHA256 = "61dea1d405c8699f678b49886708fd4f5c5a06bb2dc9fdd2f920c406e76c321c"
RAW_ARCHIVE_SHA256 = "ae5d0fdab8234bf69153cd83d1f411ecdd4e3a887cfd62fd71b47842e8251ae5"
CONTRACT_VERSION = "dexuseu-current-history-snapshot:v3"
SNAPSHOT_DATE = "2026-08-07"
HOST = "api.stlouisfed.org"
KEY_PATTERN = re.compile(r"[a-z0-9]{32}")
HASH_PATTERN = re.compile(r"[0-9a-f]{64}")
ALLOWED_TLS_VERSIONS = {"TLSv1.2", "TLSv1.3"}
FORBIDDEN_CIPHER_TOKENS = {"NULL", "RC4", "3DES", "DES-CBC", "MD5", "SHA1"}

AUTHORITY = {
    "live_observation_retrieval_authorized_by_contract_alone": False,
    "downstream_date_use_authorized": False,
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
    "release_source": "/fred/release/sources",
    "observations": "/fred/series/observations",
}


@dataclass(frozen=True)
class SnapshotConfig:
    owner_profile_id: str
    private_truth_base: Path
    retrieval_batch_id: str
    transport_mode: str = "production_https"

    def validate(self) -> "SnapshotConfig":
        if not v2.PROFILE_PATTERN.fullmatch(self.owner_profile_id):
            raise ValueError("owner_profile_id is invalid")
        if not v2.BATCH_PATTERN.fullmatch(self.retrieval_batch_id):
            raise ValueError("retrieval_batch_id is invalid")
        if "20260807" not in self.retrieval_batch_id:
            raise ValueError("retrieval_batch_id must include frozen snapshot date 20260807")
        if self.transport_mode not in {"production_https", "test_injected"}:
            raise ValueError("transport_mode is invalid")
        if (
            not self.private_truth_base.is_absolute()
            or self.private_truth_base.name != ".fund-account-truth"
            or ".." in self.private_truth_base.parts
        ):
            raise ValueError("private_truth_base is invalid")
        return self


TransportRequest = v2.TransportRequest
TransportExchange = v2.TransportExchange


class SnapshotTransport(Protocol):
    test_transport: bool

    def fetch(self, request: TransportRequest, credential: str) -> TransportExchange: ...


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _verify_dependencies(repo_root: Path = REPO_ROOT) -> None:
    expected = {
        repo_root / V2_REVIEW_PATH.relative_to(REPO_ROOT): V2_REVIEW_SHA256,
        repo_root / V2_PATH.relative_to(REPO_ROOT): V2_SHA256,
        repo_root / RAW_ARCHIVE_PATH.relative_to(REPO_ROOT): RAW_ARCHIVE_SHA256,
    }
    root = repo_root.resolve()
    for path, digest in expected.items():
        resolved = path.resolve()
        if path.is_symlink() or root not in resolved.parents or not resolved.is_file() or _sha(resolved) != digest:
            raise ValueError("v3 exact security dependency is missing or changed")


def load_and_validate_contract(path: Path = CONTRACT_PATH) -> Mapping[str, Any]:
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != CONTRACT_SHA256:
        raise ValueError("v3 contract exact bytes differ")
    payload = v2._parse_json(raw, "v3 contract")
    if (
        payload.get("artifact") != "stage3_dexuseu_current_history_snapshot_contract_v3"
        or payload.get("contract_version") != CONTRACT_VERSION
        or payload.get("frozen_snapshot", {}).get("snapshot_date") != SNAPSHOT_DATE
        or payload.get("authority") != AUTHORITY
        or any(payload.get("authority", {}).values())
    ):
        raise ValueError("v3 contract identity, date, or authority differs")
    bindings = payload.get("exact_bindings", {})
    if (
        bindings.get("v2_independent_review", {}).get("sha256") != V2_REVIEW_SHA256
        or bindings.get("v2_secure_storage_dependency", {}).get("sha256") != V2_SHA256
        or bindings.get("raw_archive_dependency", {}).get("sha256") != RAW_ARCHIVE_SHA256
    ):
        raise ValueError("v3 contract dependency bindings differ")
    _verify_dependencies()
    return payload


def _package_bindings(repo_root: Path = REPO_ROOT) -> Mapping[str, Mapping[str, str]]:
    paths = {
        "v3_contract": "docs/fund/stage3-dexuseu-current-history-snapshot-contract-v3-2026-08-08.json",
        "v3_implementation": "services/api/app/fund_policy/dexuseu_current_history_snapshot_v3.py",
        "v3_tests": "services/api/tests/test_dexuseu_current_history_snapshot_v3.py",
        "v2_independent_review": "docs/fund/stage3-dexuseu-current-history-snapshot-v2-independent-review-2026-08-08.json",
        "v2_secure_storage_dependency": "services/api/app/fund_policy/dexuseu_current_history_snapshot_v2.py",
        "raw_archive_dependency": "services/api/app/fund_policy/raw_source_archive.py",
    }
    return {
        key: {"path": relative, "sha256": _sha(repo_root / relative)}
        for key, relative in paths.items()
    }


def owner_acceptance_path(owner_profile_id: str, repo_root: Path = REPO_ROOT) -> Path:
    if not v2.PROFILE_PATTERN.fullmatch(owner_profile_id):
        raise ValueError("owner_profile_id is invalid")
    return repo_root / f"docs/fund/stage3-dexuseu-current-history-snapshot-v3-owner-acceptance-{owner_profile_id}.json"


def generate_owner_acceptance_preflight(
    owner_profile_id: str, *, repo_root: Path = REPO_ROOT
) -> Mapping[str, Any]:
    return {
        "schema_version": "1.0",
        "artifact": "stage3_dexuseu_current_history_snapshot_v3_owner_acceptance_request",
        "owner_profile_id": owner_profile_id,
        "snapshot_date": SNAPSHOT_DATE,
        "canonical_acceptance_path": str(owner_acceptance_path(owner_profile_id, repo_root).relative_to(repo_root)),
        "required_decision": "accepted_for_one_bounded_provider_snapshot_retrieval_only",
        "bindings": _package_bindings(repo_root),
        "authority_after_acceptance": dict(AUTHORITY),
    }


def _validate_owner_acceptance(owner_profile_id: str, repo_root: Path = REPO_ROOT) -> Mapping[str, Any]:
    path = owner_acceptance_path(owner_profile_id, repo_root)
    root = repo_root.resolve()
    resolved = path.resolve()
    if path.is_symlink() or root not in resolved.parents or not resolved.is_file():
        raise ValueError("canonical repository owner acceptance is absent")
    raw = resolved.read_bytes()
    payload = v2._parse_json(raw, "v3 owner acceptance")
    if raw != canonical_bytes(payload) + b"\n":
        raise ValueError("owner acceptance bytes are not canonical")
    expected = {
        "schema_version": "1.0",
        "artifact": "stage3_dexuseu_current_history_snapshot_v3_owner_acceptance",
        "owner_profile_id": owner_profile_id,
        "snapshot_date": SNAPSHOT_DATE,
        "decision": "accepted_for_one_bounded_provider_snapshot_retrieval_only",
        "bindings": _package_bindings(repo_root),
        "authority": dict(AUTHORITY),
    }
    if payload != expected:
        raise ValueError("owner acceptance semantics or exact package bindings differ")
    return {"path": str(path.relative_to(repo_root)), "sha256": hashlib.sha256(raw).hexdigest()}


def build_requests() -> tuple[TransportRequest, ...]:
    common = {
        "file_type": "json",
        "realtime_end": SNAPSHOT_DATE,
        "realtime_start": SNAPSHOT_DATE,
        "series_id": "DEXUSEU",
    }
    parameters = {
        "series_metadata": common,
        "series_release": common,
        "release_source": {
            "file_type": "json", "limit": "1000", "offset": "0",
            "order_by": "source_id", "realtime_end": SNAPSHOT_DATE,
            "realtime_start": SNAPSHOT_DATE, "release_id": "17", "sort_order": "asc",
        },
        "observations": {
            "file_type": "json", "limit": "100000", "observation_end": SNAPSHOT_DATE,
            "observation_start": "1999-01-04", "offset": "0",
            "order_by": "observation_date", "output_type": "1",
            "realtime_end": SNAPSHOT_DATE, "realtime_start": SNAPSHOT_DATE,
            "series_id": "DEXUSEU", "sort_order": "asc", "units": "lin",
        },
    }
    result = []
    for endpoint_id in ENDPOINTS:
        pairs = tuple(sorted(parameters[endpoint_id].items()))
        path = ENDPOINTS[endpoint_id]
        result.append(
            TransportRequest(
                endpoint_id, path, pairs,
                v2.canonicalize_url(f"https://{HOST}{path}?{urlencode(pairs)}"),
                v2._public_request_bytes(path, pairs),
            )
        )
    return tuple(result)


def _cipher_allowed(cipher: str) -> bool:
    upper = cipher.upper()
    return (
        ("GCM" in upper or "CHACHA20" in upper)
        and not any(token in upper for token in FORBIDDEN_CIPHER_TOKENS)
    )


def _scan_views(raw: bytes) -> set[str]:
    queue = [raw]
    seen: set[bytes] = set()
    for _ in range(4):
        next_queue: list[bytes] = []
        for value in queue:
            if value in seen:
                continue
            seen.add(value)
            text = value.decode("utf-8", errors="ignore")
            next_queue.extend(
                [
                    unquote_to_bytes(text),
                    unquote_plus(text).encode("utf-8"),
                ]
            )
        queue = next_queue
    views: set[str] = set()
    for value in seen:
        for encoding in ("utf-8", "latin-1"):
            try:
                text = value.decode(encoding)
            except UnicodeDecodeError:
                continue
            views.add(unicodedata.normalize("NFKC", text).casefold())
            unescaped = re.sub(
                r"\\u([0-9a-fA-F]{4})",
                lambda match: chr(int(match.group(1), 16)),
                text,
            )
            views.add(unicodedata.normalize("NFKC", unescaped).casefold())
    return views


def reject_credential_echo(raw: bytes, credential: str) -> None:
    target = unicodedata.normalize("NFKC", credential).casefold()
    if any(target in view for view in _scan_views(raw)):
        raise ValueError("provider exchange contains a credential echo variant")


def _validate_tls(receipt: Mapping[str, Any]) -> None:
    tls = receipt.get("tls")
    required = {
        "server_hostname", "certificate_verified", "hostname_verified", "verify_mode",
        "tls_version", "cipher", "peer_certificate_sha256", "peer_certificate_der_base64",
    }
    if not isinstance(tls, Mapping) or set(tls) != required:
        raise ValueError("v3 TLS receipt fields differ")
    try:
        der = base64.b64decode(tls["peer_certificate_der_base64"], validate=True)
    except (TypeError, ValueError) as exc:
        raise ValueError("peer certificate evidence is invalid") from exc
    if (
        not der
        or tls["server_hostname"] != HOST
        or tls["certificate_verified"] is not True
        or tls["hostname_verified"] is not True
        or tls["verify_mode"] != "CERT_REQUIRED"
        or tls["tls_version"] not in ALLOWED_TLS_VERSIONS
        or not isinstance(tls["cipher"], str)
        or not _cipher_allowed(tls["cipher"])
        or hashlib.sha256(der).hexdigest() != tls["peer_certificate_sha256"]
    ):
        raise ValueError("TLS version, cipher, or peer certificate policy failed")


def _receipt_v3(
    request: TransportRequest,
    wire_request: bytes,
    raw_response: bytes,
    body: bytes,
    header_bytes: bytes,
    status: int,
    headers: Sequence[tuple[str, str]],
    started: str,
    completed: str,
    tls: Mapping[str, Any],
) -> Mapping[str, Any]:
    base = dict(
        v2._receipt(
            request,
            actual_wire_request=wire_request,
            raw_response=raw_response,
            response_body=body,
            header_bytes=header_bytes,
            status=status,
            headers=headers,
            started_at=started,
            completed_at=completed,
            tls_context={key: value for key, value in tls.items() if key != "peer_certificate_der_base64"},
        )
    )
    base["receipt_version"] = "fred-verified-https-receipt:v3"
    base["tls"] = dict(tls)
    return base


class VerifiedHttpsTransportV3:
    test_transport = False

    def __init__(self, timeout_seconds: float = 30.0):
        self.timeout_seconds = timeout_seconds

    def fetch(self, request: TransportRequest, credential: str) -> TransportExchange:
        pairs = tuple(sorted((*request.public_parameters, ("api_key", credential))))
        wire = v2._public_request_bytes(request.path, pairs)
        started = v2._utc_now()
        context = ssl.create_default_context()
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.maximum_version = ssl.TLSVersion.TLSv1_3
        with socket.create_connection((HOST, 443), timeout=self.timeout_seconds) as plain:
            with context.wrap_socket(plain, server_hostname=HOST) as secure:
                secure.sendall(wire)
                chunks, total = [], 0
                while True:
                    chunk = secure.recv(65_536)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > v2.MAX_WIRE_BYTES:
                        raise ValueError("wire response exceeds limit")
                    chunks.append(chunk)
                raw = b"".join(chunks)
                der = secure.getpeercert(binary_form=True)
                cipher = secure.cipher()
                tls = {
                    "server_hostname": HOST,
                    "certificate_verified": True,
                    "hostname_verified": True,
                    "verify_mode": "CERT_REQUIRED",
                    "tls_version": secure.version(),
                    "cipher": cipher[0] if cipher else None,
                    "peer_certificate_sha256": hashlib.sha256(der).hexdigest(),
                    "peer_certificate_der_base64": base64.b64encode(der).decode("ascii"),
                }
        completed = v2._utc_now()
        status, headers, body, header_bytes = v2._parse_wire_response(raw)
        receipt = _receipt_v3(
            request, wire, raw, body, header_bytes, status, headers, started, completed, tls
        )
        return TransportExchange(request.endpoint_id, raw, body, receipt)


def make_test_exchange(
    request: TransportRequest,
    body: bytes,
    *,
    attempt_second: int = 0,
) -> TransportExchange:
    base = v2.make_test_exchange(request, body, snapshot_date=SNAPSHOT_DATE)
    der = b"synthetic-public-certificate-evidence"
    timestamp = f"{SNAPSHOT_DATE}T12:00:{attempt_second:02d}.000000Z"
    tls = {
        **base.receipt["tls"],
        "peer_certificate_sha256": hashlib.sha256(der).hexdigest(),
        "peer_certificate_der_base64": base64.b64encode(der).decode("ascii"),
    }
    receipt = dict(base.receipt)
    receipt.update(
        receipt_version="fred-verified-https-receipt:v3",
        request_started_at=timestamp,
        response_completed_at=timestamp,
        tls=tls,
    )
    return replace(base, receipt=receipt)


def _validate_exchange(
    request: TransportRequest, exchange: TransportExchange, credential: str
) -> Mapping[str, Any]:
    reject_credential_echo(exchange.raw_response_bytes, credential)
    reject_credential_echo(canonical_bytes(exchange.receipt), credential)
    receipt = exchange.receipt
    _validate_tls(receipt)
    reduced_tls = {key: value for key, value in receipt["tls"].items() if key != "peer_certificate_der_base64"}
    v2_receipt = dict(receipt)
    v2_receipt["receipt_version"] = "fred-verified-https-receipt:v1"
    v2_receipt["tls"] = reduced_tls
    validated = v2._validate_receipt(request, replace(exchange, receipt=v2_receipt), SNAPSHOT_DATE)
    if validated["http_status"] != 200:
        raise ValueError("provider status is not 200")
    return receipt


def validate_release(raw: bytes) -> None:
    payload = v2._parse_json(raw, "series release")
    v2._exact_keys(payload, v2._RELEASE_TOP_KEYS, "release response")
    v2._validate_realtime(payload, SNAPSHOT_DATE, "release response")
    records = payload["releases"]
    if not isinstance(records, list) or len(records) != 1 or not isinstance(records[0], Mapping):
        raise ValueError("release response must contain one record")
    record = records[0]
    v2._exact_keys(record, v2._RELEASE_REQUIRED_KEYS, "release record", {"notes"})
    v2._validate_realtime(record, SNAPSHOT_DATE, "release record")
    expected = {
        "id": 17,
        "name": "H.10 Foreign Exchange Rates",
        "press_release": True,
        "link": "http://www.federalreserve.gov/releases/h10/",
    }
    if any(record[key] != value for key, value in expected.items()):
        raise ValueError("exact inert H.10 release metadata differs")


def validate_source(raw: bytes) -> None:
    payload = v2._parse_json(raw, "release source")
    required_top = {"realtime_start", "realtime_end", "order_by", "sort_order", "count", "offset", "limit", "sources"}
    v2._exact_keys(payload, required_top, "source response")
    v2._validate_realtime(payload, SNAPSHOT_DATE, "source response")
    if any(payload[key] != value for key, value in {"order_by": "source_id", "sort_order": "asc", "offset": 0, "limit": 1000}.items()):
        raise ValueError("source response semantics differ")
    records = payload["sources"]
    if payload["count"] != 1 or not isinstance(records, list) or len(records) != 1:
        raise ValueError("source response must contain exactly one source")
    record = records[0]
    required = {"id", "realtime_start", "realtime_end", "name", "link"}
    v2._exact_keys(record, required, "source record", {"notes"})
    v2._validate_realtime(record, SNAPSHOT_DATE, "source record")
    if (
        record["id"] != 1
        or record["name"] != "Board of Governors of the Federal Reserve System (US)"
        or record["link"] not in {
            "http://www.federalreserve.gov/",
            "https://www.federalreserve.gov/",
        }
    ):
        raise ValueError("exact originating source identity differs")


def _attempt_bytes(
    requests: Sequence[TransportRequest],
    exchanges: Mapping[str, TransportExchange],
    receipts: Mapping[str, Mapping[str, Any]],
) -> bytes:
    payload = {
        "schema_version": "1.0",
        "artifact": "dexuseu_v3_append_only_transport_attempt",
        "receipts": receipts,
        "exact_wire_responses_base64": {
            request.endpoint_id: base64.b64encode(exchanges[request.endpoint_id].raw_response_bytes).decode("ascii")
            for request in requests
        },
    }
    return canonical_bytes(payload) + b"\n"


def _open_product(config: SnapshotConfig) -> tuple[list[int], int]:
    base = v2._open_private_base(config.private_truth_base)
    opened = [base]
    for name in (config.owner_profile_id, "market-data", "dexuseu-current-history-v3"):
        child = v2._open_dir_component(opened[-1], name, create=True, secure_mode=True)
        opened.append(child)
    return opened, opened[-1]


def _verify_content(directory_fd: int, stable_id: str) -> None:
    expected_files = {
        "stable-content-package.json",
        "eligible-observation-dates.csv",
        "date-only-attestation.json",
        "CONTENT.json",
        "attempts",
    }
    if set(os.listdir(directory_fd)) != expected_files:
        raise ValueError("stable content file set differs")
    marker = v2._parse_json(v2._read_regular(directory_fd, "CONTENT.json"), "content marker")
    if set(marker) != {
        "schema_version", "artifact", "stable_content_id", "identity", "file_sha256s"
    }:
        raise ValueError("stable content marker fields differ")
    identity = marker["identity"]
    if marker.get("stable_content_id") != stable_id or content_hash(identity) != stable_id:
        raise ValueError("batch already contains different stable response content")
    hashes = marker.get("file_sha256s")
    expected_hashed_files = expected_files - {"CONTENT.json", "attempts"}
    if not isinstance(hashes, Mapping) or set(hashes) != expected_hashed_files:
        raise ValueError("stable content hashes are absent")
    for name, digest in hashes.items():
        if hashlib.sha256(v2._read_regular(directory_fd, name)).hexdigest() != digest:
            raise ValueError("stable content file bytes differ")
    package_bytes = v2._read_regular(directory_fd, "stable-content-package.json")
    package = v2._parse_json(package_bytes, "stable content package")
    if package_bytes != canonical_bytes(package) + b"\n":
        raise ValueError("stable content package bytes are not canonical")
    _manifest, entries = verify_raw_source_package(package)
    body_hashes = {
        entry["logical_payload_name"].removesuffix("-response-body"): entry["payload_sha256"]
        for entry in entries
    }
    if body_hashes != identity.get("response_body_sha256s"):
        raise ValueError("stable response body identity differs")
    dates = v2._read_regular(directory_fd, "eligible-observation-dates.csv")
    if hashlib.sha256(dates).hexdigest() != identity.get("eligible_date_payload_sha256"):
        raise ValueError("stable date identity differs")
    attestation = v2._parse_json(
        v2._read_regular(directory_fd, "date-only-attestation.json"), "stable attestation"
    )
    if attestation.get("stable_content_id") != stable_id or attestation.get("authority") != AUTHORITY:
        raise ValueError("stable attestation identity or authority differs")


def _append_attempt(batch_fd: int, attempt_bytes: bytes) -> tuple[str, bool]:
    attempts_fd = v2._open_dir_component(batch_fd, "attempts", create=True, secure_mode=True)
    try:
        attempt_id = hashlib.sha256(attempt_bytes).hexdigest()
        name = f"attempt-{attempt_id}.json"
        try:
            existing = v2._read_regular(attempts_fd, name)
            if existing != attempt_bytes:
                raise ValueError("append-only attempt collision")
            return attempt_id, False
        except FileNotFoundError:
            pass
        temporary = f"pending-{secrets.token_hex(16)}"
        try:
            v2._write_exclusive(attempts_fd, temporary, attempt_bytes)
            try:
                os.link(
                    temporary,
                    name,
                    src_dir_fd=attempts_fd,
                    dst_dir_fd=attempts_fd,
                    follow_symlinks=False,
                )
                appended = True
            except FileExistsError:
                if v2._read_regular(attempts_fd, name) != attempt_bytes:
                    raise ValueError("append-only attempt collision")
                appended = False
            os.unlink(temporary, dir_fd=attempts_fd)
            os.fsync(attempts_fd)
            return attempt_id, appended
        except Exception:
            try:
                os.unlink(temporary, dir_fd=attempts_fd)
            except FileNotFoundError:
                pass
            raise
    finally:
        os.close(attempts_fd)


def _publish(
    config: SnapshotConfig,
    stable_id: str,
    stable_files: Mapping[str, bytes],
    attempt_bytes: bytes,
) -> tuple[str, str, bool]:
    opened, product_fd = _open_product(config)
    stage = f"txn-{secrets.token_hex(16)}"
    try:
        try:
            batch_fd = v2._open_dir_component(
                product_fd, config.retrieval_batch_id, create=False, secure_mode=False
            )
        except FileNotFoundError:
            os.mkdir(stage, 0o700, dir_fd=product_fd)
            stage_fd = v2._open_dir_component(product_fd, stage, create=False, secure_mode=True)
            try:
                for name, payload in stable_files.items():
                    v2._write_exclusive(stage_fd, name, payload)
                attempts_fd = v2._open_dir_component(stage_fd, "attempts", create=True, secure_mode=True)
                try:
                    attempt_id = hashlib.sha256(attempt_bytes).hexdigest()
                    v2._write_exclusive(attempts_fd, f"attempt-{attempt_id}.json", attempt_bytes)
                    os.fsync(attempts_fd)
                finally:
                    os.close(attempts_fd)
                os.fsync(stage_fd)
            finally:
                os.close(stage_fd)
            try:
                os.rename(stage, config.retrieval_batch_id, src_dir_fd=product_fd, dst_dir_fd=product_fd)
                os.fsync(product_fd)
                final_fd = v2._open_dir_component(
                    product_fd, config.retrieval_batch_id, create=False, secure_mode=False
                )
                try:
                    _verify_content(final_fd, stable_id)
                finally:
                    os.close(final_fd)
                return attempt_id, stable_id, True
            except OSError as exc:
                if exc.errno not in {errno.EEXIST, errno.ENOTEMPTY}:
                    raise
                v2._remove_tree(product_fd, stage)
            batch_fd = v2._open_dir_component(
                product_fd, config.retrieval_batch_id, create=False, secure_mode=False
            )
        try:
            _verify_content(batch_fd, stable_id)
            attempt_id, appended = _append_attempt(batch_fd, attempt_bytes)
            return attempt_id, stable_id, appended
        finally:
            os.close(batch_fd)
    finally:
        if stage in os.listdir(product_fd):
            v2._remove_tree(product_fd, stage)
        for fd in reversed(opened):
            os.close(fd)


def _execute(config: SnapshotConfig, credential: str, transport: SnapshotTransport) -> Mapping[str, Any]:
    requests = build_requests()
    exchanges, receipts = {}, {}
    for request in requests:
        exchange = transport.fetch(request, credential)
        receipts[request.endpoint_id] = _validate_exchange(request, exchange, credential)
        exchanges[request.endpoint_id] = exchange
    metadata = v2.validate_series(exchanges["series_metadata"].response_body_bytes, SNAPSHOT_DATE)
    validate_release(exchanges["series_release"].response_body_bytes)
    validate_source(exchanges["release_source"].response_body_bytes)
    outcome = v2.validate_observations(
        exchanges["observations"].response_body_bytes,
        SNAPSHOT_DATE,
        metadata["observation_end"],
    )
    dates_bytes = v2._date_csv(outcome["eligible_observation_dates"])
    body_hashes = {
        request.endpoint_id: hashlib.sha256(exchanges[request.endpoint_id].response_body_bytes).hexdigest()
        for request in requests
    }
    identity_payload = {
        "owner_profile_id": config.owner_profile_id,
        "snapshot_date": SNAPSHOT_DATE,
        "response_body_sha256s": body_hashes,
        "eligible_date_payload_sha256": hashlib.sha256(dates_bytes).hexdigest(),
    }
    stable_id = content_hash(identity_payload)
    entries = [
        canonical_archive_entry(
            exchanges[request.endpoint_id].response_body_bytes,
            source_id="fred_v3_stable_content",
            canonical_url=request.canonical_public_url,
            retrieved_at=f"{SNAPSHOT_DATE}T23:59:59.000000Z",
            content_type="application/json",
            logical_payload_name=f"{request.endpoint_id}-response-body",
            retrieval_batch_id=config.retrieval_batch_id,
            research_profile_id=config.owner_profile_id,
        )
        for request in requests
    ]
    manifest = build_raw_source_manifest(entries)
    package = build_raw_source_package(manifest, entries)
    package_bytes = canonical_bytes(package) + b"\n"
    attestation = {
        "schema_version": "1.0",
        "artifact": "stage3_dexuseu_current_history_snapshot_v3_date_attestation",
        "snapshot_date": SNAPSHOT_DATE,
        "stable_content_id": stable_id,
        "source_identity_validated": True,
        **outcome,
        "values_or_raw_bytes_outward": False,
        "authority": dict(AUTHORITY),
    }
    attestation_bytes = canonical_bytes(attestation) + b"\n"
    hashes = {
        "stable-content-package.json": hashlib.sha256(package_bytes).hexdigest(),
        "eligible-observation-dates.csv": hashlib.sha256(dates_bytes).hexdigest(),
        "date-only-attestation.json": hashlib.sha256(attestation_bytes).hexdigest(),
    }
    marker_bytes = canonical_bytes(
        {
            "schema_version": "1.0",
            "artifact": "dexuseu_v3_stable_content_commit",
            "stable_content_id": stable_id,
            "identity": identity_payload,
            "file_sha256s": hashes,
        }
    ) + b"\n"
    stable_files = {
        "stable-content-package.json": package_bytes,
        "eligible-observation-dates.csv": dates_bytes,
        "date-only-attestation.json": attestation_bytes,
        "CONTENT.json": marker_bytes,
    }
    attempt_bytes = _attempt_bytes(requests, exchanges, receipts)
    reject_credential_echo(attempt_bytes, credential)
    attempt_id, _, appended = _publish(config, stable_id, stable_files, attempt_bytes)
    return {
        **attestation,
        "status": "stable_content_committed_attempt_lineage_appended_downstream_closed",
        "attempt_id": attempt_id,
        "attempt_appended": appended,
        "committed_relative_directory": (
            f"{config.owner_profile_id}/market-data/dexuseu-current-history-v3/"
            f"{config.retrieval_batch_id}"
        ),
    }


def retrieve_and_publish(
    config: SnapshotConfig,
    *,
    credential: str,
    transport: SnapshotTransport | None = None,
) -> Mapping[str, Any]:
    config.validate()
    load_and_validate_contract()
    if not KEY_PATTERN.fullmatch(credential or ""):
        raise ValueError("FRED credential must be exactly 32 lowercase alphanumeric characters")
    if config.transport_mode == "production_https":
        if transport is not None:
            raise ValueError("production retrieval prohibits injected transports")
        _validate_owner_acceptance(config.owner_profile_id)
        selected: SnapshotTransport = VerifiedHttpsTransportV3()
    else:
        if transport is None or getattr(transport, "test_transport", False) is not True:
            raise ValueError("test mode requires an explicitly marked test transport")
        selected = transport
    return _execute(config, credential, selected)

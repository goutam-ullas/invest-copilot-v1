"""Pure offline construction for authenticated wheel-inventory acquisition v7.

This module has no acquisition entrypoint and performs no I/O. Every governance
document, protocol observation, provider response, and wheel is supplied by the
caller as synthetic or previously acquired bytes.
"""

from __future__ import annotations

import ast
import base64
import csv
import hashlib
import io
import ipaddress
import json
import posixpath
import re
import struct
import zipfile
from dataclasses import dataclass, field
from email.parser import BytesParser
from email.policy import compat32
from email.utils import format_datetime, parsedate_to_datetime
from typing import Any, Mapping, Sequence
from urllib.parse import urlsplit

from packaging.requirements import InvalidRequirement, Requirement
from packaging.specifiers import InvalidSpecifier, SpecifierSet
from packaging.utils import InvalidWheelFilename, canonicalize_name, parse_wheel_filename
from packaging.version import InvalidVersion, Version


OWNER_PROFILE_ID = "pilot_project_owner_personal_fund"
AS_OF_DATE = "2026-08-10"
DESIGN_SHA256 = "d50d06268224f47f5cd083f8a179fa79fc827450de810b22ac21339884f73d79"
DESIGN_REVIEW_SHA256 = "fae04a38795e81083197195c52b2598b47d58122bb0bc7d528e9407a1b48e22f"
OWNER_CONSTRUCTION_ACCEPTANCE_SHA256 = "195eea4c21c94089619e0596240a3a5e5c4b179fd88f2a3a2324bae401c3c78b"
PRIOR_V5_DESIGN_SHA256 = "a5fe7d46fdeb96a210137d07fd34390eddfdd45b6439c9743235a3ce5ec02eb3"
PRIOR_V5_REVIEW_SHA256 = "5d85d11e85ea0b059bfdcce71ac180a1c16a7d3643512f80a4472d1bd528acda"
PRIOR_V5_ACCEPTANCE_SHA256 = "0d286ce0368992c88b469b32b6d463937a961428dd85c199c83b57a82fc949a5"
ZERO_HASH = "0" * 64
ALLOWED_HOSTS = ("pypi.org", "files.pythonhosted.org")
FAILURE_CLASSES = {
    "GOVERNANCE_FAILURE", "NETWORK_POLICY_FAILURE", "PROVIDER_PROVENANCE_FAILURE",
    "RESOLUTION_FAILURE", "LIMIT_FAILURE", "DURABILITY_FAILURE",
}
BINDING_KEYS = {
    "design_sha256", "design_review_sha256", "owner_construction_acceptance_sha256",
    "implementation_sha256", "tests_sha256", "dependency_contract_sha256",
    "implementation_review_sha256", "resolution_inputs_sha256",
    "run_proposal_sha256", "owner_run_acceptance_sha256",
}
AUTHORITY_KEYS = {
    "acquisition_completed", "one_bounded_PyPI_acquisition", "network_reuse",
    "runtime_build_or_install", "provider_contact_other_than_exact_GETs",
    "database_or_private_value_query", "economic_value_use", "PIT_use",
    "feature_construction", "calibration", "selection", "admission", "allocation",
    "deployment", "orders", "trades",
}
DEPENDENCY_AUTHORITY_KEYS = {
    "dependency_contract_constructed", "acquisition_network_or_package_download",
    "runtime_build_or_install", "database_or_private_value_query", "economic_value_use",
    "PIT_use", "feature_construction", "calibration", "selection", "admission",
    "allocation", "deployment", "orders", "trades",
}
CONSTRUCTION_AUTHORITY_KEYS = {
    "PIT_use", "admission", "allocation", "calibration",
    "database_or_private_value_query", "deployment", "economic_value_use",
    "external_entitlement_read", "feature_construction", "implementation",
    "independent_implementation_review", "local_cache_or_environment_inventory_read",
    "network_or_package_download", "orders", "provider_contact",
    "reconciliation_execution", "runtime_build_or_install", "selection",
    "synthetic_adversarial_tests", "trades",
}
REQUEST_KEYS = {
    "URL", "method", "status", "content_type", "content_encoding", "content_length",
    "ETag", "Last_Modified", "retrieved_at", "raw_sha256", "raw_size",
}
BROKER_REQUEST_KEYS = {"run_id", "sequence", "request_nonce", "hostname"}
BROKER_RECORD_KEYS = {
    "schema_version", "artifact", "run_id", "sequence", "request_nonce", "hostname",
    "created_monotonic_ns", "expires_monotonic_ns", "addresses", "selected_address",
    "failure", "record_sha256",
}
BROKER_FAILURES = {None, "DNS_TIMEOUT", "DNS_FAILURE", "NO_PUBLIC_ADDRESS"}
PROVIDER_SIDECAR_KEYS = {"schema_version", "artifact", "normalized_name", "request", "releases"}
PROVIDER_RELEASE_KEYS = {"raw_version", "normalized_version", "files"}
PROVIDER_FILE_KEYS = {
    "filename", "URL", "packagetype", "python_version", "requires_python", "yanked",
    "size", "sha256", "upload_time_iso_8601",
}
MANIFEST_KEYS = {
    "schema_version", "artifact", "as_of_date", "owner_profile_id", "run_id",
    "target_runtime", "bindings", "provider", "distributions", "files", "tree_hash",
    "authority",
}
RECEIPT_KEYS = {
    "schema_version", "artifact", "as_of_date", "owner_profile_id", "run_id",
    "terminal_status", "bindings", "inventory_manifest_sha256", "inventory_tree_hash",
    "distribution_count", "wheel_count", "total_bytes", "failure_class", "authority",
}
FILE_KEYS = {"path", "sha256", "size", "mode"}
DIST_KEYS = {
    "normalized_name", "version", "active_requirements", "selected_wheel_filename",
    "selected_wheel_sha256", "selected_wheel_size", "selected_tag", "provider_record_sha256",
}
TARGET_RUNTIME_KEYS = {
    "python_implementation", "python_version", "platform_system", "platform_machine",
    "ordered_tags_sha256",
}
PROVIDER_KEYS = {"name", "allowed_hosts", "raw_record_count", "raw_records_tree_hash"}
TRANSPORT_POLICY_KEYS = {
    "allowed_hosts", "method", "redirects", "proxy", "custom_CA", "client_certificate",
    "minimum_TLS", "child_DNS", "inherited_descriptors", "destination_port",
}
RESOLUTION_INPUT_KEYS = {
    "schema_version", "artifact", "owner_profile_id", "run_id",
    "requirements_lock_sha256", "direct_requirements", "target_environment",
    "ordered_tags", "ordered_tags_sha256",
}
RUN_BINDING_KEYS = {
    "design_sha256", "design_review_sha256", "owner_construction_acceptance_sha256",
    "implementation_sha256", "tests_sha256", "dependency_contract_sha256",
    "implementation_review_sha256", "resolution_inputs_sha256",
}
RUN_PROPOSAL_KEYS = {"schema_version", "artifact", "owner_profile_id", "run_id", "bindings", "authorization"}
RUN_ACCEPTANCE_KEYS = {
    "schema_version", "artifact", "owner_profile_id", "run_id",
    "accepted_run_proposal_sha256", "authorization",
}
RESOLUTION_EVIDENCE_KEYS = {
    "resolution_inputs_bytes", "run_proposal_bytes", "owner_run_acceptance_bytes",
    "requirements_lock_bytes", "dependency_contract",
}
DIRECT_PIN_LOCK_KEYS = {"schema_version", "artifact", "direct_roots", "distributions"}
IMPORT_EXPORT_INVENTORY_KEYS = {"schema_version", "artifact", "modules", "tree_hash"}
IMPORT_EXPORT_MODULE_KEYS = {
    "module", "origin_class", "source_path", "source_sha256", "is_package",
    "package_members", "defined_names", "literal_all", "dynamic_exports",
}
SOURCELESS_CAPABILITY_POLICY = {
    "os": frozenset({"name", "sep"}),
    "sys": frozenset({"version_info"}),
}
ANNOTATION_STRING_MAX_DEPTH = 8
ANNOTATION_STRING_MAX_COUNT = 32
ANNOTATION_STRING_MAX_UTF8_BYTES = 16_384
ANNOTATION_STRING_MAX_AST_NODES = 4_096
ANNOTATION_STATIC_FOLD_MAX_DEPTH = 32
MAX_AUTHENTICATED_SOURCE_BYTES = 262_144
MAX_AUTHENTICATED_SOURCE_TOTAL_BYTES = 2_097_152
MAX_AUTHENTICATED_SOURCE_AST_NODES = 65_536
MAX_AUTHENTICATED_SOURCE_TOTAL_AST_NODES = 262_144
MAX_AUTHENTICATED_SOURCE_AST_DEPTH = 128
PROJECT_FILE_CLOSURE = {
    "services/api/app/__init__.py",
    "services/api/app/fund_policy/__init__.py",
    "services/api/app/fund_policy/authenticated_wheel_inventory_acquisition_v1.py",
    "services/api/scripts/__init__.py",
    "services/api/scripts/acquire_authenticated_fund_wheel_inventory_v1.py",
    "services/api/tests/__init__.py",
    "services/api/tests/test_authenticated_wheel_inventory_acquisition_v1.py",
}
PROJECT_IMPORT_ROOTS = {
    "app.fund_policy.authenticated_wheel_inventory_acquisition_v1",
    "scripts.acquire_authenticated_fund_wheel_inventory_v1",
    "tests.test_authenticated_wheel_inventory_acquisition_v1",
}


class ContractError(ValueError):
    """An injected artifact violates the accepted closed contract."""


class LimitError(ContractError):
    """A bounded parser or resolver limit was exceeded."""


class ResolutionError(ContractError):
    """No deterministic compatible dependency fixed point exists."""


class WheelCompatibilityError(ContractError):
    """A valid wheel does not support the injected ordered target tags."""


def sha256_bytes(value: bytes) -> str:
    if type(value) is not bytes:
        raise TypeError("hash input must be bytes")
    return hashlib.sha256(value).hexdigest()


def canonical_bytes(value: Any) -> bytes:
    try:
        raw = json.dumps(
            value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
            allow_nan=False,
        ).encode("utf-8")
    except (TypeError, ValueError, UnicodeEncodeError) as exc:
        raise ContractError("value is not canonical JSON data") from exc
    if raw.endswith(b"\n"):
        raise AssertionError("canonical encoder emitted trailing LF")
    return raw


def _strict_json(raw: bytes) -> Any:
    def object_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                raise ContractError("duplicate JSON object key")
            result[key] = value
        return result

    try:
        return json.loads(
            raw.decode("utf-8"), object_pairs_hook=object_pairs,
            parse_constant=lambda token: (_ for _ in ()).throw(ContractError(token)),
        )
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ContractError("invalid JSON bytes") from exc


def canonical_object(raw: bytes) -> dict[str, Any]:
    if type(raw) is not bytes:
        raise TypeError("canonical input must be bytes")
    value = _strict_json(raw)
    if type(value) is not dict or canonical_bytes(value) != raw:
        raise ContractError("JSON object is not exact canonical bytes")
    return value


def _exact(value: Mapping[str, Any], keys: set[str], label: str) -> Mapping[str, Any]:
    if type(value) is not dict or set(value) != keys:
        raise ContractError(f"{label} keys differ")
    return value


def _hash(value: Any, label: str) -> str:
    if type(value) is not str or re.fullmatch(r"[0-9a-f]{64}", value) is None:
        raise ContractError(f"{label} must be lowercase SHA-256")
    return value


def _integer(value: Any, label: str, *, minimum: int = 0) -> int:
    if type(value) is not int or value < minimum:
        raise ContractError(f"{label} must be integer >= {minimum}")
    return value


def _ascii(value: Any, label: str, *, nonblank: bool = True) -> str:
    if type(value) is not str or (nonblank and not value) or not value.isascii() or any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise ContractError(f"{label} must be printable ASCII")
    return value


def normalize_project_name(value: Any) -> str:
    raw = _ascii(value, "project name")
    if re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?", raw) is None:
        raise ContractError("invalid project name")
    return re.sub(r"[-_.]+", "-", raw).lower()


def _version(value: Any, label: str = "version") -> Version:
    value = _ascii(value, label)
    try:
        return Version(value)
    except InvalidVersion as exc:
        raise ContractError(f"invalid {label}") from exc


def _rfc3339_utc(value: Any) -> str:
    value = _ascii(value, "timestamp")
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{6}Z", value) is None:
        raise ContractError("timestamp must be UTC RFC3339 with microseconds")
    return value


def _https_url(value: Any, *, host: str | None = None) -> str:
    value = _ascii(value, "URL")
    try:
        parsed = urlsplit(value)
        port = parsed.port
    except ValueError as exc:
        raise ContractError("URL authority differs") from exc
    if (
        parsed.scheme != "https" or not parsed.hostname or parsed.username is not None
        or parsed.password is not None or parsed.fragment or parsed.query
        or port is not None or parsed.hostname not in ALLOWED_HOSTS
        or parsed.hostname != parsed.hostname.lower()
    ):
        raise ContractError("URL violates exact HTTPS policy")
    if host is not None and parsed.hostname != host:
        raise ContractError("URL hostname differs")
    return value


def _imf_fixdate(value: Any) -> str:
    value = _ascii(value, "Last-Modified")
    if re.fullmatch(r"(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun), \d{2} (?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec) \d{4} \d{2}:\d{2}:\d{2} GMT", value) is None:
        raise ContractError("Last-Modified is not exact IMF-fixdate")
    try:
        parsed = parsedate_to_datetime(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ContractError("Last-Modified is not exact IMF-fixdate") from exc
    if parsed is None or format_datetime(parsed, usegmt=True) != value:
        raise ContractError("Last-Modified is not exact IMF-fixdate")
    return value


def validate_governance_bundle(documents: Mapping[str, bytes]) -> None:
    """Validate the v1-v7 hash chain, clean reviews, and construction authority."""
    legacy_paths = [
        f"docs/fund/fund-authenticated-wheel-inventory-acquisition-design-v{i}-2026-08-09.json"
        for i in range(1, 6)
    ]
    v6_path = "docs/fund/fund-authenticated-wheel-inventory-acquisition-design-v6-2026-08-10.json"
    v7_path = "docs/fund/fund-authenticated-wheel-inventory-acquisition-design-v7-2026-08-10.json"
    v5_review_path = "docs/fund/fund-authenticated-wheel-inventory-acquisition-design-v5-independent-review-2026-08-09.json"
    v7_review_path = "docs/fund/fund-authenticated-wheel-inventory-acquisition-design-v7-independent-review-2026-08-10.json"
    v5_acceptance_path = "docs/fund/fund-authenticated-wheel-inventory-acquisition-v5-owner-construction-acceptance-2026-08-09.json"
    v7_acceptance_path = "docs/fund/fund-authenticated-wheel-inventory-acquisition-v7-owner-construction-acceptance-2026-08-10.json"
    paths = [*legacy_paths, v6_path, v7_path]
    if set(documents) != {*paths, v5_review_path, v7_review_path, v5_acceptance_path, v7_acceptance_path}:
        raise ContractError("governance document closure differs")
    values = [canonical_object(documents[path]) for path in paths]
    expected_hashes = [
        "3c54dc1cd7c673254166e6a597ab8b946d73e98ebf11b9573eb8827c154ff170",
        "387c6f3bdadfc77a751d44ca7e9d10fcdba163b87e0e5e7d190427be3b631e9b",
        "d1751902995f408792a2e1f0065a821c471ad4efe3cea9f7c9353922f4939821",
        "7ddd19d92e71cf7f9cebc9fea27ca75deeca71076c0d77edbc0607881d457301",
        PRIOR_V5_DESIGN_SHA256,
        "6894a692d029506472510027a8cdd5c70a93e8fe7305ad52fa7d91c1e89dc2ad",
        DESIGN_SHA256,
    ]
    if [sha256_bytes(documents[path]) for path in paths] != expected_hashes:
        raise ContractError("governance design hash differs")
    for index, value in enumerate(values, 1):
        if value.get("artifact") != f"fund_authenticated_wheel_inventory_acquisition_design_v{index}" or value.get("owner_profile_id") != OWNER_PROFILE_ID:
            raise ContractError("governance design identity differs")
    v5_review = canonical_object(documents[v5_review_path])
    if sha256_bytes(documents[v5_review_path]) != PRIOR_V5_REVIEW_SHA256 or v5_review.get("findings") != [] or v5_review.get("verdict", {}).get("exact_v5_design_passed") is not True:
        raise ContractError("clean design review differs")
    v6, v7 = values[-2:]
    if v6.get("bindings") != {
        "v5_design": {"path": legacy_paths[-1], "sha256": PRIOR_V5_DESIGN_SHA256},
        "v5_design_review": {"path": v5_review_path, "sha256": PRIOR_V5_REVIEW_SHA256},
    } or v7.get("bindings") != {
        "v6_design": {"path": v6_path, "sha256": expected_hashes[-2]},
    }:
        raise ContractError("governance successor binding differs")
    v7_review = canonical_object(documents[v7_review_path])
    if sha256_bytes(documents[v7_review_path]) != DESIGN_REVIEW_SHA256 or v7_review.get("findings") != [] or v7_review.get("verdict", {}).get("exact_v7_design_passed") is not True:
        raise ContractError("clean v7 design review differs")
    v5_acceptance = canonical_object(documents[v5_acceptance_path])
    if sha256_bytes(documents[v5_acceptance_path]) != PRIOR_V5_ACCEPTANCE_SHA256 or v5_acceptance.get("bindings") != {
        "acquisition_design_sha256": PRIOR_V5_DESIGN_SHA256,
        "independent_design_review_sha256": PRIOR_V5_REVIEW_SHA256,
    }:
        raise ContractError("prior owner acceptance differs")
    acceptance = canonical_object(documents[v7_acceptance_path])
    if sha256_bytes(documents[v7_acceptance_path]) != OWNER_CONSTRUCTION_ACCEPTANCE_SHA256:
        raise ContractError("owner acceptance hash differs")
    if acceptance.get("bindings") != {
        "acquisition_design_sha256": DESIGN_SHA256,
        "independent_design_review_sha256": DESIGN_REVIEW_SHA256,
        "prior_v5_owner_construction_acceptance_sha256": PRIOR_V5_ACCEPTANCE_SHA256,
    } or acceptance.get("owner_profile_id") != OWNER_PROFILE_ID:
        raise ContractError("owner acceptance binding differs")
    if (
        acceptance.get("artifact") != "fund_authenticated_wheel_inventory_acquisition_v7_owner_construction_acceptance"
        or acceptance.get("as_of_date") != AS_OF_DATE
    ):
        raise ContractError("owner acceptance identity differs")
    authorization = acceptance.get("authorization")
    expected_authorization = {key: False for key in CONSTRUCTION_AUTHORITY_KEYS}
    for key in ("implementation", "synthetic_adversarial_tests", "independent_implementation_review"):
        expected_authorization[key] = True
    if type(authorization) is not dict or authorization != expected_authorization or any(type(value) is not bool for value in authorization.values()):
        raise ContractError("owner construction authority exceeds accepted boundary")


def _normalized_content_type(value: Any, *, kind: str) -> str:
    value = _ascii(value, "content type")
    if kind == "json":
        if value not in {"application/json", "application/json;charset=utf-8"}:
            raise ContractError("JSON content type differs")
    elif kind == "wheel":
        if value not in {"application/octet-stream", "application/zip"}:
            raise ContractError("wheel content type differs")
    else:
        raise ContractError("unknown content kind")
    return value


def validate_request_record(
    record: Mapping[str, Any], body: bytes, *, expected_url: str, kind: str,
) -> None:
    _exact(record, REQUEST_KEYS, "request record")
    if record["URL"] != expected_url or _https_url(record["URL"]) != expected_url:
        raise ContractError("request URL differs")
    if record["method"] != "GET" or record["status"] != 200 or record["content_encoding"] != "identity":
        raise ContractError("request method/status/encoding differs")
    _normalized_content_type(record["content_type"], kind=kind)
    size = _integer(record["content_length"], "Content-Length")
    if _integer(record["raw_size"], "raw size") != size or size != len(body):
        raise ContractError("request body length differs")
    if _hash(record["raw_sha256"], "raw body") != sha256_bytes(body):
        raise ContractError("request body hash differs")
    if record["ETag"] is not None:
        _ascii(record["ETag"], "ETag", nonblank=False)
    if record["Last_Modified"] is not None:
        _imf_fixdate(record["Last_Modified"])
    _rfc3339_utc(record["retrieved_at"])


def validate_transport_policy(policy: Mapping[str, Any]) -> None:
    _exact(policy, TRANSPORT_POLICY_KEYS, "transport policy")
    expected = {
        "allowed_hosts": list(ALLOWED_HOSTS), "method": "GET", "redirects": False,
        "proxy": None, "custom_CA": None, "client_certificate": None,
        "minimum_TLS": "TLSv1.2", "child_DNS": False,
        "inherited_descriptors": ["stdin", "stdout", "stderr", "broker_seqpacket"],
        "destination_port": 443,
    }
    if dict(policy) != expected:
        raise ContractError("transport policy exceeds closed allowlist")


def _validate_request_record_shape(record: Mapping[str, Any], *, expected_url: str) -> None:
    _exact(record, REQUEST_KEYS, "request record")
    if record["URL"] != expected_url or _https_url(record["URL"]) != expected_url:
        raise ContractError("request URL differs")
    if record["method"] != "GET" or record["status"] != 200 or record["content_encoding"] != "identity":
        raise ContractError("request method/status/encoding differs")
    _normalized_content_type(record["content_type"], kind="json")
    if _integer(record["content_length"], "Content-Length") != _integer(record["raw_size"], "raw size"):
        raise ContractError("request body length relation differs")
    _hash(record["raw_sha256"], "raw body"); _rfc3339_utc(record["retrieved_at"])
    if record["ETag"] is not None:
        _ascii(record["ETag"], "ETag", nonblank=False)
    if record["Last_Modified"] is not None:
        _imf_fixdate(record["Last_Modified"])


def request_record_from_headers(
    *, url: str, status: int, headers: Sequence[tuple[str, str]], body: bytes,
    retrieved_at: str, kind: str,
) -> dict[str, Any]:
    """Construct a closed request record from an injected HTTP observation."""
    if type(status) is not int or status != 200:
        if type(status) is int and 300 <= status < 400:
            raise ContractError("redirects are terminal")
        raise ContractError("HTTP status differs")
    singleton = {"content-type", "content-encoding", "content-length", "etag", "last-modified"}
    collected: dict[str, str] = {}
    for name, value in headers:
        key = _ascii(name, "header name").lower()
        if key in singleton:
            if key in collected:
                raise ContractError("duplicate singleton header")
            collected[key] = _ascii(value.strip(" \t"), "header value", nonblank=False)
    if not {"content-type", "content-encoding", "content-length"} <= set(collected):
        raise ContractError("required response header absent")
    if not re.fullmatch(r"0|[1-9][0-9]*", collected["content-length"]):
        raise ContractError("Content-Length syntax differs")
    record = {
        "URL": _https_url(url), "method": "GET", "status": status,
        "content_type": _normalized_content_type(collected["content-type"], kind=kind),
        "content_encoding": collected["content-encoding"],
        "content_length": int(collected["content-length"]),
        "ETag": collected.get("etag"), "Last_Modified": collected.get("last-modified"),
        "retrieved_at": retrieved_at, "raw_sha256": sha256_bytes(body), "raw_size": len(body),
    }
    validate_request_record(record, body, expected_url=url, kind=kind)
    return record


def _provider_file(raw: Mapping[str, Any]) -> dict[str, Any]:
    required = {"filename", "url", "packagetype", "python_version", "requires_python", "yanked", "size", "digests", "upload_time_iso_8601"}
    if type(raw) is not dict or not required <= set(raw) or type(raw["digests"]) is not dict or set(raw["digests"]) < {"sha256"}:
        raise ContractError("raw provider file fields differ")
    requires_python = raw["requires_python"]
    if requires_python is not None:
        requires_python = _ascii(requires_python.strip(), "Requires-Python", nonblank=False)
        try:
            SpecifierSet(requires_python)
        except InvalidSpecifier as exc:
            raise ContractError("invalid Requires-Python") from exc
    result = {
        "filename": _ascii(raw["filename"], "filename"),
        "URL": _https_url(raw["url"]),
        "packagetype": _ascii(raw["packagetype"], "packagetype"),
        "python_version": _ascii(raw["python_version"], "python_version"),
        "requires_python": requires_python,
        "yanked": raw["yanked"],
        "size": _integer(raw["size"], "provider file size"),
        "sha256": _hash(raw["digests"]["sha256"], "provider file"),
        "upload_time_iso_8601": _rfc3339_utc(raw["upload_time_iso_8601"]),
    }
    if type(result["yanked"]) is not bool:
        raise ContractError("provider yanked must be bool")
    validate_provider_file_record(result)
    return result


def validate_provider_file_record(record: Mapping[str, Any]) -> None:
    """Validate the one closed normalized provider-file representation."""
    _exact(record, PROVIDER_FILE_KEYS, "provider file")
    filename = _ascii(record["filename"], "provider filename")
    if (
        filename != filename.strip() or filename in {".", ".."}
        or "/" in filename or "\\" in filename or ":" in filename or "%" in filename
        or filename.startswith(("//", "\\\\"))
    ):
        raise ContractError("provider filename is not normalized")
    provider_url = _https_url(record["URL"])
    url_path = urlsplit(provider_url).path
    if not url_path or url_path.endswith("/") or url_path.rsplit("/", 1)[-1] != filename:
        raise ContractError("provider filename/URL basename relation differs")
    if record["packagetype"] not in {"bdist_wheel", "sdist"}:
        raise ContractError("provider package type differs")
    python_version = _ascii(record["python_version"], "provider python_version")
    if python_version != python_version.strip():
        raise ContractError("provider python_version is not normalized")
    requires_python = record["requires_python"]
    if requires_python is not None:
        if type(requires_python) is not str or not requires_python or requires_python != requires_python.strip() or not requires_python.isascii():
            raise ContractError("provider Requires-Python is not normalized")
        try:
            SpecifierSet(requires_python)
        except InvalidSpecifier as exc:
            raise ContractError("invalid provider Requires-Python") from exc
    if type(record["yanked"]) is not bool:
        raise ContractError("provider yanked must be bool")
    _integer(record["size"], "provider size")
    _hash(record["sha256"], "provider file")
    _rfc3339_utc(record["upload_time_iso_8601"])


def normalize_provider_response(
    raw_body: bytes, request: Mapping[str, Any], *, requested_name: str,
) -> dict[str, Any]:
    if type(raw_body) is not bytes or len(raw_body) > 5_000_000:
        raise LimitError("provider JSON byte limit exceeded")
    requested = normalize_project_name(requested_name)
    validate_request_record(request, raw_body, expected_url=f"https://pypi.org/pypi/{requested}/json", kind="json")
    raw = _strict_json(raw_body)
    if type(raw) is not dict or type(raw.get("info")) is not dict or type(raw.get("releases")) is not dict:
        raise ContractError("provider JSON shape differs")
    if normalize_project_name(raw["info"].get("name")) != requested:
        raise ContractError("provider normalized name differs")
    releases: list[dict[str, Any]] = []
    seen_versions: set[Version] = set()
    for raw_version, raw_files in raw["releases"].items():
        if type(raw_version) is not str or type(raw_files) is not list:
            raise ContractError("provider release type differs")
        parsed_version = _version(raw_version, "release version")
        normalized = str(parsed_version)
        if parsed_version in seen_versions:
            raise ContractError("distinct raw versions normalize identically")
        seen_versions.add(parsed_version)
        files = [_provider_file(item) for item in raw_files]
        if len(files) > 256:
            raise LimitError("provider files-per-release limit exceeded")
        files.sort(key=lambda item: (item["filename"], item["sha256"]))
        identities: dict[str, tuple[str, str]] = {}
        for item in files:
            prior = identities.setdefault(item["filename"], (item["URL"], item["sha256"]))
            if prior != (item["URL"], item["sha256"]):
                raise ContractError("duplicate provider filename conflicts")
        if len(identities) != len(files):
            raise ContractError("duplicate provider file")
        releases.append({"raw_version": raw_version, "normalized_version": normalized, "files": files})
    releases.sort(key=lambda item: (_version(item["normalized_version"]), item["raw_version"]), reverse=True)
    sidecar = {
        "schema_version": "1.0", "artifact": "fund_authenticated_wheel_inventory_provider_record",
        "normalized_name": requested, "request": dict(request), "releases": releases,
    }
    validate_provider_sidecar(sidecar)
    return sidecar


def validate_provider_sidecar(sidecar: Mapping[str, Any], *, raw_body: bytes | None = None) -> None:
    _exact(sidecar, PROVIDER_SIDECAR_KEYS, "provider sidecar")
    name = normalize_project_name(sidecar["normalized_name"])
    if name != sidecar["normalized_name"] or sidecar["schema_version"] != "1.0" or sidecar["artifact"] != "fund_authenticated_wheel_inventory_provider_record":
        raise ContractError("provider sidecar identity differs")
    _validate_request_record_shape(
        sidecar["request"], expected_url=f"https://pypi.org/pypi/{name}/json",
    )
    releases = sidecar["releases"]
    if type(releases) is not list:
        raise ContractError("provider releases differ")
    seen: set[Version] = set()
    prior: tuple[Version, str] | None = None
    for release in releases:
        _exact(release, PROVIDER_RELEASE_KEYS, "provider release")
        parsed_version = _version(release["raw_version"])
        normalized = str(parsed_version)
        if release["normalized_version"] != normalized or parsed_version in seen:
            raise ContractError("provider release normalization differs")
        seen.add(parsed_version)
        order = (_version(normalized), release["raw_version"])
        if prior is not None and order > prior:
            raise ContractError("provider releases are not descending")
        prior = order
        if type(release["files"]) is not list:
            raise ContractError("provider files differ")
        projected = []
        identities: set[tuple[str, str, str]] = set()
        for item in release["files"]:
            validate_provider_file_record(item)
            projected.append(dict(item))
            identity = (item["filename"], item["URL"], item["sha256"])
            if identity in identities or any(prior[0] == item["filename"] for prior in identities):
                raise ContractError("duplicate provider file")
            identities.add(identity)
        if projected != sorted(projected, key=lambda item: (item["filename"], item["sha256"])):
            raise ContractError("provider files are not ordered")
    if raw_body is not None:
        request = sidecar["request"]
        validate_request_record(request, raw_body, expected_url=f"https://pypi.org/pypi/{name}/json", kind="json")
        rebuilt = normalize_provider_response(raw_body, request, requested_name=name)
        if rebuilt != sidecar:
            raise ContractError("provider sidecar projection differs")


def _canonical_ip(value: Any) -> str:
    value = _ascii(value, "IP address")
    try:
        address = ipaddress.ip_address(value)
    except ValueError as exc:
        raise ContractError("invalid IP address") from exc
    if str(address) != value or not address.is_global:
        raise ContractError("IP address is not canonical globally routable")
    return value


def _nonce(value: Any) -> str:
    value = _ascii(value, "request nonce")
    if "=" in value or re.fullmatch(r"[A-Za-z0-9_-]{43}", value) is None:
        raise ContractError("request nonce encoding differs")
    try:
        decoded = base64.urlsafe_b64decode(value + "=")
    except Exception as exc:
        raise ContractError("request nonce encoding differs") from exc
    if len(decoded) != 32:
        raise ContractError("request nonce length differs")
    return value


def broker_record_hash(record: Mapping[str, Any]) -> str:
    material = dict(record)
    material["record_sha256"] = ZERO_HASH
    return sha256_bytes(canonical_bytes(material))


def validate_broker_record(
    record: Mapping[str, Any], request: Mapping[str, Any], *, now_monotonic_ns: int,
    max_duration_ns: int,
) -> str | None:
    _exact(request, BROKER_REQUEST_KEYS, "broker request")
    _exact(record, BROKER_RECORD_KEYS, "broker record")
    request_sequence = _integer(request["sequence"], "broker request sequence", minimum=1)
    if record["schema_version"] != "1.0" or record["artifact"] != "fund_wheel_inventory_DNS_broker_record":
        raise ContractError("broker record identity differs")
    for key in ("run_id", "sequence", "request_nonce", "hostname"):
        if record[key] != request[key]:
            raise ContractError("broker echo differs")
    _ascii(record["run_id"], "run id"); _nonce(record["request_nonce"])
    sequence = _integer(record["sequence"], "broker sequence", minimum=1)
    if sequence != request_sequence:
        raise ContractError("broker sequence differs")
    if record["hostname"] not in ALLOWED_HOSTS:
        raise ContractError("broker hostname differs")
    created = _integer(record["created_monotonic_ns"], "broker created time")
    expires = _integer(record["expires_monotonic_ns"], "broker expiry")
    now = _integer(now_monotonic_ns, "child receive time")
    duration = _integer(max_duration_ns, "broker duration", minimum=1)
    if not created <= now < expires or expires - created > duration:
        raise ContractError("broker monotonic expiry differs")
    addresses = record["addresses"]
    if type(addresses) is not list or addresses != sorted(set(addresses)):
        raise ContractError("broker addresses are not sorted unique")
    for address in addresses:
        _canonical_ip(address)
    failure = record["failure"]
    if failure not in BROKER_FAILURES:
        raise ContractError("broker failure differs")
    selected = record["selected_address"]
    if (failure is None) != (type(selected) is str) or (failure is None and selected not in addresses) or (failure is not None and selected is not None):
        raise ContractError("broker selected address relation differs")
    if failure is None and not addresses:
        raise ContractError("successful broker record has no addresses")
    if _hash(record["record_sha256"], "broker record") != broker_record_hash(record):
        raise ContractError("broker record hash differs")
    return selected


@dataclass
class BrokerProtocol:
    run_id: str
    parent_pid: int
    max_duration_ns: int
    next_sequence: int = 1
    used_nonces: set[str] = field(default_factory=set)
    pending: dict[str, Any] | None = None
    selected_address: str | None = None
    egress_active: bool = False
    closed: bool = False

    def request(self, request: Mapping[str, Any]) -> None:
        if self.closed or self.pending is not None or self.egress_active:
            raise ContractError("broker request state differs")
        _exact(request, BROKER_REQUEST_KEYS, "broker request")
        _integer(self.parent_pid, "broker parent PID", minimum=1)
        _integer(self.max_duration_ns, "broker duration", minimum=1)
        _integer(self.next_sequence, "broker next sequence", minimum=1)
        sequence = _integer(request["sequence"], "broker request sequence", minimum=1)
        if request["run_id"] != self.run_id or sequence != self.next_sequence or request["hostname"] not in ALLOWED_HOSTS:
            raise ContractError("broker request binding differs")
        nonce = _nonce(request["request_nonce"])
        if nonce in self.used_nonces:
            raise ContractError("broker nonce replay")
        self.used_nonces.add(nonce); self.pending = dict(request)

    def response(self, record: Mapping[str, Any], *, now_monotonic_ns: int, peer_pid: int, peer_credentials_ok: bool) -> str | None:
        peer_pid = _integer(peer_pid, "broker peer PID", minimum=1)
        if self.pending is None or self.closed or peer_pid != self.parent_pid or peer_credentials_ok is not True:
            raise ContractError("broker channel identity differs")
        selected = validate_broker_record(record, self.pending, now_monotonic_ns=now_monotonic_ns, max_duration_ns=self.max_duration_ns)
        self.pending = None; self.selected_address = selected; self.next_sequence += 1
        return selected

    def enable_egress(self, address: str, *, port: int = 443) -> None:
        if self.closed or self.pending is not None or self.egress_active or address != self.selected_address or type(port) is not int or port != 443:
            raise ContractError("egress rule differs")
        self.egress_active = True

    def revoke_egress(self) -> None:
        if not self.egress_active:
            raise ContractError("egress rule was not active")
        self.egress_active = False; self.selected_address = None

    def close(self, request: Mapping[str, Any]) -> None:
        if self.closed or self.pending is not None or self.egress_active:
            raise ContractError("broker close state differs")
        _exact(request, BROKER_REQUEST_KEYS, "broker close request")
        _integer(request["sequence"], "broker close sequence", minimum=1)
        if request != {"run_id": self.run_id, "sequence": self.next_sequence, "request_nonce": "CLOSE", "hostname": "CLOSE"}:
            raise ContractError("broker close request differs")
        self.closed = True


@dataclass
class RequestProtocol:
    """Pure state machine for one injected HTTPS response at a time."""

    whole_deadline_ns: int
    per_request_limit_ns: int
    pending: tuple[str, str, int] | None = None
    completed: int = 0
    terminal: bool = False

    def begin(self, *, url: str, kind: str, now_monotonic_ns: int) -> None:
        now = _integer(now_monotonic_ns, "request start time")
        _integer(self.whole_deadline_ns, "whole deadline", minimum=1)
        _integer(self.per_request_limit_ns, "per-request limit", minimum=1)
        if self.terminal or self.pending is not None or now >= self.whole_deadline_ns or kind not in {"json", "wheel"}:
            raise ContractError("request start state differs")
        self.pending = (_https_url(url), kind, now)

    def response(
        self, *, status: int, headers: Sequence[tuple[str, str]], body: bytes,
        retrieved_at: str, now_monotonic_ns: int,
    ) -> dict[str, Any]:
        if self.pending is None or self.terminal:
            raise ContractError("request response state differs")
        url, kind, started = self.pending
        now = _integer(now_monotonic_ns, "request completion time")
        if now < started or now >= self.whole_deadline_ns or now - started > self.per_request_limit_ns:
            self.terminal = True
            raise ContractError("request deadline exceeded")
        try:
            record = request_record_from_headers(
                url=url, status=status, headers=headers, body=body,
                retrieved_at=retrieved_at, kind=kind,
            )
        except ContractError:
            self.terminal = True
            raise
        self.pending = None; self.completed += 1
        return record

    def close(self) -> None:
        if self.terminal or self.pending is not None:
            raise ContractError("request close state differs")
        self.terminal = True


def _safe_member_name(name: str) -> str:
    _ascii(name, "wheel member path")
    if "\\" in name or "\x00" in name or name.startswith("/") or name.endswith("/") or posixpath.normpath(name) != name:
        raise ContractError("unsafe wheel member path")
    parts = name.split("/")
    if any(part in {"", ".", ".."} for part in parts):
        raise ContractError("unsafe wheel member path")
    return name


def _record_digest(raw: bytes) -> str:
    return "sha256=" + base64.urlsafe_b64encode(hashlib.sha256(raw).digest()).decode().rstrip("=")


def inspect_wheel(
    filename: str, wheel_bytes: bytes, *, expected_name: str, expected_version: str,
    ordered_tags: Sequence[str], member_limit: int = 4096,
    member_bytes_limit: int = 50_000_000, aggregate_limit: int = 250_000_000,
    ratio_each: int = 200, ratio_aggregate: int = 100,
) -> dict[str, Any]:
    if type(wheel_bytes) is not bytes or len(wheel_bytes) > 100_000_000:
        raise LimitError("wheel byte limit exceeded")
    try:
        parsed_name, parsed_version, _, parsed_tags = parse_wheel_filename(filename)
    except InvalidWheelFilename as exc:
        raise ContractError("invalid wheel filename") from exc
    normalized_name = normalize_project_name(expected_name)
    normalized_version = str(_version(expected_version))
    if canonicalize_name(parsed_name) != normalized_name or str(parsed_version) != normalized_version:
        raise ContractError("wheel filename identity differs")
    tag_strings = {str(tag) for tag in parsed_tags}
    ranks = [index for index, tag in enumerate(ordered_tags) if tag in tag_strings]
    if not ranks:
        raise WheelCompatibilityError("wheel has no compatible target tag")
    try:
        archive = zipfile.ZipFile(io.BytesIO(wheel_bytes), "r")
    except (zipfile.BadZipFile, OSError) as exc:
        raise ContractError("invalid wheel ZIP") from exc
    infos = archive.infolist()
    if len(infos) > member_limit:
        raise LimitError("wheel member count exceeded")
    names: set[str] = set(); folded: set[str] = set(); total = compressed = 0
    supported = {zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED}
    raw_stream = io.BytesIO(wheel_bytes)
    members: dict[str, bytes] = {}
    for info in infos:
        name = _safe_member_name(info.filename)
        if name in names or name.casefold() in folded:
            raise ContractError("wheel member alias or duplicate")
        names.add(name); folded.add(name.casefold())
        mode = (info.external_attr >> 16) & 0o170000
        if mode not in {0, 0o100000} or info.flag_bits & 0x9 or info.compress_type not in supported:
            raise ContractError("wheel member type, encryption, descriptor, or compression differs")
        if info.file_size > member_bytes_limit:
            raise LimitError("wheel member byte limit exceeded")
        if info.file_size and (info.compress_size == 0 or info.file_size > info.compress_size * ratio_each):
            raise LimitError("wheel member compression ratio exceeded")
        total += info.file_size; compressed += info.compress_size
        if total > aggregate_limit or (total and (compressed == 0 or total > compressed * ratio_aggregate)):
            raise LimitError("wheel aggregate limit exceeded")
        raw_stream.seek(info.header_offset)
        header = raw_stream.read(30)
        if len(header) != 30:
            raise ContractError("wheel local header truncated")
        signature, _, flags, compression, _, _, crc, compressed_size, file_size, name_len, extra_len = struct.unpack("<IHHHHHIIIHH", header)
        local_name = raw_stream.read(name_len)
        local_extra = raw_stream.read(extra_len)
        if signature != 0x04034B50 or local_name != name.encode("ascii") or local_extra != info.extra or flags != info.flag_bits or compression != info.compress_type or crc != info.CRC or compressed_size != info.compress_size or file_size != info.file_size:
            raise ContractError("wheel central/local header mismatch")
        try:
            members[name] = archive.read(info)
        except (zipfile.BadZipFile, RuntimeError) as exc:
            raise ContractError("wheel member CRC differs") from exc
    archive.close()
    dist_prefix = f"{normalized_name.replace('-', '_')}-{normalized_version}.dist-info/"
    metadata_paths = [name for name in names if name.endswith(".dist-info/METADATA")]
    wheel_paths = [name for name in names if name.endswith(".dist-info/WHEEL")]
    record_paths = [name for name in names if name.endswith(".dist-info/RECORD")]
    expected_paths = [dist_prefix + suffix for suffix in ("METADATA", "WHEEL", "RECORD")]
    if metadata_paths != [expected_paths[0]] or wheel_paths != [expected_paths[1]] or record_paths != [expected_paths[2]]:
        raise ContractError("wheel dist-info identity differs")
    try:
        metadata = BytesParser(policy=compat32).parsebytes(members[expected_paths[0]])
    except Exception as exc:
        raise ContractError("wheel METADATA parser defect") from exc
    if metadata.defects or len(metadata.get_all("Metadata-Version", [])) != 1 or metadata["Metadata-Version"] not in {"1.2", "2.0", "2.1", "2.2", "2.3", "2.4"} or len(metadata.get_all("Name", [])) != 1 or len(metadata.get_all("Version", [])) != 1 or len(metadata.get_all("Requires-Python", [])) > 1:
        raise ContractError("wheel METADATA schema differs")
    if normalize_project_name(metadata.get("Name")) != normalized_name or str(_version(metadata.get("Version"))) != normalized_version:
        raise ContractError("wheel METADATA identity differs")
    requires_python_headers = metadata.get_all("Requires-Python", [])
    if requires_python_headers:
        requires_python = requires_python_headers[0]
        if type(requires_python) is not str or not requires_python or requires_python != requires_python.strip() or not requires_python.isascii():
            raise ContractError("wheel METADATA Requires-Python is not normalized")
        try:
            SpecifierSet(requires_python)
        except InvalidSpecifier as exc:
            raise ContractError("wheel METADATA Requires-Python differs") from exc
    for requirement_text in metadata.get_all("Requires-Dist", []):
        if type(requirement_text) is not str or not requirement_text.isascii():
            raise ContractError("wheel METADATA Requires-Dist differs")
        try:
            Requirement(requirement_text)
        except InvalidRequirement as exc:
            raise ContractError("wheel METADATA Requires-Dist differs") from exc
    try:
        wheel_message = BytesParser(policy=compat32).parsebytes(members[expected_paths[1]])
    except Exception as exc:
        raise ContractError("wheel WHEEL parser defect") from exc
    if wheel_message.defects or len(wheel_message.get_all("Wheel-Version", [])) != 1 or wheel_message["Wheel-Version"] != "1.0":
        raise ContractError("wheel WHEEL schema differs")
    declared_tags = wheel_message.get_all("Tag", [])
    if not declared_tags or len(declared_tags) != len(set(declared_tags)) or set(declared_tags) != tag_strings:
        raise ContractError("wheel WHEEL tags differ")
    try:
        record_text = members[expected_paths[2]].decode("utf-8")
        rows = list(csv.reader(io.StringIO(record_text, newline=""), strict=True))
    except (UnicodeDecodeError, csv.Error) as exc:
        raise ContractError("wheel RECORD parser defect") from exc
    if any(len(row) != 3 for row in rows):
        raise ContractError("wheel RECORD shape differs")
    record_map: dict[str, tuple[str, str]] = {}
    for path, digest, size in rows:
        path = _safe_member_name(path)
        if path in record_map:
            raise ContractError("wheel RECORD duplicate")
        record_map[path] = (digest, size)
    if set(record_map) != names:
        raise ContractError("wheel RECORD closure differs")
    for path, raw in members.items():
        digest, size = record_map[path]
        if path == expected_paths[2]:
            if digest or size:
                raise ContractError("wheel RECORD self relation differs")
        elif digest != _record_digest(raw) or size != str(len(raw)):
            raise ContractError("wheel RECORD hash or size differs")
    requirements = metadata.get_all("Requires-Dist", [])
    return {
        "normalized_name": normalized_name, "version": normalized_version,
        "filename": filename, "sha256": sha256_bytes(wheel_bytes), "size": len(wheel_bytes),
        "selected_tag": ordered_tags[min(ranks)], "requires_python": metadata.get("Requires-Python"),
        "requires_dist": requirements, "member_count": len(infos),
        "uncompressed_bytes": total,
    }


def validate_downloaded_wheel(
    file_record: Mapping[str, Any], request: Mapping[str, Any], wheel_bytes: bytes,
) -> None:
    """Bind an injected wheel response to its exact provider-sidecar file record."""
    validate_provider_file_record(file_record)
    if file_record["packagetype"] != "bdist_wheel" or file_record["yanked"] is not False:
        raise ContractError("downloaded artifact is not an eligible wheel")
    validate_request_record(request, wheel_bytes, expected_url=file_record["URL"], kind="wheel")
    if request["URL"] != file_record["URL"] or len(wheel_bytes) != file_record["size"] or sha256_bytes(wheel_bytes) != file_record["sha256"] or request["raw_sha256"] != file_record["sha256"]:
        raise ContractError("downloaded wheel provider provenance differs")


def validate_wheel_acquisition(
    sidecar: Mapping[str, Any], *, version: str, filename: str,
    request: Mapping[str, Any], wheel_bytes: bytes,
) -> Mapping[str, Any]:
    """Require the downloaded wheel to be one exact archived release record."""
    validate_provider_sidecar(sidecar)
    matches = [
        item
        for release in sidecar["releases"]
        if release["normalized_version"] == str(_version(version))
        for item in release["files"]
        if item["filename"] == filename
    ]
    if len(matches) != 1:
        raise ContractError("wheel download is absent or ambiguous in provider archive")
    validate_downloaded_wheel(matches[0], request, wheel_bytes)
    return matches[0]


def validate_peer_address(selected_address: str, peer_address: str) -> None:
    if _canonical_ip(selected_address) != _canonical_ip(peer_address):
        raise ContractError("TLS peer address differs from broker selection")


def _marker_environment(target: Mapping[str, str]) -> dict[str, str]:
    required = {
        "implementation_name", "implementation_version", "os_name", "platform_machine",
        "platform_release", "platform_system", "platform_version",
        "platform_python_implementation", "python_full_version", "python_version",
        "sys_platform",
    }
    if type(target) is not dict or set(target) != required:
        raise ContractError("target marker environment differs")
    environment = {key: _ascii(value, f"target {key}", nonblank=key not in {"platform_release", "platform_version"}) for key, value in target.items()}
    environment["extra"] = ""
    return environment


def _active_requirement(text: str, environment: Mapping[str, str]) -> Requirement | None:
    try:
        requirement = Requirement(text)
    except InvalidRequirement as exc:
        raise ContractError("invalid wheel requirement") from exc
    if requirement.url is not None or requirement.extras:
        raise ContractError("URLs and extras are prohibited")
    if requirement.marker is not None and not requirement.marker.evaluate(environment):
        return None
    return requirement


@dataclass(frozen=True)
class _Candidate:
    name: str
    version: str
    file: Mapping[str, Any]
    inspection: Mapping[str, Any]


def deterministic_resolve(
    direct_pins: Mapping[str, str], provider_sidecars: Mapping[str, Mapping[str, Any]],
    wheel_bytes_by_filename: Mapping[str, bytes], *, ordered_tags: Sequence[str],
    target_environment: Mapping[str, str], candidate_limit: int = 256,
    state_limit: int = 100_000, edge_limit: int = 1024, distribution_limit: int = 128,
) -> list[dict[str, Any]]:
    """Resolve exact pins and transitive wheel metadata with deterministic DFS."""
    if not direct_pins or type(direct_pins) is not dict:
        raise ContractError("direct pins differ")
    tags = list(ordered_tags)
    if not tags or len(tags) != len(set(tags)) or any(type(tag) is not str for tag in tags):
        raise ContractError("ordered target tags differ")
    environment = _marker_environment(target_environment)
    if sum(len(raw) for raw in wheel_bytes_by_filename.values()) > 1_000_000_000:
        raise LimitError("total wheel byte limit exceeded")
    sidecars: dict[str, Mapping[str, Any]] = {}
    for raw_name, sidecar in provider_sidecars.items():
        name = normalize_project_name(raw_name)
        if name in sidecars:
            raise ContractError("provider normalization collision")
        validate_provider_sidecar(sidecar)
        if sidecar["normalized_name"] != name:
            raise ContractError("provider sidecar map binding differs")
        sidecars[name] = sidecar
    constraints: dict[str, list[SpecifierSet]] = {}
    direct_prerelease: set[str] = set()
    for raw_name, raw_version in direct_pins.items():
        name = normalize_project_name(raw_name)
        if name in constraints:
            raise ContractError("duplicate direct normalized name")
        version = _version(raw_version, "direct pin")
        if str(version) != raw_version:
            raise ContractError("direct pin must be canonical exact version")
        constraints[name] = [SpecifierSet(f"=={version}")]
        if version.is_prerelease:
            direct_prerelease.add(name)
    states = 0

    def candidates(name: str, specs: list[SpecifierSet]) -> list[_Candidate]:
        if name not in sidecars:
            return []
        result: list[_Candidate] = []
        for release in sidecars[name]["releases"]:
            version = _version(release["normalized_version"])
            if version.is_prerelease and name not in direct_prerelease:
                continue
            if any(not spec.contains(version, prereleases=True) for spec in specs):
                continue
            compatible: list[tuple[int, str, Mapping[str, Any], Mapping[str, Any]]] = []
            for file_record in release["files"]:
                if file_record["packagetype"] != "bdist_wheel" or file_record["yanked"] is True:
                    continue
                requires_python = file_record["requires_python"]
                if requires_python is not None and not SpecifierSet(requires_python).contains(environment["python_full_version"], prereleases=True):
                    continue
                filename = file_record["filename"]
                raw = wheel_bytes_by_filename.get(filename)
                if raw is None:
                    continue
                if len(raw) != file_record["size"] or sha256_bytes(raw) != file_record["sha256"]:
                    raise ContractError("wheel bytes differ from provider provenance")
                try:
                    inspected = inspect_wheel(filename, raw, expected_name=name, expected_version=str(version), ordered_tags=tags)
                except WheelCompatibilityError:
                    continue
                metadata_python = inspected["requires_python"]
                if metadata_python is not None:
                    metadata_python = metadata_python.strip()
                    try:
                        SpecifierSet(metadata_python)
                    except InvalidSpecifier as exc:
                        raise ContractError("wheel METADATA Requires-Python differs") from exc
                if metadata_python != requires_python:
                    raise ContractError("provider and wheel Requires-Python differ")
                rank = tags.index(inspected["selected_tag"])
                compatible.append((rank, filename, file_record, inspected))
            if compatible:
                compatible.sort(key=lambda item: (item[0], item[1]))
                best_rank = compatible[0][0]
                best = [item for item in compatible if item[0] == best_rank]
                if len({(item[2]["sha256"], item[2]["URL"]) for item in best}) != 1:
                    raise ResolutionError("ambiguous wheels at equal tag rank")
                _, _, file_record, inspected = best[0]
                result.append(_Candidate(name, str(version), file_record, inspected))
            if len(result) > candidate_limit:
                raise LimitError("candidate version limit exceeded")
        return result

    def search(selected: dict[str, _Candidate], current: dict[str, list[SpecifierSet]], edges: int) -> dict[str, _Candidate] | None:
        nonlocal states
        states += 1
        if states > state_limit:
            raise LimitError("resolver state limit exceeded")
        if len(current) > distribution_limit or edges > edge_limit:
            raise LimitError("resolver closure limit exceeded")
        for name, candidate in selected.items():
            if any(not spec.contains(candidate.version, prereleases=True) for spec in current.get(name, [])):
                return None
        unresolved = sorted(set(current) - set(selected))
        if not unresolved:
            return selected
        name = unresolved[0]
        for candidate in candidates(name, current[name]):
            next_selected = dict(selected); next_selected[name] = candidate
            next_constraints = {key: list(value) for key, value in current.items()}
            next_edges = edges
            try:
                for text in candidate.inspection["requires_dist"]:
                    requirement = _active_requirement(text, environment)
                    if requirement is None:
                        continue
                    dependency = normalize_project_name(requirement.name)
                    next_constraints.setdefault(dependency, []).append(requirement.specifier)
                    next_edges += 1
                solved = search(next_selected, next_constraints, next_edges)
            except ResolutionError:
                solved = None
            if solved is not None:
                return solved
        return None

    solved = search({}, constraints, 0)
    if solved is None:
        raise ResolutionError("dependency resolution exhausted")
    records: list[dict[str, Any]] = []
    for name in sorted(solved):
        candidate = solved[name]
        active = []
        for text in candidate.inspection["requires_dist"]:
            requirement = _active_requirement(text, environment)
            if requirement is not None:
                active.append(str(requirement))
        records.append({
            "normalized_name": name, "version": candidate.version,
            "active_requirements": sorted(active),
            "selected_wheel_filename": candidate.file["filename"],
            "selected_wheel_sha256": candidate.file["sha256"],
            "selected_wheel_size": candidate.file["size"],
            "selected_tag": candidate.inspection["selected_tag"],
            "provider_record_sha256": sha256_bytes(canonical_bytes(sidecars[name])),
        })
    return records


def validate_bindings(bindings: Mapping[str, Any]) -> None:
    _exact(bindings, BINDING_KEYS, "result bindings")
    for key, value in bindings.items():
        _hash(value, key)
    if bindings["design_sha256"] != DESIGN_SHA256 or bindings["design_review_sha256"] != DESIGN_REVIEW_SHA256 or bindings["owner_construction_acceptance_sha256"] != OWNER_CONSTRUCTION_ACCEPTANCE_SHA256:
        raise ContractError("result governance binding differs")


def validate_resolution_evidence(
    evidence: Mapping[str, Any], *, manifest: Mapping[str, Any],
    ordered_tags: Sequence[str],
) -> tuple[dict[str, str], dict[str, str]]:
    _exact(evidence, RESOLUTION_EVIDENCE_KEYS, "resolution evidence")
    resolution_raw = evidence["resolution_inputs_bytes"]
    if type(resolution_raw) is not bytes:
        raise ContractError("resolution input bytes differ")
    resolution = canonical_object(resolution_raw)
    _exact(resolution, RESOLUTION_INPUT_KEYS, "resolution inputs")
    if (
        resolution["schema_version"] != "1.0"
        or resolution["artifact"] != "fund_authenticated_wheel_inventory_resolution_inputs"
        or resolution["owner_profile_id"] != OWNER_PROFILE_ID
        or resolution["run_id"] != manifest["run_id"]
        or sha256_bytes(resolution_raw) != manifest["bindings"]["resolution_inputs_sha256"]
    ):
        raise ContractError("resolution input identity or result binding differs")
    proposal_raw = evidence["run_proposal_bytes"]
    proposal = canonical_object(proposal_raw) if type(proposal_raw) is bytes else None
    if proposal is None:
        raise ContractError("run proposal bytes differ")
    _exact(proposal, RUN_PROPOSAL_KEYS, "run proposal")
    proposal_bindings = proposal["bindings"]
    _exact(proposal_bindings, RUN_BINDING_KEYS, "run proposal bindings")
    if any(_hash(value, key) != manifest["bindings"][key] for key, value in proposal_bindings.items()):
        raise ContractError("run proposal/result bindings differ")
    if (
        proposal["schema_version"] != "1.0"
        or proposal["artifact"] != "fund_authenticated_wheel_inventory_acquisition_run_proposal"
        or proposal["owner_profile_id"] != OWNER_PROFILE_ID
        or proposal["run_id"] != resolution["run_id"]
        or sha256_bytes(proposal_raw) != manifest["bindings"]["run_proposal_sha256"]
        or proposal_bindings["resolution_inputs_sha256"] != sha256_bytes(resolution_raw)
        or sha256_bytes(proposal_raw) == sha256_bytes(resolution_raw)
    ):
        raise ContractError("run proposal/resolution input relation differs")
    acceptance_raw = evidence["owner_run_acceptance_bytes"]
    acceptance = canonical_object(acceptance_raw) if type(acceptance_raw) is bytes else None
    if acceptance is None:
        raise ContractError("owner run acceptance bytes differ")
    _exact(acceptance, RUN_ACCEPTANCE_KEYS, "owner run acceptance")
    if (
        acceptance["schema_version"] != "1.0"
        or acceptance["artifact"] != "fund_authenticated_wheel_inventory_acquisition_owner_run_acceptance"
        or acceptance["owner_profile_id"] != OWNER_PROFILE_ID
        or acceptance["run_id"] != proposal["run_id"]
        or acceptance["accepted_run_proposal_sha256"] != sha256_bytes(proposal_raw)
        or acceptance["authorization"] != proposal["authorization"]
        or sha256_bytes(acceptance_raw) != manifest["bindings"]["owner_run_acceptance_sha256"]
    ):
        raise ContractError("owner run acceptance relation differs")
    authorization = proposal["authorization"]
    if type(authorization) is not dict or set(authorization) != AUTHORITY_KEYS or authorization.get("one_bounded_PyPI_acquisition") is not True or any(
        type(value) is not bool or (key != "one_bounded_PyPI_acquisition" and value is not False)
        for key, value in authorization.items()
    ):
        raise ContractError("run authorization differs")
    dependency_contract = evidence["dependency_contract"]
    if type(dependency_contract) is not dict or sha256_bytes(canonical_bytes(dependency_contract)) != manifest["bindings"]["dependency_contract_sha256"]:
        raise ContractError("resolution dependency contract binding differs")
    lock_raw = evidence["requirements_lock_bytes"]
    if type(lock_raw) is not bytes or sha256_bytes(lock_raw) != _hash(resolution["requirements_lock_sha256"], "requirements lock"):
        raise ContractError("resolution requirements lock binding differs")
    lock = canonical_object(lock_raw)
    _exact(lock, DIRECT_PIN_LOCK_KEYS, "resolution requirements lock")
    if lock["schema_version"] != "1.0" or lock["artifact"] != "fund_authenticated_wheel_inventory_requirements_lock":
        raise ContractError("resolution requirements lock identity differs")
    contract_lock = dependency_contract.get("requirements_lock")
    if type(contract_lock) is not dict:
        raise ContractError("dependency requirements lock differs")
    _exact(contract_lock, {"path", "sha256", "direct_roots", "distributions"}, "dependency requirements lock")
    if (
        contract_lock["sha256"] != sha256_bytes(lock_raw)
        or contract_lock["direct_roots"] != lock["direct_roots"]
        or contract_lock["distributions"] != lock["distributions"]
    ):
        raise ContractError("dependency/resolution requirements lock differs")
    roots = resolution["direct_requirements"]
    if type(roots) is not list or not roots or roots != sorted(set(roots)) or roots != lock["direct_roots"] or roots != contract_lock["direct_roots"]:
        raise ContractError("resolution direct root closure differs")
    distributions = lock["distributions"]
    if type(distributions) is not dict or list(distributions) != sorted(distributions):
        raise ContractError("requirements lock distributions differ")
    for name, record in distributions.items():
        if normalize_project_name(name) != name or type(record) is not dict:
            raise ContractError("requirements lock distribution differs")
        _exact(record, {"version", "selected_wheel_filename", "selected_wheel_sha256"}, "requirements lock distribution")
        version = str(_version(record["version"], "locked distribution version"))
        if version != record["version"]:
            raise ContractError("requirements lock distribution version is not canonical")
        _ascii(record["selected_wheel_filename"], "locked wheel filename")
        _hash(record["selected_wheel_sha256"], "locked wheel")
    normalized_pins: dict[str, str] = {}
    for root in roots:
        if type(root) is not str or root.count("==") != 1 or root != root.strip() or not root.isascii():
            raise ContractError("resolution direct root syntax differs")
        raw_name, raw_version = root.split("==")
        name = normalize_project_name(raw_name)
        version = str(_version(raw_version, "direct root version"))
        if name != raw_name or version != raw_version or name in normalized_pins or root != f"{name}=={version}":
            raise ContractError("resolution direct root is not canonical exact pin")
        record = distributions.get(name)
        if type(record) is not dict or record.get("version") != version:
            raise ContractError("resolution direct root/distribution bijection differs")
        normalized_pins[name] = version
    if len(normalized_pins) != len(roots):
        raise ContractError("resolution direct root bijection differs")
    target = resolution["target_environment"]
    normalized_target = _marker_environment(target)
    normalized_target.pop("extra")
    if resolution["ordered_tags"] != list(ordered_tags) or resolution["ordered_tags_sha256"] != sha256_bytes(canonical_bytes(list(ordered_tags))):
        raise ContractError("resolution ordered tags binding differs")
    runtime = manifest["target_runtime"]
    if (
        normalized_target["implementation_name"] != "cpython"
        or normalized_target["python_full_version"] != runtime["python_version"]
        or normalized_target["platform_system"] != runtime["platform_system"]
        or normalized_target["platform_machine"] != runtime["platform_machine"]
    ):
        raise ContractError("resolution target runtime relation differs")
    return normalized_pins, normalized_target


def authority(*, completed: bool) -> dict[str, bool]:
    result = {key: False for key in AUTHORITY_KEYS}
    result["acquisition_completed"] = completed
    return result


def validate_authority(value: Mapping[str, Any], *, completed: bool) -> None:
    _exact(value, AUTHORITY_KEYS, "authority")
    if any(type(item) is not bool for item in value.values()) or dict(value) != authority(completed=completed):
        raise ContractError("authority relation differs")


def validate_file_records(files: Any) -> None:
    if type(files) is not list:
        raise ContractError("file records differ")
    prior = ""; seen: set[str] = set()
    for item in files:
        _exact(item, FILE_KEYS, "file record")
        path = _safe_member_name(item["path"])
        if path == "manifest.json" or path <= prior or path in seen:
            raise ContractError("file record closure/order differs")
        prior = path; seen.add(path)
        _hash(item["sha256"], "file record"); _integer(item["size"], "file size")
        if item["mode"] != "0600":
            raise ContractError("file mode differs")


def validate_manifest(
    manifest: Mapping[str, Any], *, archived_files: Mapping[str, bytes],
    ordered_tags: Sequence[str], resolution_evidence: Mapping[str, Any],
) -> None:
    _exact(manifest, MANIFEST_KEYS, "manifest")
    if (manifest["schema_version"], manifest["artifact"], manifest["as_of_date"], manifest["owner_profile_id"]) != ("1.0", "fund_authenticated_wheel_inventory_manifest", AS_OF_DATE, OWNER_PROFILE_ID):
        raise ContractError("manifest identity differs")
    _ascii(manifest["run_id"], "run id"); validate_bindings(manifest["bindings"])
    _exact(manifest["target_runtime"], TARGET_RUNTIME_KEYS, "target runtime")
    runtime = manifest["target_runtime"]
    if (runtime["python_implementation"], runtime["python_version"], runtime["platform_system"], runtime["platform_machine"]) != ("CPython", "3.13.12", "Darwin", "arm64"):
        raise ContractError("target runtime differs")
    if type(ordered_tags) not in {list, tuple} or not ordered_tags or any(type(tag) is not str for tag in ordered_tags) or len(ordered_tags) != len(set(ordered_tags)):
        raise ContractError("ordered tags evidence differs")
    if _hash(runtime["ordered_tags_sha256"], "ordered tags") != sha256_bytes(canonical_bytes(list(ordered_tags))):
        raise ContractError("ordered tags evidence hash differs")
    direct_pins, target_environment = validate_resolution_evidence(
        resolution_evidence, manifest=manifest, ordered_tags=ordered_tags,
    )
    _exact(manifest["provider"], PROVIDER_KEYS, "provider")
    provider = manifest["provider"]
    if provider["name"] != "Python Package Index" or provider["allowed_hosts"] != list(ALLOWED_HOSTS):
        raise ContractError("provider identity differs")
    _integer(provider["raw_record_count"], "raw record count"); _hash(provider["raw_records_tree_hash"], "raw records tree")
    if type(archived_files) is not dict or any(type(path) is not str or type(raw) is not bytes for path, raw in archived_files.items()):
        raise ContractError("archived file byte map differs")
    distributions = manifest["distributions"]
    if type(distributions) is not list or not distributions:
        raise ContractError("manifest distributions differ")
    prior = ""; distribution_names: set[str] = set(); selected_wheels: set[str] = set()
    selected_sidecars: set[str] = set(); selected_raw_records: set[str] = set()
    provider_sidecars: dict[str, Mapping[str, Any]] = {}
    for item in distributions:
        _exact(item, DIST_KEYS, "distribution record")
        name = normalize_project_name(item["normalized_name"])
        if name != item["normalized_name"] or name <= prior:
            raise ContractError("distribution order differs")
        prior = name; distribution_names.add(name); _version(item["version"])
        if type(item["active_requirements"]) is not list or item["active_requirements"] != sorted(item["active_requirements"]):
            raise ContractError("active requirements differ")
        filename = _ascii(item["selected_wheel_filename"], "wheel filename")
        if "/" in filename or f"wheels/{filename}" in selected_wheels:
            raise ContractError("selected wheel is multiply referenced")
        _hash(item["selected_wheel_sha256"], "wheel"); _integer(item["selected_wheel_size"], "wheel size", minimum=1)
        _ascii(item["selected_tag"], "selected tag"); _hash(item["provider_record_sha256"], "provider record")
        wheel_path = f"wheels/{filename}"
        sidecar_path = f"provider/normalized/{name}.json"
        raw_path = f"provider/raw/{name}.json"
        for path in (wheel_path, sidecar_path, raw_path):
            if path not in archived_files:
                raise ContractError("selected distribution evidence is missing")
        sidecar_raw = archived_files[sidecar_path]
        sidecar = canonical_object(sidecar_raw)
        validate_provider_sidecar(sidecar, raw_body=archived_files[raw_path])
        if sidecar["normalized_name"] != name or sha256_bytes(sidecar_raw) != item["provider_record_sha256"]:
            raise ContractError("selected provider sidecar relation differs")
        releases = [release for release in sidecar["releases"] if release["normalized_version"] == item["version"]]
        provider_files = [record for release in releases for record in release["files"] if record["filename"] == filename]
        if len(releases) != 1 or len(provider_files) != 1:
            raise ContractError("selected provider release relation differs")
        provider_file = provider_files[0]
        wheel_raw = archived_files[wheel_path]
        if (
            provider_file["packagetype"] != "bdist_wheel" or provider_file["yanked"] is not False
            or provider_file["sha256"] != item["selected_wheel_sha256"]
            or provider_file["size"] != item["selected_wheel_size"]
            or sha256_bytes(wheel_raw) != item["selected_wheel_sha256"]
            or len(wheel_raw) != item["selected_wheel_size"]
        ):
            raise ContractError("selected wheel/provider relation differs")
        inspection = inspect_wheel(
            filename, wheel_raw, expected_name=name, expected_version=item["version"],
            ordered_tags=ordered_tags,
        )
        if inspection["selected_tag"] != item["selected_tag"]:
            raise ContractError("selected wheel tag relation differs")
        metadata_python = inspection["requires_python"]
        if metadata_python is not None:
            metadata_python = metadata_python.strip()
        if metadata_python != provider_file["requires_python"]:
            raise ContractError("selected wheel Requires-Python relation differs")
        selected_wheels.add(wheel_path); selected_sidecars.add(sidecar_path); selected_raw_records.add(raw_path)
        provider_sidecars[name] = sidecar
    validate_file_records(manifest["files"])
    file_records = {item["path"]: item for item in manifest["files"]}
    if set(file_records) != set(archived_files):
        raise ContractError("archived file closure differs")
    for path, raw in archived_files.items():
        record = file_records[path]
        if record["sha256"] != sha256_bytes(raw) or record["size"] != len(raw):
            raise ContractError("archived file hash/size relation differs")
    wheel_paths = {path for path in archived_files if path.startswith("wheels/")}
    sidecar_paths = {path for path in archived_files if path.startswith("provider/normalized/")}
    raw_paths = {path for path in archived_files if path.startswith("provider/raw/")}
    if wheel_paths != selected_wheels or sidecar_paths != selected_sidecars or raw_paths != selected_raw_records:
        raise ContractError("archived evidence is missing, extra, or multiply referenced")
    if set(archived_files) != wheel_paths | sidecar_paths | raw_paths:
        raise ContractError("unknown archived evidence path")
    raw_records = [item for item in manifest["files"] if item["path"] in raw_paths]
    if provider["raw_record_count"] != len(raw_records) or provider["raw_records_tree_hash"] != sha256_bytes(canonical_bytes(raw_records)):
        raise ContractError("provider raw record count/tree relation differs")
    resolved = deterministic_resolve(
        direct_pins, provider_sidecars,
        {path.removeprefix("wheels/"): archived_files[path] for path in wheel_paths},
        ordered_tags=ordered_tags, target_environment=target_environment,
    )
    if resolved != distributions or {item["normalized_name"] for item in resolved} != distribution_names:
        raise ContractError("manifest distributions differ from authenticated resolution fixed point")
    expected_tree = sha256_bytes(canonical_bytes(manifest["files"]))
    if _hash(manifest["tree_hash"], "manifest tree") != expected_tree:
        raise ContractError("manifest tree hash differs")
    validate_authority(manifest["authority"], completed=True)


def validate_receipt(
    receipt: Mapping[str, Any], *, manifest_bytes: bytes | None,
    archived_files: Mapping[str, bytes] | None = None,
    ordered_tags: Sequence[str] | None = None,
    resolution_evidence: Mapping[str, Any] | None = None,
) -> None:
    _exact(receipt, RECEIPT_KEYS, "result receipt")
    if (receipt["schema_version"], receipt["artifact"], receipt["as_of_date"], receipt["owner_profile_id"]) != ("1.0", "fund_authenticated_wheel_inventory_acquisition_result", AS_OF_DATE, OWNER_PROFILE_ID):
        raise ContractError("receipt identity differs")
    _ascii(receipt["run_id"], "run id"); validate_bindings(receipt["bindings"])
    for key in ("distribution_count", "wheel_count", "total_bytes"):
        _integer(receipt[key], key)
    status = receipt["terminal_status"]
    if status == "COMPLETED":
        if manifest_bytes is None:
            raise ContractError("completed receipt lacks manifest")
        if archived_files is None or ordered_tags is None or resolution_evidence is None:
            raise ContractError("completed receipt lacks archived evidence")
        manifest = canonical_object(manifest_bytes)
        validate_manifest(
            manifest, archived_files=archived_files, ordered_tags=ordered_tags,
            resolution_evidence=resolution_evidence,
        )
        if receipt["bindings"] != manifest["bindings"] or receipt["run_id"] != manifest["run_id"]:
            raise ContractError("receipt/manifest binding differs")
        if receipt["inventory_manifest_sha256"] != sha256_bytes(manifest_bytes) or receipt["inventory_tree_hash"] != manifest["tree_hash"]:
            raise ContractError("receipt inventory hash differs")
        wheel_files = [item for item in manifest["files"] if item["path"].startswith("wheels/")]
        if (receipt["distribution_count"], receipt["wheel_count"], receipt["total_bytes"]) != (len(manifest["distributions"]), len(wheel_files), sum(item["size"] for item in wheel_files)):
            raise ContractError("receipt counts differ")
        if min(receipt["distribution_count"], receipt["wheel_count"], receipt["total_bytes"]) <= 0 or receipt["failure_class"] is not None:
            raise ContractError("completed receipt relation differs")
        validate_authority(receipt["authority"], completed=True)
    elif status == "FAILED_TERMINAL":
        if manifest_bytes is not None or archived_files is not None or ordered_tags is not None or resolution_evidence is not None or receipt["inventory_manifest_sha256"] is not None or receipt["inventory_tree_hash"] is not None:
            raise ContractError("failed receipt inventory relation differs")
        if any(receipt[key] != 0 for key in ("distribution_count", "wheel_count", "total_bytes")) or receipt["failure_class"] not in FAILURE_CLASSES:
            raise ContractError("failed receipt status relation differs")
        validate_authority(receipt["authority"], completed=False)
    else:
        raise ContractError("receipt terminal status differs")


def _project_module_name(path: str) -> str:
    prefix = "services/api/"
    if not path.startswith(prefix) or not path.endswith(".py"):
        raise ContractError("project Python origin path differs")
    module = path[len(prefix):-3].replace("/", ".")
    return module.removesuffix(".__init__")


def _assignment_names(target: ast.expr) -> set[str]:
    if isinstance(target, ast.Name):
        return {target.id}
    if isinstance(target, ast.Starred):
        return _assignment_names(target.value)
    if isinstance(target, (ast.Tuple, ast.List)):
        names: set[str] = set()
        for item in target.elts:
            names.update(_assignment_names(item))
        return names
    return set()


def _literal_all_value(value: ast.expr | None) -> list[str] | None:
    if not isinstance(value, (ast.List, ast.Tuple)) or not all(
        isinstance(item, ast.Constant) and type(item.value) is str for item in value.elts
    ):
        return None
    values = [item.value for item in value.elts]
    if len(values) != len(set(values)):
        raise ContractError("literal __all__ contains duplicates")
    for name in values:
        _safe_component(name, "literal __all__ name")
    return sorted(values)


def _compound_has_module_binding_mutation(node: ast.stmt) -> bool:
    for child in ast.walk(node):
        if child is node:
            continue
        if isinstance(child, (ast.Assign, ast.AugAssign, ast.Delete, ast.Import, ast.ImportFrom, ast.NamedExpr)):
            return True
        if isinstance(child, ast.AnnAssign) and child.value is not None:
            return True
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            return True
        if isinstance(child, ast.Name) and isinstance(child.ctx, (ast.Store, ast.Del)):
            return True
        if isinstance(child, ast.ExceptHandler) and child.name is not None:
            return True
        if isinstance(child, (ast.MatchAs, ast.MatchStar)) and child.name is not None:
            return True
    return False


def _reject_dynamic_namespace_or_code(node: ast.AST) -> None:
    message = "dynamic namespace or code operation is prohibited"
    prohibited_names = {
        "__import__", "compile", "delattr", "dir", "eval", "exec", "globals",
        "import_module", "importlib", "locals", "setattr", "vars",
    }
    prohibited_attributes = {
        "__builtins__", "__delattr__", "__dict__", "__getattribute__",
        "__setattr__", "compile", "eval", "exec", "import_module", "modules",
    }
    namespace_mutators = {"__delitem__", "clear", "pop", "popitem", "setdefault", "update"}
    parents = {
        child: parent for parent in ast.walk(node) for child in ast.iter_child_nodes(parent)
    }
    sys_aliases = {"sys"}
    for child in ast.walk(node):
        if isinstance(child, ast.Import):
            for alias in child.names:
                bound = alias.asname or alias.name.split(".", 1)[0]
                if alias.name == "sys":
                    sys_aliases.add(bound)
                if alias.name.split(".", 1)[0] in {"builtins", "importlib", "zipimport"}:
                    raise ContractError(message)
        elif isinstance(child, ast.ImportFrom):
            if child.module == "sys" and any(alias.name == "modules" for alias in child.names):
                raise ContractError(message)
            if child.module and child.module.split(".", 1)[0] in {"builtins", "importlib", "zipimport"}:
                raise ContractError(message)

    def is_sys_modules(value: ast.AST) -> bool:
        return (
            isinstance(value, ast.Attribute) and value.attr == "modules"
            and isinstance(value.value, ast.Name) and value.value.id in sys_aliases
        )

    def is_namespace(value: ast.AST) -> bool:
        if isinstance(value, ast.Name):
            return value.id in {"builtins", "__builtins__"}
        if isinstance(value, ast.Call) and isinstance(value.func, ast.Name):
            return value.func.id in {"globals", "locals", "vars"}
        if isinstance(value, ast.Attribute):
            return value.attr in {"__dict__", "__builtins__"} or is_sys_modules(value)
        if isinstance(value, ast.Subscript):
            return is_namespace(value.value)
        return False

    def contains_sensitive_alias(value: ast.AST) -> bool:
        if isinstance(value, ast.Name):
            return value.id in sys_aliases | {"builtins", "__builtins__", "globals", "locals", "vars"}
        if isinstance(value, ast.Attribute):
            return value.attr in {"__dict__", "__builtins__"} or is_sys_modules(value) or contains_sensitive_alias(value.value)
        if isinstance(value, (ast.Tuple, ast.List, ast.Set)):
            return any(contains_sensitive_alias(item) for item in value.elts)
        return False

    for child in ast.walk(node):
        if isinstance(child, ast.Name) and child.id in prohibited_names | {"__builtins__", "builtins"}:
            if child.id in {"getattr", "hasattr"}:
                continue
            raise ContractError(message)
        if isinstance(child, ast.Attribute) and (child.attr in prohibited_attributes or is_sys_modules(child)):
            raise ContractError(message)
        if isinstance(child, ast.Assign) and contains_sensitive_alias(child.value):
            raise ContractError(message)
        if isinstance(child, ast.AnnAssign) and child.value is not None and contains_sensitive_alias(child.value):
            raise ContractError(message)
        if isinstance(child, ast.NamedExpr) and contains_sensitive_alias(child.value):
            raise ContractError(message)
        if not isinstance(child, ast.Call) or not isinstance(child.func, (ast.Name, ast.Attribute)):
            continue
        selector = child.func.id if isinstance(child.func, ast.Name) else child.func.attr
        if selector in {"getattr", "hasattr"}:
            attribute = child.args[1] if len(child.args) >= 2 else None
            static_name = attribute.value if isinstance(attribute, ast.Constant) and type(attribute.value) is str else None
            root = child.args[0] if child.args else None
            if static_name is None or static_name in prohibited_attributes or root is None or is_namespace(root):
                raise ContractError(message)
        if isinstance(child.func, ast.Attribute):
            if child.func.attr in namespace_mutators and is_namespace(child.func.value):
                raise ContractError(message)

    for child in ast.walk(node):
        if not isinstance(child, ast.Name) or child.id not in {"getattr", "hasattr"}:
            continue
        parent = parents.get(child)
        if not isinstance(parent, ast.Call) or parent.func is not child:
            raise ContractError(message)


def _reject_reflection_primitives(node: ast.AST) -> None:
    prohibited = {"getattr", "hasattr", "setattr", "delattr", "attrgetter", "methodcaller"}
    message = (
        "reflection primitive is prohibited in authenticated dependency source; "
        "reflection on authenticated module alias; operator reflection factory reference; "
        "callable capability result; class or instance capability attribute; "
        "lambda capability; compound capability binding mutation"
    )
    for child in ast.walk(node):
        if isinstance(child, ast.ImportFrom) and any(alias.name in prohibited for alias in child.names):
            raise ContractError(message)
        if isinstance(child, ast.Name) and isinstance(child.ctx, ast.Load) and child.id in prohibited:
            raise ContractError(message)
        if isinstance(child, ast.Attribute) and child.attr in prohibited:
            raise ContractError(message)


def _reject_runtime_namespace_introspection(node: ast.AST) -> None:
    builtin_producers = {
        "__builtins__", "breakpoint", "compile", "eval", "exec", "globals", "locals", "vars",
    }
    access_surfaces = {
        "AsyncGeneratorType", "CellType", "CodeType", "CoroutineType", "FrameType",
        "FunctionType", "GeneratorType", "MethodType", "TracebackType", "__base__", "__bases__",
        "__closure__", "__code__", "__delete__", "__func__", "__get__", "__globals__",
        "__mro__", "__objclass__", "__reduce__", "__reduce_ex__", "__self__", "__set__",
        "__subclasses__", "__traceback__", "__breakpointhook__", "__displayhook__",
        "__excepthook__", "__unraisablehook__", "_current_exceptions", "_current_frames",
        "_getframe", "_source_traceback", "addaudithook",
        "ag_await", "ag_code", "ag_frame", "audit", "call_tracing", "cell_contents",
        "cr_await", "cr_code", "cr_frame", "currentframe", "exc_info", "f_builtins",
        "f_globals", "func_globals", "get_asyncgen_hooks", "get_coroutine_origin_tracking_depth",
        "get_objects", "get_referrers", "get_referents", "getcoroutinestate", "getframeinfo",
        "get_stack", "getgeneratorstate", "getouterframes", "getprofile", "gettrace",
        "getweakrefcount", "getweakrefs", "gi_code", "gi_frame", "gr_context", "gr_frame",
        "gr_parent",
        "breakpointhook", "displayhook", "excepthook", "monitoring", "mro",
        "print_stack", "proxy", "ref", "set_asyncgen_hooks", "set_coroutine_origin_tracking_depth", "setprofile",
        "setprofile_all_threads", "settrace", "settrace_all_threads", "stack", "tb_frame",
        "tb_next", "with_traceback", "all_tasks", "current_task", "unraisablehook",
        "walk_stack", "walk_tb", "__callback__", "__weakref__", "__weakrefoffset__",
    }
    prohibited_modules = {
        "_greenlet", "_marshal", "_pickle", "_weakref", "cloudpickle", "copyreg", "dill",
        "gc", "greenlet", "inspect", "marshal", "pickle", "shelve", "traceback", "types",
        "weakref",
    }
    prefixes = ("ag_", "co_", "cr_", "f_", "gi_", "tb_")
    message = (
        "runtime namespace, frame, code, or traceback introspection or object-graph "
        "reconstruction producer is prohibited"
    )

    def prohibited_access(value: str) -> bool:
        return value in access_surfaces or value.startswith(prefixes)

    def static_string(value: ast.AST) -> str | None:
        if isinstance(value, ast.Constant) and type(value.value) is str:
            return value.value
        if isinstance(value, ast.BinOp) and isinstance(value.op, ast.Add):
            left = static_string(value.left); right = static_string(value.right)
            return left + right if left is not None and right is not None else None
        if isinstance(value, ast.JoinedStr):
            parts = [static_string(part) for part in value.values]
            return "".join(parts) if all(part is not None for part in parts) else None
        return None

    for child in ast.walk(node):
        if isinstance(child, ast.Name) and child.id in builtin_producers:
            raise ContractError(message)
        if isinstance(child, ast.Attribute) and prohibited_access(child.attr):
            raise ContractError(message)
        if isinstance(child, ast.Import):
            if any(alias.name.split(".", 1)[0] in prohibited_modules for alias in child.names):
                raise ContractError(message)
        if isinstance(child, ast.ImportFrom):
            if (
                child.module is not None and child.module.split(".", 1)[0] in prohibited_modules
            ) or any(prohibited_access(alias.name) for alias in child.names):
                raise ContractError(message)
        if isinstance(child, ast.Subscript):
            key = static_string(child.slice)
            if key is not None and (key in builtin_producers or prohibited_access(key)):
                raise ContractError(message)
        if (
            isinstance(child, ast.Call) and isinstance(child.func, ast.Attribute)
            and child.func.attr in {"get", "pop", "setdefault"} and child.args
        ):
            key = static_string(child.args[0])
            if key is not None and (key in builtin_producers or prohibited_access(key)):
                raise ContractError(message)


def _module_binding_events(tree: ast.Module) -> tuple[list[tuple[int, int, int, str, str, Any]], bool]:
    events: list[tuple[int, int, int, str, str, Any]] = []
    dynamic = False
    ordinal = 0

    def record(node: ast.AST, action: str, name: str, payload: Any = None) -> None:
        nonlocal ordinal
        _safe_component(name, "module binding name")
        line = node.lineno
        column = node.col_offset
        if type(line) is not int or type(column) is not int or line < 1 or column < 0:
            raise ContractError("module binding event position differs")
        events.append((line, column, ordinal, action, name, payload))
        ordinal += 1

    compound_types = (
        ast.If, ast.For, ast.AsyncFor, ast.While, ast.With, ast.AsyncWith,
        ast.Try, ast.TryStar, ast.Match,
    )
    _reject_reflection_primitives(tree)
    _reject_runtime_namespace_introspection(tree)
    _reject_dynamic_namespace_or_code(tree)
    for node in tree.body:
        for child in ast.walk(node):
            if isinstance(child, ast.NamedExpr):
                names = _assignment_names(child.target)
                if not names:
                    raise ContractError("dynamic named-expression target is prohibited")
                for name in sorted(names):
                    record(child, "UNRESOLVED", name)
                dynamic = True
            if (
                isinstance(child, ast.Call) and isinstance(child.func, ast.Attribute)
                and isinstance(child.func.value, ast.Name) and child.func.value.id == "__all__"
            ):
                record(child, "UNRESOLVED", "__all__")
                dynamic = True
        if isinstance(node, compound_types):
            if _compound_has_module_binding_mutation(node):
                raise ContractError("module-scope compound binding mutation is prohibited")
            continue
        if isinstance(node, ast.TypeAlias):
            if not isinstance(node.name, ast.Name):
                raise ContractError("type alias binding differs")
            record(node, "DEFINE", node.name.id)
            continue
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            record(node, "DEFINE", node.name)
            if node.name in {"__getattr__", "__dir__"}:
                dynamic = True
            continue
        if isinstance(node, ast.Assign):
            names: set[str] = set()
            for target in node.targets:
                target_names = _assignment_names(target)
                if not target_names:
                    raise ContractError("dynamic assignment target is prohibited")
                names.update(target_names)
            literal_all = _literal_all_value(node.value) if "__all__" in names else None
            for name in sorted(names):
                if name == "__all__" and literal_all is None:
                    record(node, "UNRESOLVED", name)
                    dynamic = True
                else:
                    record(node, "DEFINE", name, literal_all if name == "__all__" else None)
            continue
        if isinstance(node, ast.AnnAssign):
            names = _assignment_names(node.target)
            if not names:
                raise ContractError("dynamic annotated assignment target is prohibited")
            if node.value is not None:
                literal_all = _literal_all_value(node.value) if "__all__" in names else None
                for name in sorted(names):
                    if name == "__all__" and literal_all is None:
                        record(node, "UNRESOLVED", name)
                        dynamic = True
                    else:
                        record(node, "DEFINE", name, literal_all if name == "__all__" else None)
            continue
        if isinstance(node, ast.AugAssign):
            names = _assignment_names(node.target)
            if not names:
                raise ContractError("dynamic augmented assignment target is prohibited")
            for name in sorted(names):
                record(node, "UNRESOLVED", name)
            dynamic = True
            continue
        if isinstance(node, ast.Delete):
            for target in node.targets:
                names = _assignment_names(target)
                if not names:
                    raise ContractError("dynamic delete target is prohibited")
                for name in sorted(names):
                    record(node, "DELETE", name)
            continue
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.split(".", 1)[0] in {"builtins", "importlib", "zipimport"}:
                    raise ContractError("dynamic import facility is prohibited")
                record(node, "DEFINE", alias.asname or alias.name.split(".", 1)[0])
            continue
        if isinstance(node, ast.ImportFrom):
            if node.module and node.module.split(".", 1)[0] in {"builtins", "importlib", "zipimport"}:
                raise ContractError("dynamic import facility is prohibited")
            for alias in node.names:
                if alias.name == "*":
                    dynamic = True
                else:
                    record(node, "DEFINE", alias.asname or alias.name)
            continue
    return sorted(events), dynamic


def _binding_value_pairs(target: ast.expr, value: ast.expr) -> list[tuple[str, ast.expr | None]]:
    if isinstance(target, ast.Name):
        return [(target.id, value)]
    if isinstance(target, (ast.Tuple, ast.List)):
        if isinstance(value, (ast.Tuple, ast.List)) and len(target.elts) == len(value.elts):
            pairs: list[tuple[str, ast.expr | None]] = []
            for child_target, child_value in zip(target.elts, value.elts, strict=True):
                pairs.extend(_binding_value_pairs(child_target, child_value))
            return pairs
        return [(name, value) for name in sorted(_assignment_names(target))]
    return []


def _fold_static_annotation_string(value: ast.AST, depth: int = 0) -> str | None:
    if depth > ANNOTATION_STATIC_FOLD_MAX_DEPTH:
        raise ContractError("static annotation string fold depth differs")
    if isinstance(value, ast.Constant) and type(value.value) is str:
        return value.value
    if isinstance(value, ast.BinOp) and isinstance(value.op, ast.Add):
        left = _fold_static_annotation_string(value.left, depth + 1)
        right = _fold_static_annotation_string(value.right, depth + 1)
        if left is not None and right is not None:
            return left + right
        return None
    if isinstance(value, ast.JoinedStr):
        parts = [
            child.value for child in value.values
            if isinstance(child, ast.Constant) and type(child.value) is str
        ]
        if len(parts) == len(value.values):
            return "".join(parts)
    return None


def _definition_time_expressions(
    node: ast.AST, *, literal_resolver: Any = None,
    string_name_resolver: Any = None, include_runtime_expressions: bool = True,
    include_type_expressions: bool = True,
) -> list[ast.AST]:
    expressions: list[ast.AST] = []
    parsed_count = 0
    parsed_utf8_bytes = 0
    parsed_ast_nodes = 0
    active_strings: set[str] = set()
    seen_strings: set[str] = set()

    def contains_string_literal(value: ast.AST) -> bool:
        return any(
            isinstance(child, ast.Constant) and type(child.value) is str
            for child in ast.walk(value)
        )

    def literal_arguments(value: ast.AST) -> list[ast.AST]:
        return list(value.elts) if isinstance(value, ast.Tuple) else [value]

    def is_direct_scalar_literal(value: ast.AST) -> bool:
        return isinstance(value, ast.Constant) and type(value.value) in {
            str, bytes, int, float, complex, bool, type(None), type(Ellipsis),
        }

    def scan_nested_strings(value: ast.AST, depth: int, *, literal_value: bool = False) -> None:
        if isinstance(value, ast.Name) and string_name_resolver is not None:
            resolved_string = string_name_resolver(value)
            if resolved_string is not None:
                parse_annotation_string(resolved_string, value, depth)
                return
        folded = _fold_static_annotation_string(value)
        if folded is not None:
            if not literal_value:
                parse_annotation_string(folded, value, depth)
            return
        if isinstance(value, ast.BinOp) and (
            isinstance(value.op, ast.Add) or contains_string_literal(value)
        ):
            raise ContractError("dynamic annotation string construction is prohibited")
        if isinstance(value, ast.JoinedStr):
            raise ContractError("dynamic annotation joined string is prohibited")
        if isinstance(value, (ast.BoolOp, ast.IfExp)) and contains_string_literal(value):
            raise ContractError("dynamic annotation string construction is prohibited")
        if isinstance(value, ast.Call) and contains_string_literal(value):
            raise ContractError("dynamic annotation string construction is prohibited")
        if (
            isinstance(value, ast.Subscript) and literal_resolver is not None
            and literal_resolver(value.value)
        ):
            scan_nested_strings(value.value, depth, literal_value=False)
            for argument in literal_arguments(value.slice):
                scan_nested_strings(
                    argument, depth,
                    literal_value=is_direct_scalar_literal(argument),
                )
            return
        for child in ast.iter_child_nodes(value):
            scan_nested_strings(child, depth, literal_value=literal_value)

    def parse_annotation_string(raw: str, location: ast.AST, depth: int) -> None:
        nonlocal parsed_count, parsed_utf8_bytes, parsed_ast_nodes
        if depth >= ANNOTATION_STRING_MAX_DEPTH:
            raise ContractError("postponed annotation recursion limit differs")
        try:
            raw_size = len(raw.encode("utf-8", errors="strict"))
        except UnicodeEncodeError as exc:
            raise ContractError("postponed annotation UTF-8 differs") from exc
        parsed_count += 1
        parsed_utf8_bytes += raw_size
        if (
            parsed_count > ANNOTATION_STRING_MAX_COUNT
            or parsed_utf8_bytes > ANNOTATION_STRING_MAX_UTF8_BYTES
        ):
            raise ContractError("postponed annotation text limit differs")
        if raw in active_strings:
            raise ContractError("cyclic postponed annotation string differs")
        simple_forward_reference = re.fullmatch(
            r"[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*", raw,
        ) is not None
        if raw in seen_strings and not simple_forward_reference:
            raise ContractError("repeated ambiguous postponed annotation string differs")
        active_strings.add(raw)
        seen_strings.add(raw)
        try:
            parsed = ast.parse(raw, mode="eval").body
        except (SyntaxError, ValueError, MemoryError, RecursionError) as exc:
            raise ContractError("postponed annotation parser defect") from exc
        nodes = list(ast.walk(parsed))
        parsed_ast_nodes += len(nodes)
        if parsed_ast_nodes > ANNOTATION_STRING_MAX_AST_NODES:
            raise ContractError("postponed annotation AST limit differs")
        for child in nodes:
            ast.copy_location(child, location)
        _reject_reflection_primitives(parsed)
        _reject_dynamic_namespace_or_code(parsed)
        _reject_runtime_namespace_introspection(parsed)
        expressions.append(parsed)
        try:
            scan_nested_strings(parsed, depth + 1)
        finally:
            active_strings.remove(raw)

    def append_annotation(annotation: ast.AST) -> None:
        expressions.append(annotation)
        scan_nested_strings(annotation, 0)

    is_type_alias = isinstance(node, ast.TypeAlias)

    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        if include_runtime_expressions:
            expressions.extend(node.decorator_list)
            expressions.extend(node.args.defaults)
            expressions.extend(value for value in node.args.kw_defaults if value is not None)
        if include_type_expressions and node.returns is not None:
            append_annotation(node.returns)
        arguments = [
            *node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs,
        ]
        if node.args.vararg is not None:
            arguments.append(node.args.vararg)
        if node.args.kwarg is not None:
            arguments.append(node.args.kwarg)
        for argument in arguments:
            if include_type_expressions and argument.annotation is not None:
                append_annotation(argument.annotation)
    elif isinstance(node, ast.Lambda):
        if include_runtime_expressions:
            expressions.extend(node.args.defaults)
            expressions.extend(value for value in node.args.kw_defaults if value is not None)
    elif isinstance(node, ast.ClassDef):
        if include_runtime_expressions:
            expressions.extend(node.decorator_list)
            expressions.extend(node.bases)
            expressions.extend(keyword.value for keyword in node.keywords)
    elif isinstance(node, ast.AnnAssign):
        if include_type_expressions:
            append_annotation(node.annotation)
    elif is_type_alias:
        if include_type_expressions:
            append_annotation(node.value)
    else:
        return expressions

    type_parameters = (
        node.type_params
        if include_type_expressions and isinstance(
            node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.TypeAlias),
        ) else ()
    )
    for parameter in type_parameters:
        for _, value in ast.iter_fields(parameter):
            if isinstance(value, ast.AST):
                append_annotation(value)
            elif isinstance(value, list):
                for item in value:
                    if isinstance(item, ast.AST):
                        append_annotation(item)
    return expressions


def _capability_histories(
    body: Sequence[ast.stmt], *, module: str, is_package: bool,
    initial_safe_names: set[str] | None = None,
    initial_capabilities: Mapping[str, tuple[str, str] | None] | None = None,
) -> dict[str, list[tuple[int, int, int, str, Any]]]:
    histories: dict[str, list[tuple[int, int, int, str, Any]]] = {}
    ordinal = 0

    def record(node: ast.AST | None, name: str, kind: str, payload: Any = None) -> None:
        nonlocal ordinal
        _safe_component(name, "capability binding name")
        line = 0 if node is None else node.lineno
        column = 0 if node is None else node.col_offset
        if type(line) is not int or type(column) is not int or line < 0 or column < 0:
            raise ContractError("capability binding position differs")
        histories.setdefault(name, []).append((line, column, ordinal, kind, payload))
        ordinal += 1

    for name in sorted(initial_safe_names or set()):
        record(None, name, "SAFE")
    for name, value in sorted((initial_capabilities or {}).items()):
        record(None, name, "CAPABILITY" if value is not None else "SAFE", value)
    for node in body:
        if isinstance(node, ast.Import):
            for alias in node.names:
                bound = alias.asname or alias.name.split(".", 1)[0]
                target = alias.name if alias.asname else alias.name.split(".", 1)[0]
                record(node, bound, "MODULE", target)
        elif isinstance(node, ast.ImportFrom):
            if any(alias.name == "*" for alias in node.names):
                continue
            try:
                base = _resolve_relative_base(module, is_package, node.level, node.module) if node.level else (node.module or "")
            except ContractError:
                base = ""
            for alias in node.names:
                record(node, alias.asname or alias.name, "FROM", (base, alias.name))
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                for name, value in _binding_value_pairs(target, node.value):
                    record(node, name, "VALUE" if value is not None else "SAFE", value)
        elif isinstance(node, ast.AnnAssign):
            if node.value is not None:
                for name, value in _binding_value_pairs(node.target, node.value):
                    record(node, name, "VALUE" if value is not None else "SAFE", value)
        elif isinstance(node, ast.NamedExpr):
            for name, value in _binding_value_pairs(node.target, node.value):
                record(node, name, "VALUE" if value is not None else "SAFE", value)
        elif isinstance(node, ast.Delete):
            for target in node.targets:
                for name in sorted(_assignment_names(target)):
                    record(node, name, "DELETE")
        elif isinstance(node, ast.AugAssign):
            for name in sorted(_assignment_names(node.target)):
                record(node, name, "AUGMENT", (node.target, node.value))
        elif isinstance(node, ast.TypeAlias):
            if not isinstance(node.name, ast.Name):
                raise ContractError("type alias capability binding differs")
            record(node, node.name.id, "SAFE")
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            record(node, node.name, "SAFE")
    for history in histories.values():
        history.sort(key=lambda item: item[:3])
    return histories


def _validate_reflection_capability_closure(
    *, source_bytes: Mapping[str, bytes], module_origins: Mapping[str, str],
    sourceless_policy: Mapping[str, frozenset[str]] | None = None,
) -> None:
    _validate_source_closure_limits(source_bytes)
    known = set(module_origins)
    sourceless_policy = sourceless_policy or {}
    sourceless = set(sourceless_policy)
    parsed = {
        module: _parse_source(path, source_bytes[path])
        for module, path in module_origins.items()
    }
    for tree in parsed.values():
        _reject_reflection_primitives(tree)
        _reject_runtime_namespace_introspection(tree)
    packages = {
        module for module, path in module_origins.items() if path.endswith("/__init__.py")
    }
    histories = {
        module: _capability_histories(parsed[module].body, module=module, is_package=module in packages)
        for module in sorted(parsed)
    }
    def event_before(
        history: Sequence[tuple[int, int, int, str, Any]],
        before: tuple[int, int, int] | None,
    ) -> tuple[int, int, int, str, Any] | None:
        selected = None
        for event in history:
            if before is not None and event[:3] >= before:
                break
            selected = event
        return selected

    def module_resolve(
        module: str, name: str, before: tuple[int, int, int] | None = None,
        resolving: frozenset[tuple[str, str, tuple[int, int, int] | None]] = frozenset(),
    ) -> tuple[str, str] | None:
        identity = (module, name, before)
        if identity in resolving:
            raise ContractError("authenticated capability alias cycle differs")
        history = histories.get(module, {}).get(name, [])
        event = event_before(history, before)
        if event is None:
            return None
        line, column, ordinal, kind, payload = event
        position = (line, column, ordinal)
        next_resolving = resolving | {identity}
        if kind in {"SAFE", "DELETE"}:
            return None
        if kind == "MODULE":
            if payload in sourceless:
                return ("SOURCELESS", payload)
            if payload == "operator":
                return ("MODULE", "operator")
            return ("MODULE", payload)
        if kind == "FROM":
            base, target = payload
            if base in sourceless:
                return ("SOURCELESS", f"{base}.{target}")
            if base in {"typing", "typing_extensions"} and target == "Literal" and base in known:
                return ("LITERAL", base)
            if base == "operator" and target in {"attrgetter", "methodcaller"}:
                return ("FACTORY", f"operator.{target}")
            child = f"{base}.{target}" if base else target
            if child in known:
                return ("MODULE", child)
            if base in known:
                return module_resolve(base, target, None, next_resolving)
            return None
        if kind == "VALUE":
            return expression_capability(
                payload, module=module, before=position,
                resolver=lambda candidate, cutoff=None: module_resolve(
                    module, candidate, cutoff if cutoff is not None else position,
                    next_resolving,
                ),
            )
        if kind == "AUGMENT":
            target, value = payload
            augmented_resolver = lambda candidate, cutoff=None: module_resolve(
                module, candidate, cutoff if cutoff is not None else position,
                next_resolving,
            )
            left = (
                augmented_resolver(target.id, position)
                if isinstance(target, ast.Name)
                else expression_capability(
                    target, module=module, before=position, resolver=augmented_resolver,
                )
            )
            right = expression_capability(
                value, module=module, before=position, resolver=augmented_resolver,
            )
            if left is None:
                return right
            if right is None or right == left:
                return left
            return ("TAINT", "mixed_capability_augmentation")
        raise AssertionError("unknown capability binding event")

    def expression_capability(
        value: ast.AST, *, module: str, before: tuple[int, int, int],
        resolver: Any,
    ) -> tuple[str, str] | None:
        def join(values: Sequence[tuple[str, str] | None]) -> tuple[str, str] | None:
            present = [item for item in values if item is not None]
            if not present:
                return None
            kinds = {item[0] for item in present}
            if "TAINT" in kinds or len(kinds) > 1:
                return ("TAINT", "mixed_capability_expression")
            kind = present[0][0]
            targets = {item[1] for item in present}
            if kind == "LITERAL" and len(targets) != 1:
                return ("TAINT", "mixed_literal_origins")
            return (kind, present[0][1] if len(targets) == 1 else f"multiple_{kind.lower()}_capabilities")

        if isinstance(value, ast.Name):
            return resolver(value.id, before) if isinstance(value.ctx, ast.Load) else None
        if isinstance(value, ast.Attribute):
            root = expression_capability(value.value, module=module, before=before, resolver=resolver)
            if root is None:
                return None
            if root[0] in {"FACTORY", "TAINT"}:
                return root
            if root[0] == "SOURCELESS":
                return ("SOURCELESS", f"{root[1]}.{value.attr}")
            if (
                root[0] == "MODULE" and root[1] in {"typing", "typing_extensions"}
                and value.attr == "Literal" and root[1] in known
            ):
                return ("LITERAL", root[1])
            if root[1] == "operator" and value.attr in {"attrgetter", "methodcaller"}:
                return ("FACTORY", f"operator.{value.attr}")
            child = f"{root[1]}.{value.attr}"
            if child in known:
                return ("MODULE", child)
            if root[0] == "MODULE" and root[1] in known:
                export_history = histories.get(root[1], {}).get(value.attr, [])
                if event_before(export_history, None) is not None:
                    return module_resolve(root[1], value.attr)
            return ("MODULE", root[1])
        if isinstance(value, ast.Constant):
            return None
        if isinstance(value, ast.IfExp):
            branches = [
                expression_capability(value.body, module=module, before=before, resolver=resolver),
                expression_capability(value.orelse, module=module, before=before, resolver=resolver),
            ]
            if branches[0] is None and branches[1] is None:
                return None
            if branches[0] is not None and branches[0] == branches[1]:
                condition = expression_capability(
                    value.test, module=module, before=before, resolver=resolver,
                )
                return branches[0] if condition is None else ("TAINT", "conditional_literal_test")
            return ("TAINT", "mixed_or_unresolved_conditional_capability")
        if isinstance(value, ast.BoolOp):
            branches = [
                expression_capability(child, module=module, before=before, resolver=resolver)
                for child in value.values
            ]
            if all(item is None for item in branches):
                return None
            if all(item is not None and item == branches[0] for item in branches):
                return branches[0]
            return ("TAINT", "mixed_or_unresolved_boolean_capability")
        if isinstance(value, (ast.Tuple, ast.List, ast.Set, ast.Dict)):
            nested = join([
                expression_capability(child, module=module, before=before, resolver=resolver)
                for child in ast.iter_child_nodes(value)
            ])
            return None if nested is None else ("TAINT", "container_derived_capability")
        if isinstance(value, ast.Call):
            nested = join([
                expression_capability(child, module=module, before=before, resolver=resolver)
                for child in ast.iter_child_nodes(value)
            ])
            return None if nested is None else ("TAINT", "call_derived_capability")
        if isinstance(value, ast.Subscript):
            base = expression_capability(
                value.value, module=module, before=before, resolver=resolver,
            )
            nested = expression_capability(
                value.slice, module=module, before=before, resolver=resolver,
            )
            if base is not None and base[0] == "LITERAL" and nested is None:
                return base
            if base is None:
                return nested
            if nested is None:
                return base
            return ("TAINT", "indexed_mixed_capability")
        return join([
            expression_capability(child, module=module, before=before, resolver=resolver)
            for child in ast.iter_child_nodes(value)
        ])

    def module_annotation_status(
        target_module: str, name: str,
        resolving: frozenset[tuple[str, str]] = frozenset(),
    ) -> tuple[str, str | None]:
        identity = (target_module, name)
        if identity in resolving:
            raise ContractError("annotation binding status cycle differs")
        event = event_before(histories.get(target_module, {}).get(name, []), None)
        if event is None:
            return ("UNRESOLVED", None)
        _, _, _, kind, payload = event
        if kind in {"SAFE", "CAPABILITY"}:
            return ("DECLARATION", None)
        if kind == "DELETE":
            return ("UNRESOLVED", None)
        if kind == "MODULE":
            return ("AUTHENTICATED_IMPORT", payload)
        if kind == "FROM":
            base, imported = payload
            child = f"{base}.{imported}" if base else imported
            if child in known:
                return ("AUTHENTICATED_IMPORT", child)
            if base in known:
                return module_annotation_status(base, imported, resolving | {identity})
            return ("UNRESOLVED", None)
        if kind == "VALUE":
            static_string = _fold_static_annotation_string(payload)
            resolved = expression_capability(
                payload, module=target_module,
                before=(event[0], event[1], event[2]),
                resolver=lambda candidate, cutoff=None: module_resolve(
                    target_module, candidate, cutoff,
                ),
            )
            if resolved is not None and resolved[0] == "LITERAL":
                return ("AUTHENTICATED_IMPORT", resolved[1])
            return (
                ("STATIC_STRING", static_string)
                if static_string is not None else ("ORDINARY_VALUE", None)
            )
        return ("ORDINARY_VALUE", None)

    def scope_nodes(node: ast.AST, literal_resolver: Any = None) -> list[ast.AST]:
        result: list[ast.AST] = []

        def visit(value: ast.AST, *, root: bool = False) -> None:
            result.append(value)
            if isinstance(value, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                if root:
                    for expression in _definition_time_expressions(
                        value, literal_resolver=literal_resolver,
                    ):
                        visit(expression)
                return
            if isinstance(value, ast.ClassDef):
                if root:
                    for expression in _definition_time_expressions(
                        value, literal_resolver=literal_resolver,
                    ):
                        visit(expression)
                return
            for child in ast.iter_child_nodes(value):
                visit(child)

        visit(node, root=True)
        return result

    def use_position(node: ast.AST) -> tuple[int, int, int]:
        line = node.lineno; column = node.col_offset
        if type(line) is not int or type(column) is not int:
            raise ContractError("capability use position differs")
        return (line, column, 1 << 30)

    def parameter_capabilities(
        node: ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda, *, module: str,
        resolver: Any,
    ) -> dict[str, tuple[str, str] | None]:
        arguments = node.args
        positional = [*arguments.posonlyargs, *arguments.args]
        result: dict[str, tuple[str, str] | None] = {
            argument.arg: None for argument in (*positional, *arguments.kwonlyargs)
        }
        if arguments.vararg is not None:
            result[arguments.vararg.arg] = None
        if arguments.kwarg is not None:
            result[arguments.kwarg.arg] = None
        if arguments.defaults:
            for argument, default in zip(positional[-len(arguments.defaults):], arguments.defaults, strict=True):
                result[argument.arg] = expression_capability(
                    default, module=module, before=use_position(default), resolver=resolver,
                )
        for argument, default in zip(arguments.kwonlyargs, arguments.kw_defaults, strict=True):
            if default is not None:
                result[argument.arg] = expression_capability(
                    default, module=module, before=use_position(default), resolver=resolver,
                )
        return result

    def analyze_scope(
        body: Sequence[ast.stmt], *, module: str, is_package: bool,
        fallback: Any, fallback_annotation_status: Any,
        initial_safe_names: set[str] | None = None,
        initial_capabilities: Mapping[str, tuple[str, str] | None] | None = None,
        scope_kind: str,
    ) -> None:
        local_histories = _capability_histories(
            body, module=module, is_package=is_package,
            initial_safe_names=initial_safe_names,
            initial_capabilities=initial_capabilities,
        )
        def local_resolve(
            name: str, before: tuple[int, int, int] | None = None,
            resolving: frozenset[tuple[str, tuple[int, int, int] | None]] = frozenset(),
        ) -> tuple[str, str] | None:
            identity = (name, before)
            if identity in resolving:
                raise ContractError("nested capability alias cycle differs")
            history = local_histories.get(name)
            if history is None:
                return fallback(name)
            event = event_before(history, before)
            if event is None:
                return None
            line, column, ordinal, kind, payload = event
            position = (line, column, ordinal)
            if kind in {"SAFE", "DELETE"}:
                return None
            if kind == "CAPABILITY":
                return payload
            if kind == "MODULE":
                if payload in sourceless:
                    return ("SOURCELESS", payload)
                if payload == "operator":
                    return ("MODULE", "operator")
                return ("MODULE", payload)
            if kind == "FROM":
                base, target = payload
                if base in sourceless:
                    return ("SOURCELESS", f"{base}.{target}")
                if base in {"typing", "typing_extensions"} and target == "Literal" and base in known:
                    return ("LITERAL", base)
                if base == "operator" and target in {"attrgetter", "methodcaller"}:
                    return ("FACTORY", f"operator.{target}")
                child = f"{base}.{target}" if base else target
                if child in known:
                    return ("MODULE", child)
                if base in known:
                    return module_resolve(base, target)
                return None
            if kind == "VALUE":
                return expression_capability(
                    payload, module=module, before=position,
                    resolver=lambda candidate, cutoff=None: local_resolve(
                        candidate, cutoff if cutoff is not None else position,
                        resolving | {identity},
                    ),
                )
            if kind == "AUGMENT":
                target, value = payload
                augmented_resolver = lambda candidate, cutoff=None: local_resolve(
                    candidate, cutoff if cutoff is not None else position,
                    resolving | {identity},
                )
                left = (
                    augmented_resolver(target.id, position)
                    if isinstance(target, ast.Name)
                    else expression_capability(
                        target, module=module, before=position, resolver=augmented_resolver,
                    )
                )
                right = expression_capability(
                    value, module=module, before=position, resolver=augmented_resolver,
                )
                if left is None:
                    return right
                if right is None or right == left:
                    return left
                return ("TAINT", "mixed_capability_augmentation")
            raise AssertionError("unknown nested capability event")

        def local_annotation_status(
            name: str, before: tuple[int, int, int] | None = None,
        ) -> tuple[str, str | None]:
            event = event_before(local_histories.get(name, []), before)
            if event is None:
                return fallback_annotation_status(name, before)
            _, _, _, kind, payload = event
            if kind in {"SAFE", "CAPABILITY"}:
                return ("DECLARATION", None)
            if kind == "DELETE":
                return ("UNRESOLVED", None)
            if kind == "MODULE":
                return ("AUTHENTICATED_IMPORT", payload)
            if kind == "FROM":
                base, imported = payload
                if base in {"typing", "typing_extensions"} and imported == "Literal" and base in known:
                    return ("AUTHENTICATED_IMPORT", f"{base}.Literal")
                child = f"{base}.{imported}" if base else imported
                if child in known:
                    return ("AUTHENTICATED_IMPORT", child)
                if base in known:
                    return module_annotation_status(base, imported)
                return ("UNRESOLVED", None)
            if kind == "VALUE":
                static_string = _fold_static_annotation_string(payload)
                resolved = expression_capability(
                    payload, module=module,
                    before=(event[0], event[1], event[2]), resolver=local_resolve,
                )
                if resolved is not None and resolved[0] == "LITERAL":
                    return ("AUTHENTICATED_IMPORT", resolved[1])
                return (
                    ("STATIC_STRING", static_string)
                    if static_string is not None else ("ORDINARY_VALUE", None)
                )
            return ("ORDINARY_VALUE", None)

        def validate_nodes(nodes: Sequence[ast.AST], resolver: Any) -> None:
            mutating_methods = {
                "__delitem__", "__ior__", "__setitem__", "add", "append", "clear",
                "difference_update", "discard", "extend", "insert", "intersection_update", "ior",
                "pop", "popitem", "remove",
                "reverse", "setdefault", "sort", "symmetric_difference_update", "update",
            }
            parents = {
                child: parent for parent in nodes for child in ast.iter_child_nodes(parent)
            }

            def validate_sourceless(
                value: tuple[str, str] | None, node: ast.AST,
            ) -> None:
                if value is None or value[0] != "SOURCELESS":
                    return
                relation = value[1]
                root, separator, attribute = relation.partition(".")
                if root not in sourceless_policy:
                    raise ContractError(
                        "definition-time or runtime unapproved source-less module capability"
                    )
                if not separator:
                    parent = parents.get(node)
                    if isinstance(parent, ast.Attribute) and parent.value is node:
                        return
                    raise ContractError("source-less module object transfer is prohibited")
                if "." in attribute or attribute not in sourceless_policy[root]:
                    raise ContractError(
                        "definition-time or runtime unapproved source-less module attribute capability"
                    )

            for node in nodes:
                if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
                    validate_sourceless(resolver(node.id, use_position(node)), node)
                elif isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Load):
                    validate_sourceless(
                        expression_capability(
                            node, module=module, before=use_position(node), resolver=resolver,
                        ),
                        node,
                    )
                if isinstance(node, ast.Delete):
                    position = use_position(node)
                    if any(
                        expression_capability(
                            target, module=module, before=position, resolver=resolver,
                        ) is not None
                        for target in node.targets
                    ):
                        raise ContractError("capability-bearing mutable state deletion is prohibited")
                if isinstance(node, ast.AugAssign):
                    position = use_position(node)
                    prior = (
                        resolver(node.target.id, (node.lineno, node.col_offset, -1))
                        if isinstance(node.target, ast.Name)
                        else expression_capability(
                            node.target, module=module, before=position, resolver=resolver,
                        )
                    )
                    if prior is not None or expression_capability(
                        node.value, module=module, before=position, resolver=resolver,
                    ) is not None:
                        raise ContractError("capability-bearing augmented assignment is prohibited")
                if (
                    isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and node.func.attr in mutating_methods
                ):
                    position = use_position(node)
                    receiver = expression_capability(
                        node.func.value, module=module, before=position, resolver=resolver,
                    )
                    if receiver == ("MODULE", "operator") and node.func.attr != "ior":
                        continue
                    mutation_inputs = [node.func.value, *node.args, *(keyword.value for keyword in node.keywords)]
                    if any(
                        expression_capability(
                            value, module=module, before=position, resolver=resolver,
                        ) is not None
                        for value in mutation_inputs
                    ):
                        raise ContractError("capability-bearing mutable state transfer is prohibited")
                if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
                    position = use_position(node)
                    value = resolver(node.id, position)
                    if value is not None and value[0] in {"FACTORY", "TAINT"}:
                        raise ContractError(
                            "operator reflection factory or tainted capability reference is prohibited"
                        )

        def authenticated_literal(value: ast.AST, resolver: Any) -> bool:
            resolved = expression_capability(
                value, module=module, before=use_position(value), resolver=resolver,
            )
            return resolved is not None and resolved[0] == "LITERAL"

        def validate_static_type_expression(
            expression: ast.AST, resolver: Any, *, literal_metadata: bool = False,
        ) -> None:
            if isinstance(expression, ast.Name):
                status, _ = local_annotation_status(
                    expression.id, use_position(expression),
                )
                if status in {"STATIC_STRING", "ORDINARY_VALUE"}:
                    raise ContractError(
                        f"annotation name resolves to an ordinary value: {expression.id}"
                    )
                return
            if isinstance(expression, ast.Attribute):
                validate_static_type_expression(expression.value, resolver)
                return
            if isinstance(expression, ast.Subscript):
                validate_static_type_expression(expression.value, resolver)
                arguments = (
                    list(expression.slice.elts)
                    if isinstance(expression.slice, ast.Tuple) else [expression.slice]
                )
                is_literal = authenticated_literal(expression.value, resolver)
                for argument in arguments:
                    if is_literal and isinstance(argument, ast.Constant) and type(argument.value) in {
                        str, bytes, int, float, complex, bool, type(None), type(Ellipsis),
                    }:
                        continue
                    if (
                        is_literal and isinstance(argument, ast.UnaryOp)
                        and isinstance(argument.op, (ast.UAdd, ast.USub))
                        and isinstance(argument.operand, ast.Constant)
                        and type(argument.operand.value) in {int, float, complex}
                    ):
                        continue
                    validate_static_type_expression(argument, resolver)
                return
            if isinstance(expression, ast.Tuple):
                for item in expression.elts:
                    validate_static_type_expression(item, resolver)
                return
            if isinstance(expression, ast.Starred):
                validate_static_type_expression(expression.value, resolver)
                return
            if isinstance(expression, (ast.IfExp, ast.BoolOp)):
                if authenticated_literal(expression, resolver):
                    return
                raise ContractError("non-unanimous Literal base is outside the closed type grammar")
            if isinstance(expression, ast.BinOp) and isinstance(expression.op, ast.BitOr):
                validate_static_type_expression(expression.left, resolver)
                validate_static_type_expression(expression.right, resolver)
                return
            if isinstance(expression, (ast.BinOp, ast.JoinedStr)):
                if _fold_static_annotation_string(expression) is not None:
                    return
                raise ContractError("dynamic annotation string construction is prohibited")
            if isinstance(expression, ast.Constant):
                if type(expression.value) is str or expression.value is None or expression.value is Ellipsis:
                    return
                if literal_metadata and type(expression.value) in {bytes, int, float, complex, bool}:
                    return
                raise ContractError("annotation scalar value is outside the closed type grammar")
            if isinstance(expression, ast.Call):
                raise ContractError("annotation call is outside the closed type grammar")
            raise ContractError("annotation expression is outside the closed type grammar")

        def validate_definition_construction(node: ast.AST, resolver: Any) -> None:
            for expression in _definition_time_expressions(
                node,
                literal_resolver=lambda value: authenticated_literal(value, resolver),
                string_name_resolver=lambda value: (
                    local_annotation_status(value.id, use_position(value))[1]
                    if local_annotation_status(value.id, use_position(value))[0] == "STATIC_STRING"
                    else None
                ),
                include_type_expressions=False,
            ):
                resolved = expression_capability(
                    expression, module=module, before=use_position(expression), resolver=resolver,
                )
                if resolved is not None and resolved[0] != "LITERAL":
                    raise ContractError(
                        "capability-bearing definition-time expression is prohibited; "
                        "capability-bearing decorated definition or class construction is prohibited; "
                        "callable capability result is prohibited"
                    )
            for expression in _definition_time_expressions(
                node,
                literal_resolver=lambda value: authenticated_literal(value, resolver),
                string_name_resolver=lambda value: (
                    local_annotation_status(value.id, use_position(value))[1]
                    if local_annotation_status(value.id, use_position(value))[0] == "STATIC_STRING"
                    else None
                ),
                include_runtime_expressions=False,
            ):
                resolved = expression_capability(
                    expression, module=module, before=use_position(expression), resolver=resolver,
                )
                if resolved is not None and resolved[0] not in {"LITERAL", "MODULE"}:
                    raise ContractError(
                        "definition-time type expression contains a prohibited capability"
                    )
                validate_static_type_expression(expression, resolver)

        def compound_is_capability_relevant(node: ast.stmt) -> bool:
            if not _compound_has_module_binding_mutation(node):
                return False
            compound_nodes = scope_nodes(
                node,
                literal_resolver=lambda value: authenticated_literal(value, local_resolve),
            )
            parents = {
                child: parent
                for parent in compound_nodes for child in ast.iter_child_nodes(parent)
            }
            for child in compound_nodes:
                if isinstance(child, ast.Import):
                    return True
                if isinstance(child, ast.ImportFrom):
                    base = child.module or ""
                    if base in known or any(
                        f"{base}.{alias.name}" in known
                        or base == "operator" and alias.name in {"attrgetter", "methodcaller"}
                        for alias in child.names if alias.name != "*"
                    ):
                        return True
                if isinstance(child, ast.Name) and isinstance(child.ctx, (ast.Load, ast.Store, ast.Del)):
                    parent = parents.get(child)
                    if (
                        isinstance(parent, ast.Attribute) and parent.value is child
                        and expression_capability(
                            parent, module=module, before=use_position(parent),
                            resolver=local_resolve,
                        ) is None
                    ):
                        continue
                    value = local_resolve(child.id, use_position(child))
                    if value is not None:
                        return True
                if isinstance(child, ast.Attribute):
                    value = expression_capability(
                        child, module=module, before=use_position(child), resolver=local_resolve,
                    )
                    if value is not None:
                        return True
            return False

        def analyze_lambda(node: ast.Lambda, parent_resolver: Any) -> None:
            validate_definition_construction(node, parent_resolver)
            parameters = parameter_capabilities(node, module=module, resolver=parent_resolver)

            def lambda_resolve(
                name: str, before: tuple[int, int, int] | None = None,
            ) -> tuple[str, str] | None:
                if name in parameters:
                    return parameters[name]
                return parent_resolver(name, before)

            nodes = scope_nodes(
                node.body,
                literal_resolver=lambda value: authenticated_literal(value, lambda_resolve),
            )
            for child in nodes:
                if isinstance(child, ast.NamedExpr):
                    value = expression_capability(
                        child.value, module=module, before=use_position(child), resolver=lambda_resolve,
                    )
                    if value is not None:
                        raise ContractError("lambda capability binding is prohibited")
            validate_nodes(nodes, lambda_resolve)
            result = expression_capability(
                node.body, module=module, before=use_position(node.body), resolver=lambda_resolve,
            )
            if result is not None:
                raise ContractError("callable capability result is prohibited")
            for child in nodes:
                if isinstance(child, ast.Lambda):
                    analyze_lambda(child, lambda_resolve)

        def validate_callable_results_and_attribute_writes(
            nodes: Sequence[ast.AST], resolver: Any,
        ) -> None:
            for node in nodes:
                result_expression: ast.AST | None = None
                if isinstance(node, (ast.Return, ast.Yield, ast.YieldFrom)):
                    result_expression = node.value
                if result_expression is not None:
                    result = expression_capability(
                        result_expression, module=module,
                        before=use_position(result_expression), resolver=resolver,
                    )
                    if result is not None:
                        raise ContractError("callable capability result is prohibited")
                assignment_value: ast.AST | None = None
                assignment_targets: Sequence[ast.AST] = ()
                if isinstance(node, ast.Assign):
                    assignment_value = node.value; assignment_targets = node.targets
                elif isinstance(node, ast.AnnAssign) and node.value is not None:
                    assignment_value = node.value; assignment_targets = (node.target,)
                elif isinstance(node, ast.NamedExpr):
                    assignment_value = node.value; assignment_targets = (node.target,)
                if assignment_value is None:
                    continue
                indirect_target = any(
                    any(isinstance(child, (ast.Attribute, ast.Subscript)) for child in ast.walk(target))
                    for target in assignment_targets
                )
                if indirect_target and any(
                    expression_capability(
                        target, module=module, before=use_position(target), resolver=resolver,
                    ) is not None
                    for target in assignment_targets
                ):
                    raise ContractError("capability-bearing mutable state target is prohibited")
                stored = expression_capability(
                    assignment_value, module=module,
                    before=use_position(assignment_value), resolver=resolver,
                )
                if stored is None:
                    continue
                if stored[0] == "SOURCELESS":
                    raise ContractError("source-less module capability transfer is prohibited")
                if scope_kind == "class" or indirect_target:
                    raise ContractError("class or instance capability attribute is prohibited")

        for statement in body:
            if isinstance(statement, (
                ast.If, ast.For, ast.AsyncFor, ast.While, ast.With, ast.AsyncWith,
                ast.Try, ast.TryStar, ast.Match,
            )) and compound_is_capability_relevant(statement):
                raise ContractError("compound capability binding mutation is prohibited")
            current_nodes = scope_nodes(
                statement,
                literal_resolver=lambda value: authenticated_literal(value, local_resolve),
            )
            validate_nodes(current_nodes, local_resolve)
            for type_expression_node in current_nodes:
                validate_definition_construction(type_expression_node, local_resolve)
            validate_callable_results_and_attribute_writes(current_nodes, local_resolve)
            for node in current_nodes:
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    child_fallback = fallback if scope_kind == "class" else lambda name, resolver=local_resolve: resolver(name, None)
                    parameters = parameter_capabilities(node, module=module, resolver=local_resolve)
                    analyze_scope(
                        node.body, module=module, is_package=is_package,
                        fallback=child_fallback,
                        fallback_annotation_status=local_annotation_status,
                        initial_capabilities=parameters,
                        scope_kind="function",
                    )
                elif isinstance(node, ast.ClassDef):
                    analyze_scope(
                        node.body, module=module, is_package=is_package,
                        fallback=lambda name, resolver=local_resolve: resolver(name, None),
                        fallback_annotation_status=local_annotation_status,
                        scope_kind="class",
                    )
                elif isinstance(node, ast.Lambda):
                    analyze_lambda(node, local_resolve)

    for module in sorted(parsed):
        analyze_scope(
            parsed[module].body, module=module, is_package=module in packages,
            fallback=lambda name: None,
            fallback_annotation_status=lambda name, before=None: ("UNRESOLVED", None),
            scope_kind="module",
        )


def _safe_component(value: str, label: str) -> str:
    if type(value) is not str or re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", value) is None:
        raise ContractError(f"{label} is not a dotted-name-safe component")
    return value


def _safe_module_name(value: Any) -> str:
    value = _ascii(value, "module name")
    if any(not part for part in value.split(".")):
        raise ContractError("module name differs")
    for part in value.split("."):
        _safe_component(part, "module name component")
    return value


def _parse_source(path: str, raw: bytes) -> ast.Module:
    if type(raw) is not bytes:
        raise ContractError("authenticated dependency source bytes differ")
    if len(raw) > MAX_AUTHENTICATED_SOURCE_BYTES:
        raise LimitError("authenticated dependency source byte limit exceeded")
    try:
        text = raw.decode("utf-8", errors="strict")
        tree = ast.parse(text, filename=path)
    except (UnicodeDecodeError, SyntaxError) as exc:
        raise ContractError("authenticated dependency source parser defect") from exc
    except (MemoryError, RecursionError) as exc:
        raise LimitError("authenticated dependency source parser resource limit") from exc
    try:
        node_count = 0
        stack: list[tuple[ast.AST, int]] = [(tree, 0)]
        while stack:
            node, depth = stack.pop()
            node_count += 1
            if node_count > MAX_AUTHENTICATED_SOURCE_AST_NODES:
                raise LimitError("authenticated dependency source AST node limit exceeded")
            if depth > MAX_AUTHENTICATED_SOURCE_AST_DEPTH:
                raise LimitError("authenticated dependency source AST nesting limit exceeded")
            stack.extend((child, depth + 1) for child in ast.iter_child_nodes(node))
    except (MemoryError, RecursionError) as exc:
        raise LimitError("authenticated dependency source validation resource limit") from exc
    return tree


def _validate_source_closure_limits(source_bytes: Mapping[str, bytes]) -> None:
    if type(source_bytes) is not dict:
        raise ContractError("authenticated dependency source closure differs")
    total_bytes = 0
    total_nodes = 0
    for path in sorted(source_bytes):
        raw = source_bytes[path]
        if type(path) is not str or type(raw) is not bytes:
            raise ContractError("authenticated dependency source closure differs")
        total_bytes += len(raw)
        if total_bytes > MAX_AUTHENTICATED_SOURCE_TOTAL_BYTES:
            raise LimitError("authenticated dependency aggregate source byte limit exceeded")
        tree = _parse_source(path, raw)
        try:
            total_nodes += sum(1 for _ in ast.walk(tree))
        except (MemoryError, RecursionError) as exc:
            raise LimitError(
                "authenticated dependency aggregate validation resource limit"
            ) from exc
        if total_nodes > MAX_AUTHENTICATED_SOURCE_TOTAL_AST_NODES:
            raise LimitError("authenticated dependency aggregate AST node limit exceeded")


def derive_import_export_inventory(
    *, source_bytes: Mapping[str, bytes], module_origins: Mapping[str, str],
    origin_classes: Mapping[str, str],
) -> dict[str, Any]:
    _validate_source_closure_limits(source_bytes)
    if (
        type(source_bytes) is not dict or type(module_origins) is not dict
        or type(origin_classes) is not dict or list(module_origins) != sorted(module_origins)
        or set(module_origins) != set(origin_classes)
    ):
        raise ContractError("import/export origin class closure differs")
    records = []
    for module in sorted(module_origins):
        _safe_module_name(module)
        path = module_origins[module]
        _safe_member_name(path)
        if origin_classes[module] not in {"PROJECT", "EXTERNAL", "STDLIB"} or path not in source_bytes or type(source_bytes[path]) is not bytes:
            raise ContractError("import/export source origin differs")
        raw = source_bytes[path]
        tree = _parse_source(path, raw)
        events, dynamic = _module_binding_events(tree)
        defined: set[str] = set()
        literal_all: list[str] | None = None
        for _, _, _, action, name, payload in events:
            if action == "DEFINE":
                defined.add(name)
                if name == "__all__":
                    literal_all = payload
            elif action in {"DELETE", "UNRESOLVED"}:
                defined.discard(name)
                if name == "__all__":
                    literal_all = None
            else:
                raise AssertionError("unknown module binding event")
        is_package = path.endswith("/__init__.py")
        prefix = module + "."
        members = sorted({
            candidate[len(prefix):].split(".", 1)[0]
            for candidate in module_origins
            if candidate.startswith(prefix)
        }) if is_package else []
        for member in members:
            _safe_component(member, "package member")
        if literal_all is not None and any(name not in defined and name not in members for name in literal_all):
            dynamic = True
        records.append({
            "module": module, "origin_class": origin_classes[module],
            "source_path": path, "source_sha256": sha256_bytes(raw),
            "is_package": is_package, "package_members": members,
            "defined_names": sorted(defined), "literal_all": literal_all,
            "dynamic_exports": dynamic,
        })
    _validate_reflection_capability_closure(
        source_bytes=source_bytes, module_origins=module_origins,
    )
    return {
        "schema_version": "1.0",
        "artifact": "fund_authenticated_wheel_inventory_import_export_inventory",
        "modules": records, "tree_hash": sha256_bytes(canonical_bytes(records)),
    }


def _resolve_relative_base(module: str, is_package: bool, level: int, node_module: str | None) -> str:
    package = module if is_package else module.rpartition(".")[0]
    parts = package.split(".") if package else []
    if level < 1 or level > len(parts):
        raise ContractError("relative import escapes authenticated package")
    base = parts[: len(parts) - level + 1]
    if node_module:
        base.extend(node_module.split("."))
    if not base:
        raise ContractError("relative import has no authenticated base")
    return ".".join(base)


def _validate_import_fixed_point(
    *, source_bytes: Mapping[str, bytes], module_origins: Mapping[str, str],
    inventory: Mapping[str, Any], roots: set[str], builtin: set[str], frozen: set[str],
    sourceless_policy: Mapping[str, frozenset[str]],
) -> None:
    records = {record["module"]: record for record in inventory["modules"]}
    reachable: set[str] = set(); pending: list[str] = []

    def require_module(name: str) -> None:
        parts = name.split(".")
        candidates = [".".join(parts[:index]) for index in range(1, len(parts) + 1)]
        for candidate in candidates:
            if candidate in records:
                if candidate not in reachable:
                    reachable.add(candidate); pending.append(candidate)
            elif candidate in builtin or candidate in frozen:
                if candidate not in sourceless_policy:
                    raise ContractError(f"unapproved source-less recursive import: {candidate}")
                continue
            else:
                raise ContractError(f"unresolved recursive import: {candidate}")
        pending.sort()

    def require_export(base: str, alias_name: str) -> None:
        base_record = records[base]
        if base_record["dynamic_exports"]:
            raise ContractError("dynamic module cannot prove an export")
        member = alias_name in base_record["package_members"] if base_record["is_package"] else False
        defined = alias_name in base_record["defined_names"]
        if base_record["is_package"]:
            if member:
                require_module(f"{base}.{alias_name}")
                if defined and base_record["literal_all"] is not None and alias_name not in base_record["literal_all"]:
                    raise ContractError("package export conflicts with literal __all__")
            elif not defined:
                raise ContractError("unknown package export")
            elif base_record["literal_all"] is not None and alias_name not in base_record["literal_all"]:
                raise ContractError("defined package export is absent from literal __all__")
        elif not defined:
            raise ContractError("unknown nonpackage export")

    for root in sorted(roots):
        require_module(root)

    while pending:
        module = pending.pop(0)
        record = records[module]
        tree = _parse_source(record["source_path"], source_bytes[record["source_path"]])
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    require_module(alias.name)
            elif isinstance(node, ast.ImportFrom):
                if node.module == "__future__" and node.level == 0:
                    continue
                base = _resolve_relative_base(module, record["is_package"], node.level, node.module) if node.level else (node.module or "")
                if not base:
                    raise ContractError("ImportFrom base differs")
                require_module(base)
                base_record = records.get(base)
                if base_record is None:
                    if base not in builtin | frozen or base not in sourceless_policy:
                        raise ContractError("ImportFrom base lacks export evidence")
                    for alias in node.names:
                        if alias.name == "*" or alias.name not in sourceless_policy[base]:
                            raise ContractError("unapproved source-less module export")
                    continue
                for alias in node.names:
                    if alias.name == "*":
                        if base_record["dynamic_exports"] or base_record["literal_all"] is None:
                            raise ContractError("star import lacks static literal __all__")
                        for exported in base_record["literal_all"]:
                            require_export(base, exported)
                    else:
                        require_export(base, alias.name)
    if reachable != set(records):
        extras = ",".join(sorted(set(records) - reachable))
        raise ContractError(
            f"authenticated dependency origins contain unreachable extras: {extras}"
        )


def validate_dependency_contract(
    contract: Mapping[str, Any], *, source_bytes: Mapping[str, bytes],
    module_origins: Mapping[str, str],
) -> None:
    keys = {"schema_version", "artifact", "entrypoint", "project_files", "requirements_lock", "interpreter_runtime", "external_distributions", "stdlib_files", "dynamic_entrypoints", "import_export_inventory", "authority"}
    _exact(contract, keys, "dependency contract")
    if (contract["schema_version"], contract["artifact"], contract["entrypoint"], contract["dynamic_entrypoints"]) != ("1.0", "fund_authenticated_wheel_inventory_acquisition_dependency_contract", "services/api/scripts/acquire_authenticated_fund_wheel_inventory_v1.py", []):
        raise ContractError("dependency contract identity differs")
    _validate_path_hash_map(contract["project_files"], "project files")
    if set(contract["project_files"]) != PROJECT_FILE_CLOSURE:
        raise ContractError("dependency project file closure differs")
    lock = contract["requirements_lock"]
    _exact(lock, {"path", "sha256", "direct_roots", "distributions"}, "requirements lock")
    _safe_member_name(lock["path"]); _hash(lock["sha256"], "requirements lock")
    direct_roots = lock["direct_roots"]
    if type(direct_roots) is not list or not direct_roots or direct_roots != sorted(set(direct_roots)):
        raise ContractError("lock direct roots differ")
    distributions = lock["distributions"]
    if type(distributions) is not dict or list(distributions) != sorted(distributions):
        raise ContractError("lock distributions order differs")
    lock_names: set[str] = set()
    for name, item in distributions.items():
        if normalize_project_name(name) != name or name in lock_names:
            raise ContractError("lock distribution name differs")
        lock_names.add(name)
        _exact(item, {"version", "selected_wheel_filename", "selected_wheel_sha256"}, "lock distribution")
        if str(_version(item["version"])) != item["version"]:
            raise ContractError("locked distribution version is not canonical")
        _ascii(item["selected_wheel_filename"], "locked wheel"); _hash(item["selected_wheel_sha256"], "locked wheel")
    root_names: set[str] = set()
    for root in direct_roots:
        if type(root) is not str or root.count("==") != 1 or root != root.strip() or not root.isascii():
            raise ContractError("lock direct root syntax differs")
        raw_name, raw_version = root.split("==")
        name = normalize_project_name(raw_name); version = str(_version(raw_version))
        if root != f"{name}=={version}" or name in root_names or name not in distributions or distributions[name]["version"] != version:
            raise ContractError("lock direct root/distribution bijection differs")
        root_names.add(name)
    runtime = contract["interpreter_runtime"]
    runtime_keys = {"implementation", "version", "executable_path", "executable_sha256", "platform_system", "platform_machine", "builtin_modules", "frozen_modules"}
    _exact(runtime, runtime_keys, "interpreter runtime")
    if (runtime["implementation"], runtime["version"], runtime["platform_system"], runtime["platform_machine"]) != ("CPython", "3.13.12", "Darwin", "arm64"):
        raise ContractError("dependency interpreter differs")
    _safe_member_name(runtime["executable_path"]); _hash(runtime["executable_sha256"], "interpreter executable")
    for key in ("builtin_modules", "frozen_modules"):
        if type(runtime[key]) is not list or runtime[key] != sorted(set(runtime[key])) or any(type(item) is not str for item in runtime[key]):
            raise ContractError("interpreter module list differs")
    external = contract["external_distributions"]
    if type(external) is not dict or list(external) != sorted(external) or set(external) != lock_names or "packaging" not in external:
        raise ContractError("external distribution closure differs")
    for name, item in external.items():
        _exact(item, {"version", "selected_wheel_filename", "selected_wheel_sha256", "installed_files", "import_origins"}, "external distribution")
        locked = distributions[name]
        if {key: item[key] for key in ("version", "selected_wheel_filename", "selected_wheel_sha256")} != locked:
            raise ContractError("lock/external distribution differs")
        _validate_authenticated_files(item["installed_files"], "installed files")
        installed = {record["path"] for record in item["installed_files"]}
        origins = item["import_origins"]
        if type(origins) is not dict or list(origins) != sorted(origins) or not origins:
            raise ContractError("import origins differ")
        if any(type(module) is not str or path not in installed for module, path in origins.items()):
            raise ContractError("import origin is not authenticated")
        if name == "packaging" and not {
            "packaging", "packaging._elffile", "packaging._manylinux",
            "packaging._musllinux", "packaging._parser", "packaging._structures",
            "packaging._tokenizer", "packaging.markers", "packaging.requirements",
            "packaging.specifiers", "packaging.tags", "packaging.utils",
            "packaging.version",
        } <= set(origins):
            raise ContractError("packaging import origin closure differs")
    stdlib = contract["stdlib_files"]
    if type(stdlib) is not dict or list(stdlib) != sorted(stdlib):
        raise ContractError("stdlib file order differs")
    required_stdlib = {
        "ast", "base64", "csv", "dataclasses", "email.parser", "email.policy", "email.utils",
        "hashlib", "io", "ipaddress", "json", "posixpath", "re", "struct", "typing",
        "urllib.parse", "zipfile",
    }
    if not required_stdlib <= set(stdlib):
        raise ContractError("stdlib parser/network floor differs")
    for module, record in stdlib.items():
        if type(module) is not str:
            raise ContractError("stdlib module differs")
        _exact(record, {"path", "sha256", "size", "mode"}, "stdlib file")
        _safe_member_name(record["path"]); _hash(record["sha256"], "stdlib file"); _integer(record["size"], "stdlib size")
        if record["mode"] != "0644":
            raise ContractError("stdlib mode differs")
    dep_authority = contract["authority"]
    _exact(dep_authority, DEPENDENCY_AUTHORITY_KEYS, "dependency authority")
    expected_authority = {key: False for key in DEPENDENCY_AUTHORITY_KEYS}
    expected_authority["dependency_contract_constructed"] = True
    if any(type(value) is not bool for value in dep_authority.values()) or dep_authority != expected_authority:
        raise ContractError("dependency contract authority differs")
    expected_origins: dict[str, str] = {
        _project_module_name(path): path for path in contract["project_files"]
    }
    origin_classes: dict[str, str] = {module: "PROJECT" for module in expected_origins}
    authenticated_records: dict[str, tuple[str, int | None]] = {
        path: (digest, None) for path, digest in contract["project_files"].items()
    }
    for distribution in external.values():
        for record in distribution["installed_files"]:
            path = record["path"]
            if path in authenticated_records:
                raise ContractError("dependency file path is multiply authenticated")
            authenticated_records[path] = (record["sha256"], record["size"])
        for module, path in distribution["import_origins"].items():
            if module in expected_origins:
                raise ContractError("dependency module origin is multiply claimed")
            expected_origins[module] = path
            origin_classes[module] = "EXTERNAL"
    for module, record in stdlib.items():
        path = record["path"]
        if path in authenticated_records or module in expected_origins:
            raise ContractError("stdlib dependency origin is multiply claimed")
        authenticated_records[path] = (record["sha256"], record["size"])
        expected_origins[module] = path
        origin_classes[module] = "STDLIB"
    if type(module_origins) is not dict or list(module_origins) != sorted(module_origins) or module_origins != dict(sorted(expected_origins.items())):
        raise ContractError("recursive module origin closure differs")
    if type(source_bytes) is not dict or set(source_bytes) != set(authenticated_records):
        raise ContractError("authenticated dependency source closure differs")
    for path, (digest, size) in authenticated_records.items():
        raw = source_bytes[path]
        if type(raw) is not bytes or sha256_bytes(raw) != digest or (size is not None and len(raw) != size):
            raise ContractError("authenticated dependency source substitution")
    builtin = set(runtime["builtin_modules"]); frozen = set(runtime["frozen_modules"])
    roots = set(PROJECT_IMPORT_ROOTS)
    inventory = contract["import_export_inventory"]
    _exact(inventory, IMPORT_EXPORT_INVENTORY_KEYS, "import/export inventory")
    derived_inventory = derive_import_export_inventory(
        source_bytes=source_bytes, module_origins=module_origins,
        origin_classes=origin_classes,
    )
    _validate_reflection_capability_closure(
        source_bytes=source_bytes, module_origins=module_origins,
        sourceless_policy={
            module: SOURCELESS_CAPABILITY_POLICY.get(module, frozenset())
            for module in sorted(builtin | frozen)
        },
    )
    if inventory != derived_inventory:
        raise ContractError("import/export inventory derivation differs")
    _validate_import_fixed_point(
        source_bytes=source_bytes, module_origins=module_origins,
        inventory=inventory, roots=roots, builtin=builtin, frozen=frozen,
        sourceless_policy=SOURCELESS_CAPABILITY_POLICY,
    )


def _validate_path_hash_map(value: Any, label: str) -> None:
    if type(value) is not dict or not value or list(value) != sorted(value):
        raise ContractError(f"{label} order differs")
    for path, digest in value.items():
        _safe_member_name(path); _hash(digest, label)


def _validate_authenticated_files(value: Any, label: str) -> None:
    if type(value) is not list or not value:
        raise ContractError(f"{label} differ")
    paths = []
    for record in value:
        _exact(record, FILE_KEYS, label)
        paths.append(_safe_member_name(record["path"]))
        _hash(record["sha256"], label); _integer(record["size"], label)
        if type(record["mode"]) is not str or re.fullmatch(r"0[0-7]{3}", record["mode"]) is None:
            raise ContractError(f"{label} mode differs")
    if paths != sorted(set(paths)):
        raise ContractError(f"{label} order differs")


@dataclass
class PublicationProtocol:
    """Validate durability ordering from injected acknowledgements only."""

    phase: str = "EMPTY"
    closed: bool = False

    def record(self, event: str) -> None:
        transitions = {
            ("EMPTY", "STAGING_CREATED"): "STAGING",
            ("STAGING", "PROVIDER_FILES_FSYNCED"): "PROVIDER",
            ("PROVIDER", "WHEELS_FSYNCED"): "WHEELS",
            ("WHEELS", "MANIFEST_FSYNCED"): "MANIFEST",
            ("MANIFEST", "STAGING_DIRS_FSYNCED"): "DURABLE_STAGING",
            ("DURABLE_STAGING", "ROOT_RENAMED_NO_REPLACE"): "ROOT",
            ("ROOT", "ROOT_PARENT_FSYNCED"): "DURABLE_ROOT",
            ("DURABLE_ROOT", "RECEIPT_PUBLISHED_NO_REPLACE"): "RECEIPT",
            ("RECEIPT", "RECEIPT_PARENT_FSYNCED"): "COMPLETE",
        }
        if self.closed or (self.phase, event) not in transitions:
            raise ContractError("publication ordering differs")
        self.phase = transitions[(self.phase, event)]
        if self.phase == "COMPLETE":
            self.closed = True


def validate_existing_inventory(
    manifest_bytes: bytes, actual_files: Mapping[str, bytes], *,
    expected_manifest: Mapping[str, Any], ordered_tags: Sequence[str],
    resolution_evidence: Mapping[str, Any],
) -> None:
    manifest = canonical_object(manifest_bytes)
    validate_manifest(
        manifest, archived_files=actual_files, ordered_tags=ordered_tags,
        resolution_evidence=resolution_evidence,
    )
    if manifest != expected_manifest:
        raise ContractError("existing inventory manifest substitution")
    expected_paths = {item["path"] for item in manifest["files"]}
    if set(actual_files) != expected_paths:
        raise ContractError("existing inventory tree closure differs")
    for item in manifest["files"]:
        raw = actual_files[item["path"]]
        if type(raw) is not bytes or len(raw) != item["size"] or sha256_bytes(raw) != item["sha256"]:
            raise ContractError("existing inventory file substitution")


__all__ = [
    "ALLOWED_HOSTS", "AS_OF_DATE", "BrokerProtocol", "ContractError", "DESIGN_REVIEW_SHA256",
    "DESIGN_SHA256", "LimitError", "OWNER_CONSTRUCTION_ACCEPTANCE_SHA256", "OWNER_PROFILE_ID",
    "PublicationProtocol", "RequestProtocol", "ResolutionError", "WheelCompatibilityError", "authority", "broker_record_hash", "canonical_bytes",
    "canonical_object", "derive_import_export_inventory", "deterministic_resolve", "inspect_wheel", "normalize_project_name",
    "normalize_provider_response", "request_record_from_headers", "sha256_bytes",
    "validate_broker_record", "validate_dependency_contract", "validate_existing_inventory",
    "validate_downloaded_wheel",
    "validate_peer_address", "validate_wheel_acquisition",
    "validate_governance_bundle", "validate_manifest", "validate_provider_sidecar",
    "validate_provider_file_record", "validate_receipt", "validate_request_record",
    "validate_resolution_evidence", "validate_transport_policy",
]

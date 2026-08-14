"""Hard-closed live-run successor for the accepted metadata acquisition v14 design.

The complete production path is dormant behind separately accepted, exact-hash run
activation artifacts.  With those hash constants unset, the entrypoint closes before
lock, state, environment, DNS, client, network, parsing, or publication effects.
"""

from __future__ import annotations

import ast
import base64
import codecs
import csv
import email.policy
import email.parser
import hashlib
import http.client
import importlib.machinery
import importlib.metadata
import importlib.util
import ipaddress
import io
import json
import os
import fcntl
import platform
import signal
import shutil
import socket
import ssl
import stat
import subprocess
import re
import sys
import time
import zlib
import zipfile
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from packaging.markers import default_environment
from packaging.requirements import InvalidRequirement, Requirement
from packaging.specifiers import InvalidSpecifier, SpecifierSet
from packaging.tags import sys_tags
from packaging.utils import InvalidWheelFilename, parse_wheel_filename
from packaging.version import InvalidVersion, Version

from app.fund_policy.strategic_metadata_acquisition_runtime_v4 import TARGETS
from app.fund_policy import strategic_metadata_acquisition_runtime_v10 as _accepted_parser
from app.fund_policy import strategic_metadata_import_guard_v1 as _import_guard


REPO_ROOT = Path(__file__).resolve().parents[4]
DESIGN_PATH = REPO_ROOT / "docs/fund/strategic-policy-metadata-acquisition-v4-live-run-design-v14-2026-08-09.json"
DESIGN_SHA256 = "fdc04918d763bb1497af6551ad4dd41c328619797ac6d466ad0d82bf395c6a0d"
DESIGN_REVIEW_PATH = REPO_ROOT / "docs/fund/strategic-policy-metadata-acquisition-v4-live-run-design-v14-independent-review-2026-08-09.json"
DESIGN_REVIEW_SHA256 = "84699b279d88399dc9f22792c5dc12d075fedfcdfdf83905275ad3b72b8fb53e"
CONSTRUCTION_ACCEPTANCE_PATH = REPO_ROOT / "docs/fund/strategic-policy-metadata-acquisition-v4-live-run-v14-owner-construction-acceptance-2026-08-09.json"
CONSTRUCTION_ACCEPTANCE_SHA256 = "efacd19a3c976b0e43b40a225890c61c25957d1b5c439f444c453f40c97c9959"
DESIGN_CHAIN = (
    (REPO_ROOT / "docs/fund/strategic-policy-metadata-acquisition-v4-live-run-design-v10-2026-08-09.json", "284639e5c1d8922d5ef467a2fe8ef069a3306b28d6ebdad62cbc9eeb572b5866"),
    (REPO_ROOT / "docs/fund/strategic-policy-metadata-acquisition-v4-live-run-design-v11-2026-08-09.json", "1d85b44a530bf0837294c842c2830264b9c1ad757a77cc508279fddc35545c25"),
    (REPO_ROOT / "docs/fund/strategic-policy-metadata-acquisition-v4-live-run-design-v12-2026-08-09.json", "84fd431befc95bcaeb58276138b6b13b0534897348ee9b61e975ee7ae0213d0b"),
    (REPO_ROOT / "docs/fund/strategic-policy-metadata-acquisition-v4-live-run-design-v13-2026-08-09.json", "7530c3411a08d39afe00ba53d406202163d41a40bad4055045764194fdb002d4"),
    (DESIGN_PATH, DESIGN_SHA256),
)
PARSER_PATH = REPO_ROOT / "services/api/app/fund_policy/strategic_metadata_acquisition_runtime_v10.py"
PARSER_SHA256 = "fb5be97edd334be938b770f765ea198baeacedfe2de68cf7a20f59ed7075bda9"

ACTIVATION_PROPOSAL_PATH = REPO_ROOT / "docs/fund/strategic-policy-metadata-acquisition-v4-live-run-activation-proposal-2026-08-09.json"
OWNER_RUN_ACCEPTANCE_PATH = REPO_ROOT / "docs/fund/strategic-policy-metadata-acquisition-v4-live-run-owner-acceptance-2026-08-09.json"
DEPENDENCY_CONTRACT_PATH = REPO_ROOT / "docs/fund/strategic-policy-metadata-acquisition-v4-live-run-dependency-contract-v1-2026-08-09.json"
IMPLEMENTATION_REVIEW_PATH = REPO_ROOT / "docs/fund/strategic-policy-metadata-acquisition-v4-live-run-v1-independent-review-2026-08-09.json"
IMPLEMENTATION_PATH = REPO_ROOT / "services/api/app/fund_policy/strategic_metadata_acquisition_live_run_v1.py"
TESTS_PATH = REPO_ROOT / "services/api/tests/test_strategic_metadata_acquisition_live_run_v1.py"
IMPORT_GUARD_PATH = REPO_ROOT / "services/api/app/fund_policy/strategic_metadata_import_guard_v1.py"

# A later, exact owner run activation must replace both None values.  Keeping them
# unset is the first and effect-free construction-stage gate.
ACTIVATION_PROPOSAL_SHA256: str | None = None
OWNER_RUN_ACCEPTANCE_SHA256: str | None = None
_ACTIVE_IMPORT_GUARD: Any | None = None

PRIVATE_ROOT = Path.home() / ".invest-copilot" / "private" / "metadata-acquisition-v4"
LOCK_PATH = PRIVATE_ROOT / "run.lock"
STATE_PATH = PRIVATE_ROOT / "state.json"
PACKAGE_PATH = PRIVATE_ROOT / "private-package"
COMMITTED_RECEIPT_PATH = PRIVATE_ROOT / "committed-receipt.json"
FAILED_RECEIPT_PATH = PRIVATE_ROOT / "failed-receipt.json"
RECOVERY_RECEIPT_PATH = PRIVATE_ROOT / "recovery-failure-receipt.json"
RECOVERY_RECEIPTS_PATH = PRIVATE_ROOT / "recovery-receipts"
FAILED_TERMINAL_COMMITMENT_PATH = PRIVATE_ROOT / "failed-terminal-commitment.json"

OWNER_PROFILE_ID = "pilot_project_owner_personal_fund"
OWNER_IDENTITY = "contact@example.com"
RUN_ID = "SP2a_metadata_acquisition_2026_08_09_run_1"
REGISTRY_SHA256 = "8c785839deb57efdafdf585df6ca19465abf1e53240b4f12d089f854aab06fd5"
ZERO_HASH = "0" * 64
WIRE_LIMIT = 25_000_000
DECODED_LIMIT = 25_000_000
HEADER_LIMIT = 65_536
WHEEL_UNCOMPRESSED_LIMIT = 100_000_000
WHEEL_COMPRESSION_RATIO_LIMIT = 100
PACKAGE_FILE_LIMIT = 25_000_000
PACKAGE_AGGREGATE_LIMIT = 150_000_000
TARGET_ORDER = tuple(TARGETS)
HASH_RE = re.compile(r"^[0-9a-f]{64}$")
PRIVATE_PACKAGE_NAMES = {
    "candidate-registry.json", "residual-gap-matrix.json", "attempt-ledger.json", "COMMIT.json",
    *(f"raw-target-{index:02d}.bin" for index in range(1, 7)),
}

TERMINAL_STATUSES = (
    "SUCCESS_FIELDS_PROMOTED",
    "SUCCESS_NO_FIELD_PROMOTED",
    "HTTP_OR_TRANSPORT_FAILURE",
    "BODY_REJECTED",
    "IDENTITY_FAILURE",
    "PARSER_FAILURE",
    "CANDIDATE_AMBIGUITY",
    "NOT_ATTEMPTED_GLOBAL_FAILURE",
)
COMMITTABLE_STATUSES = TERMINAL_STATUSES[:-1]
RAW_PRESENT_STATUSES = {
    "SUCCESS_FIELDS_PROMOTED",
    "SUCCESS_NO_FIELD_PROMOTED",
    "BODY_REJECTED",
    "IDENTITY_FAILURE",
    "PARSER_FAILURE",
    "CANDIDATE_AMBIGUITY",
}
STATUS_FAILURES = {
    "SUCCESS_FIELDS_PROMOTED": {None},
    "SUCCESS_NO_FIELD_PROMOTED": {"NO_PROMOTABLE_FIELD"},
    "HTTP_OR_TRANSPORT_FAILURE": {"HTTP_STATUS", "URL_OR_REDIRECT", "TIMEOUT", "HEADER_LIMIT", "WIRE_LIMIT"},
    "BODY_REJECTED": {"CONTENT_ENCODING", "DECODE_LIMIT", "GZIP_INVALID", "MIME_MISMATCH", "BODY_SAFETY"},
    "IDENTITY_FAILURE": {"IDENTITY_MISSING", "IDENTITY_AMBIGUOUS"},
    "PARSER_FAILURE": {"PARSER_REJECTED"},
    "CANDIDATE_AMBIGUITY": {"FIELD_AMBIGUOUS"},
}
GLOBAL_FAILURES = {
    "GOVERNANCE_FAILURE", "LOCK_OR_STATE_FAILURE", "NETWORK_CLIENT_FAILURE",
    "GLOBAL_TRANSPORT_CONTRACT_FAILURE", "PACKAGE_DURABILITY_FAILURE", "RECOVERY_FAILURE",
}
AUTHORITY = {
    "PIT_use": False, "SP2b": False, "admission": False, "allocation": False,
    "calibration": False, "deployment": False, "feature_construction": False,
    "metadata_admitted": False, "orders": False, "run_execution_completed": True,
    "selection": False, "trades": False,
}
NORMALIZED_AUTHORITY = {**AUTHORITY, "run_execution_completed": None}
NORMALIZED_AUTHORITY.pop("run_execution_completed")
FAILED_AUTHORITY = {**AUTHORITY, "run_execution_completed": False}

PROPOSAL_AUTHORITY = {
    "PIT_use": False, "admission": False, "allocation": False, "calibration": False,
    "deployment": False, "economic_value_use": False, "external_entitlement_read": False,
    "feature_construction": False, "one_bounded_six_target_public_document_run": True,
    "orders": False, "provider_contact_other_than_exact_GETs": False, "selection": False,
    "trades": False,
}
PROPOSAL_BINDING_KEYS = {
    "live_run_design_v3_sha256", "live_run_design_v3_review_sha256",
    "owner_construction_acceptance_sha256", "implementation_sha256", "tests_sha256",
    "dependency_contract_sha256", "implementation_review_sha256", "canonical_registry_sha256",
}
COMMIT_KEYS = {
    "schema_version", "artifact", "owner_profile_id", "run_id", "live_run_design_sha256",
    "live_run_design_review_sha256", "owner_construction_acceptance_sha256",
    "activation_proposal_sha256", "owner_run_acceptance_sha256", "implementation_sha256",
    "tests_sha256", "dependency_contract_sha256", "implementation_review_sha256",
    "registry_sha256", "terminal_state", "present_files", "absent_raw_files",
    "target_terminal_records", "attempt_records", "authority", "internal_package_hash",
}
TARGET_RECORD_KEYS = {
    "target_id", "ordinal", "status", "raw_presence", "raw_sha256",
    "observed_wire_bytes", "observed_decoded_bytes", "stored_raw_bytes",
    "HTTP_accepted", "identity_passed", "parser_completed", "candidate_count", "failure_class",
}
ATTEMPT_KEYS = {
    "target_id", "ordinal", "request_started", "request_count", "HTTP_accepted",
    "observed_wire_bytes", "observed_decoded_bytes", "stored_raw_bytes", "raw_sha256",
    "terminal_status", "failure_class",
}
COMMON_KEYS = {
    "schema_version", "artifact", "owner_profile_id", "run_id", "activation_proposal_sha256",
    "owner_run_acceptance_sha256", "registry_sha256", "authority",
}
PROMOTED_FIELD_KEYS = {"field_name", "state", "normalized_string", "raw_sha256", "source_locator"}
PROMOTED_FIELDS = {"provider_and_identifier", "return_type_and_distribution_reinvestment"}
ALL_FIELDS = {
    "exact_product_benchmark_name_and_version_chain", "methodology_versions_and_effective_dates",
    *PROMOTED_FIELDS,
}
TARGET_FAILURES = set().union(*STATUS_FAILURES.values()) - {None}
IDENTITY_AMBIGUOUS_REACHABLE = False
_UNSAFE_PDF_NAME = re.compile(rb"(?i)/(?:encrypt|javascript|js|openaction|aa|objstm)\b")
PARSER_RESULT_KEYS = {
    "target_id", "wire_sha256", "decoded_sha256", "wire_count", "decoded_count",
    "content_encoding", "parser_version", "status", "failure_class",
    "identity_gate_passed", "fields",
}
PARSER_FIELD_KEYS = {
    "field_name", "state", "normalized_string", "wire_sha256", "decoded_sha256",
    "parser_version", "source_locator",
}
PARSER_LOCATOR_KEYS = {"document_kind", "ordinal", "label"}
ACCEPTED_PARSER_VERSION = "metadata-byte-parser:v9:detached-DOM-safe"
IMPLEMENTATION_REVIEW_AUTHORITY = {
    "database_or_private_value_query": False,
    "network_or_public_document_run": False,
    "external_entitlement_read": False,
    "reconciliation_execution": False,
    "PIT_use": False,
    "calibration": False,
    "selection": False,
    "admission": False,
    "allocation": False,
    "deployment": False,
    "orders": False,
    "trades": False,
    "eligible_for_exact_owner_run_activation": True,
}
IMPLEMENTATION_REVIEW_KEYS = {
    "schema_version", "artifact", "owner_profile_id", "run_id", "reviewer",
    "review_mode", "governance_bindings", "reviewed_files", "findings",
    "severity_counts", "disposition", "authority",
}


class MetadataRunActivationClosed(RuntimeError):
    """Raised before any effect when the separately governed run is not active."""


class _BodyContractError(ValueError):
    """Stable local classification boundary around the accepted untyped parser."""

    def __init__(self, code: str) -> None:
        super().__init__("body contract rejected")
        self.code = code


class _HeaderBoundedReader:
    """Bound response headers while http.client is still parsing them."""

    def __init__(self, wrapped: Any) -> None:
        self._wrapped = wrapped
        self._remaining = HEADER_LIMIT
        self._headers_complete = False

    def readline(self, limit: int = -1) -> bytes:
        if self._headers_complete:
            return self._wrapped.readline(limit)
        bounded = self._remaining + 1 if limit < 0 else min(limit, self._remaining + 1)
        line = self._wrapped.readline(bounded)
        self._remaining -= len(line)
        if self._remaining < 0:
            raise http.client.LineTooLong("aggregate response headers")
        return line

    def __getattr__(self, name: str) -> Any:
        return getattr(self._wrapped, name)


class _HeaderBoundedHTTPResponse(http.client.HTTPResponse):
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.fp = _HeaderBoundedReader(self.fp)

    def begin(self) -> None:
        super().begin()
        self.fp._headers_complete = True


def _sha256(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _canonical_bytes(value: Any) -> bytes:
    return json.dumps(value, allow_nan=False, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode()


def _require_exact_keys(value: Mapping[str, Any], keys: set[str], message: str) -> None:
    if not isinstance(value, Mapping) or set(value) != keys:
        raise ValueError(message)


def _require_hash(value: Any, message: str = "hash differs") -> str:
    if not isinstance(value, str) or HASH_RE.fullmatch(value) is None:
        raise ValueError(message)
    return value


def _require_integer(value: Any, message: str, *, minimum: int = 0) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise ValueError(message)
    return value


def _require_sorted_mapping(value: Any, message: str) -> Mapping[str, Any]:
    if not isinstance(value, dict) or list(value) != sorted(value) or any(not isinstance(key, str) for key in value):
        raise ValueError(message)
    return value


def _relative_posix_path(value: Any, message: str, *, basename_only: bool = False) -> str:
    if not isinstance(value, str) or not value or not value.isascii() or "\\" in value:
        raise ValueError(message)
    parts = value.split("/")
    if any(part in {"", ".", ".."} for part in parts) or (basename_only and len(parts) != 1):
        raise ValueError(message)
    return value


def private_package_tree_manifest(files: Mapping[str, bytes]) -> dict[str, Any]:
    """Build the v13 preimage for a closed in-memory private package tree."""

    validate_terminal_package(files)
    nodes = []
    for name in sorted(files):
        body = files[name]
        _relative_posix_path(name, "private package path differs", basename_only=True)
        if not isinstance(body, bytes):
            raise ValueError("private package bytes differ")
        nodes.append({
            "path": name, "node_type": "REGULAR_FILE", "mode": 0o600,
            "size": len(body), "sha256": _sha256(body),
        })
    return {
        "schema_version": "1.0",
        "artifact": "strategic_policy_metadata_acquisition_v4_private_package_tree_manifest",
        "root_label": "private-package",
        "nodes": nodes,
    }


def validate_private_package_tree_manifest(value: Mapping[str, Any], files: Mapping[str, bytes]) -> dict[str, Any]:
    _require_exact_keys(value, {"schema_version", "artifact", "root_label", "nodes"}, "private package tree manifest schema differs")
    if (value["schema_version"], value["artifact"], value["root_label"]) != (
        "1.0", "strategic_policy_metadata_acquisition_v4_private_package_tree_manifest", "private-package",
    ):
        raise ValueError("private package tree manifest identity differs")
    if value != private_package_tree_manifest(files):
        raise ValueError("private package tree manifest differs")
    return dict(value)


def _validate_file_record(value: Mapping[str, Any], *, distribution: bool = True) -> None:
    keys = {"sha256", "size", "mode", "distribution"} if distribution else {"normalized_absolute_path", "sha256", "size", "mode"}
    _require_exact_keys(value, keys, "runtime file record schema differs")
    _require_hash(value["sha256"], "runtime file hash differs")
    _require_integer(value["size"], "runtime file size differs")
    mode = _require_integer(value["mode"], "runtime file mode differs")
    if mode > 0o777:
        raise ValueError("runtime file mode differs")
    if distribution and (not isinstance(value["distribution"], str) or _normalized_distribution(value["distribution"]) != value["distribution"]):
        raise ValueError("runtime file distribution differs")
    if not distribution and (
        not isinstance(value["normalized_absolute_path"], str)
        or not Path(value["normalized_absolute_path"]).is_absolute()
        or os.path.normpath(value["normalized_absolute_path"]) != value["normalized_absolute_path"]
    ):
        raise ValueError("stdlib path differs")


def _validate_distribution_record(name: str, value: Mapping[str, Any]) -> None:
    keys = {
        "normalized_name", "version", "selected_wheel_filename", "selected_wheel_sha256",
        "wheel_tags", "wheel_RECORD_sha256", "wheel_members", "installation_generated_files", "import_origins",
    }
    _require_exact_keys(value, keys, "installed distribution schema differs")
    if value["normalized_name"] != name or _normalized_distribution(name) != name:
        raise ValueError("installed distribution name differs")
    if not isinstance(value["version"], str) or not value["version"]:
        raise ValueError("selected wheel identity differs")
    _, parsed_tags, expected_dist_info, expected_data_root = _validated_wheel_identity(name, value)
    _require_hash(value["selected_wheel_sha256"], "selected wheel hash differs")
    _require_hash(value["wheel_RECORD_sha256"], "wheel RECORD hash differs")
    tags = value["wheel_tags"]
    if not isinstance(tags, list) or tags != parsed_tags:
        raise ValueError("wheel tags differ")
    members = _require_sorted_mapping(value["wheel_members"], "wheel members differ")
    generated = _require_sorted_mapping(value["installation_generated_files"], "generated files differ")
    origins = _require_sorted_mapping(value["import_origins"], "distribution import origins differ")
    installed_paths: set[str] = set()
    required_metadata = {
        f"{expected_dist_info}/METADATA", f"{expected_dist_info}/WHEEL", f"{expected_dist_info}/RECORD",
    }
    if not required_metadata <= set(members):
        raise ValueError("wheel canonical dist-info members differ")
    for archive_path, record in members.items():
        _relative_posix_path(archive_path, "wheel member path differs")
        if ".dist-info/" in archive_path and archive_path.split("/", 1)[0] != expected_dist_info:
            raise ValueError("wheel dist-info identity root differs")
        _require_exact_keys(record, {"sha256", "size", "installed_path"}, "wheel member record differs")
        _require_hash(record["sha256"], "wheel member hash differs")
        _require_integer(record["size"], "wheel member size differs")
        installed_paths.add(_relative_posix_path(record["installed_path"], "wheel installed path differs"))
        if record["installed_path"] != _normative_wheel_install_path(archive_path, expected_data_root):
            raise ValueError("wheel normative installation mapping differs")
        if record["installed_path"].endswith((".pyc", ".pyo")) or "__pycache__" in record["installed_path"].split("/"):
            raise ValueError("bytecode prohibited")
    for path, record in generated.items():
        installed_paths.add(_relative_posix_path(path, "generated file path differs"))
        _require_exact_keys(record, {"sha256", "size", "mode", "generation_rule"}, "generated file record differs")
        _require_hash(record["sha256"], "generated file hash differs")
        _require_integer(record["size"], "generated file size differs")
        _require_integer(record["mode"], "generated file mode differs")
        _generated_rule_bytes(path, record["generation_rule"], expected_dist_info)
    if len(installed_paths) != len(members) + len(generated):
        raise ValueError("installed file mapping collides")
    for module, path in origins.items():
        if not isinstance(module, str) or not module or _relative_posix_path(path, "import origin path differs") not in installed_paths:
            raise ValueError("distribution import origin differs")


def _generated_rule_bytes(path: str, rule: Any, expected_dist_info: str) -> bytes:
    if path not in {f"{expected_dist_info}/INSTALLER", f"{expected_dist_info}/REQUESTED"}:
        raise ValueError("generated installer metadata path differs")
    if rule == "empty_file":
        return b""
    if isinstance(rule, str) and rule.startswith("literal_base64url:"):
        encoded = rule.removeprefix("literal_base64url:")
        if not encoded or not re.fullmatch(r"[A-Za-z0-9_-]+", encoded):
            raise ValueError("generated file rule differs")
        try:
            body = base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4))
        except (ValueError, TypeError) as exc:
            raise ValueError("generated file rule differs") from exc
        if len(body) > 4096:
            raise ValueError("generated file rule differs")
        return body
    raise ValueError("generated file rule differs")


def _normative_wheel_install_path(archive_path: str, expected_data_root: str) -> str:
    first, separator, remainder = archive_path.partition("/")
    if not separator or not first.endswith(".data"):
        return archive_path
    if first != expected_data_root:
        raise ValueError("wheel data identity root differs")
    scheme, separator, relative = remainder.partition("/")
    if not separator or scheme not in {"purelib", "platlib"}:
        raise ValueError("wheel data installation scheme prohibited")
    return _relative_posix_path(relative, "wheel installed path differs")


def _validated_wheel_identity(name: str, distribution: Mapping[str, Any]) -> tuple[str, list[str], str, str]:
    filename = _validated_wheel_identity_from_filename(distribution.get("selected_wheel_filename"))
    try:
        parsed_name, parsed_version, _, tags = parse_wheel_filename(filename)
    except (InvalidWheelFilename, TypeError) as exc:
        raise ValueError("selected wheel filename differs") from exc
    normalized_name = str(parsed_name)
    version = str(parsed_version)
    if normalized_name != name or distribution.get("normalized_name") != name or version != distribution.get("version"):
        raise ValueError("selected wheel distribution identity differs")
    rendered_tags = sorted(str(tag) for tag in tags)
    stem = f"{normalized_name.replace('-', '_')}-{version}"
    return filename, rendered_tags, f"{stem}.dist-info", f"{stem}.data"


def validate_wheel_runtime_manifest(distribution: Mapping[str, Any], wheel_bytes: bytes) -> dict[str, Any]:
    """Reconstruct a v12 wheel-member manifest from authenticated in-memory bytes."""

    if not isinstance(wheel_bytes, bytes) or len(wheel_bytes) > 50_000_000:
        raise ValueError("wheel bytes differ")
    if _sha256(wheel_bytes) != distribution.get("selected_wheel_sha256"):
        raise ValueError("selected wheel bytes differ")
    filename, tags, expected_dist_info, expected_data_root = _validated_wheel_identity(str(distribution.get("normalized_name", "")), distribution)
    if distribution.get("selected_wheel_filename") != filename or distribution.get("wheel_tags") != tags:
        raise ValueError("selected wheel tags differ")
    try:
        archive = zipfile.ZipFile(io.BytesIO(wheel_bytes))
        infos = archive.infolist()
    except (OSError, zipfile.BadZipFile) as exc:
        raise ValueError("wheel archive differs") from exc
    if not infos or len(infos) > 10_000:
        raise ValueError("wheel member count differs")
    aggregate_uncompressed = sum(info.file_size for info in infos)
    aggregate_compressed = sum(info.compress_size for info in infos)
    if aggregate_uncompressed > WHEEL_UNCOMPRESSED_LIMIT:
        raise ValueError("wheel aggregate uncompressed limit differs")
    if aggregate_uncompressed and (
        aggregate_compressed <= 0
        or aggregate_uncompressed > aggregate_compressed * WHEEL_COMPRESSION_RATIO_LIMIT
        or any(info.file_size and (info.compress_size <= 0 or info.file_size > info.compress_size * WHEEL_COMPRESSION_RATIO_LIMIT) for info in infos)
    ):
        raise ValueError("wheel compression ratio differs")
    observed: dict[str, dict[str, Any]] = {}
    record_names = []
    with archive:
        for info in infos:
            name = _relative_posix_path(info.filename, "wheel archive path differs")
            file_type = (info.external_attr >> 16) & 0o170000
            if info.is_dir() or file_type == stat.S_IFLNK or name in observed or info.file_size > 25_000_000:
                raise ValueError("wheel archive member differs")
            body = archive.read(info)
            if len(body) != info.file_size:
                raise ValueError("wheel archive size differs")
            observed[name] = {"sha256": _sha256(body), "size": len(body)}
            if name.endswith(".dist-info/RECORD"):
                record_names.append(name)
        dist_info_roots = {name.split("/", 1)[0] for name in observed if ".dist-info/" in name}
        expected_record = f"{expected_dist_info}/RECORD"
        if len(record_names) != 1 or record_names[0] != expected_record or dist_info_roots != {expected_dist_info}:
            raise ValueError("wheel RECORD selection differs")
        metadata_path = f"{expected_dist_info}/METADATA"
        wheel_path = f"{expected_dist_info}/WHEEL"
        required_metadata = {metadata_path, wheel_path, expected_record}
        if not required_metadata <= set(observed):
            raise ValueError("wheel canonical dist-info members differ")
        metadata_bytes = archive.read(metadata_path)
        wheel_metadata_bytes = archive.read(wheel_path)
        record_bytes = archive.read(record_names[0])
    dependency_metadata = _validate_wheel_headers(
        distribution, metadata_bytes, wheel_metadata_bytes, tags, tuple(observed)
    )
    if _sha256(record_bytes) != distribution.get("wheel_RECORD_sha256"):
        raise ValueError("wheel RECORD hash differs")
    expected = distribution.get("wheel_members")
    if not isinstance(expected, dict) or set(expected) != set(observed):
        raise ValueError("wheel member universe differs")
    for name, record in expected.items():
        if {"sha256": record.get("sha256"), "size": record.get("size")} != observed[name]:
            raise ValueError("wheel member bytes differ")
        if record.get("installed_path") != _normative_wheel_install_path(name, expected_data_root):
            raise ValueError("wheel normative installation mapping differs")
    try:
        rows = list(csv.reader(io.StringIO(record_bytes.decode("utf-8", errors="strict"), newline="")))
    except (UnicodeDecodeError, csv.Error) as exc:
        raise ValueError("wheel RECORD encoding differs") from exc
    if len(rows) != len(observed) or any(len(row) != 3 for row in rows):
        raise ValueError("wheel RECORD rows differ")
    seen = set()
    for path, digest, size in rows:
        if path not in observed or path in seen:
            raise ValueError("wheel RECORD path differs")
        seen.add(path)
        if path == record_names[0]:
            if digest or size:
                raise ValueError("wheel RECORD self row differs")
            continue
        encoded = base64.urlsafe_b64encode(bytes.fromhex(observed[path]["sha256"])).rstrip(b"=").decode("ascii")
        if digest != f"sha256={encoded}" or size != str(observed[path]["size"]):
            raise ValueError("wheel RECORD member differs")
    return dependency_metadata


def _single_header(message: Any, name: str) -> str:
    values = message.get_all(name, failobj=[])
    if len(values) != 1 or not isinstance(values[0], str) or not values[0].strip():
        raise ValueError(f"wheel {name} header differs")
    return values[0].strip()


def _validate_wheel_headers(
    distribution: Mapping[str, Any], metadata_bytes: bytes, wheel_bytes: bytes,
    filename_tags: Sequence[str], archive_names: Sequence[str],
) -> dict[str, Any]:
    parser = email.parser.BytesParser(policy=email.policy.default)
    metadata = parser.parsebytes(metadata_bytes)
    wheel = parser.parsebytes(wheel_bytes)
    if metadata.defects or wheel.defects:
        raise ValueError("wheel RFC header syntax differs")
    metadata_version = _single_header(metadata, "Metadata-Version")
    if metadata_version not in {"2.1", "2.2", "2.3", "2.4"}:
        raise ValueError("wheel Metadata-Version differs")
    declared_name = _single_header(metadata, "Name")
    declared_version = _single_header(metadata, "Version")
    if not declared_name.isascii() or _normalized_distribution(declared_name) != distribution["normalized_name"]:
        raise ValueError("wheel METADATA Name differs")
    try:
        canonical_version = str(Version(declared_version))
    except InvalidVersion as exc:
        raise ValueError("wheel METADATA Version differs") from exc
    if canonical_version != distribution["version"] or declared_version != distribution["version"]:
        raise ValueError("wheel METADATA Version differs")
    if _single_header(wheel, "Wheel-Version") != "1.0":
        raise ValueError("wheel Wheel-Version differs")
    purelib_header = _single_header(wheel, "Root-Is-Purelib").casefold()
    if purelib_header not in {"true", "false"}:
        raise ValueError("wheel Root-Is-Purelib differs")
    wheel_tags = [value.strip() for value in wheel.get_all("Tag", failobj=[])]
    if not wheel_tags or len(wheel_tags) != len(set(wheel_tags)) or sorted(wheel_tags) != list(filename_tags) or sorted(wheel_tags) != distribution["wheel_tags"]:
        raise ValueError("wheel WHEEL Tag set differs")
    data_schemes = {
        name.split("/", 2)[1]
        for name in archive_names
        if name.split("/", 1)[0].endswith(".data") and len(name.split("/", 2)) == 3
    }
    all_tags_pure = all(tag.rsplit("-", 1)[-1] == "any" for tag in filename_tags)
    if purelib_header == "true":
        if not all_tags_pure or "platlib" in data_schemes:
            raise ValueError("wheel Root-Is-Purelib mapping differs")
    elif all_tags_pure or "purelib" in data_schemes:
        raise ValueError("wheel Root-Is-Purelib mapping differs")
    return _parse_wheel_dependency_metadata(distribution, metadata)


def _parse_wheel_dependency_metadata(
    distribution: Mapping[str, Any], metadata: Any,
) -> dict[str, Any]:
    raw_python = _single_header(metadata, "Requires-Python")
    try:
        requires_python = SpecifierSet(raw_python)
    except InvalidSpecifier as exc:
        raise ValueError("wheel Requires-Python differs") from exc
    requirements = []
    for raw in metadata.get_all("Requires-Dist", failobj=[]):
        if not isinstance(raw, str) or not raw.strip():
            raise ValueError("wheel Requires-Dist differs")
        try:
            requirement = Requirement(raw)
        except InvalidRequirement as exc:
            raise ValueError("wheel Requires-Dist differs") from exc
        if requirement.url is not None:
            raise ValueError("wheel Requires-Dist direct URL prohibited")
        normalized = _normalized_distribution(requirement.name)
        if requirement.name != normalized:
            raise ValueError("wheel Requires-Dist normalized key differs")
        if requirement.extras:
            raise ValueError("wheel Requires-Dist unsupported extra")
        _validate_marker_variables(requirement)
        requirements.append(requirement)
    return {"requires_python": requires_python, "requirements": tuple(requirements)}


def _marker_variables(node: Any) -> set[str]:
    variables: set[str] = set()
    if isinstance(node, list):
        for item in node:
            variables.update(_marker_variables(item))
    elif isinstance(node, tuple):
        for item in node:
            if item.__class__.__name__ == "Variable" and isinstance(getattr(item, "value", None), str):
                variables.add(item.value)
            elif isinstance(item, (list, tuple)):
                variables.update(_marker_variables(item))
    return variables


def _validate_marker_variables(requirement: Requirement) -> None:
    if requirement.marker is None:
        return
    allowed = {
        "implementation_name", "implementation_version", "platform_machine",
        "platform_python_implementation", "platform_system", "python_full_version",
        "python_version", "sys_platform", "os_name", "extra",
    }
    markers = getattr(requirement.marker, "_markers", None)
    variables = _marker_variables(markers)
    if not variables or not variables <= allowed:
        raise ValueError("wheel Requires-Dist marker environment differs")


def _bound_marker_environment(runtime: Mapping[str, Any]) -> dict[str, str]:
    implementation = runtime["python_implementation"]
    if implementation != "CPython":
        raise ValueError("bound marker implementation must be CPython")
    version = runtime["python_version"]
    try:
        parsed_version = Version(version)
    except InvalidVersion as exc:
        raise ValueError("bound Python version differs") from exc
    if re.fullmatch(r"(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)", version) is None or str(parsed_version) != version:
        raise ValueError("bound Python version differs")
    system = runtime["platform_system"]
    platform_values = {
        "Darwin": ("posix", "darwin"),
        "Linux": ("posix", "linux"),
        "Windows": ("nt", "win32"),
    }
    if system not in platform_values:
        raise ValueError("bound marker platform differs")
    os_name, sys_platform = platform_values[system]
    return {
        "implementation_name": "cpython",
        "implementation_version": version,
        "platform_machine": runtime["platform_machine"],
        "platform_python_implementation": implementation,
        "platform_system": system,
        "python_full_version": version,
        "python_version": ".".join(str(part) for part in parsed_version.release[:2]),
        "sys_platform": sys_platform,
        "os_name": os_name,
        "extra": "",
    }


def _validate_wheel_dependency_closure(
    dependency: Mapping[str, Any],
    locked: Mapping[str, tuple[str, str, frozenset[str]]],
    parsed: Mapping[str, Mapping[str, Any]],
    roots: set[str],
) -> None:
    distributions = dependency["installed_distributions"]
    universe = set(distributions)
    if set(locked) != universe or set(parsed) != universe:
        raise ValueError("wheel dependency universe differs")
    if not roots or not roots <= universe:
        raise ValueError("wheel dependency roots differ")
    environment = _bound_marker_environment(dependency["interpreter_runtime"])
    bound_python = environment["python_full_version"]
    for name, metadata in parsed.items():
        if not metadata["requires_python"].contains(bound_python, prereleases=True):
            raise ValueError("wheel Requires-Python excludes bound interpreter")
        if distributions[name]["version"] != locked[name][1]:
            raise ValueError("installed and lock version differ")
    closure = set(roots)
    pending = list(sorted(roots, reverse=True))
    while pending:
        name = pending.pop()
        for requirement in parsed[name]["requirements"]:
            if requirement.marker is not None and not requirement.marker.evaluate(environment=environment):
                continue
            required = _normalized_distribution(requirement.name)
            if required != requirement.name:
                raise ValueError("wheel Requires-Dist normalized key differs")
            if required not in universe or required not in locked:
                raise ValueError("active wheel dependency missing")
            version = locked[required][1]
            try:
                satisfies = not requirement.specifier or requirement.specifier.contains(version, prereleases=True)
            except InvalidVersion as exc:
                raise ValueError("locked dependency version differs") from exc
            if not satisfies:
                raise ValueError("active wheel dependency version mismatch")
            if required not in closure:
                closure.add(required)
                pending.append(required)
    if closure != universe:
        raise ValueError("installed or locked distribution is undeclared or extra")


def validate_dependency_contract_v2(value: Mapping[str, Any]) -> dict[str, Any]:
    """Validate the exact v14 successor schema without inspecting a live runtime."""

    keys = {
        "schema_version", "artifact", "entrypoint", "project_files", "requirements_lock",
        "interpreter_runtime", "installed_distributions", "runtime_authentication", "dynamic_entrypoints",
    }
    _require_exact_keys(value, keys, "dependency contract successor schema differs")
    fixed = (value["schema_version"], value["artifact"], value["entrypoint"], value["dynamic_entrypoints"])
    if fixed != (
        "2.0", "strategic_policy_metadata_acquisition_v4_live_run_dependency_contract",
        "app.fund_policy.strategic_metadata_acquisition_live_run_v1.execute_authorized_run", [],
    ):
        raise ValueError("dependency contract successor identity differs")
    project = _require_sorted_mapping(value["project_files"], "project files differ")
    for path, digest in project.items():
        _relative_posix_path(path, "project path differs")
        _require_hash(digest, "project file hash differs")
    guard_relative = str(IMPORT_GUARD_PATH.relative_to(REPO_ROOT))
    if guard_relative not in project:
        raise ValueError("import guard missing from project closure")
    _require_exact_keys(value["requirements_lock"], {"path", "sha256"}, "requirements lock schema differs")
    _relative_posix_path(value["requirements_lock"]["path"], "requirements lock path differs")
    _require_hash(value["requirements_lock"]["sha256"], "requirements lock hash differs")
    runtime = value["interpreter_runtime"]
    _require_exact_keys(runtime, {"python_implementation", "python_version", "python_executable_sha256", "platform_system", "platform_machine", "uv_version"}, "interpreter runtime schema differs")
    _require_hash(runtime["python_executable_sha256"], "interpreter hash differs")
    if any(not isinstance(runtime[key], str) or not runtime[key] for key in runtime if key != "python_executable_sha256"):
        raise ValueError("interpreter runtime differs")
    if runtime["python_implementation"] != "CPython":
        raise ValueError("interpreter runtime must be CPython")
    marker_environment = _bound_marker_environment(runtime)
    if marker_environment["implementation_version"] != runtime["python_version"]:
        raise ValueError("bound CPython implementation version differs")
    distributions = _require_sorted_mapping(value["installed_distributions"], "installed distributions differ")
    if not distributions:
        raise ValueError("installed distributions empty")
    import_modules: set[str] = set()
    for name, record in distributions.items():
        _validate_distribution_record(name, record)
        modules = set(record["import_origins"])
        if import_modules & modules:
            raise ValueError("duplicate distribution import origin differs")
        import_modules.update(modules)
    authentication = value["runtime_authentication"]
    auth_keys = {"site_packages_root", "site_packages_directories", "site_packages_files", "stdlib_files", "builtin_modules", "frozen_modules", "import_guard"}
    _require_exact_keys(authentication, auth_keys, "runtime authentication schema differs")
    root = authentication["site_packages_root"]
    if not isinstance(root, str) or not Path(root).is_absolute() or os.path.normpath(root) != root:
        raise ValueError("site-packages root differs")
    directories = _require_sorted_mapping(authentication["site_packages_directories"], "site-packages directories differ")
    for path, record in directories.items():
        _relative_posix_path(path, "site-packages directory differs")
        _require_exact_keys(record, {"mode"}, "directory record schema differs")
        _require_integer(record["mode"], "directory mode differs")
    files = _require_sorted_mapping(authentication["site_packages_files"], "site-packages files differ")
    for path, record in files.items():
        _relative_posix_path(path, "site-packages file path differs")
        if path.endswith((".pyc", ".pyo")) or "__pycache__" in path.split("/"):
            raise ValueError("bytecode prohibited")
        _validate_file_record(record)
        if record["distribution"] not in distributions:
            raise ValueError("site-packages distribution differs")
    wheel_files: dict[str, tuple[str, Mapping[str, Any], bool]] = {}
    for distribution_name, distribution in distributions.items():
        for record in distribution["wheel_members"].values():
            wheel_files[record["installed_path"]] = (distribution_name, record, False)
        for path, record in distribution["installation_generated_files"].items():
            wheel_files[path] = (distribution_name, record, True)
    if set(files) != set(wheel_files):
        raise ValueError("site-packages file universe differs")
    for path, (distribution_name, source, generated) in wheel_files.items():
        installed = files[path]
        if installed["distribution"] != distribution_name or installed["sha256"] != source["sha256"] or installed["size"] != source["size"]:
            raise ValueError("wheel-derived installed file differs")
        if generated and installed["mode"] != source["mode"]:
            raise ValueError("generated installed mode differs")
    stdlib = _require_sorted_mapping(authentication["stdlib_files"], "stdlib files differ")
    for module, record in stdlib.items():
        if not isinstance(module, str) or not module:
            raise ValueError("stdlib module differs")
        _validate_file_record(record, distribution=False)
    for key in ("builtin_modules", "frozen_modules"):
        names = authentication[key]
        if not isinstance(names, list) or names != sorted(set(names)) or any(not isinstance(name, str) or not name for name in names):
            raise ValueError(f"{key} differs")
    if set(authentication["builtin_modules"]) & set(authentication["frozen_modules"]):
        raise ValueError("builtin and frozen modules overlap")
    guard = authentication["import_guard"]
    _require_exact_keys(guard, {"implementation_path", "implementation_sha256", "policy_sha256"}, "import guard schema differs")
    if guard["implementation_path"] != guard_relative or guard["implementation_sha256"] != project[guard_relative]:
        raise ValueError("import guard implementation binding differs")
    _require_hash(guard["implementation_sha256"], "import guard hash differs")
    if guard["policy_sha256"] != _import_guard.policy_sha256(authentication):
        raise ValueError("runtime manifest policy hash differs")
    return json.loads(_canonical_bytes(value))


def validate_runtime_origin_snapshot(
    runtime_authentication: Mapping[str, Any], observed: Mapping[str, Mapping[str, Any]],
) -> None:
    """Compare synthetic or live stdlib/builtin/frozen origins to the v14 policy."""

    expected_names = set(runtime_authentication["stdlib_files"]) | set(runtime_authentication["builtin_modules"]) | set(runtime_authentication["frozen_modules"])
    _require_sorted_mapping(observed, "runtime origin snapshot differs")
    if set(observed) != expected_names:
        raise ValueError("runtime origin universe differs")
    for name in runtime_authentication["builtin_modules"]:
        if observed[name] != {"origin": "built-in"}:
            raise ValueError("builtin origin differs")
    for name in runtime_authentication["frozen_modules"]:
        if observed[name] != {"origin": "frozen"}:
            raise ValueError("frozen origin differs")
    for name, expected in runtime_authentication["stdlib_files"].items():
        record = observed[name]
        _require_exact_keys(record, {"origin", "sha256", "size", "mode"}, "stdlib origin record differs")
        if record != {
            "origin": expected["normalized_absolute_path"], "sha256": expected["sha256"],
            "size": expected["size"], "mode": expected["mode"],
        }:
            raise ValueError("stdlib origin differs")


def _load_canonical(path: Path, *, expected_hash: str | None = None) -> tuple[dict[str, Any], bytes]:
    try:
        body = path.read_bytes()
    except (FileNotFoundError, OSError) as exc:
        raise MetadataRunActivationClosed("metadata run activation remains closed") from exc
    if expected_hash is not None and _sha256(body) != expected_hash:
        raise ValueError("governance artifact changed")
    try:
        value = json.loads(body)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("governance artifact invalid") from exc
    if not isinstance(value, dict) or _canonical_bytes(value) != body:
        raise ValueError("governance artifact is not canonical")
    return value, body


def canonical_registry() -> dict[str, Any]:
    targets = []
    for target_id, item in TARGETS.items():
        targets.append({"target_id": target_id, **item})
    registry = {"target_order": list(TARGET_ORDER), "targets": targets}
    if _sha256(_canonical_bytes(registry)) != REGISTRY_SHA256:
        raise ValueError("canonical registry differs")
    return registry


def _validate_construction_chain() -> None:
    for path, digest in (
        *DESIGN_CHAIN, (DESIGN_REVIEW_PATH, DESIGN_REVIEW_SHA256),
        (CONSTRUCTION_ACCEPTANCE_PATH, CONSTRUCTION_ACCEPTANCE_SHA256), (PARSER_PATH, PARSER_SHA256),
    ):
        if _sha256(path.read_bytes()) != digest:
            raise ValueError("construction binding differs")
    if not callable(_accepted_parser.stream_and_process_v10):
        raise ValueError("accepted parser unavailable")
    canonical_registry()


def _validate_proposal(value: Mapping[str, Any]) -> None:
    _require_exact_keys(value, {"schema_version", "artifact", "owner_profile_id", "run_id", "bindings", "authorization"}, "proposal schema differs")
    if (value["schema_version"], value["artifact"], value["owner_profile_id"], value["run_id"]) != (
        "1.0", "strategic_policy_metadata_acquisition_v4_live_run_activation_proposal", OWNER_PROFILE_ID, RUN_ID,
    ):
        raise ValueError("proposal identity differs")
    _require_exact_keys(value["bindings"], PROPOSAL_BINDING_KEYS, "proposal bindings differ")
    for item in value["bindings"].values():
        _require_hash(item, "proposal binding hash differs")
    if value["bindings"]["live_run_design_v3_sha256"] != DESIGN_SHA256:
        raise ValueError("proposal design binding differs")
    if value["bindings"]["live_run_design_v3_review_sha256"] != DESIGN_REVIEW_SHA256:
        raise ValueError("proposal review binding differs")
    if value["bindings"]["owner_construction_acceptance_sha256"] != CONSTRUCTION_ACCEPTANCE_SHA256:
        raise ValueError("proposal construction binding differs")
    if value["bindings"]["canonical_registry_sha256"] != REGISTRY_SHA256:
        raise ValueError("proposal registry binding differs")
    if value["authorization"] != PROPOSAL_AUTHORITY:
        raise ValueError("proposal authority differs")


def _validate_owner_run_acceptance(value: Mapping[str, Any], proposal_hash: str) -> None:
    keys = {"schema_version", "artifact", "owner_profile_id", "owner_identity", "run_id", "accepted_proposal", "owner_statement", "authorization"}
    _require_exact_keys(value, keys, "owner run acceptance schema differs")
    if (value["schema_version"], value["artifact"], value["owner_profile_id"], value["owner_identity"], value["run_id"]) != (
        "1.0", "strategic_policy_metadata_acquisition_v4_live_run_owner_acceptance",
        OWNER_PROFILE_ID, OWNER_IDENTITY, RUN_ID,
    ):
        raise ValueError("owner run acceptance identity differs")
    _require_exact_keys(value["accepted_proposal"], {"path", "sha256"}, "accepted proposal schema differs")
    if value["accepted_proposal"] != {"path": str(ACTIVATION_PROPOSAL_PATH.relative_to(REPO_ROOT)), "sha256": proposal_hash}:
        raise ValueError("accepted proposal differs")
    statement = value["owner_statement"]
    if not isinstance(statement, str) or proposal_hash not in statement or "private" not in statement.casefold():
        raise ValueError("owner statement does not bind proposal and private archival")
    if value["authorization"] != PROPOSAL_AUTHORITY:
        raise ValueError("owner run authority differs")


def _validate_dependency_and_review(bindings: Mapping[str, str]) -> None:
    if _sha256(IMPLEMENTATION_PATH.read_bytes()) != bindings["implementation_sha256"]:
        raise ValueError("implementation self-binding differs")
    if _sha256(TESTS_PATH.read_bytes()) != bindings["tests_sha256"]:
        raise ValueError("tests self-binding differs")
    dependency, dependency_bytes = _load_canonical(
        DEPENDENCY_CONTRACT_PATH, expected_hash=bindings["dependency_contract_sha256"]
    )
    keys = {
        "schema_version", "artifact", "entrypoint", "project_files", "requirements_lock",
        "interpreter_runtime", "external_packages", "dynamic_entrypoints",
    }
    _require_exact_keys(dependency, keys, "dependency contract schema differs")
    if dependency["entrypoint"] != "services/api/app/fund_policy/strategic_metadata_acquisition_live_run_v1.py":
        raise ValueError("dependency entrypoint differs")
    floor = {
        "services/api/app/fund_policy/strategic_metadata_acquisition_live_run_v1.py",
        "services/api/tests/test_strategic_metadata_acquisition_live_run_v1.py",
        *(f"services/api/app/fund_policy/strategic_metadata_acquisition_runtime_v{i}.py" for i in range(4, 11)),
        "services/api/app/fund_policy/strategic_metadata_acquisition_design_v4.py",
    }
    project_files = dependency["project_files"]
    if not isinstance(project_files, dict) or list(project_files) != sorted(project_files) or set(project_files) != _reconstruct_project_closure(floor):
        raise ValueError("dependency project closure differs")
    for relative, digest in project_files.items():
        _require_hash(digest, "dependency file hash differs")
        path = REPO_ROOT / relative
        if relative.startswith(("/", "../")) or ".." in Path(relative).parts or path.is_symlink() or not path.is_file():
            raise ValueError("dependency path differs")
        if path.resolve().is_relative_to(REPO_ROOT) is False or _sha256(path.read_bytes()) != digest:
            raise ValueError("dependency file differs")
    _require_exact_keys(dependency["requirements_lock"], {"path", "sha256"}, "requirements lock schema differs")
    lock_relative = dependency["requirements_lock"]["path"]
    lock_path = REPO_ROOT / lock_relative
    if lock_relative.startswith(("/", "../")) or lock_path.is_symlink() or not lock_path.is_file():
        raise ValueError("requirements lock path differs")
    if _sha256(lock_path.read_bytes()) != _require_hash(dependency["requirements_lock"]["sha256"]):
        raise ValueError("requirements lock differs")
    runtime = dependency["interpreter_runtime"]
    _require_exact_keys(runtime, {"python_implementation", "python_version", "python_executable_sha256", "platform_system", "platform_machine", "uv_version"}, "interpreter runtime schema differs")
    expected_runtime = {
        "python_implementation": platform.python_implementation(), "python_version": platform.python_version(),
        "python_executable_sha256": _sha256(Path(sys.executable).read_bytes()),
        "platform_system": platform.system(), "platform_machine": platform.machine(),
        "uv_version": _actual_uv_version(),
    }
    if any(runtime[key] != value for key, value in expected_runtime.items()):
        raise ValueError("interpreter runtime differs")
    if dependency["dynamic_entrypoints"] != [] or not isinstance(dependency["external_packages"], dict) or list(dependency["external_packages"]) != sorted(dependency["external_packages"]):
        raise ValueError("dependency dynamic or package closure differs")
    reconstructed = _reconstruct_external_distribution_closure(project_files, lock_path)
    if dependency["external_packages"] != reconstructed:
        raise ValueError("dependency external package closure differs")
    for distribution, version in reconstructed.items():
        if importlib.metadata.version(distribution) != version:
            raise ValueError("external package version differs")

    review, _ = _load_canonical(IMPLEMENTATION_REVIEW_PATH, expected_hash=bindings["implementation_review_sha256"])
    _validate_implementation_review(review, bindings, dependency_bytes)


def _validate_runtime_filesystem_v14(dependency: Mapping[str, Any]) -> None:
    """Authenticate the dedicated runtime described by a validated v14 contract."""

    project = dependency["project_files"]
    expected_project = _reconstruct_project_closure({
        "services/api/app/fund_policy/strategic_metadata_acquisition_live_run_v1.py",
        "services/api/app/fund_policy/strategic_metadata_import_guard_v1.py",
        "services/api/tests/test_strategic_metadata_acquisition_live_run_v1.py",
        "services/api/tests/test_strategic_metadata_import_guard_v1.py",
        *(f"services/api/app/fund_policy/strategic_metadata_acquisition_runtime_v{i}.py" for i in range(4, 11)),
        "services/api/app/fund_policy/strategic_metadata_acquisition_design_v4.py",
    })
    if set(project) != expected_project:
        raise ValueError("dependency project closure differs")
    for relative, digest in project.items():
        path = REPO_ROOT / relative
        if path.is_symlink() or not path.is_file() or path.resolve().is_relative_to(REPO_ROOT) is False or _sha256(path.read_bytes()) != digest:
            raise ValueError("dependency project file differs")
    lock = dependency["requirements_lock"]
    lock_path = REPO_ROOT / lock["path"]
    if lock_path.is_symlink() or not lock_path.is_file() or _sha256(lock_path.read_bytes()) != lock["sha256"]:
        raise ValueError("requirements lock differs")
    runtime = dependency["interpreter_runtime"]
    expected_runtime = {
        "python_implementation": platform.python_implementation(), "python_version": platform.python_version(),
        "python_executable_sha256": _sha256(Path(sys.executable).read_bytes()),
        "platform_system": platform.system(), "platform_machine": platform.machine(), "uv_version": _actual_uv_version(),
    }
    if runtime != expected_runtime:
        raise ValueError("interpreter runtime differs")
    authentication = dependency["runtime_authentication"]
    root = Path(authentication["site_packages_root"])
    if not _owned_private_directory(root) or not _trusted_directory_chain(root, leaf_uid=os.getuid()):
        raise ValueError("dedicated site-packages root differs")
    observed_directories: dict[str, dict[str, int]] = {}
    observed_files: dict[str, dict[str, Any]] = {}
    for node in root.rglob("*"):
        metadata = node.lstat()
        relative = node.relative_to(root).as_posix()
        if node.is_symlink():
            raise ValueError("dedicated runtime symlink differs")
        if node.is_dir():
            observed_directories[relative] = {"mode": stat.S_IMODE(metadata.st_mode)}
        elif node.is_file() and metadata.st_nlink == 1:
            bound = authentication["site_packages_files"].get(relative)
            if bound is None:
                raise ValueError("dedicated runtime extra file differs")
            observed_files[relative] = {
                "sha256": _sha256(node.read_bytes()), "size": metadata.st_size,
                "mode": stat.S_IMODE(metadata.st_mode), "distribution": bound["distribution"],
            }
        else:
            raise ValueError("dedicated runtime node differs")
    if observed_directories != authentication["site_packages_directories"] or observed_files != authentication["site_packages_files"]:
        raise ValueError("dedicated runtime manifest differs")
    _validate_selected_wheel_manifests(dependency, root, lock_path)
    observed_origins: dict[str, dict[str, Any]] = {}
    for name, record in authentication["stdlib_files"].items():
        path = Path(record["normalized_absolute_path"])
        metadata = path.lstat()
        observed = {"normalized_absolute_path": str(path.resolve()), "sha256": _sha256(path.read_bytes()), "size": metadata.st_size, "mode": stat.S_IMODE(metadata.st_mode)}
        if path.is_symlink() or not path.is_file() or metadata.st_nlink != 1 or observed != record:
            raise ValueError("stdlib runtime manifest differs")
        spec = importlib.util.find_spec(name)
        if spec is None or getattr(spec, "origin", None) != record["normalized_absolute_path"]:
            raise ValueError("stdlib reported origin differs")
        observed_origins[name] = {"origin": record["normalized_absolute_path"], "sha256": record["sha256"], "size": record["size"], "mode": record["mode"]}
    for name in authentication["builtin_modules"]:
        spec = importlib.machinery.BuiltinImporter.find_spec(name)
        if spec is None or spec.origin != "built-in":
            raise ValueError("builtin reported origin differs")
        observed_origins[name] = {"origin": "built-in"}
    for name in authentication["frozen_modules"]:
        spec = importlib.machinery.FrozenImporter.find_spec(name)
        if spec is None or spec.origin != "frozen":
            raise ValueError("frozen reported origin differs")
        observed_origins[name] = {"origin": "frozen"}
    validate_runtime_origin_snapshot(authentication, dict(sorted(observed_origins.items())))
    for name, record in dependency["installed_distributions"].items():
        if importlib.metadata.version(name) != record["version"]:
            raise ValueError("installed distribution version differs")


def _validate_selected_wheel_manifests(
    dependency: Mapping[str, Any], site_packages_root: Path, lock_path: Path,
) -> None:
    locked = _locked_distribution_hashes(lock_path)
    if set(locked) != set(dependency["installed_distributions"]):
        raise ValueError("lock and installed distribution universe differs")
    compatible_tags = {str(tag) for tag in sys_tags()}
    parsed_dependencies: dict[str, Mapping[str, Any]] = {}
    for name, distribution in dependency["installed_distributions"].items():
        _, locked_version, locked_hashes = locked[name]
        if distribution["version"] != locked_version or distribution["selected_wheel_sha256"] not in locked_hashes:
            raise ValueError("lock-selected wheel differs")
        if not compatible_tags.intersection(distribution["wheel_tags"]):
            raise ValueError("selected wheel is incompatible with bound runtime")
        wheel_bytes = _read_authenticated_wheel(site_packages_root, distribution["selected_wheel_filename"])
        parsed_dependencies[name] = validate_wheel_runtime_manifest(distribution, wheel_bytes)
        _, _, expected_dist_info, _ = _validated_wheel_identity(name, distribution)
        for relative, generated in distribution["installation_generated_files"].items():
            body = (site_packages_root / relative).read_bytes()
            normative = _generated_rule_bytes(relative, generated["generation_rule"], expected_dist_info)
            if body != normative or _sha256(normative) != generated["sha256"] or len(normative) != generated["size"]:
                raise ValueError("generated installer metadata differs")
    roots = set()
    for import_root in _external_import_roots(dependency["project_files"]):
        matches = {
            name for name, distribution in dependency["installed_distributions"].items()
            if any(module.split(".", 1)[0] == import_root for module in distribution["import_origins"])
        }
        if len(matches) != 1:
            raise ValueError("wheel dependency root import differs")
        roots.update(matches)
    _validate_wheel_dependency_closure(dependency, locked, parsed_dependencies, roots)


def _install_authenticated_import_guard(dependency: Mapping[str, Any]) -> Any:
    global _ACTIVE_IMPORT_GUARD
    if _ACTIVE_IMPORT_GUARD is not None:
        _ACTIVE_IMPORT_GUARD.assert_healthy()
        return _ACTIVE_IMPORT_GUARD
    project_origins: dict[str, dict[str, Any]] = {}
    for relative, digest in dependency["project_files"].items():
        path = (REPO_ROOT / relative).resolve(strict=True)
        metadata = path.lstat()
        project_origins[str(path)] = {"sha256": digest, "size": metadata.st_size, "mode": stat.S_IMODE(metadata.st_mode)}
    site_root = Path(dependency["runtime_authentication"]["site_packages_root"])
    module_origins: dict[str, str] = {}
    for distribution in dependency["installed_distributions"].values():
        for module, relative in distribution["import_origins"].items():
            if module in module_origins:
                raise ValueError("duplicate module origin differs")
            module_origins[module] = str((site_root / relative).resolve(strict=True))
    guard = _import_guard.AuthenticatedImportGuard(dependency["runtime_authentication"], project_origins, module_origins)
    _validate_loaded_executable_modules(guard, sys.modules)
    guard.install()
    _ACTIVE_IMPORT_GUARD = guard
    return guard


def _validate_loaded_executable_modules(guard: Any, modules: Mapping[str, Any]) -> None:
    for name, module in tuple(modules.items()):
        if module is None:
            continue
        spec = getattr(module, "__spec__", None)
        module_file = getattr(module, "__file__", None)
        if module_file is not None and (
            spec is None or not isinstance(getattr(spec, "origin", None), str)
            or getattr(spec, "origin", None) in {"built-in", "frozen"}
        ):
            raise ValueError("loaded executable module lacks valid spec and origin")
        if spec is None:
            continue
        origin = getattr(spec, "origin", None)
        if origin is None and getattr(spec, "submodule_search_locations", None) is None:
            continue
        guard.validate_loaded_module(name, module, spec)
        if module_file is not None and str(Path(module_file).resolve(strict=True)) != str(Path(origin).resolve(strict=True)):
            raise ValueError("loaded executable module file and spec origin differ")


def _assert_guard_healthy_if_active() -> None:
    if _ACTIVE_IMPORT_GUARD is not None:
        _ACTIVE_IMPORT_GUARD.assert_healthy()


def _guarded_return(value: Any) -> Any:
    _assert_guard_healthy_if_active()
    return value


def _validate_dependency_and_review(bindings: Mapping[str, str]) -> Mapping[str, Any]:
    if _sha256(IMPLEMENTATION_PATH.read_bytes()) != bindings["implementation_sha256"]:
        raise ValueError("implementation self-binding differs")
    if _sha256(TESTS_PATH.read_bytes()) != bindings["tests_sha256"]:
        raise ValueError("tests self-binding differs")
    dependency, dependency_bytes = _load_canonical(DEPENDENCY_CONTRACT_PATH, expected_hash=bindings["dependency_contract_sha256"])
    validated = validate_dependency_contract_v2(dependency)
    _validate_runtime_filesystem_v14(validated)
    review, _ = _load_canonical(IMPLEMENTATION_REVIEW_PATH, expected_hash=bindings["implementation_review_sha256"])
    _validate_implementation_review(review, bindings, dependency_bytes)
    return validated


def _validate_implementation_review(review: Mapping[str, Any], bindings: Mapping[str, str], dependency_bytes: bytes) -> None:
    _require_exact_keys(review, IMPLEMENTATION_REVIEW_KEYS, "implementation review schema differs")
    expected_reviewed = {
        "implementation": {"path": str(IMPLEMENTATION_PATH.relative_to(REPO_ROOT)), "sha256": bindings["implementation_sha256"]},
        "tests": {"path": str(TESTS_PATH.relative_to(REPO_ROOT)), "sha256": bindings["tests_sha256"]},
        "dependency_contract": {"path": str(DEPENDENCY_CONTRACT_PATH.relative_to(REPO_ROOT)), "sha256": _sha256(dependency_bytes)},
    }
    expected_governance = {
        "design": {"path": str(DESIGN_PATH.relative_to(REPO_ROOT)), "sha256": DESIGN_SHA256},
        "design_review": {"path": str(DESIGN_REVIEW_PATH.relative_to(REPO_ROOT)), "sha256": DESIGN_REVIEW_SHA256},
        "owner_construction_acceptance": {"path": str(CONSTRUCTION_ACCEPTANCE_PATH.relative_to(REPO_ROOT)), "sha256": CONSTRUCTION_ACCEPTANCE_SHA256},
    }
    fixed = (
        review["schema_version"], review["artifact"], review["owner_profile_id"],
        review["run_id"], review["reviewer"], review["review_mode"],
    )
    if fixed != (
        "1.0", "strategic_policy_metadata_acquisition_v4_live_run_v1_independent_review",
        OWNER_PROFILE_ID, RUN_ID, "independent_codex_reviewer", "synthetic_data_free_adversarial",
    ):
        raise ValueError("implementation review identity differs")
    if review["governance_bindings"] != expected_governance or review["reviewed_files"] != expected_reviewed:
        raise ValueError("implementation review binding differs")
    if review["findings"] != [] or review["severity_counts"] != {"P0": 0, "P1": 0, "P2": 0, "P3": 0}:
        raise ValueError("implementation review is not clean")
    if review["disposition"] != "pass_eligible_for_exact_owner_run_activation" or review["authority"] != IMPLEMENTATION_REVIEW_AUTHORITY:
        raise ValueError("implementation review disposition differs")


def _reconstruct_project_closure(floor: set[str]) -> set[str]:
    api_root = REPO_ROOT / "services/api"
    import_roots = (REPO_ROOT, api_root)
    pending = list(floor)
    closure: set[str] = set()
    while pending:
        relative = pending.pop()
        if relative in closure:
            continue
        path = REPO_ROOT / relative
        if path.is_symlink() or not path.is_file() or path.resolve().is_relative_to(REPO_ROOT) is False:
            raise ValueError("dependency closure path differs")
        closure.add(relative)
        if path.suffix != ".py":
            continue
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=relative)
        except (UnicodeDecodeError, SyntaxError) as exc:
            raise ValueError("dependency source differs") from exc
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in {"eval", "exec", "__import__"}:
                raise ValueError("dynamic dependency entrypoint differs")
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in {"import_module", "resolve_name"}:
                raise ValueError("dynamic dependency entrypoint differs")
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                owner = ast.unparse(node.func.value)
                if (owner == "sys.path" and node.func.attr in {"append", "extend", "insert", "remove", "pop", "clear"}) or (owner == "site" and node.func.attr == "addsitedir"):
                    raise ValueError("module path mutation differs")
            if isinstance(node, (ast.Assign, ast.AugAssign, ast.AnnAssign)):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                for target in targets:
                    rendered_target = ast.unparse(target)
                    if rendered_target == "sys.path" or rendered_target.startswith("sys.path[") or ".__path__" in rendered_target:
                        raise ValueError("module path mutation differs")
            if not isinstance(node, (ast.Import, ast.ImportFrom)):
                continue
            modules: list[str] = []
            optional_modules: set[str] = set()
            if isinstance(node, ast.Import):
                modules.extend(alias.name for alias in node.names)
            else:
                current_root = api_root if path.is_relative_to(api_root) else REPO_ROOT
                current = path.relative_to(current_root).with_suffix("").parts
                package = list(current[:-1])
                if node.level:
                    trim = node.level - 1
                    if trim > len(package):
                        raise ValueError("relative import differs")
                    package = package[:len(package) - trim]
                    base = ".".join((*package, *(node.module.split(".") if node.module else ())))
                else:
                    base = node.module or ""
                if base:
                    modules.append(base)
                children = [f"{base}.{alias.name}" if base else alias.name for alias in node.names if alias.name != "*"]
                modules.extend(children)
                optional_modules.update(children)
            for module in modules:
                parts = module.split(".")
                candidates = set()
                for root in import_roots:
                    for candidate in (root.joinpath(*parts).with_suffix(".py"), root.joinpath(*parts, "__init__.py")):
                        if candidate.is_file() and not candidate.is_symlink():
                            candidates.add(candidate.resolve())
                if len(candidates) > 1:
                    raise ValueError("ambiguous dependency import differs")
                if candidates:
                    candidate_relative = str(next(iter(candidates)).relative_to(REPO_ROOT))
                    if candidate_relative not in closure:
                        pending.append(candidate_relative)
                elif module not in optional_modules and ((REPO_ROOT / parts[0]).exists() or parts[0] in {"app", "apps", "services", "scripts", "tests"}):
                    raise ValueError("unresolved repo-local import differs")
    return closure


def _normalized_distribution(value: str) -> str:
    return re.sub(r"[-_.]+", "-", value).casefold()


def _locked_distributions(path: Path) -> dict[str, tuple[str, str]]:
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise ValueError("requirements lock differs") from exc
    logical = text.replace("\\\n", " ")
    locked: dict[str, tuple[str, str]] = {}
    pattern = re.compile(r"^([A-Za-z0-9_.-]+)==([^\s;]+)(?:\s+--hash=sha256:[0-9a-f]{64})+$")
    for raw_line in logical.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        match = pattern.fullmatch(line)
        if match is None:
            raise ValueError("requirements lock is not exact and hash locked")
        display_name, version = match.groups()
        normalized = _normalized_distribution(display_name)
        if normalized in locked:
            raise ValueError("requirements lock distribution differs")
        locked[normalized] = (display_name, version)
    if not locked:
        raise ValueError("requirements lock is empty")
    return locked


def _locked_distribution_hashes(path: Path) -> dict[str, tuple[str, str, frozenset[str]]]:
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise ValueError("requirements lock differs") from exc
    logical = text.replace("\\\n", " ")
    locked: dict[str, tuple[str, str, frozenset[str]]] = {}
    pattern = re.compile(r"^([A-Za-z0-9_.-]+)==([^\s;]+)((?:\s+--hash=sha256:[0-9a-f]{64})+)$")
    for raw_line in logical.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        match = pattern.fullmatch(line)
        if match is None:
            raise ValueError("requirements lock is not exact and hash locked")
        display_name, version, rendered_hashes = match.groups()
        normalized = _normalized_distribution(display_name)
        hashes = frozenset(re.findall(r"--hash=sha256:([0-9a-f]{64})", rendered_hashes))
        if normalized in locked or not hashes:
            raise ValueError("requirements lock distribution differs")
        locked[normalized] = (display_name, version, hashes)
    if not locked:
        raise ValueError("requirements lock is empty")
    return locked


def _read_authenticated_wheel(site_packages_root: Path, filename: str) -> bytes:
    _validated_wheel_identity_from_filename(filename)
    wheelhouse = site_packages_root.parent / "wheelhouse"
    if not _owned_private_directory(wheelhouse) or not _trusted_directory_chain(wheelhouse, leaf_uid=os.getuid()):
        raise ValueError("authenticated wheelhouse differs")
    wheelhouse_real = wheelhouse.resolve(strict=True)
    path = wheelhouse_real / filename
    try:
        candidate_metadata = path.lstat()
    except OSError as exc:
        raise ValueError("authenticated wheel file differs") from exc
    if path.is_symlink() or not stat.S_ISREG(candidate_metadata.st_mode):
        raise ValueError("authenticated wheel file differs")
    try:
        resolved = path.resolve(strict=True)
    except OSError as exc:
        raise ValueError("authenticated wheel file differs") from exc
    if resolved.parent != wheelhouse_real or path.parent != wheelhouse_real:
        raise ValueError("authenticated wheel parent differs")
    path = resolved
    if not _owned_regular(path):
        raise ValueError("authenticated wheel file differs")
    metadata = path.lstat()
    if metadata.st_size > 50_000_000:
        raise ValueError("authenticated wheel file differs")
    return path.read_bytes()


def _validated_wheel_identity_from_filename(filename: Any) -> str:
    if (
        not isinstance(filename, str) or not filename.isascii() or not filename.endswith(".whl")
        or filename in {".", ".."} or ".." in filename or "/" in filename or "\\" in filename
        or os.path.isabs(filename) or Path(filename).name != filename
        or not re.fullmatch(r"[A-Za-z0-9_.+-]+\.whl", filename)
    ):
        raise ValueError("selected wheel filename differs")
    return filename


def _external_import_roots(project_files: Mapping[str, str]) -> set[str]:
    roots: set[str] = set()
    repo_roots = {"app", "apps", "services", "scripts", "tests"}
    for relative in project_files:
        path = REPO_ROOT / relative
        if path.suffix != ".py":
            continue
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=relative)
        except (OSError, UnicodeDecodeError, SyntaxError) as exc:
            raise ValueError("dependency import source differs") from exc
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                candidates = [alias.name.split(".")[0] for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                candidates = [node.module.split(".")[0]]
            else:
                continue
            for root in candidates:
                if root not in sys.stdlib_module_names and root not in repo_roots and not (REPO_ROOT / root).exists() and not (REPO_ROOT / "services/api" / root).exists():
                    roots.add(root)
    return roots


def _reconstruct_external_distribution_closure(project_files: Mapping[str, str], lock_path: Path) -> dict[str, str]:
    locked = _locked_distributions(lock_path)
    package_map = importlib.metadata.packages_distributions()
    closure: dict[str, tuple[str, str]] = {}
    active_extras: dict[str, set[str]] = {}
    pending: list[str] = []
    for import_root in sorted(_external_import_roots(project_files)):
        candidates = package_map.get(import_root)
        if not candidates:
            raise ValueError("external import distribution unresolved")
        matches = []
        for candidate in candidates:
            normalized = _normalized_distribution(candidate)
            if normalized in locked:
                matches.append(locked[normalized])
        if len(matches) != 1:
            raise ValueError("external import distribution ambiguous")
        display_name, version = matches[0]
        normalized = _normalized_distribution(display_name)
        if normalized not in closure:
            closure[normalized] = (display_name, version)
            active_extras[normalized] = set()
            pending.append(normalized)
    while pending:
        normalized = pending.pop()
        display_name, locked_version = closure[normalized]
        try:
            if importlib.metadata.version(display_name) != locked_version:
                raise ValueError("external package version differs")
            requires_dist = importlib.metadata.requires(display_name) or []
        except importlib.metadata.PackageNotFoundError as exc:
            raise ValueError("external package unavailable") from exc
        environments = []
        for extra in sorted(active_extras[normalized] | {""}):
            environment = default_environment()
            environment["extra"] = extra
            environments.append(environment)
        for raw_requirement in requires_dist:
            try:
                requirement = Requirement(raw_requirement)
            except InvalidRequirement as exc:
                raise ValueError("Requires-Dist differs") from exc
            if requirement.url is not None:
                raise ValueError("Requires-Dist URL prohibited")
            if requirement.marker is not None and not any(requirement.marker.evaluate(environment) for environment in environments):
                continue
            required_normalized = _normalized_distribution(requirement.name)
            if required_normalized not in locked:
                raise ValueError("transitive distribution missing from lock")
            required_name, required_version = locked[required_normalized]
            if requirement.specifier and not requirement.specifier.contains(required_version, prereleases=True):
                raise ValueError("transitive distribution version violates Requires-Dist")
            extras = set(requirement.extras)
            if required_normalized not in closure:
                closure[required_normalized] = (required_name, required_version)
                active_extras[required_normalized] = extras
                pending.append(required_normalized)
            elif not extras <= active_extras[required_normalized]:
                active_extras[required_normalized].update(extras)
                pending.append(required_normalized)
    if set(locked) != set(closure):
        raise ValueError("requirements lock has distributions outside runtime closure")
    return dict(sorted((display_name, version) for display_name, version in closure.values()))


def _actual_uv_version() -> str:
    executable = shutil.which("uv")
    if executable is None:
        raise ValueError("uv executable unavailable")
    path = Path(executable)
    try:
        metadata = path.lstat()
    except OSError as exc:
        raise ValueError("uv executable unavailable") from exc
    if path.is_symlink() or not path.is_file() or metadata.st_uid not in {0, os.getuid()}:
        raise ValueError("uv executable identity differs")
    try:
        completed = subprocess.run(
            [str(path), "--version"], check=True, stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, env={}, timeout=5,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise ValueError("uv version unavailable") from exc
    try:
        output = completed.stdout.decode("ascii", errors="strict").strip()
    except UnicodeDecodeError as exc:
        raise ValueError("uv version differs") from exc
    match = re.fullmatch(r"uv ([0-9]+\.[0-9]+\.[0-9]+)(?: \([^\r\n]+\))?", output)
    if match is None:
        raise ValueError("uv version differs")
    return match.group(1)


def _fsync_directory(path: Path) -> None:
    _assert_guard_healthy_if_active()
    descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
    try:
        os.fsync(descriptor)
    finally:
        try:
            _assert_guard_healthy_if_active()
        finally:
            os.close(descriptor)


def _owned_regular(path: Path) -> bool:
    try:
        metadata = path.lstat()
    except FileNotFoundError:
        return False
    return (
        not path.is_symlink() and path.is_file() and metadata.st_uid == os.getuid()
        and metadata.st_nlink == 1 and stat.S_IMODE(metadata.st_mode) == 0o600
    )


def _owned_private_directory(path: Path) -> bool:
    try:
        metadata = path.lstat()
    except FileNotFoundError:
        return False
    return (
        not path.is_symlink() and path.is_dir() and metadata.st_uid == os.getuid()
        and stat.S_IMODE(metadata.st_mode) == 0o700
    )


def _trusted_directory_chain(path: Path, *, leaf_uid: int) -> bool:
    current = path
    while True:
        try:
            metadata = current.lstat()
        except OSError:
            return False
        if current.is_symlink() or not stat.S_ISDIR(metadata.st_mode):
            return False
        if metadata.st_mode & 0o022 or metadata.st_uid not in {0, leaf_uid}:
            return False
        if current == current.parent:
            return True
        current = current.parent


def _prepare_private_root(path: Path) -> None:
    _assert_guard_healthy_if_active()
    if path.exists() or path.is_symlink():
        try:
            metadata = path.lstat()
        except OSError as exc:
            raise ValueError("private root ownership differs") from exc
        if path.is_symlink() or not stat.S_ISDIR(metadata.st_mode) or metadata.st_uid != os.getuid():
            raise ValueError("private root ownership differs")
    else:
        path.mkdir(mode=0o700, parents=True, exist_ok=False)
        metadata = path.lstat()
        if not stat.S_ISDIR(metadata.st_mode) or metadata.st_uid != os.getuid():
            raise ValueError("private root ownership differs")
    os.chmod(path, 0o700)
    if not _owned_private_directory(path):
        raise ValueError("private root ownership differs")


def _write_exclusive(path: Path, body: bytes) -> None:
    _assert_guard_healthy_if_active()
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
    try:
        os.fchmod(descriptor, 0o600)
        metadata = os.fstat(descriptor)
        if metadata.st_uid != os.getuid() or metadata.st_nlink != 1 or stat.S_IMODE(metadata.st_mode) != 0o600:
            raise ValueError("private file ownership differs")
        with os.fdopen(descriptor, "wb", closefd=False) as handle:
            handle.write(body)
            handle.flush()
            os.fsync(handle.fileno())
    finally:
        try:
            _assert_guard_healthy_if_active()
        finally:
            os.close(descriptor)
    _fsync_directory(path.parent)


def _write_atomic_new(path: Path, body: bytes) -> None:
    _assert_guard_healthy_if_active()
    if path.exists():
        if not _owned_regular(path) or path.read_bytes() != body:
            raise ValueError("private atomic target differs")
        return
    temporary = path.parent / f".{path.name}.staging"
    if temporary.exists():
        if not _owned_regular(temporary):
            raise ValueError("private atomic staging differs")
        if temporary.read_bytes() != body:
            raise ValueError("private atomic staging contradicts requested publication")
    if not temporary.exists():
        _write_exclusive(temporary, body)
    _assert_guard_healthy_if_active()
    os.rename(temporary, path)
    _fsync_directory(path.parent)


def _atomic_cas(path: Path, expected: bytes, replacement: bytes) -> None:
    _assert_guard_healthy_if_active()
    if not _owned_regular(path):
        raise ValueError("state CAS precondition differs")
    current = path.read_bytes()
    temporary = path.parent / ".state.next"
    if current == replacement:
        if temporary.exists():
            if not _owned_regular(temporary):
                raise ValueError("state CAS temporary differs")
            if temporary.read_bytes() != replacement:
                raise ValueError("state CAS temporary contradicts durable state")
            _assert_guard_healthy_if_active()
            temporary.unlink()
            _fsync_directory(path.parent)
        return
    if current != expected:
        raise ValueError("state CAS precondition differs")
    if temporary.exists():
        if not _owned_regular(temporary):
            raise ValueError("state CAS temporary differs")
        if temporary.read_bytes() == replacement:
            if path.read_bytes() != expected:
                raise ValueError("state CAS raced")
            _assert_guard_healthy_if_active()
            os.replace(temporary, path)
            os.chmod(path, 0o600)
            _fsync_directory(path.parent)
            return
        raise ValueError("state CAS temporary contradicts requested transition")
    _write_exclusive(temporary, replacement)
    if path.read_bytes() != expected:
        raise ValueError("state CAS raced")
    _assert_guard_healthy_if_active()
    os.replace(temporary, path)
    os.chmod(path, 0o600)
    _fsync_directory(path.parent)


def _state_value(state: str, bindings: Mapping[str, str], proposal_hash: str, acceptance_hash: str, *, previous: bytes | None = None, receipt: bytes | None = None) -> dict[str, Any]:
    generation = {"AUTHORIZED_NOT_STARTED": 0, "RUNNING": 1, "COMMITTED": 2, "FAILED_TERMINAL": 2}[state]
    return {
        "schema_version": "1.0", "artifact": "strategic_policy_metadata_acquisition_v4_live_run_state",
        "owner_profile_id": OWNER_PROFILE_ID, "run_id": RUN_ID,
        "activation_proposal_sha256": proposal_hash, "owner_run_acceptance_sha256": acceptance_hash,
        "implementation_sha256": bindings["implementation_sha256"],
        "dependency_contract_sha256": bindings["dependency_contract_sha256"], "state": state,
        "generation": generation, "prior_state_sha256": _sha256(previous) if previous is not None else ZERO_HASH,
        "terminal_artifact_sha256": _sha256(receipt) if receipt is not None else ZERO_HASH,
    }


def _load_package(path: Path) -> dict[str, bytes] | None:
    if not _owned_private_directory(path):
        return None
    items: dict[str, tuple[Path, os.stat_result]] = {}
    aggregate_size = 0
    try:
        with os.scandir(path) as iterator:
            for entry in iterator:
                if len(items) >= len(PRIVATE_PACKAGE_NAMES):
                    return None
                name = entry.name
                if name not in PRIVATE_PACKAGE_NAMES or name in items:
                    return None
                item = path / name
                metadata = item.lstat()
                if (
                    item.is_symlink() or not stat.S_ISREG(metadata.st_mode)
                    or metadata.st_uid != os.getuid() or metadata.st_nlink != 1
                    or stat.S_IMODE(metadata.st_mode) != 0o600
                    or metadata.st_size > PACKAGE_FILE_LIMIT
                ):
                    return None
                aggregate_size += metadata.st_size
                if aggregate_size > PACKAGE_AGGREGATE_LIMIT:
                    return None
                items[name] = (item, metadata)
    except OSError:
        return None
    core = {"candidate-registry.json", "residual-gap-matrix.json", "attempt-ledger.json", "COMMIT.json"}
    if not core <= set(items) or not 4 <= len(items) <= len(PRIVATE_PACKAGE_NAMES):
        return None
    loaded: dict[str, bytes] = {}
    for name in sorted(items):
        item, expected = items[name]
        try:
            descriptor = os.open(item, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        except OSError:
            return None
        try:
            observed = os.fstat(descriptor)
            if (
                (observed.st_dev, observed.st_ino, observed.st_size, observed.st_uid, observed.st_nlink, stat.S_IMODE(observed.st_mode))
                != (expected.st_dev, expected.st_ino, expected.st_size, expected.st_uid, expected.st_nlink, stat.S_IMODE(expected.st_mode))
                or not stat.S_ISREG(observed.st_mode)
            ):
                return None
            chunks = []
            remaining = observed.st_size
            while remaining:
                chunk = os.read(descriptor, min(65_536, remaining))
                if not chunk:
                    return None
                chunks.append(chunk)
                remaining -= len(chunk)
            if os.read(descriptor, 1):
                return None
            loaded[name] = b"".join(chunks)
        finally:
            try:
                _assert_guard_healthy_if_active()
            finally:
                os.close(descriptor)
    return loaded


def _validate_receipt_bindings(receipt: Mapping[str, Any], bindings: Mapping[str, str], proposal_hash: str, acceptance_hash: str) -> None:
    validate_receipt(receipt)
    if receipt["activation_proposal_sha256"] != proposal_hash or receipt["owner_run_acceptance_sha256"] != acceptance_hash or receipt["implementation_review_sha256"] != bindings["implementation_review_sha256"]:
        raise ValueError("terminal receipt binding differs")


def _validate_package_bindings(files: Mapping[str, bytes], bindings: Mapping[str, str], proposal_hash: str, acceptance_hash: str) -> dict[str, Any]:
    commit = validate_terminal_package(files)
    expected = {
        "activation_proposal_sha256": proposal_hash, "owner_run_acceptance_sha256": acceptance_hash,
        "implementation_sha256": bindings["implementation_sha256"], "tests_sha256": bindings["tests_sha256"],
        "dependency_contract_sha256": bindings["dependency_contract_sha256"],
        "implementation_review_sha256": bindings["implementation_review_sha256"],
    }
    if any(commit[key] != value for key, value in expected.items()):
        raise ValueError("private package current binding differs")
    return commit


def _select_terminal_receipt(state: str, terminal_hash: str, bindings: Mapping[str, str], proposal_hash: str, acceptance_hash: str) -> tuple[dict[str, Any], bytes]:
    if state == "FAILED_TERMINAL":
        commitment, commitment_bytes = _load_canonical(FAILED_TERMINAL_COMMITMENT_PATH, expected_hash=terminal_hash)
        selected_path = commitment.get("selected_receipt_path")
        if selected_path == "failed-receipt.json":
            path = FAILED_RECEIPT_PATH
        elif isinstance(selected_path, str) and re.fullmatch(r"recovery-receipts/sha256-[0-9a-f]{64}\.json", selected_path):
            path = PRIVATE_ROOT / selected_path
        else:
            raise ValueError("failed terminal selected path differs")
        receipt, receipt_bytes = _load_canonical(path)
        _validate_receipt_bindings(receipt, bindings, proposal_hash, acceptance_hash)
        inventory = _terminal_inventory(bindings, proposal_hash, acceptance_hash, selected_path)
        validate_failed_terminal_commitment(commitment, inventory=inventory, selected_receipt_bytes=receipt_bytes)
        return receipt, commitment_bytes
    paths = (COMMITTED_RECEIPT_PATH,)
    matches = []
    for path in paths:
        if not _owned_regular(path):
            continue
        try:
            receipt, body = _load_canonical(path)
            _validate_receipt_bindings(receipt, bindings, proposal_hash, acceptance_hash)
        except (MetadataRunActivationClosed, ValueError, KeyError, TypeError):
            continue
        if _sha256(body) == terminal_hash:
            matches.append((receipt, body))
    if len(matches) != 1:
        raise ValueError("terminal receipt selection differs")
    return matches[0]


def _optional_canonical(path: Path) -> dict[str, Any] | None:
    if not _owned_regular(path):
        return None
    try:
        return _load_canonical(path)[0]
    except (MetadataRunActivationClosed, ValueError, KeyError, TypeError):
        return None


def _valid_unselected_receipt(path: Path, bindings: Mapping[str, str], proposal_hash: str, acceptance_hash: str) -> dict[str, Any] | None:
    if not _owned_regular(path):
        return None
    try:
        receipt, _ = _load_canonical(path)
        _validate_receipt_bindings(receipt, bindings, proposal_hash, acceptance_hash)
        return receipt
    except (MetadataRunActivationClosed, ValueError, KeyError, TypeError):
        return None


def _valid_unselected_package(bindings: Mapping[str, str], proposal_hash: str, acceptance_hash: str) -> tuple[dict[str, bytes], dict[str, Any]] | None:
    package = _load_package(PACKAGE_PATH)
    if package is None:
        return None
    try:
        return package, _validate_package_bindings(package, bindings, proposal_hash, acceptance_hash)
    except (ValueError, KeyError, TypeError):
        return None


def _committed_conflict_inventory(
    bindings: Mapping[str, str], proposal_hash: str, acceptance_hash: str,
) -> list[dict[str, str]]:
    inventory: list[dict[str, str]] = []
    if FAILED_TERMINAL_COMMITMENT_PATH.exists() or FAILED_TERMINAL_COMMITMENT_PATH.is_symlink():
        digest = _artifact_evidence_hash(FAILED_TERMINAL_COMMITMENT_PATH)
        classification = "MALFORMED_PRESERVED"
        if _owned_regular(FAILED_TERMINAL_COMMITMENT_PATH):
            try:
                value, body = _load_canonical(FAILED_TERMINAL_COMMITMENT_PATH)
                if value.get("artifact") == "strategic_policy_metadata_acquisition_v4_failed_terminal_commitment" and _sha256(body) == digest:
                    classification = "VALID_CONTRADICTORY"
            except (MetadataRunActivationClosed, ValueError, KeyError, TypeError):
                pass
        inventory.append({"path": "failed-terminal-commitment.json", "classification": classification, "sha256": digest})
    if RECOVERY_RECEIPTS_PATH.exists() or RECOVERY_RECEIPTS_PATH.is_symlink():
        if not _owned_private_directory(RECOVERY_RECEIPTS_PATH):
            inventory.append({"path": "recovery-receipts", "classification": "MALFORMED_PRESERVED", "sha256": _artifact_evidence_hash(RECOVERY_RECEIPTS_PATH)})
            return inventory
        for path in sorted(RECOVERY_RECEIPTS_PATH.iterdir(), key=lambda item: item.name):
            label = f"recovery-receipts/{path.name}"
            digest = _artifact_evidence_hash(path)
            classification = "MALFORMED_PRESERVED"
            if _owned_regular(path) and path.name == f"sha256-{digest}.json":
                try:
                    receipt, body = _load_canonical(path)
                    _validate_receipt_bindings(receipt, bindings, proposal_hash, acceptance_hash)
                    if _sha256(body) == digest:
                        classification = "VALID_CONTRADICTORY"
                except (MetadataRunActivationClosed, ValueError, KeyError, TypeError):
                    pass
            inventory.append({"path": label, "classification": classification, "sha256": digest})
    return inventory


def _reject_contradictory_terminal_evidence(state: str, bindings: Mapping[str, str], proposal_hash: str, acceptance_hash: str, *, selected_receipt: Mapping[str, Any] | None = None) -> None:
    committed = _valid_unselected_receipt(COMMITTED_RECEIPT_PATH, bindings, proposal_hash, acceptance_hash)
    failed = _valid_unselected_receipt(FAILED_RECEIPT_PATH, bindings, proposal_hash, acceptance_hash)
    recovery_failed = _valid_unselected_receipt(RECOVERY_RECEIPT_PATH, bindings, proposal_hash, acceptance_hash)
    package_evidence = _valid_unselected_package(bindings, proposal_hash, acceptance_hash)
    if state == "COMMITTED":
        recovery_inventory = _committed_conflict_inventory(bindings, proposal_hash, acceptance_hash)
        if failed is not None or recovery_failed is not None or recovery_inventory:
            raise ValueError("contradictory terminal receipt differs")
        return
    if state != "FAILED_TERMINAL":
        raise ValueError("terminal contradiction state differs")
    if selected_receipt is not None:
        # V11+ binds every preserved contradiction in the selected commitment.
        return
    if failed is not None and recovery_failed is not None:
        raise ValueError("contradictory failed terminal receipts differ")
    if package_evidence is not None:
        raise ValueError("contradictory committed package differs")
    if committed is not None:
        raise ValueError("contradictory committed receipt differs")


def _classify_running_recovery(package: Mapping[str, bytes] | None, committed: Mapping[str, Any] | None, failed_candidates: Sequence[tuple[Path, Mapping[str, Any]]]) -> tuple[str, Path | None, Mapping[str, Any] | None]:
    if len(failed_candidates) > 1:
        return "CREATE_OR_VALIDATE_RECOVERY_FAILURE_CAS_FAILED_TERMINAL_NO_NETWORK", None, None
    selected_path, selected = failed_candidates[0] if failed_candidates else (None, None)
    action = recovery_contract(state="RUNNING", package_files=package, committed_receipt=committed, failed_receipt=selected)
    return action, selected_path, selected


def _build_private_package(results: Sequence[Mapping[str, Any]], bindings: Mapping[str, str], proposal_hash: str, acceptance_hash: str) -> dict[str, bytes]:
    if len(results) != 6 or tuple(item["record"]["target_id"] for item in results) != TARGET_ORDER:
        raise ValueError("result cardinality differs")
    files: dict[str, bytes] = {}
    targets, attempts, terminal, gaps = [], [], [], []
    for result in results:
        record = dict(result["record"])
        attempt = dict(result["attempt"])
        target_id = record["target_id"]
        target = TARGETS[target_id]
        raw = result["raw"]
        raw_hash = _sha256(raw) if raw is not None else None
        if raw is not None:
            files[f"raw-target-{record['ordinal']:02d}.bin"] = raw
        fields = list(result["fields"])
        targets.append({
            "target_id": target_id, "ordinal": record["ordinal"], "instrument_id": target["instrument_id"],
            "ISIN": target["ISIN"], "status": record["status"], "raw_sha256": raw_hash,
            "identity_passed": record["identity_passed"], "promoted_fields": fields,
        })
        attempts.append(attempt)
        terminal.append(record)
        promoted = {field["field_name"] for field in fields}
        for field_name in sorted(ALL_FIELDS - promoted):
            gaps.append({
                "target_id": target_id, "field_name": field_name, "predecessor_state": "unchanged",
                "result_state": "unchanged", "failure_class": record["failure_class"] or "not_promoted",
            })
    base = {
        "schema_version": "1.0", "owner_profile_id": OWNER_PROFILE_ID, "run_id": RUN_ID,
        "activation_proposal_sha256": proposal_hash, "owner_run_acceptance_sha256": acceptance_hash,
        "registry_sha256": REGISTRY_SHA256, "authority": NORMALIZED_AUTHORITY,
    }
    files["candidate-registry.json"] = _canonical_bytes({**base, "artifact": "strategic_policy_metadata_acquisition_v4_candidate_registry", "targets": targets})
    files["residual-gap-matrix.json"] = _canonical_bytes({**base, "artifact": "strategic_policy_metadata_acquisition_v4_residual_gap_matrix", "gaps": gaps})
    files["attempt-ledger.json"] = _canonical_bytes({**base, "artifact": "strategic_policy_metadata_acquisition_v4_attempt_ledger", "attempts": attempts})
    raw_names = {f"raw-target-{index:02d}.bin" for index in range(1, 7)}
    commit = {
        "schema_version": "1.0", "artifact": "strategic_policy_metadata_acquisition_v4_private_COMMIT",
        "owner_profile_id": OWNER_PROFILE_ID, "run_id": RUN_ID, "live_run_design_sha256": DESIGN_SHA256,
        "live_run_design_review_sha256": DESIGN_REVIEW_SHA256,
        "owner_construction_acceptance_sha256": CONSTRUCTION_ACCEPTANCE_SHA256,
        "activation_proposal_sha256": proposal_hash, "owner_run_acceptance_sha256": acceptance_hash,
        "implementation_sha256": bindings["implementation_sha256"], "tests_sha256": bindings["tests_sha256"],
        "dependency_contract_sha256": bindings["dependency_contract_sha256"],
        "implementation_review_sha256": bindings["implementation_review_sha256"],
        "registry_sha256": REGISTRY_SHA256, "terminal_state": "COMMITTED",
        "present_files": {name: {"sha256": _sha256(body), "size": len(body)} for name, body in sorted(files.items())},
        "absent_raw_files": sorted(raw_names - set(files)), "target_terminal_records": terminal,
        "attempt_records": attempts, "authority": AUTHORITY,
    }
    commit["internal_package_hash"] = _sha256(_canonical_bytes(commit))
    files["COMMIT.json"] = _canonical_bytes(commit)
    validate_terminal_package(files)
    return files


def _transport_failure_result(target_id: str, ordinal: int, failure: str, *, request_started: bool, observed_wire_bytes: int = 0) -> dict[str, Any]:
    record = {"target_id": target_id, "ordinal": ordinal, "status": "HTTP_OR_TRANSPORT_FAILURE", "raw_presence": "absent", "raw_sha256": None, "observed_wire_bytes": observed_wire_bytes, "observed_decoded_bytes": 0, "stored_raw_bytes": 0, "HTTP_accepted": False, "identity_passed": False, "parser_completed": False, "candidate_count": 0, "failure_class": failure}
    attempt = {"target_id": target_id, "ordinal": ordinal, "request_started": request_started, "request_count": int(request_started), "HTTP_accepted": False, "observed_wire_bytes": observed_wire_bytes, "observed_decoded_bytes": 0, "stored_raw_bytes": 0, "raw_sha256": None, "terminal_status": record["status"], "failure_class": failure}
    return {"record": record, "attempt": attempt, "fields": [], "raw": None}


def _decode_name_escapes(value: bytes) -> bytes:
    return re.sub(rb"#([0-9A-Fa-f]{2})", lambda match: bytes([int(match.group(1), 16)]), value)


def _stream_gzip_count(raw: bytes) -> int:
    decoder = zlib.decompressobj(16 + zlib.MAX_WBITS)
    decoded_count = 0
    try:
        for offset in range(0, len(raw), 65_536):
            pending = raw[offset:offset + 65_536]
            while pending:
                piece = decoder.decompress(pending, min(65_536, DECODED_LIMIT + 1 - decoded_count))
                decoded_count += len(piece)
                if decoded_count > DECODED_LIMIT:
                    raise _BodyContractError("DECODE_LIMIT")
                next_pending = decoder.unconsumed_tail
                if next_pending == pending:
                    raise _BodyContractError("GZIP_INVALID")
                pending = next_pending
        decoded_count += len(decoder.flush(DECODED_LIMIT + 1 - decoded_count))
    except zlib.error as exc:
        raise _BodyContractError("GZIP_INVALID") from exc
    if decoded_count > DECODED_LIMIT:
        raise _BodyContractError("DECODE_LIMIT")
    if not decoder.eof or decoder.unused_data or decoder.unconsumed_tail:
        raise _BodyContractError("GZIP_INVALID")
    return decoded_count


def _validate_body_contract(target: Mapping[str, Any], content_type: str, content_encoding: str, raw: bytes) -> tuple[int, str]:
    parts = [part.strip() for part in content_type.split(";")]
    expected = target["content_type"]
    if not parts or parts[0].casefold() != expected:
        raise _BodyContractError("MIME_MISMATCH")
    if expected == "text/html" and parts[1:] not in ([], ["charset=utf-8"], ["charset=UTF-8"]):
        raise _BodyContractError("MIME_MISMATCH")
    if expected == "application/pdf" and parts[1:]:
        raise _BodyContractError("MIME_MISMATCH")
    if content_encoding not in {"identity", "gzip"}:
        raise _BodyContractError("CONTENT_ENCODING")

    decoder = zlib.decompressobj(16 + zlib.MAX_WBITS) if content_encoding == "gzip" else None
    utf8 = codecs.getincrementaldecoder("utf-8")("strict") if expected == "text/html" else None
    decoded_count = 0
    decoded_hasher = hashlib.sha256()
    safety_tail = b""
    try:
        for offset in range(0, len(raw), 65_536):
            pending = raw[offset:offset + 65_536]
            while pending:
                piece = decoder.decompress(pending, min(65_536, DECODED_LIMIT + 1 - decoded_count)) if decoder else pending
                decoded_count += len(piece)
                decoded_hasher.update(piece)
                if decoded_count > DECODED_LIMIT:
                    raise _BodyContractError("DECODE_LIMIT")
                if utf8 is not None:
                    utf8.decode(piece, final=False)
                else:
                    safety = _decode_name_escapes(safety_tail + piece)
                    if _UNSAFE_PDF_NAME.search(safety):
                        raise _BodyContractError("BODY_SAFETY")
                    safety_tail = (safety_tail + piece)[-256:]
                if decoder is None:
                    pending = b""
                else:
                    next_pending = decoder.unconsumed_tail
                    if next_pending == pending:
                        raise _BodyContractError("GZIP_INVALID")
                    pending = next_pending
        if decoder is not None:
            final_piece = decoder.flush(DECODED_LIMIT + 1 - decoded_count)
            decoded_count += len(final_piece)
            decoded_hasher.update(final_piece)
            if decoded_count > DECODED_LIMIT:
                raise _BodyContractError("DECODE_LIMIT")
            if not decoder.eof or decoder.unused_data or decoder.unconsumed_tail:
                raise _BodyContractError("GZIP_INVALID")
        else:
            final_piece = b""
        if utf8 is not None:
            utf8.decode(final_piece, final=True)
        elif final_piece and _UNSAFE_PDF_NAME.search(_decode_name_escapes(safety_tail + final_piece)):
            raise _BodyContractError("BODY_SAFETY")
    except _BodyContractError:
        raise
    except (UnicodeDecodeError, zlib.error) as exc:
        code = "GZIP_INVALID" if isinstance(exc, zlib.error) else "PARSER_REJECTED"
        raise _BodyContractError(code) from exc
    return decoded_count, decoded_hasher.hexdigest()


def _parse_archived_body(target_id: str, target: Mapping[str, Any], content_type: str, content_encoding: str, raw: bytes) -> tuple[str, str | None, bool, bool, int, list[dict[str, Any]], int]:
    decoded_count, decoded_sha256 = _validate_body_contract(target, content_type, content_encoding, raw)
    raw_hash = _sha256(raw)
    try:
        parsed = _accepted_parser.stream_and_process_v10(
            target_id=target_id, requested_URL=target["URL"], final_URL=target["URL"], status=200,
            content_type=content_type, content_encoding=content_encoding,
            chunks=(raw[index:index + 65_536] for index in range(0, len(raw), 65_536)),
        )
    except ValueError as exc:
        raise _BodyContractError("PARSER_REJECTED") from exc
    try:
        _validate_parser_result(parsed, target_id, content_encoding, raw, decoded_count, decoded_sha256)
    except (ValueError, KeyError, TypeError) as exc:
        raise _BodyContractError("PARSER_REJECTED") from exc
    if parsed["status"] == "identity_missing":
        return "IDENTITY_FAILURE", "IDENTITY_MISSING", False, True, 0, [], decoded_count
    if parsed["status"] == "field_ambiguity":
        return "CANDIDATE_AMBIGUITY", "FIELD_AMBIGUOUS", True, True, 2, [], decoded_count
    fields = [
        {"field_name": item["field_name"], "state": item["state"], "normalized_string": item["normalized_string"],
         "raw_sha256": raw_hash, "source_locator": item["source_locator"]}
        for item in parsed["fields"]
    ]
    status = "SUCCESS_FIELDS_PROMOTED" if fields else "SUCCESS_NO_FIELD_PROMOTED"
    return status, None if fields else "NO_PROMOTABLE_FIELD", True, True, len(fields), fields, decoded_count


def _validate_parser_result(parsed: Any, target_id: str, content_encoding: str, raw: bytes, decoded_count: int, decoded_sha256: str) -> None:
    _require_exact_keys(parsed, PARSER_RESULT_KEYS, "parser result schema differs")
    if parsed["target_id"] != target_id or parsed["wire_sha256"] != _sha256(raw):
        raise ValueError("parser result identity differs")
    _require_hash(parsed["wire_sha256"], "parser wire hash differs")
    _require_hash(parsed["decoded_sha256"], "parser decoded hash differs")
    if parsed["decoded_sha256"] != decoded_sha256:
        raise ValueError("parser decoded hash differs")
    for key, expected in (("wire_count", len(raw)), ("decoded_count", decoded_count)):
        if isinstance(parsed[key], bool) or not isinstance(parsed[key], int) or parsed[key] != expected:
            raise ValueError("parser count differs")
    if parsed["content_encoding"] != content_encoding or parsed["parser_version"] != ACCEPTED_PARSER_VERSION:
        raise ValueError("parser runtime binding differs")
    if not isinstance(parsed["identity_gate_passed"], bool) or not isinstance(parsed["fields"], list):
        raise TypeError("parser result type differs")
    expected_outcomes = {
        "identity_missing": ("identity_missing", False, True),
        "field_ambiguity": ("field_ambiguity", True, True),
        "success": (None, True, False),
    }
    if parsed["status"] not in expected_outcomes:
        raise ValueError("parser status differs")
    expected_failure, expected_identity, fields_must_be_empty = expected_outcomes[parsed["status"]]
    if parsed["failure_class"] != expected_failure or parsed["identity_gate_passed"] is not expected_identity:
        raise ValueError("parser outcome differs")
    if fields_must_be_empty and parsed["fields"] != []:
        raise ValueError("parser outcome fields differ")
    if len(parsed["fields"]) > 2:
        raise ValueError("parser field cardinality differs")
    names = []
    target = TARGETS[target_id]
    for field in parsed["fields"]:
        _require_exact_keys(field, PARSER_FIELD_KEYS, "parser field schema differs")
        if field["field_name"] not in PROMOTED_FIELDS or field["state"] != "SOURCE_BOUND_candidate":
            raise ValueError("parser field value differs")
        if not isinstance(field["normalized_string"], str) or not field["normalized_string"]:
            raise TypeError("parser normalized field differs")
        if field["wire_sha256"] != parsed["wire_sha256"] or field["decoded_sha256"] != parsed["decoded_sha256"] or field["parser_version"] != ACCEPTED_PARSER_VERSION:
            raise ValueError("parser field binding differs")
        locator = field["source_locator"]
        _require_exact_keys(locator, PARSER_LOCATOR_KEYS, "parser locator schema differs")
        if locator["document_kind"] not in {"PDF_page", "HTML_element"} or locator["label"] not in {"provider_identifier", "return_type"}:
            raise ValueError("parser locator value differs")
        if isinstance(locator["ordinal"], bool) or not isinstance(locator["ordinal"], int) or locator["ordinal"] < 1:
            raise TypeError("parser locator ordinal differs")
        expected_document_kind = "PDF_page" if target["content_type"] == "application/pdf" else "HTML_element"
        if locator["document_kind"] != expected_document_kind:
            raise ValueError("parser locator document differs")
        if field["field_name"] == "provider_and_identifier":
            if field["normalized_string"] != target["provider"] or locator["label"] != "provider_identifier":
                raise ValueError("parser provider field differs")
        elif not target["return_allowed"] or locator["label"] != "return_type" or field["normalized_string"] not in {
            "price_return", "gross_total_return", "net_total_return", "total_return",
            "capitalizing_NAV_net_of_fund_fees", "no_income_return", "unresolved",
        }:
            raise ValueError("parser return field differs")
        names.append(field["field_name"])
    if len(names) != len(set(names)):
        raise ValueError("parser field duplication differs")


def _raise_deadline_timeout(_signum: int, _frame: Any) -> None:
    raise TimeoutError


def _remaining_deadline(target_deadline: float, run_deadline: float, *, cap: float | None = None) -> float:
    remaining = min(target_deadline, run_deadline) - time.monotonic()
    if remaining <= 0:
        raise TimeoutError
    return min(cap, remaining) if cap is not None else remaining


def _publish_private_package(files: Mapping[str, bytes]) -> None:
    _assert_guard_healthy_if_active()
    validate_terminal_package(files)
    if PACKAGE_PATH.exists():
        raise FileExistsError("private package already exists")
    staging = PRIVATE_ROOT / ".private-package.staging"
    staging.mkdir(mode=0o700)
    os.chmod(staging, 0o700)
    if not _owned_private_directory(staging):
        raise ValueError("private staging ownership differs")
    for name, body in sorted(files.items()):
        _write_exclusive(staging / name, body)
    _fsync_directory(staging)
    _assert_guard_healthy_if_active()
    os.rename(staging, PACKAGE_PATH)
    _fsync_directory(PRIVATE_ROOT)


def _recover_package_publication(bindings: Mapping[str, str], proposal_hash: str, acceptance_hash: str) -> dict[str, bytes] | None:
    staging = PRIVATE_ROOT / ".private-package.staging"
    if PACKAGE_PATH.exists():
        package = _load_package(PACKAGE_PATH)
        if package is None:
            raise ValueError("private package ownership differs")
        _validate_package_bindings(package, bindings, proposal_hash, acceptance_hash)
        return package
    if not staging.exists():
        return None
    package = _load_package(staging)
    if package is None:
        raise ValueError("private staging recovery differs")
    _validate_package_bindings(package, bindings, proposal_hash, acceptance_hash)
    _assert_guard_healthy_if_active()
    os.rename(staging, PACKAGE_PATH)
    _fsync_directory(PRIVATE_ROOT)
    return package


def _scan_recovery_receipt(path: Path, bindings: Mapping[str, str], proposal_hash: str, acceptance_hash: str) -> tuple[dict[str, Any] | None, bool]:
    if not path.exists() and not path.is_symlink():
        return None, False
    if not _owned_regular(path):
        return None, True
    try:
        receipt, _ = _load_canonical(path)
        _validate_receipt_bindings(receipt, bindings, proposal_hash, acceptance_hash)
        return receipt, False
    except (MetadataRunActivationClosed, ValueError, KeyError, TypeError):
        return None, True


def _inspect_running_recovery(bindings: Mapping[str, str], proposal_hash: str, acceptance_hash: str) -> tuple[dict[str, bytes] | None, dict[str, Any] | None, list[tuple[Path, Mapping[str, Any]]], tuple[Path, ...]]:
    package = _recover_package_publication(bindings, proposal_hash, acceptance_hash)
    committed, committed_conflict = _scan_recovery_receipt(COMMITTED_RECEIPT_PATH, bindings, proposal_hash, acceptance_hash)
    failed, failed_conflict = _scan_recovery_receipt(FAILED_RECEIPT_PATH, bindings, proposal_hash, acceptance_hash)
    recovery_failed, recovery_conflict = _scan_recovery_receipt(RECOVERY_RECEIPT_PATH, bindings, proposal_hash, acceptance_hash)
    failed_candidates = [(FAILED_RECEIPT_PATH, failed), (RECOVERY_RECEIPT_PATH, recovery_failed)]
    conflicts = tuple(path for path, conflict in (
        (COMMITTED_RECEIPT_PATH, committed_conflict), (FAILED_RECEIPT_PATH, failed_conflict),
        (RECOVERY_RECEIPT_PATH, recovery_conflict),
    ) if conflict)
    return package, committed, [(path, receipt) for path, receipt in failed_candidates if receipt is not None], conflicts


def _write_content_addressed_recovery_receipt(body: bytes) -> Path:
    """Publish immutable recovery evidence without selecting an occupied fixed name."""

    _assert_guard_healthy_if_active()
    digest = _sha256(body)
    if not RECOVERY_RECEIPTS_PATH.exists():
        RECOVERY_RECEIPTS_PATH.mkdir(mode=0o700)
        _fsync_directory(PRIVATE_ROOT)
    if not _owned_private_directory(RECOVERY_RECEIPTS_PATH):
        raise ValueError("recovery receipt directory differs")
    path = RECOVERY_RECEIPTS_PATH / f"sha256-{digest}.json"
    if path.exists() or path.is_symlink():
        if not _owned_regular(path) or path.read_bytes() != body:
            raise ValueError("content-addressed recovery collision")
        return path
    temporary = RECOVERY_RECEIPTS_PATH / f".sha256-{digest}.staging"
    if temporary.exists() or temporary.is_symlink():
        if not _owned_regular(temporary) or temporary.read_bytes() != body:
            raise ValueError("content-addressed recovery staging differs")
    else:
        _write_exclusive(temporary, body)
    try:
        _assert_guard_healthy_if_active()
        os.link(temporary, path, follow_symlinks=False)
    except FileExistsError:
        if not _owned_regular(path) or path.read_bytes() != body:
            raise ValueError("content-addressed recovery collision")
    _assert_guard_healthy_if_active()
    temporary.unlink()
    _fsync_directory(RECOVERY_RECEIPTS_PATH)
    if not _owned_regular(path) or path.read_bytes() != body:
        raise ValueError("content-addressed recovery durability differs")
    return path


def _package_evidence_hash(
    bindings: Mapping[str, str], proposal_hash: str, acceptance_hash: str,
) -> tuple[str, bool]:
    if not PACKAGE_PATH.exists() and not PACKAGE_PATH.is_symlink():
        return ZERO_HASH, False
    package = _load_package(PACKAGE_PATH)
    if package is not None:
        try:
            _validate_package_bindings(package, bindings, proposal_hash, acceptance_hash)
            manifest = private_package_tree_manifest(package)
            return _sha256(_canonical_bytes(manifest)), True
        except (ValueError, KeyError, TypeError):
            pass
    nodes = _filesystem_evidence(PACKAGE_PATH)
    return _sha256(_canonical_bytes(nodes)), False


def _filesystem_evidence(path: Path) -> list[dict[str, Any]]:
    """Hash malformed evidence deterministically without following links."""

    root = path.parent
    pending = [path]
    nodes: list[dict[str, Any]] = []
    while pending:
        node = pending.pop()
        metadata = node.lstat()
        relative = node.relative_to(root).as_posix()
        record: dict[str, Any] = {
            "path": relative, "mode": stat.S_IMODE(metadata.st_mode), "size": metadata.st_size,
            "uid": metadata.st_uid, "nlink": metadata.st_nlink,
        }
        if stat.S_ISLNK(metadata.st_mode):
            record.update({"type": "symlink", "target": os.readlink(node)})
        elif stat.S_ISREG(metadata.st_mode):
            record.update({"type": "regular", "sha256": _sha256(node.read_bytes())})
        elif stat.S_ISDIR(metadata.st_mode):
            record["type"] = "directory"
            pending.extend(sorted(node.iterdir(), key=lambda item: item.name, reverse=True))
        else:
            record["type"] = "unsupported"
        nodes.append(record)
    return sorted(nodes, key=lambda item: item["path"])


def _artifact_evidence_hash(path: Path) -> str:
    if not path.exists() and not path.is_symlink():
        return ZERO_HASH
    metadata = path.lstat()
    if stat.S_ISREG(metadata.st_mode):
        return _sha256(path.read_bytes())
    return _sha256(_canonical_bytes(_filesystem_evidence(path)))


def _terminal_inventory(
    bindings: Mapping[str, str], proposal_hash: str, acceptance_hash: str, selected_path: str,
) -> list[dict[str, str]]:
    fixed = (
        ("private-package", PACKAGE_PATH), ("committed-receipt.json", COMMITTED_RECEIPT_PATH),
        ("failed-receipt.json", FAILED_RECEIPT_PATH), ("recovery-failure-receipt.json", RECOVERY_RECEIPT_PATH),
    )
    entries: list[dict[str, str]] = []
    package_hash, package_valid = _package_evidence_hash(bindings, proposal_hash, acceptance_hash)
    entries.append({
        "path": "private-package",
        "classification": "VALID_CONTRADICTORY" if package_valid else ("ABSENT" if package_hash == ZERO_HASH else "MALFORMED_PRESERVED"),
        "sha256": package_hash,
    })
    for label, path in fixed[1:]:
        if not path.exists() and not path.is_symlink():
            entries.append({"path": label, "classification": "ABSENT", "sha256": ZERO_HASH})
            continue
        digest = _artifact_evidence_hash(path)
        valid = False
        if _owned_regular(path):
            body = path.read_bytes()
            digest = _sha256(body)
            try:
                receipt, canonical = _load_canonical(path)
                _validate_receipt_bindings(receipt, bindings, proposal_hash, acceptance_hash)
                valid = canonical == body
            except (MetadataRunActivationClosed, ValueError, KeyError, TypeError):
                pass
        entries.append({"path": label, "classification": "VALID_SELECTED" if valid and label == selected_path else ("VALID_CONTRADICTORY" if valid else "MALFORMED_PRESERVED"), "sha256": digest})
    if RECOVERY_RECEIPTS_PATH.exists() or RECOVERY_RECEIPTS_PATH.is_symlink():
        if not _owned_private_directory(RECOVERY_RECEIPTS_PATH):
            raise ValueError("recovery receipt directory differs")
        for path in sorted(RECOVERY_RECEIPTS_PATH.iterdir(), key=lambda item: item.name):
            label = f"recovery-receipts/{path.name}"
            digest = _artifact_evidence_hash(path)
            valid = False
            if _owned_regular(path):
                body = path.read_bytes()
                digest = _sha256(body)
                valid_name = path.name == f"sha256-{digest}.json"
                try:
                    receipt, canonical = _load_canonical(path)
                    _validate_receipt_bindings(receipt, bindings, proposal_hash, acceptance_hash)
                    valid = valid_name and canonical == body
                except (MetadataRunActivationClosed, ValueError, KeyError, TypeError):
                    pass
            entries.append({"path": label, "classification": "VALID_SELECTED" if valid and label == selected_path else ("VALID_CONTRADICTORY" if valid else "MALFORMED_PRESERVED"), "sha256": digest})
    if sum(entry["classification"] == "VALID_SELECTED" for entry in entries) != 1:
        raise ValueError("terminal inventory selection differs")
    return entries


def validate_failed_terminal_commitment(
    value: Mapping[str, Any], *, inventory: Sequence[Mapping[str, str]], selected_receipt_bytes: bytes,
) -> dict[str, Any]:
    keys = {
        "schema_version", "artifact", "owner_profile_id", "run_id", "activation_proposal_sha256",
        "owner_run_acceptance_sha256", "implementation_review_sha256", "selected_receipt_path",
        "selected_receipt_sha256", "preserved_terminal_inventory",
    }
    _require_exact_keys(value, keys, "failed terminal commitment schema differs")
    if (value["schema_version"], value["artifact"], value["owner_profile_id"], value["run_id"]) != (
        "1.0", "strategic_policy_metadata_acquisition_v4_failed_terminal_commitment", OWNER_PROFILE_ID, RUN_ID,
    ):
        raise ValueError("failed terminal commitment identity differs")
    for key in ("activation_proposal_sha256", "owner_run_acceptance_sha256", "implementation_review_sha256", "selected_receipt_sha256"):
        _require_hash(value[key], "failed terminal commitment hash differs")
    if value["selected_receipt_sha256"] != _sha256(selected_receipt_bytes):
        raise ValueError("selected receipt hash differs")
    selected_path = value["selected_receipt_path"]
    if selected_path != "failed-receipt.json" and not re.fullmatch(r"recovery-receipts/sha256-[0-9a-f]{64}\.json", selected_path or ""):
        raise ValueError("selected receipt path differs")
    if not isinstance(inventory, Sequence) or isinstance(inventory, (str, bytes)):
        raise ValueError("terminal inventory differs")
    normalized = []
    for entry in inventory:
        _require_exact_keys(entry, {"path", "classification", "sha256"}, "terminal inventory entry differs")
        if entry["classification"] not in {"VALID_SELECTED", "VALID_CONTRADICTORY", "MALFORMED_PRESERVED", "ABSENT"}:
            raise ValueError("terminal inventory classification differs")
        _require_hash(entry["sha256"], "terminal inventory hash differs")
        normalized.append(dict(entry))
    expected_prefix = ["private-package", "committed-receipt.json", "failed-receipt.json", "recovery-failure-receipt.json"]
    paths = [entry["path"] for entry in normalized]
    if paths[:4] != expected_prefix or paths[4:] != sorted(paths[4:]) or len(paths) != len(set(paths)):
        raise ValueError("terminal inventory ordering differs")
    selected = [entry for entry in normalized if entry["classification"] == "VALID_SELECTED"]
    if len(selected) != 1 or selected[0]["path"] != selected_path or selected[0]["sha256"] != value["selected_receipt_sha256"]:
        raise ValueError("terminal inventory selected relation differs")
    if value["preserved_terminal_inventory"] != normalized:
        raise ValueError("failed terminal commitment inventory differs")
    return dict(value)


def _failed_terminal_commitment(
    bindings: Mapping[str, str], proposal_hash: str, acceptance_hash: str,
    selected_path: str, selected_receipt_bytes: bytes,
) -> dict[str, Any]:
    inventory = _terminal_inventory(bindings, proposal_hash, acceptance_hash, selected_path)
    value = {
        "schema_version": "1.0", "artifact": "strategic_policy_metadata_acquisition_v4_failed_terminal_commitment",
        "owner_profile_id": OWNER_PROFILE_ID, "run_id": RUN_ID,
        "activation_proposal_sha256": proposal_hash, "owner_run_acceptance_sha256": acceptance_hash,
        "implementation_review_sha256": bindings["implementation_review_sha256"],
        "selected_receipt_path": selected_path, "selected_receipt_sha256": _sha256(selected_receipt_bytes),
        "preserved_terminal_inventory": inventory,
    }
    return validate_failed_terminal_commitment(value, inventory=inventory, selected_receipt_bytes=selected_receipt_bytes)


def _terminalize_recovery_failure(current: bytes, bindings: Mapping[str, str], proposal_hash: str, acceptance_hash: str) -> dict[str, Any]:
    receipt = _receipt(bindings, proposal_hash, acceptance_hash, failure_class="RECOVERY_FAILURE", recovery=True)
    _validate_receipt_bindings(receipt, bindings, proposal_hash, acceptance_hash)
    receipt_bytes = _canonical_bytes(receipt)
    receipt_path = _write_content_addressed_recovery_receipt(receipt_bytes)
    persisted, persisted_bytes = _load_canonical(receipt_path)
    _validate_receipt_bindings(persisted, bindings, proposal_hash, acceptance_hash)
    if persisted_bytes != receipt_bytes:
        raise ValueError("recovery receipt persistence differs")
    selected_path = f"recovery-receipts/{receipt_path.name}"
    commitment = _failed_terminal_commitment(bindings, proposal_hash, acceptance_hash, selected_path, receipt_bytes)
    commitment_bytes = _canonical_bytes(commitment)
    _write_atomic_new(FAILED_TERMINAL_COMMITMENT_PATH, commitment_bytes)
    terminal = _canonical_bytes(_state_value("FAILED_TERMINAL", bindings, proposal_hash, acceptance_hash, previous=current, receipt=commitment_bytes))
    _atomic_cas(STATE_PATH, current, terminal)
    return receipt


def _terminalize_failed_run(
    current: bytes, bindings: Mapping[str, str], proposal_hash: str, acceptance_hash: str, failure_class: str,
) -> dict[str, Any]:
    receipt = _receipt(bindings, proposal_hash, acceptance_hash, failure_class=failure_class)
    receipt_bytes = _canonical_bytes(receipt)
    if not FAILED_RECEIPT_PATH.exists() and not FAILED_RECEIPT_PATH.is_symlink():
        _write_atomic_new(FAILED_RECEIPT_PATH, receipt_bytes)
        selected_path = "failed-receipt.json"
    elif _owned_regular(FAILED_RECEIPT_PATH) and FAILED_RECEIPT_PATH.read_bytes() == receipt_bytes:
        selected_path = "failed-receipt.json"
    else:
        receipt = _receipt(bindings, proposal_hash, acceptance_hash, failure_class="RECOVERY_FAILURE", recovery=True)
        receipt_bytes = _canonical_bytes(receipt)
        path = _write_content_addressed_recovery_receipt(receipt_bytes)
        selected_path = f"recovery-receipts/{path.name}"
    commitment = _failed_terminal_commitment(bindings, proposal_hash, acceptance_hash, selected_path, receipt_bytes)
    commitment_bytes = _canonical_bytes(commitment)
    _write_atomic_new(FAILED_TERMINAL_COMMITMENT_PATH, commitment_bytes)
    terminal = _canonical_bytes(_state_value("FAILED_TERMINAL", bindings, proposal_hash, acceptance_hash, previous=current, receipt=commitment_bytes))
    _atomic_cas(STATE_PATH, current, terminal)
    return receipt


def _recover_failed_commitment(
    current: bytes, bindings: Mapping[str, str], proposal_hash: str, acceptance_hash: str,
) -> dict[str, Any] | None:
    if not FAILED_TERMINAL_COMMITMENT_PATH.exists() and not FAILED_TERMINAL_COMMITMENT_PATH.is_symlink():
        return None
    commitment, commitment_bytes = _load_canonical(FAILED_TERMINAL_COMMITMENT_PATH)
    selected_path = commitment.get("selected_receipt_path")
    path = FAILED_RECEIPT_PATH if selected_path == "failed-receipt.json" else PRIVATE_ROOT / str(selected_path)
    receipt, receipt_bytes = _load_canonical(path)
    _validate_receipt_bindings(receipt, bindings, proposal_hash, acceptance_hash)
    inventory = _terminal_inventory(bindings, proposal_hash, acceptance_hash, str(selected_path))
    validate_failed_terminal_commitment(commitment, inventory=inventory, selected_receipt_bytes=receipt_bytes)
    terminal = _canonical_bytes(_state_value("FAILED_TERMINAL", bindings, proposal_hash, acceptance_hash, previous=current, receipt=commitment_bytes))
    _atomic_cas(STATE_PATH, current, terminal)
    return receipt


def _receipt(bindings: Mapping[str, str], proposal_hash: str, acceptance_hash: str, *, files: Mapping[str, bytes] | None = None, failure_class: str | None = None, recovery: bool = False) -> dict[str, Any]:
    common = {
        "schema_version": "1.0", "owner_profile_id": OWNER_PROFILE_ID, "run_id": RUN_ID,
        "activation_proposal_sha256": proposal_hash, "owner_run_acceptance_sha256": acceptance_hash,
        "implementation_review_sha256": bindings["implementation_review_sha256"],
    }
    if files is not None:
        commit = validate_terminal_package(files)
        counts = {status: 0 for status in TERMINAL_STATUSES}
        for record in commit["target_terminal_records"]:
            counts[record["status"]] += 1
        return {**common, "artifact": "strategic_policy_metadata_acquisition_v4_committed_receipt", "terminal_state": "COMMITTED", "target_count": 6, "attempt_count": 6, "status_counts": counts, "private_COMMIT_sha256": commit["COMMIT_sha256"], "authority": AUTHORITY}
    return {**common, "artifact": "strategic_policy_metadata_acquisition_v4_recovery_failure_receipt" if recovery else "strategic_policy_metadata_acquisition_v4_failed_receipt", "terminal_state": "FAILED_TERMINAL", "failure_class": failure_class, "authority": FAILED_AUTHORITY}


def execute_authorized_run() -> dict[str, Any]:
    """Execute the sole network-capable path after every exact gate succeeds."""

    if ACTIVATION_PROPOSAL_SHA256 is None or OWNER_RUN_ACCEPTANCE_SHA256 is None:
        raise MetadataRunActivationClosed("metadata run activation remains closed")
    proposal, proposal_bytes = _load_canonical(ACTIVATION_PROPOSAL_PATH, expected_hash=ACTIVATION_PROPOSAL_SHA256)
    _validate_proposal(proposal)
    proposal_hash = _sha256(proposal_bytes)
    acceptance, acceptance_bytes = _load_canonical(OWNER_RUN_ACCEPTANCE_PATH, expected_hash=OWNER_RUN_ACCEPTANCE_SHA256)
    _validate_owner_run_acceptance(acceptance, proposal_hash)
    acceptance_hash = _sha256(acceptance_bytes)
    _validate_construction_chain()
    bindings = proposal["bindings"]
    dependency = _validate_dependency_and_review(bindings)
    _install_authenticated_import_guard(dependency)

    _assert_guard_healthy_if_active()
    _prepare_private_root(PRIVATE_ROOT)
    _assert_guard_healthy_if_active()
    lock_descriptor = os.open(LOCK_PATH, os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o600)
    try:
        os.fchmod(lock_descriptor, 0o600)
        lock_metadata = os.fstat(lock_descriptor)
        if lock_metadata.st_uid != os.getuid() or lock_metadata.st_nlink != 1 or stat.S_IMODE(lock_metadata.st_mode) != 0o600:
            raise ValueError("run lock ownership differs")
        fcntl.flock(lock_descriptor, fcntl.LOCK_EX)
        generation_zero = _canonical_bytes(_state_value("AUTHORIZED_NOT_STARTED", bindings, proposal_hash, acceptance_hash))
        if not STATE_PATH.exists():
            _write_atomic_new(STATE_PATH, generation_zero)
        if not _owned_regular(STATE_PATH):
            raise ValueError("state ownership differs")
        current = STATE_PATH.read_bytes()
        try:
            current_state = json.loads(current)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError("state JSON differs") from exc
        if not isinstance(current_state, dict) or _canonical_bytes(current_state) != current:
            raise ValueError("state is not canonical")
        if current_state.get("state") == "COMMITTED":
            receipt, receipt_bytes = _select_terminal_receipt("COMMITTED", current_state.get("terminal_artifact_sha256", ""), bindings, proposal_hash, acceptance_hash)
            running_prior = _canonical_bytes(_state_value("RUNNING", bindings, proposal_hash, acceptance_hash, previous=generation_zero))
            expected_terminal = _canonical_bytes(_state_value("COMMITTED", bindings, proposal_hash, acceptance_hash, previous=running_prior, receipt=receipt_bytes))
            package = _load_package(PACKAGE_PATH)
            if current != expected_terminal or package is None or receipt["private_COMMIT_sha256"] != _validate_package_bindings(package, bindings, proposal_hash, acceptance_hash)["COMMIT_sha256"]:
                raise ValueError("committed terminal evidence differs")
            _reject_contradictory_terminal_evidence("COMMITTED", bindings, proposal_hash, acceptance_hash)
            return _guarded_return(receipt)
        if current_state.get("state") == "FAILED_TERMINAL":
            receipt, receipt_bytes = _select_terminal_receipt("FAILED_TERMINAL", current_state.get("terminal_artifact_sha256", ""), bindings, proposal_hash, acceptance_hash)
            running_prior = _canonical_bytes(_state_value("RUNNING", bindings, proposal_hash, acceptance_hash, previous=generation_zero))
            expected_terminal = _canonical_bytes(_state_value("FAILED_TERMINAL", bindings, proposal_hash, acceptance_hash, previous=running_prior, receipt=receipt_bytes))
            if current != expected_terminal:
                raise ValueError("failed terminal evidence differs")
            _reject_contradictory_terminal_evidence("FAILED_TERMINAL", bindings, proposal_hash, acceptance_hash, selected_receipt=receipt)
            return _guarded_return(receipt)
        if current_state.get("state") == "RUNNING":
            expected_running = _canonical_bytes(_state_value("RUNNING", bindings, proposal_hash, acceptance_hash, previous=generation_zero))
            if current != expected_running:
                raise ValueError("running state differs")
            recovered_failed = _recover_failed_commitment(current, bindings, proposal_hash, acceptance_hash)
            if recovered_failed is not None:
                return _guarded_return(recovered_failed)
            try:
                package, committed, failed_candidates, receipt_conflicts = _inspect_running_recovery(bindings, proposal_hash, acceptance_hash)
            except (MetadataRunActivationClosed, ValueError, KeyError, TypeError):
                return _guarded_return(_terminalize_recovery_failure(current, bindings, proposal_hash, acceptance_hash))
            if package is not None and committed is None:
                if failed_candidates or COMMITTED_RECEIPT_PATH in receipt_conflicts:
                    return _guarded_return(_terminalize_recovery_failure(current, bindings, proposal_hash, acceptance_hash))
                committed = _receipt(bindings, proposal_hash, acceptance_hash, files=package)
                committed_bytes = _canonical_bytes(committed)
                _write_atomic_new(COMMITTED_RECEIPT_PATH, committed_bytes)
            action, selected_failed_path, selected_failed = _classify_running_recovery(package, committed, failed_candidates)
            if action == "CAS_RUNNING_TO_COMMITTED_NO_NETWORK":
                _validate_receipt_bindings(committed, bindings, proposal_hash, acceptance_hash)
                receipt_bytes = COMMITTED_RECEIPT_PATH.read_bytes()
                terminal = _canonical_bytes(_state_value("COMMITTED", bindings, proposal_hash, acceptance_hash, previous=current, receipt=receipt_bytes))
                _atomic_cas(STATE_PATH, current, terminal)
                return _guarded_return(committed)
            if action == "PRESERVE_FAILED_RECEIPT_CAS_FAILED_TERMINAL_NO_NETWORK":
                _validate_receipt_bindings(selected_failed, bindings, proposal_hash, acceptance_hash)
                return _guarded_return(_terminalize_failed_run(current, bindings, proposal_hash, acceptance_hash, selected_failed["failure_class"]))
            return _guarded_return(_terminalize_recovery_failure(current, bindings, proposal_hash, acceptance_hash))
        if current != generation_zero:
            raise ValueError("authorized state differs")
        running = _canonical_bytes(_state_value("RUNNING", bindings, proposal_hash, acceptance_hash, previous=current))
        _atomic_cas(STATE_PATH, current, running)

        stage = "environment"
        run_deadline = time.monotonic() + 270
        run_previous_handler = None
        run_alarm_armed = False
        try:
            if signal.getitimer(signal.ITIMER_REAL) != (0.0, 0.0):
                raise ValueError("existing process deadline differs")
            run_previous_handler = signal.signal(signal.SIGALRM, _raise_deadline_timeout)
            signal.setitimer(signal.ITIMER_REAL, _remaining_deadline(run_deadline, run_deadline))
            run_alarm_armed = True
            # Environment is intentionally first accessed only after durable RUNNING.
            if any(os.environ.get(name) for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "SSL_CERT_FILE", "REQUESTS_CA_BUNDLE")):
                raise ValueError("network environment differs")
            results = []
            stage = "network"
            for ordinal, target_id in enumerate(TARGET_ORDER, 1):
                target = TARGETS[target_id]
                target_deadline = min(run_deadline, time.monotonic() + 45)
                raw_socket = None
                connection = None
                response = None
                request_started = False
                failure = None
                wire = bytearray()
                content_type = ""
                content_encoding = "identity"
                try:
                    split = urlsplit(target["URL"])
                    if split.scheme != "https" or split.hostname is None or split.port not in (None, 443) or split.username or split.password or split.fragment:
                        raise ValueError("fixed target URL differs")
                    target_remaining = _remaining_deadline(target_deadline, run_deadline)
                    signal.setitimer(signal.ITIMER_REAL, target_remaining)
                    addresses = socket.getaddrinfo(split.hostname, 443, type=socket.SOCK_STREAM)
                    public = []
                    for family, socktype, proto, _, sockaddr in addresses:
                        try:
                            address = ipaddress.ip_address(sockaddr[0])
                        except ValueError as exc:
                            raise OSError("DNS address differs") from exc
                        if not (address.is_private or address.is_loopback or address.is_link_local or address.is_multicast or address.is_reserved or address.is_unspecified):
                            public.append((family, socktype, proto, sockaddr))
                    if not public:
                        raise OSError
                    family, socktype, proto, sockaddr = public[0]
                    context = ssl.create_default_context()
                    raw_socket = socket.socket(family, socktype, proto)
                    connection = http.client.HTTPSConnection(split.hostname, 443, timeout=_remaining_deadline(target_deadline, run_deadline, cap=10), context=context)
                    connection.response_class = _HeaderBoundedHTTPResponse
                    raw_socket.settimeout(_remaining_deadline(target_deadline, run_deadline, cap=10))
                    raw_socket.connect(sockaddr)
                    raw_socket.settimeout(_remaining_deadline(target_deadline, run_deadline, cap=10))
                    tls_socket = context.wrap_socket(raw_socket, server_hostname=split.hostname)
                    connection.sock = tls_socket
                    request_target = split.path or "/"
                    if split.query:
                        request_target += "?" + split.query
                    request_started = True
                    tls_socket.settimeout(_remaining_deadline(target_deadline, run_deadline, cap=10))
                    connection.request("GET", request_target, headers={"Accept": target["content_type"], "Accept-Encoding": "gzip, identity", "Connection": "close", "User-Agent": "invest-copilot-metadata-v4/1"})
                    tls_socket.settimeout(_remaining_deadline(target_deadline, run_deadline, cap=10))
                    response = connection.getresponse()
                    _remaining_deadline(target_deadline, run_deadline)
                    if 300 <= response.status < 400:
                        failure = "URL_OR_REDIRECT"
                    elif response.status != 200:
                        failure = "HTTP_STATUS"
                    else:
                        content_type = response.getheader("Content-Type", "")
                        content_encoding = response.getheader("Content-Encoding", "identity").casefold()
                        while True:
                            tls_socket.settimeout(_remaining_deadline(target_deadline, run_deadline, cap=15))
                            chunk = response.read(65_536)
                            _remaining_deadline(target_deadline, run_deadline)
                            if not chunk:
                                break
                            wire.extend(chunk)
                            if len(wire) > WIRE_LIMIT:
                                raise OverflowError
                except (TimeoutError, socket.timeout, socket.gaierror):
                    failure = "TIMEOUT"
                except OverflowError:
                    failure = "WIRE_LIMIT"
                except http.client.LineTooLong:
                    failure = "HEADER_LIMIT"
                except (OSError, ssl.SSLError, http.client.HTTPException):
                    failure = "URL_OR_REDIRECT"
                finally:
                    try:
                        _assert_guard_healthy_if_active()
                    finally:
                        for resource in (response, connection, raw_socket):
                            if resource is not None:
                                try:
                                    resource.close()
                                except Exception:
                                    pass
                        try:
                            signal.setitimer(signal.ITIMER_REAL, _remaining_deadline(run_deadline, run_deadline))
                        except Exception:
                            pass
                if failure is not None:
                    results.append(_transport_failure_result(target_id, ordinal, failure, request_started=request_started, observed_wire_bytes=len(wire)))
                    continue
                _remaining_deadline(run_deadline, run_deadline)
                raw = bytes(wire)
                raw_hash = _sha256(raw)
                try:
                    status, failure, identity, parser_completed, candidate_count, fields, decoded_count = _parse_archived_body(
                        target_id, target, content_type, content_encoding, raw
                    )
                except _BodyContractError as exc:
                    parser_completed, identity, candidate_count, fields = False, False, 0, []
                    decoded_count = 0
                    failure = exc.code
                    if failure in {"CONTENT_ENCODING", "DECODE_LIMIT", "GZIP_INVALID", "MIME_MISMATCH", "BODY_SAFETY"}:
                        status = "BODY_REJECTED"
                    else:
                        status = "PARSER_FAILURE"
                record = {"target_id": target_id, "ordinal": ordinal, "status": status, "raw_presence": "present", "raw_sha256": raw_hash, "observed_wire_bytes": len(raw), "observed_decoded_bytes": decoded_count, "stored_raw_bytes": len(raw), "HTTP_accepted": True, "identity_passed": identity, "parser_completed": parser_completed, "candidate_count": candidate_count, "failure_class": failure}
                attempt = {"target_id": target_id, "ordinal": ordinal, "request_started": True, "request_count": 1, "HTTP_accepted": True, "observed_wire_bytes": len(raw), "observed_decoded_bytes": decoded_count, "stored_raw_bytes": len(raw), "raw_sha256": raw_hash, "terminal_status": status, "failure_class": failure}
                results.append({"record": record, "attempt": attempt, "fields": fields, "raw": raw})
            stage = "package_possible"
            _remaining_deadline(run_deadline, run_deadline)
            files = _build_private_package(results, bindings, proposal_hash, acceptance_hash)
            _remaining_deadline(run_deadline, run_deadline)
            _publish_private_package(files)
            stage = "receipt_possible"
            _remaining_deadline(run_deadline, run_deadline)
            receipt = _receipt(bindings, proposal_hash, acceptance_hash, files=files)
            receipt_bytes = _canonical_bytes(receipt)
            _write_atomic_new(COMMITTED_RECEIPT_PATH, receipt_bytes)
            stage = "commit_cas"
            _remaining_deadline(run_deadline, run_deadline)
            terminal = _canonical_bytes(_state_value("COMMITTED", bindings, proposal_hash, acceptance_hash, previous=running, receipt=receipt_bytes))
            _atomic_cas(STATE_PATH, running, terminal)
            _remaining_deadline(run_deadline, run_deadline)
            return _guarded_return(receipt)
        except BaseException:
            if stage in {"package_possible", "receipt_possible", "commit_cas"}:
                # Durable package + committed receipt are authoritative.  Leave
                # RUNNING so the next invocation completes the COMMITTED CAS.
                raise
            failure_class = {
                "environment": "NETWORK_CLIENT_FAILURE", "network": "GLOBAL_TRANSPORT_CONTRACT_FAILURE",
            }[stage]
            return _guarded_return(_terminalize_failed_run(running, bindings, proposal_hash, acceptance_hash, failure_class))
        finally:
            try:
                _assert_guard_healthy_if_active()
            finally:
                if run_alarm_armed:
                    try:
                        signal.setitimer(signal.ITIMER_REAL, 0)
                    except Exception:
                        pass
                if run_previous_handler is not None:
                    try:
                        signal.signal(signal.SIGALRM, run_previous_handler)
                    except Exception:
                        pass
    finally:
        try:
            _assert_guard_healthy_if_active()
        finally:
            try:
                fcntl.flock(lock_descriptor, fcntl.LOCK_UN)
            finally:
                os.close(lock_descriptor)


def validate_state(value: Mapping[str, Any], *, previous_bytes: bytes | None = None, terminal_receipt_bytes: bytes | None = None) -> dict[str, Any]:
    keys = {"schema_version", "artifact", "owner_profile_id", "run_id", "activation_proposal_sha256", "owner_run_acceptance_sha256", "implementation_sha256", "dependency_contract_sha256", "state", "generation", "prior_state_sha256", "terminal_artifact_sha256"}
    _require_exact_keys(value, keys, "state schema differs")
    if (value["schema_version"], value["artifact"], value["owner_profile_id"], value["run_id"]) != (
        "1.0", "strategic_policy_metadata_acquisition_v4_live_run_state", OWNER_PROFILE_ID, RUN_ID,
    ):
        raise ValueError("state identity differs")
    for key in ("activation_proposal_sha256", "owner_run_acceptance_sha256", "implementation_sha256", "dependency_contract_sha256", "prior_state_sha256", "terminal_artifact_sha256"):
        _require_hash(value[key], "state hash differs")
    expected = {
        "AUTHORIZED_NOT_STARTED": (0, ZERO_HASH, ZERO_HASH),
        "RUNNING": (1, _sha256(previous_bytes) if previous_bytes is not None else None, ZERO_HASH),
        "COMMITTED": (2, _sha256(previous_bytes) if previous_bytes is not None else None, _sha256(terminal_receipt_bytes) if terminal_receipt_bytes is not None else None),
        "FAILED_TERMINAL": (2, _sha256(previous_bytes) if previous_bytes is not None else None, _sha256(terminal_receipt_bytes) if terminal_receipt_bytes is not None else None),
    }
    if isinstance(value["generation"], bool) or not isinstance(value["generation"], int):
        raise ValueError("state generation differs")
    if value["state"] not in expected or (value["generation"], value["prior_state_sha256"], value["terminal_artifact_sha256"]) != expected[value["state"]]:
        raise ValueError("state transition differs")
    return dict(value)


def _validate_status_counts(value: Any, *, committed: bool) -> None:
    _require_exact_keys(value, set(TERMINAL_STATUSES), "status counts schema differs")
    if any(isinstance(v, bool) or not isinstance(v, int) or v < 0 for v in value.values()) or sum(value.values()) != 6:
        raise ValueError("status counts differ")
    if committed and value["NOT_ATTEMPTED_GLOBAL_FAILURE"] != 0:
        raise ValueError("committed global-failure count differs")


def validate_receipt(value: Mapping[str, Any]) -> dict[str, Any]:
    common = {"schema_version", "artifact", "owner_profile_id", "run_id", "activation_proposal_sha256", "owner_run_acceptance_sha256", "implementation_review_sha256", "terminal_state", "authority"}
    if value.get("artifact") == "strategic_policy_metadata_acquisition_v4_committed_receipt":
        keys = common | {"target_count", "attempt_count", "status_counts", "private_COMMIT_sha256"}
        _require_exact_keys(value, keys, "committed receipt schema differs")
        if any(isinstance(value[key], bool) or not isinstance(value[key], int) for key in ("target_count", "attempt_count")):
            raise ValueError("committed receipt count differs")
        if value["terminal_state"] != "COMMITTED" or value["target_count"] != 6 or value["attempt_count"] != 6 or value["authority"] != AUTHORITY:
            raise ValueError("committed receipt differs")
        _validate_status_counts(value["status_counts"], committed=True)
        _require_hash(value["private_COMMIT_sha256"], "COMMIT hash differs")
    else:
        _require_exact_keys(value, common | {"failure_class"}, "failed receipt schema differs")
        if value.get("artifact") not in {"strategic_policy_metadata_acquisition_v4_failed_receipt", "strategic_policy_metadata_acquisition_v4_recovery_failure_receipt"}:
            raise ValueError("failed receipt artifact differs")
        if value["terminal_state"] != "FAILED_TERMINAL" or value["failure_class"] not in GLOBAL_FAILURES or value["authority"] != FAILED_AUTHORITY:
            raise ValueError("failed receipt differs")
    if (value["schema_version"], value["owner_profile_id"], value["run_id"]) != ("1.0", OWNER_PROFILE_ID, RUN_ID):
        raise ValueError("receipt identity differs")
    for key in ("activation_proposal_sha256", "owner_run_acceptance_sha256", "implementation_review_sha256"):
        _require_hash(value[key], "receipt hash differs")
    return dict(value)


def _validate_field(value: Mapping[str, Any], target_id: str, raw_hash: str) -> None:
    _require_exact_keys(value, PROMOTED_FIELD_KEYS, "promoted field schema differs")
    if value["field_name"] not in PROMOTED_FIELDS or value["state"] != "SOURCE_BOUND_candidate" or value["raw_sha256"] != raw_hash:
        raise ValueError("promoted field differs")
    locator = value["source_locator"]
    _require_exact_keys(locator, {"document_kind", "ordinal", "label"}, "source locator schema differs")
    if locator["document_kind"] not in {"PDF_page", "HTML_element"} or locator["label"] not in {"provider_identifier", "return_type"}:
        raise ValueError("source locator enum differs")
    if isinstance(locator["ordinal"], bool) or not isinstance(locator["ordinal"], int) or locator["ordinal"] < 1:
        raise ValueError("source locator ordinal differs")
    target = TARGETS[target_id]
    if value["field_name"] == "provider_and_identifier":
        if value["normalized_string"] != target["provider"] or locator["label"] != "provider_identifier":
            raise ValueError("provider candidate differs")
    elif not target["return_allowed"] or locator["label"] != "return_type" or value["normalized_string"] not in {
        "price_return", "gross_total_return", "net_total_return", "total_return",
        "capitalizing_NAV_net_of_fund_fees", "no_income_return", "unresolved",
    }:
        raise ValueError("return candidate differs")


def _json_file(files: Mapping[str, bytes], name: str) -> dict[str, Any]:
    try:
        value = json.loads(files[name])
    except (KeyError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("normalized file invalid") from exc
    if not isinstance(value, dict) or _canonical_bytes(value) != files[name]:
        raise ValueError("normalized file is not canonical")
    return value


def validate_terminal_package(files: Mapping[str, bytes]) -> dict[str, Any]:
    if not isinstance(files, Mapping) or any(not isinstance(k, str) or not isinstance(v, bytes) for k, v in files.items()):
        raise ValueError("package input differs")
    required = {"candidate-registry.json", "residual-gap-matrix.json", "attempt-ledger.json", "COMMIT.json"}
    raw_names = {f"raw-target-{i:02d}.bin" for i in range(1, 7)}
    if not required <= set(files) or set(files) - required - raw_names:
        raise ValueError("package file universe differs")
    commit = _json_file(files, "COMMIT.json")
    _require_exact_keys(commit, COMMIT_KEYS, "COMMIT schema differs")
    fixed = (commit["schema_version"], commit["artifact"], commit["owner_profile_id"], commit["run_id"], commit["registry_sha256"], commit["terminal_state"])
    if fixed != ("1.0", "strategic_policy_metadata_acquisition_v4_private_COMMIT", OWNER_PROFILE_ID, RUN_ID, REGISTRY_SHA256, "COMMITTED"):
        raise ValueError("COMMIT identity differs")
    if commit["live_run_design_sha256"] != DESIGN_SHA256 or commit["live_run_design_review_sha256"] != DESIGN_REVIEW_SHA256 or commit["owner_construction_acceptance_sha256"] != CONSTRUCTION_ACCEPTANCE_SHA256:
        raise ValueError("COMMIT construction binding differs")
    for key in ("live_run_design_sha256", "live_run_design_review_sha256", "owner_construction_acceptance_sha256", "activation_proposal_sha256", "owner_run_acceptance_sha256", "implementation_sha256", "tests_sha256", "dependency_contract_sha256", "implementation_review_sha256", "registry_sha256", "internal_package_hash"):
        _require_hash(commit[key], "COMMIT hash field differs")
    if commit["authority"] != AUTHORITY:
        raise ValueError("COMMIT authority differs")

    present = commit["present_files"]
    expected_present_names = sorted(set(files) - {"COMMIT.json"})
    if not isinstance(present, dict) or list(present) != expected_present_names:
        raise ValueError("present files differ")
    for name, meta in present.items():
        _require_exact_keys(meta, {"sha256", "size"}, "present file record differs")
        if isinstance(meta["size"], bool) or not isinstance(meta["size"], int):
            raise ValueError("present file size differs")
        if meta != {"sha256": _sha256(files[name]), "size": len(files[name])}:
            raise ValueError("present file binding differs")
    if commit["absent_raw_files"] != sorted(raw_names - set(files)):
        raise ValueError("absent raw complement differs")
    internal_preimage = dict(commit)
    internal_preimage.pop("internal_package_hash")
    if commit["internal_package_hash"] != _sha256(_canonical_bytes(internal_preimage)):
        raise ValueError("internal package hash differs")

    registry = _json_file(files, "candidate-registry.json")
    gaps = _json_file(files, "residual-gap-matrix.json")
    ledger = _json_file(files, "attempt-ledger.json")
    base_keys = COMMON_KEYS
    _require_exact_keys(registry, base_keys | {"targets"}, "candidate registry schema differs")
    _require_exact_keys(gaps, base_keys | {"gaps"}, "gap matrix schema differs")
    _require_exact_keys(ledger, base_keys | {"attempts"}, "attempt ledger schema differs")
    artifacts = (
        (registry, "strategic_policy_metadata_acquisition_v4_candidate_registry"),
        (gaps, "strategic_policy_metadata_acquisition_v4_residual_gap_matrix"),
        (ledger, "strategic_policy_metadata_acquisition_v4_attempt_ledger"),
    )
    for value, artifact in artifacts:
        if (value["schema_version"], value["artifact"], value["owner_profile_id"], value["run_id"], value["activation_proposal_sha256"], value["owner_run_acceptance_sha256"], value["registry_sha256"], value["authority"]) != (
            "1.0", artifact, OWNER_PROFILE_ID, RUN_ID, commit["activation_proposal_sha256"], commit["owner_run_acceptance_sha256"], REGISTRY_SHA256, NORMALIZED_AUTHORITY,
        ):
            raise ValueError("normalized governance binding differs")

    targets = registry["targets"]
    attempts = ledger["attempts"]
    terminal = commit["target_terminal_records"]
    commit_attempts = commit["attempt_records"]
    if not all(isinstance(v, list) and len(v) == 6 for v in (targets, attempts, terminal, commit_attempts)):
        raise ValueError("target cardinality differs")
    if any(tuple(item.get("target_id") for item in values) != TARGET_ORDER for values in (targets, attempts, terminal, commit_attempts)):
        raise ValueError("target order differs")
    if attempts != commit_attempts:
        raise ValueError("attempt ledger and COMMIT differ")

    promoted_by_target: dict[str, set[str]] = {}
    failure_by_target: dict[str, str | None] = {}
    for index, (target, attempt, record) in enumerate(zip(targets, attempts, terminal, strict=True), start=1):
        target_id = TARGET_ORDER[index - 1]
        target_spec = TARGETS[target_id]
        _require_exact_keys(target, {"target_id", "ordinal", "instrument_id", "ISIN", "status", "raw_sha256", "identity_passed", "promoted_fields"}, "candidate target schema differs")
        _require_exact_keys(attempt, ATTEMPT_KEYS, "attempt schema differs")
        _require_exact_keys(record, TARGET_RECORD_KEYS, "terminal target schema differs")
        if isinstance(target["ordinal"], bool) or not isinstance(target["ordinal"], int) or target["ordinal"] != index or target["instrument_id"] != target_spec["instrument_id"] or target["ISIN"] != target_spec["ISIN"]:
            raise ValueError("candidate target identity differs")
        if any(isinstance(item["ordinal"], bool) or not isinstance(item["ordinal"], int) for item in (attempt, record)) or attempt["ordinal"] != index or record["ordinal"] != index:
            raise ValueError("record ordinal differs")
        status = record["status"]
        failure = record["failure_class"]
        if status not in COMMITTABLE_STATUSES or failure not in STATUS_FAILURES[status]:
            raise ValueError("status failure relation differs")
        raw_name = f"raw-target-{index:02d}.bin"
        raw_present = raw_name in files
        raw_hash = _sha256(files[raw_name]) if raw_present else None
        expected_presence = "present" if raw_present else "absent"
        if raw_present != (status in RAW_PRESENT_STATUSES) or record["raw_presence"] != expected_presence:
            raise ValueError("raw status relation differs")
        for key in ("observed_wire_bytes", "observed_decoded_bytes", "stored_raw_bytes", "candidate_count"):
            if isinstance(record[key], bool) or not isinstance(record[key], int) or record[key] < 0:
                raise ValueError("terminal count differs")
        maximum_wire = WIRE_LIMIT + 65_536 if failure == "WIRE_LIMIT" else WIRE_LIMIT
        if record["observed_wire_bytes"] > maximum_wire or record["observed_decoded_bytes"] > DECODED_LIMIT:
            raise ValueError("transport count limit differs")
        if record["stored_raw_bytes"] != (len(files[raw_name]) if raw_present else 0) or record["raw_sha256"] != raw_hash:
            raise ValueError("raw hash or stored size differs")
        if raw_present and record["observed_wire_bytes"] != len(files[raw_name]):
            raise ValueError("complete wire count differs")
        if raw_present and status != "BODY_REJECTED":
            raw_body = files[raw_name]
            if raw_body.startswith(b"\x1f\x8b"):
                try:
                    expected_decoded = _stream_gzip_count(raw_body)
                except _BodyContractError as exc:
                    raise ValueError("archived gzip count differs") from exc
            else:
                expected_decoded = len(raw_body)
            if record["observed_decoded_bytes"] != expected_decoded:
                raise ValueError("decoded count differs")
        if not raw_present and status == "HTTP_OR_TRANSPORT_FAILURE" and record["stored_raw_bytes"] != 0:
            raise ValueError("absent raw stored count differs")
        bool_keys = ("HTTP_accepted", "identity_passed", "parser_completed")
        if any(not isinstance(record[key], bool) for key in bool_keys):
            raise ValueError("terminal boolean differs")
        if record["HTTP_accepted"] is not (status != "HTTP_OR_TRANSPORT_FAILURE"):
            raise ValueError("HTTP acceptance differs")
        if status in {"SUCCESS_FIELDS_PROMOTED", "SUCCESS_NO_FIELD_PROMOTED", "IDENTITY_FAILURE", "CANDIDATE_AMBIGUITY"} and not record["parser_completed"]:
            raise ValueError("parser completion differs")
        if status in {"SUCCESS_FIELDS_PROMOTED", "SUCCESS_NO_FIELD_PROMOTED", "CANDIDATE_AMBIGUITY"} and not record["identity_passed"]:
            raise ValueError("identity relation differs")
        if status == "IDENTITY_FAILURE" and record["identity_passed"]:
            raise ValueError("identity failure differs")
        fields = target["promoted_fields"]
        if not isinstance(fields, list):
            raise ValueError("promoted fields differ")
        for field in fields:
            _validate_field(field, target_id, raw_hash)
        names = [field["field_name"] for field in fields]
        if len(names) != len(set(names)):
            raise ValueError("candidate count differs")
        if status == "CANDIDATE_AMBIGUITY":
            if fields or record["candidate_count"] < 2:
                raise ValueError("ambiguous candidate count differs")
        elif record["candidate_count"] != len(fields):
            raise ValueError("candidate count differs")
        if status == "SUCCESS_FIELDS_PROMOTED" and not fields:
            raise ValueError("promoted success has no field")
        if status == "SUCCESS_NO_FIELD_PROMOTED" and fields:
            raise ValueError("no-field success has field")
        if (target["status"], target["raw_sha256"], target["identity_passed"]) != (status, raw_hash, record["identity_passed"]):
            raise ValueError("candidate terminal relation differs")
        expected_attempt = {key: record[key] for key in ATTEMPT_KEYS if key in record}
        expected_attempt.update({
            "target_id": target_id, "ordinal": index, "request_started": attempt["request_started"],
            "request_count": attempt["request_count"], "terminal_status": status,
        })
        if attempt["request_count"] not in {0, 1} or isinstance(attempt["request_count"], bool) or attempt["request_started"] is not (attempt["request_count"] == 1):
            raise ValueError("request count differs")
        if attempt != expected_attempt:
            raise ValueError("attempt terminal relation differs")
        if status != "HTTP_OR_TRANSPORT_FAILURE" and attempt["request_count"] != 1:
            raise ValueError("committable request count differs")
        promoted_by_target[target_id] = set(names)
        failure_by_target[target_id] = failure

    gap_items = gaps["gaps"]
    if not isinstance(gap_items, list):
        raise ValueError("gaps differ")
    seen: set[tuple[str, str]] = set()
    sort_keys = []
    for gap in gap_items:
        _require_exact_keys(gap, {"target_id", "field_name", "predecessor_state", "result_state", "failure_class"}, "gap schema differs")
        if gap["target_id"] not in TARGETS or gap["field_name"] not in ALL_FIELDS or gap["predecessor_state"] != "unchanged" or gap["result_state"] != "unchanged":
            raise ValueError("gap value differs")
        key = (gap["target_id"], gap["field_name"])
        if key in seen or gap["field_name"] in promoted_by_target[gap["target_id"]]:
            raise ValueError("gap duplication differs")
        expected_failure = failure_by_target[gap["target_id"]] or "not_promoted"
        if gap["failure_class"] != expected_failure:
            raise ValueError("gap failure differs")
        seen.add(key)
        sort_keys.append((TARGETS[gap["target_id"]]["ordinal"], gap["field_name"]))
    expected_gaps = {(target_id, field) for target_id in TARGET_ORDER for field in ALL_FIELDS - promoted_by_target[target_id]}
    if seen != expected_gaps or sort_keys != sorted(sort_keys):
        raise ValueError("gap completeness or order differs")
    return {**commit, "COMMIT_sha256": _sha256(files["COMMIT.json"])}


def terminal_publication_contract() -> dict[str, tuple[str, ...]]:
    return {
        "committed": ("atomic_private_package_and_COMMIT_fsync_parent", "committed_receipt_fsync_parent", "CAS_RUNNING_to_COMMITTED"),
        "failed": (
            "failed_or_content_addressed_recovery_receipt_fsync_parent",
            "complete_preserved_terminal_inventory",
            "failed_terminal_commitment_fsync_parent",
            "CAS_RUNNING_to_FAILED_TERMINAL",
        ),
    }


def recovery_contract(*, state: str, package_files: Mapping[str, bytes] | None, committed_receipt: Mapping[str, Any] | None, failed_receipt: Mapping[str, Any] | None) -> str:
    if state == "AUTHORIZED_NOT_STARTED":
        return "REQUIRE_EXACT_PROPOSAL_AND_OWNER_ACCEPTANCE_NO_NETWORK"
    if state in {"COMMITTED", "FAILED_TERMINAL"}:
        receipt = committed_receipt if state == "COMMITTED" else failed_receipt
        validate_receipt(receipt or {})
        return "RETURN_EXACT_TERMINAL_RECEIPT_NO_NETWORK"
    if state != "RUNNING":
        raise ValueError("recovery state differs")
    committed_valid = False
    if package_files is not None and committed_receipt is not None:
        try:
            commit = validate_terminal_package(package_files)
            receipt = validate_receipt(committed_receipt)
            committed_valid = receipt["private_COMMIT_sha256"] == commit["COMMIT_sha256"]
        except (ValueError, KeyError, TypeError):
            committed_valid = False
    failed_valid = False
    if failed_receipt is not None:
        try:
            validate_receipt(failed_receipt)
            failed_valid = True
        except (ValueError, KeyError, TypeError):
            failed_valid = False
    if committed_valid and not failed_valid:
        return "CAS_RUNNING_TO_COMMITTED_NO_NETWORK"
    if failed_valid and not committed_valid:
        return "PRESERVE_FAILED_RECEIPT_CAS_FAILED_TERMINAL_NO_NETWORK"
    return "CREATE_OR_VALIDATE_RECOVERY_FAILURE_CAS_FAILED_TERMINAL_NO_NETWORK"

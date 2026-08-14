"""Reusable immutable archive primitives for exact raw source response bytes."""

from __future__ import annotations

import base64
import hashlib
import json
import math
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from sqlalchemy import inspect, text


MANIFEST_VERSION = "fund-raw-source-archive-manifest:v1"
PACKAGE_VERSION = "fund-raw-source-archive-package:v1"
MANIFEST_ARTIFACT = "fund_raw_source_archive_manifest"
PACKAGE_ARTIFACT = "fund_raw_source_archive_package"
SEALED_STATUS = "sealed_raw_source_batch_zero_authority"
HISTORICAL_PIT_AUTHORITY = False
AUTHORITY = {
    "historical_pit_authority": False,
    "scenario_outcome_authority": False,
    "calibration_authority": False,
    "factor_admission_authority": False,
    "capital_deployment_authority": False,
    "order_authority": False,
    "trade_authority": False,
}

_HASH_PATTERN = re.compile(r"[0-9a-f]{64}")
_IDENTIFIER_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}")
_LOGICAL_NAME_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,191}")
_CONTENT_TYPE_PATTERN = re.compile(r"[\x21-\x7e]+(?:[ ]+[\x21-\x7e]+)*")
_SECRET_KEY_TOKENS = {
    "authorization",
    "bearer",
    "credential",
    "key",
    "password",
    "secret",
    "sig",
    "signature",
    "token",
}
_ENTRY_METADATA_KEYS = {
    "archive_entry_hash",
    "source_id",
    "canonical_url",
    "retrieved_at",
    "content_type",
    "content_length",
    "logical_payload_name",
    "retrieval_batch_id",
    "research_profile_id",
    "payload_sha256",
}
_MANIFEST_KEYS = {
    "schema_version",
    "artifact",
    "manifest_version",
    "status",
    "retrieval_batch_id",
    "research_profile_id",
    "payload_order",
    "payload_count",
    "total_content_length",
    "payloads",
    "historical_pit_authority",
    "authority",
    "manifest_hash",
}
_PACKAGE_KEYS = {
    "schema_version",
    "artifact",
    "package_version",
    "manifest",
    "payloads",
    "package_payload_hash",
}
_PACKAGE_PAYLOAD_KEYS = _ENTRY_METADATA_KEYS | {"response_base64"}


def canonical_bytes(value: Any) -> bytes:
    _reject_non_finite(value)
    return json.dumps(
        value,
        allow_nan=False,
        ensure_ascii=True,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("ascii")


def content_hash(value: Any) -> str:
    return hashlib.sha256(canonical_bytes(value)).hexdigest()


def bytes_hash(value: bytes) -> str:
    if not isinstance(value, bytes):
        raise ValueError("response payload must be exact bytes")
    return hashlib.sha256(value).hexdigest()


def _reject_non_finite(value: Any) -> None:
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError("non-finite metadata is prohibited")
    if isinstance(value, Mapping):
        for key, nested in value.items():
            if _is_secret_key(key):
                raise ValueError(f"secret-bearing metadata key is prohibited: {key}")
            _reject_non_finite(nested)
    elif isinstance(value, (list, tuple)):
        for nested in value:
            _reject_non_finite(nested)


def _is_secret_key(value: Any) -> bool:
    normalized = re.sub(r"[^a-z0-9]+", "_", str(value).lower()).strip("_")
    tokens = set(normalized.split("_"))
    compact = normalized.replace("_", "")
    sensitive_suffixes = (
        "apikey",
        "accesskey",
        "authorization",
        "credential",
        "password",
        "secret",
        "signature",
        "token",
    )
    return bool(tokens & _SECRET_KEY_TOKENS) or compact in {"key", "sig"} or compact.endswith(
        sensitive_suffixes
    )


def _identifier(value: Any, field: str) -> str:
    if not isinstance(value, str) or not _IDENTIFIER_PATTERN.fullmatch(value):
        raise ValueError(f"{field} is invalid")
    return value


def _logical_name(value: Any) -> str:
    if not isinstance(value, str) or not _LOGICAL_NAME_PATTERN.fullmatch(value):
        raise ValueError("logical_payload_name is invalid")
    return value


def _strict_length(value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError("content_length must be a non-negative integer")
    return value


def _timestamp(value: Any) -> str:
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError("retrieved_at must be an ISO-8601 timestamp") from exc
    else:
        raise ValueError("retrieved_at must be an ISO-8601 timestamp")
    if parsed.tzinfo is None:
        raise ValueError("retrieved_at must be timezone-aware")
    normalized = parsed.astimezone(timezone.utc)
    return normalized.isoformat(timespec="microseconds").replace("+00:00", "Z")


def canonicalize_url(value: Any) -> str:
    if not isinstance(value, str) or not value or any(char.isspace() for char in value):
        raise ValueError("canonical_url is malformed")
    try:
        parsed = urlsplit(value)
        port = parsed.port
    except ValueError as exc:
        raise ValueError("canonical_url is malformed") from exc
    if parsed.scheme.lower() != "https":
        raise ValueError("canonical_url must use HTTPS")
    if not parsed.hostname or parsed.username is not None or parsed.password is not None:
        raise ValueError("canonical_url must not contain user information")
    if parsed.fragment:
        raise ValueError("canonical_url must not contain fragments")
    query_items = parse_qsl(parsed.query, keep_blank_values=True, strict_parsing=True)
    if any(_is_secret_key(key) for key, _value in query_items):
        raise ValueError("canonical_url must not contain secret-bearing query parameters")
    host = parsed.hostname.lower()
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    netloc = host if port in (None, 443) else f"{host}:{port}"
    path = parsed.path or "/"
    canonical_query = urlencode(sorted(query_items), doseq=True)
    canonical = urlunsplit(("https", netloc, path, canonical_query, ""))
    if any(ord(char) < 33 or ord(char) > 126 for char in canonical):
        raise ValueError("canonical_url must contain printable ASCII only")
    return canonical


def _content_type(value: Any) -> str:
    if not isinstance(value, str):
        raise ValueError("content_type is invalid")
    if any(ord(char) < 32 or ord(char) > 126 for char in value):
        raise ValueError("content_type is invalid")
    normalized = " ".join(value.strip().split())
    if not normalized or not _CONTENT_TYPE_PATTERN.fullmatch(normalized):
        raise ValueError("content_type is invalid")
    return normalized


def canonical_archive_entry(
    response_bytes: bytes,
    *,
    source_id: Any,
    canonical_url: Any,
    retrieved_at: Any,
    content_type: Any,
    logical_payload_name: Any,
    retrieval_batch_id: Any,
    research_profile_id: Any,
    declared_content_length: Any | None = None,
    declared_payload_sha256: Any | None = None,
) -> dict[str, Any]:
    payload_sha256 = bytes_hash(response_bytes)
    content_length = len(response_bytes)
    if declared_content_length is not None and _strict_length(declared_content_length) != content_length:
        raise ValueError("declared content length does not match exact response bytes")
    if declared_payload_sha256 is not None:
        if not isinstance(declared_payload_sha256, str) or not _HASH_PATTERN.fullmatch(
            declared_payload_sha256
        ):
            raise ValueError("declared payload hash is invalid")
        if declared_payload_sha256 != payload_sha256:
            raise ValueError("declared payload hash does not match exact response bytes")
    metadata = {
        "source_id": _identifier(source_id, "source_id"),
        "canonical_url": canonicalize_url(canonical_url),
        "retrieved_at": _timestamp(retrieved_at),
        "content_type": _content_type(content_type),
        "content_length": content_length,
        "logical_payload_name": _logical_name(logical_payload_name),
        "retrieval_batch_id": _identifier(retrieval_batch_id, "retrieval_batch_id"),
        "research_profile_id": _identifier(research_profile_id, "research_profile_id"),
        "payload_sha256": payload_sha256,
    }
    return {
        **metadata,
        "archive_entry_hash": content_hash(metadata),
        "response_bytes": response_bytes,
    }


def _entry_metadata(entry: Mapping[str, Any]) -> dict[str, Any]:
    return {key: entry[key] for key in _ENTRY_METADATA_KEYS}


def _canonicalize_supplied_entry(entry: Mapping[str, Any]) -> dict[str, Any]:
    if set(entry) != _ENTRY_METADATA_KEYS | {"response_bytes"}:
        raise ValueError("archive entry keys differ from the exact contract")
    canonical = canonical_archive_entry(
        entry["response_bytes"],
        source_id=entry["source_id"],
        canonical_url=entry["canonical_url"],
        retrieved_at=entry["retrieved_at"],
        content_type=entry["content_type"],
        logical_payload_name=entry["logical_payload_name"],
        retrieval_batch_id=entry["retrieval_batch_id"],
        research_profile_id=entry["research_profile_id"],
        declared_content_length=entry["content_length"],
        declared_payload_sha256=entry["payload_sha256"],
    )
    if canonical["archive_entry_hash"] != entry["archive_entry_hash"]:
        raise ValueError("archive entry hash mismatch")
    return canonical


def build_raw_source_manifest(entries: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    canonical_entries = sorted(
        (_canonicalize_supplied_entry(dict(entry)) for entry in entries),
        key=lambda item: item["logical_payload_name"],
    )
    if not canonical_entries:
        raise ValueError("raw source archive batch cannot be empty")
    names = [entry["logical_payload_name"] for entry in canonical_entries]
    if len(names) != len(set(names)):
        raise ValueError("duplicate batch/logical payload name is ambiguous")
    batches = {entry["retrieval_batch_id"] for entry in canonical_entries}
    profiles = {entry["research_profile_id"] for entry in canonical_entries}
    if len(batches) != 1 or len(profiles) != 1:
        raise ValueError("one manifest must bind exactly one batch and research profile")
    metadata = [_entry_metadata(entry) for entry in canonical_entries]
    payload = {
        "schema_version": "1.0",
        "artifact": MANIFEST_ARTIFACT,
        "manifest_version": MANIFEST_VERSION,
        "status": SEALED_STATUS,
        "retrieval_batch_id": next(iter(batches)),
        "research_profile_id": next(iter(profiles)),
        "payload_order": "logical_payload_name_ascending",
        "payload_count": len(metadata),
        "total_content_length": sum(item["content_length"] for item in metadata),
        "payloads": metadata,
        "historical_pit_authority": HISTORICAL_PIT_AUTHORITY,
        "authority": dict(AUTHORITY),
    }
    return {**payload, "manifest_hash": content_hash(payload)}


def verify_raw_source_manifest(
    manifest: Mapping[str, Any], entries: Iterable[Mapping[str, Any]]
) -> dict[str, Any]:
    if set(manifest) != _MANIFEST_KEYS:
        return {"verified": False, "reason": "manifest_keys_mismatch"}
    supplied = dict(manifest)
    manifest_hash = supplied.pop("manifest_hash", None)
    if not isinstance(manifest_hash, str) or not _HASH_PATTERN.fullmatch(manifest_hash):
        return {"verified": False, "reason": "invalid_manifest_hash"}
    try:
        if content_hash(supplied) != manifest_hash:
            return {"verified": False, "reason": "manifest_hash_mismatch"}
        if supplied["historical_pit_authority"] is not False or supplied["authority"] != AUTHORITY:
            return {"verified": False, "reason": "authority_mismatch"}
        rebuilt = build_raw_source_manifest(entries)
    except (KeyError, TypeError, ValueError) as exc:
        return {"verified": False, "reason": "payload_rebuild_failed", "detail": str(exc)}
    if rebuilt != dict(manifest):
        return {"verified": False, "reason": "payloads_do_not_match_manifest"}
    return {
        "verified": True,
        "manifest_hash": manifest_hash,
        "payload_count": supplied["payload_count"],
        "total_content_length": supplied["total_content_length"],
        "historical_pit_authority": False,
    }


def build_raw_source_package(
    manifest: Mapping[str, Any], entries: Iterable[Mapping[str, Any]]
) -> dict[str, Any]:
    canonical_entries = sorted(
        (_canonicalize_supplied_entry(dict(entry)) for entry in entries),
        key=lambda item: item["logical_payload_name"],
    )
    verification = verify_raw_source_manifest(manifest, canonical_entries)
    if not verification["verified"]:
        raise ValueError(f"cannot package invalid raw archive: {verification['reason']}")
    package_payloads = [
        {
            **_entry_metadata(entry),
            "response_base64": base64.b64encode(entry["response_bytes"]).decode("ascii"),
        }
        for entry in canonical_entries
    ]
    wrapper = {
        "schema_version": "1.0",
        "artifact": PACKAGE_ARTIFACT,
        "package_version": PACKAGE_VERSION,
        "manifest": dict(manifest),
        "payloads": package_payloads,
    }
    return {**wrapper, "package_payload_hash": content_hash(wrapper)}


def verify_raw_source_package(package: Mapping[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    if set(package) != _PACKAGE_KEYS:
        raise ValueError("raw archive package keys differ from the exact contract")
    wrapper = dict(package)
    package_hash = wrapper.pop("package_payload_hash", None)
    if not isinstance(package_hash, str) or content_hash(wrapper) != package_hash:
        raise ValueError("raw archive package payload hash mismatch")
    if (
        wrapper["schema_version"] != "1.0"
        or wrapper["artifact"] != PACKAGE_ARTIFACT
        or wrapper["package_version"] != PACKAGE_VERSION
    ):
        raise ValueError("raw archive package version mismatch")
    entries = []
    if not isinstance(wrapper["payloads"], list):
        raise ValueError("raw archive package payload list is invalid")
    for item in wrapper["payloads"]:
        if not isinstance(item, Mapping) or set(item) != _PACKAGE_PAYLOAD_KEYS:
            raise ValueError("raw archive package payload keys differ from the exact contract")
        try:
            response_bytes = base64.b64decode(item["response_base64"], validate=True)
        except (TypeError, ValueError) as exc:
            raise ValueError("raw archive package contains invalid base64") from exc
        entry = {key: item[key] for key in _ENTRY_METADATA_KEYS}
        entry["response_bytes"] = response_bytes
        entries.append(_canonicalize_supplied_entry(entry))
    verification = verify_raw_source_manifest(wrapper["manifest"], entries)
    if not verification["verified"]:
        raise ValueError(f"raw archive package manifest verification failed: {verification['reason']}")
    return dict(wrapper["manifest"]), entries


def write_raw_source_package(package: Mapping[str, Any], path: Path) -> dict[str, Any]:
    verify_raw_source_package(package)
    destination = path.expanduser().resolve()
    destination.parent.mkdir(parents=True, exist_ok=True)
    payload = canonical_bytes(dict(package)) + b"\n"
    temporary = destination.with_name(destination.name + ".tmp")
    temporary.write_bytes(payload)
    os.chmod(temporary, 0o600)
    temporary.replace(destination)
    return {
        "package_path": str(destination),
        "package_file_sha256": hashlib.sha256(payload).hexdigest(),
        "package_payload_hash": package["package_payload_hash"],
        "manifest_hash": package["manifest"]["manifest_hash"],
    }


def load_raw_source_package(
    path: Path, *, expected_manifest_hash: str
) -> tuple[dict[str, Any], list[dict[str, Any]], dict[str, Any]]:
    if not _HASH_PATTERN.fullmatch(expected_manifest_hash):
        raise ValueError("expected manifest hash is invalid")
    source = path.expanduser().resolve()
    raw = source.read_bytes()
    try:
        package = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("raw archive package is not canonical JSON") from exc
    if raw != canonical_bytes(package) + b"\n":
        raise ValueError("raw archive package bytes are not canonical")
    manifest, entries = verify_raw_source_package(package)
    if manifest["manifest_hash"] != expected_manifest_hash:
        raise ValueError("raw archive package manifest hash differs from expected hash")
    binding = {
        "package_path": str(source),
        "package_file_sha256": hashlib.sha256(raw).hexdigest(),
        "package_payload_hash": package["package_payload_hash"],
        "manifest_hash": manifest["manifest_hash"],
    }
    return manifest, entries, binding


def _schema_present(conn) -> bool:
    if conn.engine.dialect.name == "postgresql":
        return all(
            conn.execute(text("SELECT to_regclass(:name)"), {"name": table_name}).scalar()
            for table_name in (
                "fund_raw_source_archive_manifests",
                "fund_raw_source_archive_payloads",
            )
        )
    tables = set(inspect(conn).get_table_names())
    return {
        "fund_raw_source_archive_manifests",
        "fund_raw_source_archive_payloads",
    }.issubset(tables)


def persist_raw_source_archive(
    conn, manifest: Mapping[str, Any], entries: Sequence[Mapping[str, Any]]
) -> dict[str, Any]:
    if not _schema_present(conn):
        raise ValueError("raw source archive schema is not installed")
    canonical_entries = [_canonicalize_supplied_entry(dict(entry)) for entry in entries]
    verification = verify_raw_source_manifest(manifest, canonical_entries)
    if not verification["verified"]:
        raise ValueError(f"raw source archive verification failed: {verification['reason']}")
    existing = conn.execute(text("""
        SELECT manifest_hash,manifest_json
        FROM fund_raw_source_archive_manifests
        WHERE research_profile_id=:profile AND retrieval_batch_id=:batch
    """), {
        "profile": manifest["research_profile_id"],
        "batch": manifest["retrieval_batch_id"],
    }).mappings().first()
    if existing:
        stored_manifest = (
            json.loads(existing["manifest_json"])
            if isinstance(existing["manifest_json"], str)
            else existing["manifest_json"]
        )
        if existing["manifest_hash"] != manifest["manifest_hash"] or stored_manifest != dict(manifest):
            raise ValueError("retrieval batch is already sealed with conflicting content")
        stored = verify_stored_raw_source_archive(conn, manifest["manifest_hash"])
        if not stored["verified"]:
            raise ValueError(f"idempotent replay found invalid stored archive: {stored['reason']}")
        return {**stored, "applied": False, "already_present": True}

    conn.execute(text("""
        INSERT INTO fund_raw_source_archive_manifests
          (manifest_hash,retrieval_batch_id,research_profile_id,payload_count,
           total_content_length,manifest_json,historical_pit_authority,status)
        VALUES
          (:manifest_hash,:batch,:profile,:payload_count,:total_length,
           :manifest_json,:historical_pit_authority,:status)
    """), {
        "manifest_hash": manifest["manifest_hash"],
        "batch": manifest["retrieval_batch_id"],
        "profile": manifest["research_profile_id"],
        "payload_count": manifest["payload_count"],
        "total_length": manifest["total_content_length"],
        "manifest_json": canonical_bytes(dict(manifest)).decode("ascii"),
        "historical_pit_authority": False,
        "status": SEALED_STATUS,
    })
    conn.execute(text("""
        INSERT INTO fund_raw_source_archive_payloads
          (archive_entry_hash,manifest_hash,retrieval_batch_id,research_profile_id,
           logical_payload_name,source_id,canonical_url,retrieved_at,content_type,
           content_length,payload_sha256,response_bytes)
        VALUES
          (:archive_entry_hash,:manifest_hash,:retrieval_batch_id,:research_profile_id,
           :logical_payload_name,:source_id,:canonical_url,:retrieved_at,:content_type,
           :content_length,:payload_sha256,:response_bytes)
    """), [
        {
            **_entry_metadata(entry),
            "manifest_hash": manifest["manifest_hash"],
            "response_bytes": entry["response_bytes"],
        }
        for entry in canonical_entries
    ])
    return {**verification, "applied": True, "already_present": False}


def verify_stored_raw_source_archive(conn, manifest_hash: str) -> dict[str, Any]:
    if not isinstance(manifest_hash, str) or not _HASH_PATTERN.fullmatch(manifest_hash):
        return {"verified": False, "reason": "invalid_manifest_hash"}
    if not _schema_present(conn):
        return {"verified": False, "reason": "raw_source_archive_schema_not_installed"}
    stored = conn.execute(text("""
        SELECT manifest_json FROM fund_raw_source_archive_manifests
        WHERE manifest_hash=:manifest_hash
    """), {"manifest_hash": manifest_hash}).scalar()
    if stored is None:
        return {"verified": False, "reason": "stored_manifest_not_found"}
    manifest = json.loads(stored) if isinstance(stored, str) else stored
    rows = conn.execute(text("""
        SELECT archive_entry_hash,source_id,canonical_url,retrieved_at,content_type,
               content_length,logical_payload_name,retrieval_batch_id,research_profile_id,
               payload_sha256,response_bytes
        FROM fund_raw_source_archive_payloads
        WHERE manifest_hash=:manifest_hash
        ORDER BY logical_payload_name
    """), {"manifest_hash": manifest_hash}).mappings().all()
    entries = []
    try:
        for row in rows:
            response_bytes = row["response_bytes"]
            if isinstance(response_bytes, memoryview):
                response_bytes = response_bytes.tobytes()
            entry = {key: row[key] for key in _ENTRY_METADATA_KEYS}
            entry["response_bytes"] = response_bytes
            entries.append(_canonicalize_supplied_entry(entry))
    except (KeyError, TypeError, ValueError) as exc:
        return {"verified": False, "reason": "stored_payload_invalid", "detail": str(exc)}
    return verify_raw_source_manifest(manifest, entries)

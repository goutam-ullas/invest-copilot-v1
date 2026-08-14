"""Immutable manifests for normalized macro-vintage baselines."""

from __future__ import annotations

import hashlib
import json
import math
import re
from datetime import date, datetime, time, timezone
from decimal import Decimal, InvalidOperation
from typing import Any, Iterable, Mapping, Sequence

from sqlalchemy import bindparam, inspect, text


MANIFEST_VERSION = "macro-vintage-manifest:v1"
ARCHIVE_CLASS = "normalized_baseline"
RETENTION_DISCLOSURE = (
    "Normalized vintage rows and their canonical source-payload hashes are retained; "
    "raw provider response payloads are not retained by this archive."
)
_HASH_PATTERN = re.compile(r"^[0-9a-f]{64}$")
_ROW_COLUMNS = (
    "research_profile_id",
    "source_registry_hash",
    "source_id",
    "series_id",
    "observation_date",
    "available_at",
    "retrieved_at",
    "release_id",
    "revision_id",
    "value",
    "source_payload_hash",
)
_IMMUTABLE_CONTENT_COLUMNS = tuple(
    column for column in _ROW_COLUMNS if column != "retrieved_at"
)


def _canonical_bytes(payload: Any) -> bytes:
    return json.dumps(
        payload,
        allow_nan=False,
        ensure_ascii=True,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")


def _hash(payload: Any) -> str:
    return hashlib.sha256(_canonical_bytes(payload)).hexdigest()


def _canonical_timestamp(value: Any) -> str:
    if isinstance(value, datetime):
        parsed = value
    else:
        raw = str(value).strip().replace("Z", "+00:00")
        try:
            parsed = datetime.fromisoformat(raw)
        except ValueError as exc:
            raise ValueError(f"invalid macro-vintage timestamp: {value}") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).isoformat(timespec="microseconds")


def _canonical_date(value: Any) -> str:
    if isinstance(value, datetime):
        parsed = value.date()
    elif isinstance(value, date):
        parsed = value
    else:
        try:
            parsed = date.fromisoformat(str(value)[:10])
        except ValueError as exc:
            raise ValueError(f"invalid macro-vintage observation date: {value}") from exc
    return parsed.isoformat()


def _canonical_number(value: Any) -> str:
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise ValueError("macro-vintage value must be numeric") from exc
    if not number.is_finite() or not math.isfinite(float(number)):
        raise ValueError("macro-vintage value must be finite")
    if number == 0:
        return "0"
    rendered = format(number.normalize(), "f")
    return rendered.rstrip("0").rstrip(".") if "." in rendered else rendered


def canonical_vintage_row(
    row: Mapping[str, Any], *, validate_hashes: bool = True
) -> dict[str, Any]:
    missing = [column for column in _ROW_COLUMNS if row.get(column) is None]
    if missing:
        raise ValueError(f"macro-vintage row is incomplete: {','.join(missing)}")
    normalized = {column: str(row[column]) for column in _ROW_COLUMNS}
    normalized["observation_date"] = _canonical_date(row["observation_date"])
    normalized["available_at"] = _canonical_timestamp(row["available_at"])
    normalized["retrieved_at"] = _canonical_timestamp(row["retrieved_at"])
    normalized["value"] = _canonical_number(row["value"])
    if validate_hashes:
        for field in ("source_registry_hash", "source_payload_hash"):
            if not _HASH_PATTERN.fullmatch(normalized[field]):
                raise ValueError(f"macro-vintage {field} must be a SHA-256 hash")
    return normalized


def immutable_vintage_content(row: Mapping[str, Any]) -> dict[str, Any]:
    """Canonical semantic content; retrieval time is intentionally not identity."""
    # Duplicate detection must also work for pre-validation legacy rows. New
    # manifests still enforce proper SHA-256 bindings in canonical_vintage_row.
    normalized = canonical_vintage_row(row, validate_hashes=False)
    return {column: normalized[column] for column in _IMMUTABLE_CONTENT_COLUMNS}


def _as_of_timestamp(as_of: date | datetime | str) -> str:
    if isinstance(as_of, datetime):
        parsed = as_of
    else:
        raw = str(as_of).strip()
        if isinstance(as_of, date):
            parsed = datetime.combine(as_of, time.max, tzinfo=timezone.utc)
        elif "T" in raw or " " in raw:
            parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        else:
            parsed = datetime.combine(date.fromisoformat(raw), time.max, tzinfo=timezone.utc)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).isoformat(timespec="microseconds")


def _load_rows(
    conn,
    *,
    research_profile_id: str,
    source_id: str,
    as_of_timestamp: str,
    series_ids: Sequence[str] | None,
) -> list[dict[str, Any]]:
    statement = (
        "SELECT research_profile_id, source_registry_hash, source_id, series_id, "
        "observation_date, available_at, retrieved_at, release_id, revision_id, "
        "value, source_payload_hash FROM fund_macro_source_vintages "
        "WHERE research_profile_id=:profile AND source_id=:source "
        "AND available_at<=:as_of AND retrieved_at<=:as_of"
    )
    params: dict[str, Any] = {
        "profile": research_profile_id,
        "source": source_id,
        "as_of": as_of_timestamp,
    }
    query = text(statement)
    if series_ids:
        query = text(statement + " AND series_id IN :series_ids").bindparams(
            bindparam("series_ids", expanding=True)
        )
        params["series_ids"] = sorted(set(series_ids))
    rows = [canonical_vintage_row(row) for row in conn.execute(query, params).mappings()]
    return sorted(
        rows,
        key=lambda row: (
            row["series_id"],
            row["observation_date"],
            row["available_at"],
            row["revision_id"],
            row["source_payload_hash"],
        ),
    )


def resolve_row_source_registry_hash(
    conn,
    *,
    research_profile_id: str,
    source_id: str,
    series_ids: Sequence[str] | None = None,
) -> str:
    """Return the one registry hash bound to the requested archived row scope."""
    statement = (
        "SELECT DISTINCT source_registry_hash "
        "FROM fund_macro_source_vintages "
        "WHERE research_profile_id=:profile AND source_id=:source"
    )
    params: dict[str, Any] = {
        "profile": research_profile_id,
        "source": source_id,
    }
    query = text(statement)
    requested_series = sorted(set(series_ids or []))
    if requested_series:
        query = text(statement + " AND series_id IN :series_ids").bindparams(
            bindparam("series_ids", expanding=True)
        )
        params["series_ids"] = requested_series
    values = [
        str(value)
        for value in conn.execute(query, params).scalars()
    ]
    if not values:
        raise ValueError("macro-vintage source has no archived rows")
    if len(values) != 1 or not _HASH_PATTERN.fullmatch(values[0]):
        raise ValueError("macro-vintage source rows have ambiguous registry lineage")
    return values[0]


def validate_archived_registry_definition(
    definition: Mapping[str, Any],
    *,
    archive_file_sha256: str,
    research_profile_id: str,
    source_registry_hash: str,
    source_id: str,
) -> dict[str, Any]:
    """Validate and normalize a historical source-registry lineage definition."""
    if not _HASH_PATTERN.fullmatch(archive_file_sha256):
        raise ValueError("archived registry file SHA-256 is missing or invalid")
    expected_file_sha256 = hashlib.sha256(_canonical_bytes(definition) + b"\n").hexdigest()
    if archive_file_sha256 != expected_file_sha256:
        raise ValueError("archived registry file SHA-256 does not match canonical definition")
    if definition.get("artifact") != "fund_research_source_registry_archive":
        raise ValueError("archived registry definition has the wrong artifact type")
    if str(definition.get("research_profile_id")) != research_profile_id:
        raise ValueError("archived registry definition has the wrong research profile")
    declared_hash = str(definition.get("source_registry_hash") or "")
    registry = definition.get("source_registry")
    if not isinstance(registry, list) or not registry:
        raise ValueError("archived registry definition is missing source_registry")
    calculated_hash = _hash(registry)
    if declared_hash != calculated_hash or calculated_hash != source_registry_hash:
        raise ValueError("archived registry definition does not match archived row lineage")
    source_ids = {
        str(item.get("id"))
        for item in registry
        if isinstance(item, Mapping) and item.get("id")
    }
    if source_id not in source_ids:
        raise ValueError(f"archived registry definition is missing source: {source_id}")
    controls = definition.get("controls")
    if not isinstance(controls, Mapping) or controls.get("historical_definition_only") is not True:
        raise ValueError("archived registry definition lacks historical-only controls")
    if controls.get("current_source_registry_claimed") is not False:
        raise ValueError("archived registry definition improperly claims to be current")
    normalized_definition = json.loads(_canonical_bytes(definition).decode("ascii"))
    return {
        "kind": "archived_source_registry_definition",
        "archive_file_sha256": archive_file_sha256,
        "archive_definition_hash": _hash(normalized_definition),
        "definition": normalized_definition,
    }


def _coverage(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    by_series: dict[str, list[Mapping[str, Any]]] = {}
    for row in rows:
        by_series.setdefault(str(row["series_id"]), []).append(row)
    return {
        "observation_date": {
            "first": min(row["observation_date"] for row in rows),
            "last": max(row["observation_date"] for row in rows),
        },
        "availability": {
            "first": min(row["available_at"] for row in rows),
            "last": max(row["available_at"] for row in rows),
        },
        "retrieval": {
            "first": min(row["retrieved_at"] for row in rows),
            "last": max(row["retrieved_at"] for row in rows),
        },
        "series": {
            series_id: {
                "row_count": len(series_rows),
                "observation_count": len({row["observation_date"] for row in series_rows}),
                "first_observation_date": min(row["observation_date"] for row in series_rows),
                "last_observation_date": max(row["observation_date"] for row in series_rows),
                "first_available_at": min(row["available_at"] for row in series_rows),
                "last_available_at": max(row["available_at"] for row in series_rows),
            }
            for series_id, series_rows in sorted(by_series.items())
        },
    }


def build_vintage_manifest(
    conn,
    *,
    research_profile_id: str,
    source_registry_hash: str,
    source_id: str,
    retrieval_batch_id: str,
    as_of: date | datetime | str,
    series_ids: Iterable[str] | None = None,
    archived_registry_definition: Mapping[str, Any] | None = None,
    archived_registry_file_sha256: str | None = None,
) -> dict[str, Any]:
    if not research_profile_id or not source_id or not retrieval_batch_id:
        raise ValueError("profile, source and retrieval batch are required")
    if not _HASH_PATTERN.fullmatch(source_registry_hash):
        raise ValueError("source_registry_hash must be a SHA-256 hash")
    as_of_timestamp = _as_of_timestamp(as_of)
    requested_series = sorted(set(series_ids or [])) or None
    rows = _load_rows(
        conn,
        research_profile_id=research_profile_id,
        source_id=source_id,
        as_of_timestamp=as_of_timestamp,
        series_ids=requested_series,
    )
    if not rows:
        raise ValueError("macro-vintage manifest cannot seal an empty dataset")
    actual_series = sorted({row["series_id"] for row in rows})
    if requested_series and actual_series != requested_series:
        missing = sorted(set(requested_series) - set(actual_series))
        raise ValueError(f"macro-vintage series coverage is incomplete: {','.join(missing)}")
    registry_hashes = {row["source_registry_hash"] for row in rows}
    if registry_hashes != {source_registry_hash}:
        raise ValueError("macro-vintage rows do not bind the requested source registry")
    if (archived_registry_definition is None) != (archived_registry_file_sha256 is None):
        raise ValueError("archived registry definition and file SHA-256 must be supplied together")
    registry_definition = None
    if archived_registry_definition is not None and archived_registry_file_sha256 is not None:
        registry_definition = validate_archived_registry_definition(
            archived_registry_definition,
            archive_file_sha256=archived_registry_file_sha256,
            research_profile_id=research_profile_id,
            source_registry_hash=source_registry_hash,
            source_id=source_id,
        )
    retrieval_values = sorted({row["retrieved_at"] for row in rows})
    payload = {
        "schema_version": "1.0",
        "artifact": "fund_macro_vintage_manifest",
        "manifest_version": MANIFEST_VERSION,
        "archive_class": ARCHIVE_CLASS,
        "raw_provider_payloads_retained": False,
        "retention_disclosure": RETENTION_DISCLOSURE,
        "research_profile_id": research_profile_id,
        "source_registry_hash": source_registry_hash,
        "source_id": source_id,
        "series_ids": actual_series,
        "retrieval_batch": {
            "batch_id": retrieval_batch_id,
            "retrieval_timestamp_count": len(retrieval_values),
            "first_retrieved_at": retrieval_values[0],
            "last_retrieved_at": retrieval_values[-1],
            "retrieval_timestamps_hash": _hash(retrieval_values),
        },
        "as_of_timestamp": as_of_timestamp,
        "coverage": _coverage(rows),
        "row_count": len(rows),
        "dataset_order": [
            "series_id", "observation_date", "available_at", "revision_id", "source_payload_hash"
        ],
        "dataset_hash": _hash(rows),
    }
    if registry_definition is not None:
        payload["source_registry_definition"] = registry_definition
    return {**payload, "manifest_hash": _hash(payload)}


def verify_vintage_manifest(conn, manifest: Mapping[str, Any]) -> dict[str, Any]:
    supplied = dict(manifest)
    manifest_hash = supplied.pop("manifest_hash", None)
    if not isinstance(manifest_hash, str) or _hash(supplied) != manifest_hash:
        return {"verified": False, "reason": "manifest_hash_mismatch"}
    try:
        registry_binding = supplied.get("source_registry_definition")
        archived_definition = None
        archived_file_sha256 = None
        if registry_binding is not None:
            if not isinstance(registry_binding, Mapping):
                raise ValueError("source registry definition binding is invalid")
            archived_definition = registry_binding.get("definition")
            archived_file_sha256 = registry_binding.get("archive_file_sha256")
            if not isinstance(archived_definition, Mapping):
                raise ValueError("archived registry definition is missing")
        rebuilt = build_vintage_manifest(
            conn,
            research_profile_id=str(supplied["research_profile_id"]),
            source_registry_hash=str(supplied["source_registry_hash"]),
            source_id=str(supplied["source_id"]),
            retrieval_batch_id=str(supplied["retrieval_batch"]["batch_id"]),
            as_of=str(supplied["as_of_timestamp"]),
            series_ids=list(supplied["series_ids"]),
            archived_registry_definition=archived_definition,
            archived_registry_file_sha256=archived_file_sha256,
        )
    except (KeyError, TypeError, ValueError) as exc:
        return {"verified": False, "reason": "live_row_rebuild_failed", "detail": str(exc)}
    if rebuilt != dict(manifest):
        return {
            "verified": False,
            "reason": "live_rows_do_not_match_manifest",
            "expected_dataset_hash": supplied.get("dataset_hash"),
            "actual_dataset_hash": rebuilt.get("dataset_hash"),
        }
    return {
        "verified": True,
        "manifest_hash": manifest_hash,
        "dataset_hash": supplied["dataset_hash"],
        "row_count": supplied["row_count"],
    }


def persist_vintage_manifest(conn, manifest: Mapping[str, Any]) -> dict[str, Any]:
    if not inspect(conn).has_table("fund_macro_vintage_manifests"):
        raise ValueError("macro-vintage manifest schema is not installed")
    verification = verify_vintage_manifest(conn, manifest)
    if not verification["verified"]:
        raise ValueError(f"macro-vintage manifest failed live verification: {verification['reason']}")
    batch_id = str(manifest["retrieval_batch"]["batch_id"])
    existing = conn.execute(text(
        "SELECT manifest_hash, manifest_json FROM fund_macro_vintage_manifests "
        "WHERE research_profile_id=:profile AND source_id=:source AND retrieval_batch_id=:batch"
    ), {
        "profile": manifest["research_profile_id"],
        "source": manifest["source_id"],
        "batch": batch_id,
    }).mappings().first()
    canonical_manifest = json.dumps(
        dict(manifest), allow_nan=False, sort_keys=True, separators=(",", ":")
    )
    if existing:
        stored = existing["manifest_json"]
        stored = json.loads(stored) if isinstance(stored, str) else stored
        if existing["manifest_hash"] != manifest["manifest_hash"] or stored != dict(manifest):
            raise ValueError("retrieval batch is already sealed with different content")
        return {**verification, "applied": False, "already_present": True}
    conn.execute(text(
        "INSERT INTO fund_macro_vintage_manifests "
        "(manifest_hash, research_profile_id, source_registry_hash, source_id, series_ids_json, "
        "retrieval_batch_id, as_of_timestamp, coverage_json, row_count, dataset_hash, "
        "archive_class, raw_provider_payloads_retained, manifest_json, status) "
        "VALUES (:manifest_hash,:profile,:registry,:source,:series,:batch,:as_of,:coverage,:rows,"
        ":dataset_hash,:archive_class,:raw_retained,:manifest,'sealed')"
    ), {
        "manifest_hash": manifest["manifest_hash"],
        "profile": manifest["research_profile_id"],
        "registry": manifest["source_registry_hash"],
        "source": manifest["source_id"],
        "series": json.dumps(manifest["series_ids"], separators=(",", ":")),
        "batch": batch_id,
        "as_of": manifest["as_of_timestamp"],
        "coverage": json.dumps(manifest["coverage"], sort_keys=True, separators=(",", ":")),
        "rows": manifest["row_count"],
        "dataset_hash": manifest["dataset_hash"],
        "archive_class": manifest["archive_class"],
        "raw_retained": False,
        "manifest": canonical_manifest,
    })
    return {**verification, "applied": True, "already_present": False}


def verify_stored_vintage_manifest(conn, manifest_hash: str) -> dict[str, Any]:
    if not inspect(conn).has_table("fund_macro_vintage_manifests"):
        return {"verified": False, "reason": "manifest_schema_not_installed"}
    raw = conn.execute(text(
        "SELECT manifest_json FROM fund_macro_vintage_manifests WHERE manifest_hash=:hash"
    ), {"hash": manifest_hash}).scalar()
    if raw is None:
        return {"verified": False, "reason": "stored_manifest_not_found"}
    manifest = json.loads(raw) if isinstance(raw, str) else raw
    return verify_vintage_manifest(conn, manifest)

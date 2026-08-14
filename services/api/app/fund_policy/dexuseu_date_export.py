"""Governed date-only DEXUSEU export from the sealed macro-vintage archive."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import re
import tempfile
from datetime import date
from pathlib import Path
from typing import Any, Mapping, Sequence

from sqlalchemy import text


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PRIVATE_ROOT = REPO_ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund"
DEFAULT_EXPORT_PATH = DEFAULT_PRIVATE_ROOT / "market-data/dexuseu-observation-dates.csv"
MANIFEST_HASH = "a8bdcb6ad17735fce5242f3f69d77656782ead3a8c378e5750bdbcdeab8c0a96"
SERIES_ID = "DEXUSEU"
SOURCE_ID = "fred_alfred"
QUERY_VERSION = "dexuseu-date-export:v1"
_HASH = re.compile(r"^[0-9a-f]{64}$")

# This query projects observation dates only. The value column is referenced solely
# by predicates evaluated in PostgreSQL and is never returned to Python.
DATE_QUERY = """
SELECT DISTINCT observation_date
FROM fund_macro_source_vintages
WHERE research_profile_id = :research_profile_id
  AND source_registry_hash = :source_registry_hash
  AND source_id = :source_id
  AND series_id = :series_id
  AND available_at <= :as_of_timestamp
  AND retrieved_at <= :as_of_timestamp
  AND value IS NOT NULL
  AND value NOT IN (
      'NaN'::double precision,
      'Infinity'::double precision,
      '-Infinity'::double precision
  )
ORDER BY observation_date
""".strip()

COUNT_QUERY = """
SELECT count(*) AS eligible_source_row_count,
       count(DISTINCT observation_date) AS exported_date_count
FROM fund_macro_source_vintages
WHERE research_profile_id = :research_profile_id
  AND source_registry_hash = :source_registry_hash
  AND source_id = :source_id
  AND series_id = :series_id
  AND available_at <= :as_of_timestamp
  AND retrieved_at <= :as_of_timestamp
  AND value IS NOT NULL
  AND value NOT IN (
      'NaN'::double precision,
      'Infinity'::double precision,
      '-Infinity'::double precision
  )
""".strip()


def file_hash(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def canonical_hash(payload: Any) -> str:
    encoded = json.dumps(
        payload, allow_nan=False, ensure_ascii=True, sort_keys=True, separators=(",", ":")
    ).encode("ascii")
    return hashlib.sha256(encoded).hexdigest()


def query_sha256() -> str:
    return hashlib.sha256((QUERY_VERSION + "\n" + DATE_QUERY + "\n" + COUNT_QUERY).encode()).hexdigest()


def _validate_manifest(raw: Mapping[str, Any]) -> dict[str, Any]:
    manifest = dict(raw)
    declared = manifest.pop("manifest_hash", None)
    if declared != MANIFEST_HASH or canonical_hash(manifest) != declared:
        raise ValueError("stored macro-vintage manifest hash is invalid")
    if (
        manifest.get("artifact") != "fund_macro_vintage_manifest"
        or manifest.get("source_id") != SOURCE_ID
        or SERIES_ID not in manifest.get("series_ids", [])
        or manifest.get("archive_class") != "normalized_baseline"
    ):
        raise ValueError("stored macro-vintage manifest has the wrong governed scope")
    return {**manifest, "manifest_hash": declared}


def _load_manifest(conn) -> dict[str, Any]:
    row = conn.execute(text("""
        SELECT manifest_json, status, archive_class, raw_provider_payloads_retained
        FROM fund_macro_vintage_manifests
        WHERE manifest_hash = :manifest_hash
    """), {"manifest_hash": MANIFEST_HASH}).mappings().one_or_none()
    if row is None or row["status"] != "sealed" or row["archive_class"] != "normalized_baseline":
        raise ValueError("sealed governed macro-vintage manifest is unavailable")
    if row["raw_provider_payloads_retained"] is not False:
        raise ValueError("stored manifest retention state differs")
    raw = row["manifest_json"]
    return _validate_manifest(json.loads(raw) if isinstance(raw, str) else raw)


def _verify_append_only(conn) -> None:
    trigger = conn.execute(text("""
        SELECT count(*)
        FROM pg_trigger
        WHERE tgrelid = 'fund_macro_source_vintages'::regclass
          AND tgname = 'trg_fund_macro_source_vintages_append_only'
          AND NOT tgisinternal
          AND tgenabled <> 'D'
    """)).scalar_one()
    if trigger != 1:
        raise ValueError("macro-vintage source table is not governed append-only")


def _query_parameters(manifest: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "research_profile_id": manifest["research_profile_id"],
        "source_registry_hash": manifest["source_registry_hash"],
        "source_id": SOURCE_ID,
        "series_id": SERIES_ID,
        "as_of_timestamp": manifest["as_of_timestamp"],
    }


def _query_dates(conn, manifest: Mapping[str, Any]) -> tuple[str, ...]:
    params = _query_parameters(manifest)
    dates = tuple(str(value) for value in conn.execute(text(DATE_QUERY), params).scalars())
    counts = conn.execute(text(COUNT_QUERY), params).mappings().one()
    if counts["eligible_source_row_count"] != len(dates) or counts["exported_date_count"] != len(dates):
        raise ValueError("DEXUSEU eligible rows are not one-to-one with exported dates")
    parsed: list[str] = []
    for value in dates:
        normalized = date.fromisoformat(value).isoformat()
        if normalized != value:
            raise ValueError("DEXUSEU observation date is not canonical ISO format")
        parsed.append(normalized)
    if not parsed or tuple(sorted(set(parsed))) != tuple(parsed):
        raise ValueError("DEXUSEU observation dates are empty, duplicated, or unsorted")
    return tuple(parsed)


def date_payload(dates: Sequence[str]) -> bytes:
    output = io.StringIO(newline="")
    writer = csv.writer(output, lineterminator="\r\n")
    writer.writerow(["observation_date"])
    writer.writerows((value,) for value in dates)
    return output.getvalue().encode("ascii")


def _secure_write(path: Path, payload: bytes, *, private_root: Path = DEFAULT_PRIVATE_ROOT) -> None:
    root = private_root.resolve()
    target = path.resolve(strict=False)
    if root not in target.parents or ".fund-account-truth" not in target.parts:
        raise ValueError("DEXUSEU export must remain inside the private fund truth directory")
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(path.parent, 0o700)
    descriptor, temporary = tempfile.mkstemp(prefix=".dexuseu-", dir=path.parent)
    try:
        os.fchmod(descriptor, 0o600)
        with os.fdopen(descriptor, "wb", closefd=True) as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
        os.chmod(path, 0o600)
    except BaseException:
        try:
            os.close(descriptor)
        except OSError:
            pass
        Path(temporary).unlink(missing_ok=True)
        raise


def _database_identity(conn) -> dict[str, str]:
    database, schema, server = conn.execute(text(
        "SELECT current_database(), current_schema(), coalesce(inet_server_addr()::text, '')"
    )).one()
    identity = {"database": str(database), "schema": str(schema), "server_address": str(server)}
    return {
        "database_name": identity["database"],
        "schema_name": identity["schema"],
        "database_identity_sha256": canonical_hash(identity),
        "credential_or_endpoint_disclosed": False,
    }


def export_governed_dates(engine, *, output_path: Path = DEFAULT_EXPORT_PATH) -> dict[str, Any]:
    """Export only dates, then independently repeat the date query on a new connection."""
    with engine.connect() as first:
        first.exec_driver_sql("SET TRANSACTION READ ONLY")
        manifest = _load_manifest(first)
        _verify_append_only(first)
        identity = _database_identity(first)
        dates = _query_dates(first, manifest)
    with engine.connect() as second:
        second.exec_driver_sql("SET TRANSACTION READ ONLY")
        repeated_manifest = _load_manifest(second)
        repeated_dates = _query_dates(second, repeated_manifest)
    if repeated_manifest["manifest_hash"] != manifest["manifest_hash"] or repeated_dates != dates:
        raise ValueError("independent repeat extraction differs")
    payload = date_payload(dates)
    _secure_write(output_path, payload)
    return {
        "manifest": manifest,
        "database_identity": identity,
        "dates": dates,
        "payload_sha256": hashlib.sha256(payload).hexdigest(),
        "payload_size_bytes": len(payload),
        "row_count": len(dates),
        "first_observation_date": dates[0],
        "last_observation_date": dates[-1],
        "query_version": QUERY_VERSION,
        "query_sha256": query_sha256(),
        "repeat_read_verification": True,
        "output_path": output_path,
    }


def validate_attestation(payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT) -> dict[str, Any]:
    required = {
        "schema_version", "artifact", "as_of_date", "owner_profile_id", "status", "purpose",
        "bindings", "database_identity", "source_scope", "extraction_contract", "private_payload",
        "verification", "authority",
    }
    if set(payload) != required:
        raise ValueError("DEXUSEU attestation top-level schema differs")
    if payload["artifact"] != "stage3_dexuseu_date_export_attestation":
        raise ValueError("DEXUSEU attestation artifact differs")
    bindings = payload["bindings"]
    for binding in bindings.values():
        path = repo_root / binding["path"]
        if not path.is_file() or path.is_symlink() or file_hash(path) != binding["sha256"]:
            raise ValueError(f"DEXUSEU attestation binding differs: {binding['path']}")
    source = payload["source_scope"]
    if source["manifest_hash"] != MANIFEST_HASH or source["series_id"] != SERIES_ID:
        raise ValueError("DEXUSEU attestation source scope differs")
    contract = payload["extraction_contract"]
    if contract["query_version"] != QUERY_VERSION or contract["query_sha256"] != query_sha256():
        raise ValueError("DEXUSEU attestation query contract differs")
    if contract["SQL_returns_value_column"] is not False or contract["filtering_occurs_inside_SQL"] is not True:
        raise ValueError("DEXUSEU value access boundary differs")
    private = payload["private_payload"]
    private_path = repo_root / private["path"]
    if not private_path.is_file() or file_hash(private_path) != private["sha256"]:
        raise ValueError("DEXUSEU private date payload differs")
    if private_path.stat().st_mode & 0o077:
        raise ValueError("DEXUSEU private date payload permissions are too broad")
    if payload["verification"]["repeat_read_match"] is not True:
        raise ValueError("DEXUSEU independent repeat verification is absent")
    if any(payload["authority"].values()):
        raise ValueError("DEXUSEU attestation opens downstream authority")
    return {"valid": True, "date_row_count": private["row_count"], "payload_sha256": private["sha256"]}

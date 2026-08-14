"""Offline sealing for a current FRED DEXUSEU history snapshot.

This module deliberately contains no provider client. It builds secret-free
request metadata and validates response bytes supplied by a separate,
explicitly authorized transport process.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import re
from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Mapping
from urllib.parse import urlencode

from .raw_source_archive import (
    build_raw_source_manifest,
    build_raw_source_package,
    canonical_archive_entry,
    canonical_bytes,
    canonicalize_url,
    verify_raw_source_package,
    write_raw_source_package,
)


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_CONTRACT_PATH = (
    REPO_ROOT
    / "docs/fund/stage3-dexuseu-current-history-snapshot-contract-2026-08-08.json"
)
CONTRACT_VERSION = "dexuseu-current-history-snapshot:v1"
CONTRACT_FILE_SHA256 = "e5f43727093a622314799b85f63fb37e42d6335a4dcb5a1a1aaf0b2d0e084668"
SERIES_ID = "DEXUSEU"
SOURCE_ID = "fred_current"
OBSERVATION_START = "1999-01-04"
FRED_HOST = "api.stlouisfed.org"
PROFILE_PATTERN = re.compile(r"[a-z0-9][a-z0-9_-]{1,63}")
IDENTIFIER_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}")
ISO_DATE_PATTERN = re.compile(r"\d{4}-\d{2}-\d{2}")

AUTHORITY = {
    "provider_retrieval_authorized": False,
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

_TOP_LEVEL_KEYS = {
    "schema_version", "artifact", "contract_version", "as_of_date", "status",
    "purpose", "source_scope", "owner_configuration", "request_contract",
    "response_contract", "archive_contract", "outward_attestation_contract",
    "authority", "execution_gate",
}
_SERIES_RESPONSE_KEYS = {"realtime_start", "realtime_end", "seriess"}
_SERIES_RECORD_KEYS = {
    "id", "realtime_start", "realtime_end", "title", "observation_start",
    "observation_end", "frequency", "frequency_short", "units", "units_short",
    "seasonal_adjustment", "seasonal_adjustment_short", "last_updated",
    "popularity", "notes",
}
_OBSERVATION_RESPONSE_KEYS = {
    "realtime_start", "realtime_end", "observation_start", "observation_end",
    "units", "output_type", "file_type", "order_by", "sort_order", "count",
    "offset", "limit", "observations",
}
_OBSERVATION_KEYS = {"realtime_start", "realtime_end", "date", "value"}


@dataclass(frozen=True)
class SnapshotConfig:
    owner_profile_id: str
    private_truth_root: Path
    snapshot_date: str
    retrieval_batch_id: str
    retrieved_at: str

    def validate(self) -> "SnapshotConfig":
        if not PROFILE_PATTERN.fullmatch(self.owner_profile_id):
            raise ValueError("owner_profile_id is invalid")
        if not IDENTIFIER_PATTERN.fullmatch(self.retrieval_batch_id):
            raise ValueError("retrieval_batch_id is invalid")
        _iso_date(self.snapshot_date, "snapshot_date")
        _utc_timestamp(self.retrieved_at)
        root = self.private_truth_root.expanduser().resolve()
        if ".fund-account-truth" not in root.parts or root.name != self.owner_profile_id:
            raise ValueError("private root must be the configured owner directory under .fund-account-truth")
        return self


def _no_duplicate_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def _reject_constant(value: str) -> None:
    raise ValueError(f"non-finite JSON constant is prohibited: {value}")


def _parse_json_bytes(raw: bytes, label: str) -> Mapping[str, Any]:
    if not isinstance(raw, bytes):
        raise ValueError(f"{label} response must be exact bytes")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError(f"{label} response is not UTF-8 JSON") from exc
    if text.startswith("\ufeff"):
        raise ValueError(f"{label} response must not contain a BOM")
    try:
        payload = json.loads(
            text,
            object_pairs_hook=_no_duplicate_object,
            parse_constant=_reject_constant,
        )
    except json.JSONDecodeError as exc:
        raise ValueError(f"{label} response is invalid JSON") from exc
    if not isinstance(payload, Mapping):
        raise ValueError(f"{label} response must be a JSON object")
    return payload


def _iso_date(value: Any, field: str) -> str:
    if not isinstance(value, str) or not ISO_DATE_PATTERN.fullmatch(value):
        raise ValueError(f"{field} must be a canonical ISO date")
    try:
        if date.fromisoformat(value).isoformat() != value:
            raise ValueError
    except ValueError as exc:
        raise ValueError(f"{field} must be a canonical ISO date") from exc
    return value


def _utc_timestamp(value: Any) -> str:
    if not isinstance(value, str):
        raise ValueError("retrieved_at must be an ISO timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("retrieved_at must be an ISO timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() != timezone.utc.utcoffset(parsed):
        raise ValueError("retrieved_at must be UTC")
    return parsed.astimezone(timezone.utc).isoformat(timespec="microseconds").replace(
        "+00:00", "Z"
    )


def _exact_keys(value: Mapping[str, Any], expected: set[str], label: str) -> None:
    if set(value) != expected:
        raise ValueError(f"{label} keys differ from the exact contract")


def load_and_validate_contract(path: Path = DEFAULT_CONTRACT_PATH) -> Mapping[str, Any]:
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != CONTRACT_FILE_SHA256:
        raise ValueError("snapshot contract exact bytes differ from the preregistration")
    payload = _parse_json_bytes(raw, "snapshot contract")
    _exact_keys(payload, _TOP_LEVEL_KEYS, "snapshot contract")
    if (
        payload["schema_version"] != "1.0"
        or payload["artifact"] != "stage3_dexuseu_current_history_snapshot_contract"
        or payload["contract_version"] != CONTRACT_VERSION
        or payload["status"] != "preregistered_provider_retrieval_not_executed"
    ):
        raise ValueError("snapshot contract identity or status differs")
    source = payload["source_scope"]
    if not isinstance(source, Mapping) or source != {
        "provider": "Federal_Reserve_Bank_of_St_Louis_FRED",
        "source_id": SOURCE_ID,
        "series_id": SERIES_ID,
        "release": "Federal_Reserve_H10",
        "quote_convention": "USD_per_EUR",
        "observation_start": OBSERVATION_START,
        "snapshot_semantics": "one_explicit_realtime_date_current_snapshot_not_a_historical_vintage_panel",
        "historical_PIT_authority": False,
        "macro_feature_authority": False,
    }:
        raise ValueError("snapshot source scope differs")
    request = payload["request_contract"]
    if (
        not isinstance(request, Mapping)
        or request.get("provider_retrieval_implemented_by_this_package") is not False
        or request.get("provider_retrieval_authorized_by_this_contract") is not False
        or request.get("credential_rule")
        != "API_key_injected_only_into_transport_at_retrieval_and_removed_before_any_metadata_or_byte_archive_boundary"
    ):
        raise ValueError("snapshot request boundary differs")
    response = payload["response_contract"]
    if not isinstance(response, Mapping) or response.get("exact_response_bytes_sealed_before_normalization") is not True:
        raise ValueError("snapshot response-byte boundary differs")
    observations = response.get("observations")
    if not isinstance(observations, Mapping) or observations.get("retained_value_rule") != "strict_decimal_parse_finite_and_greater_than_zero":
        raise ValueError("snapshot observation value rule differs")
    owner = payload["owner_configuration"]
    if not isinstance(owner, Mapping) or owner.get("reusable_across_owners") is not True or owner.get("pilot_owner_or_private_path_hard_coded") is not False:
        raise ValueError("snapshot owner configuration differs")
    if payload["authority"] != AUTHORITY or any(payload["authority"].values()):
        raise ValueError("snapshot authority is not closed")
    return payload


def build_request_metadata(snapshot_date: str) -> Mapping[str, Any]:
    snapshot = _iso_date(snapshot_date, "snapshot_date")
    common = {"file_type": "json", "series_id": SERIES_ID}
    realtime = {"realtime_end": snapshot, "realtime_start": snapshot}
    metadata_params = {**common, **realtime}
    observation_params = {
        **common,
        "limit": "100000",
        "observation_start": OBSERVATION_START,
        "output_type": "1",
        **realtime,
        "sort_order": "asc",
    }
    metadata_url = canonicalize_url(
        f"https://{FRED_HOST}/fred/series?{urlencode(metadata_params)}"
    )
    observations_url = canonicalize_url(
        f"https://{FRED_HOST}/fred/series/observations?{urlencode(observation_params)}"
    )
    result = {
        "method": "GET",
        "metadata_public_url": metadata_url,
        "observations_public_url": observations_url,
        "snapshot_date": snapshot,
        "credential_present": False,
    }
    if "key=" in json.dumps(result).lower() or "token" in json.dumps(result).lower():
        raise ValueError("request metadata contains credential-bearing material")
    return result


def _validate_realtime(payload: Mapping[str, Any], snapshot_date: str, label: str) -> None:
    if payload["realtime_start"] != snapshot_date or payload["realtime_end"] != snapshot_date:
        raise ValueError(f"{label} realtime period differs from snapshot date")


def validate_series_metadata(raw: bytes, *, snapshot_date: str) -> Mapping[str, Any]:
    payload = _parse_json_bytes(raw, "series metadata")
    _exact_keys(payload, _SERIES_RESPONSE_KEYS, "series metadata response")
    _validate_realtime(payload, snapshot_date, "series metadata")
    records = payload["seriess"]
    if not isinstance(records, list) or len(records) != 1 or not isinstance(records[0], Mapping):
        raise ValueError("series metadata must contain exactly one series")
    record = records[0]
    _exact_keys(record, _SERIES_RECORD_KEYS, "series metadata record")
    _validate_realtime(record, snapshot_date, "series metadata record")
    expected = {
        "id": SERIES_ID,
        "observation_start": OBSERVATION_START,
        "frequency": "Daily",
        "frequency_short": "D",
        "units": "U.S. Dollars to One Euro",
        "units_short": "U.S. $ to  1 Euro",
    }
    if any(record[key] != value for key, value in expected.items()):
        raise ValueError("DEXUSEU series identity, units, frequency, or start differs")
    _iso_date(record["observation_end"], "series observation_end")
    return {
        "series_id": SERIES_ID,
        "observation_start": OBSERVATION_START,
        "observation_end": record["observation_end"],
        "frequency": "Daily",
        "units": "U.S. Dollars to One Euro",
    }


def _positive_finite_decimal(value: Any) -> bool:
    if not isinstance(value, str) or not value or value.strip() != value:
        raise ValueError("DEXUSEU observation value must be a provider string")
    try:
        parsed = Decimal(value)
    except InvalidOperation as exc:
        raise ValueError("DEXUSEU observation value is not a strict decimal") from exc
    if not parsed.is_finite() or parsed <= 0:
        raise ValueError("DEXUSEU observation value must be finite and positive")
    return True


def validate_observations(raw: bytes, *, snapshot_date: str) -> Mapping[str, Any]:
    payload = _parse_json_bytes(raw, "observations")
    _exact_keys(payload, _OBSERVATION_RESPONSE_KEYS, "observations response")
    _validate_realtime(payload, snapshot_date, "observations")
    expected = {
        "observation_start": OBSERVATION_START,
        "units": "lin",
        "output_type": 1,
        "file_type": "json",
        "order_by": "observation_date",
        "sort_order": "asc",
        "offset": 0,
    }
    if any(payload[key] != value for key, value in expected.items()):
        raise ValueError("observations response metadata differs")
    records = payload["observations"]
    if not isinstance(records, list):
        raise ValueError("observations must be an array")
    if isinstance(payload["count"], bool) or not isinstance(payload["count"], int) or payload["count"] != len(records):
        raise ValueError("reported observation count differs from response array")
    if isinstance(payload["limit"], bool) or not isinstance(payload["limit"], int) or payload["limit"] < len(records):
        raise ValueError("observation response is paginated or limit is invalid")
    observation_end = _iso_date(payload["observation_end"], "observation_end")
    eligible: list[str] = []
    seen: set[str] = set()
    missing_count = 0
    previous: str | None = None
    for item in records:
        if not isinstance(item, Mapping):
            raise ValueError("observation record must be an object")
        _exact_keys(item, _OBSERVATION_KEYS, "observation record")
        _validate_realtime(item, snapshot_date, "observation record")
        observation_date = _iso_date(item["date"], "observation date")
        if observation_date < OBSERVATION_START or observation_date > observation_end:
            raise ValueError("observation date is outside the declared response range")
        if observation_date in seen:
            raise ValueError("duplicate DEXUSEU observation date")
        if previous is not None and observation_date <= previous:
            raise ValueError("DEXUSEU observations are not strictly date-ascending")
        seen.add(observation_date)
        previous = observation_date
        if item["value"] == ".":
            missing_count += 1
            continue
        _positive_finite_decimal(item["value"])
        eligible.append(observation_date)
    return {
        "eligible_observation_dates": tuple(eligible),
        "eligible_observation_count": len(eligible),
        "missing_observation_count": missing_count,
        "first_eligible_observation_date": eligible[0] if eligible else None,
        "last_eligible_observation_date": eligible[-1] if eligible else None,
        "reported_observation_count": len(records),
    }


def date_payload(dates: tuple[str, ...]) -> bytes:
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow(["observation_date"])
    writer.writerows((value,) for value in dates)
    return buffer.getvalue().encode("ascii")


def _secure_private_path(config: SnapshotConfig, relative: Path) -> Path:
    root = config.private_truth_root.expanduser().resolve()
    target = (root / relative).resolve()
    if root not in target.parents:
        raise ValueError("private output escaped the configured owner root")
    return target


def _ensure_private_directories(config: SnapshotConfig, destination: Path) -> None:
    root = config.private_truth_root.expanduser().resolve()
    root.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(root.parent, 0o700)
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(root, 0o700)
    current = root
    for component in destination.parent.relative_to(root).parts:
        current = current / component
        current.mkdir(exist_ok=True, mode=0o700)
        os.chmod(current, 0o700)


def _secure_immutable_write(path: Path, payload: bytes) -> None:
    if path.exists():
        if not path.is_file() or path.read_bytes() != payload:
            raise ValueError("versioned private snapshot path already contains different bytes")
        os.chmod(path, 0o600)
        return
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_bytes(payload)
    os.chmod(temporary, 0o600)
    temporary.replace(path)
    os.chmod(path, 0o600)


def _validate_json_content_type(value: str, label: str) -> None:
    if not isinstance(value, str):
        raise ValueError(f"{label} content type must be application/json")
    media_type = value.split(";", 1)[0].strip().lower()
    if media_type != "application/json":
        raise ValueError(f"{label} content type must be application/json")


def seal_supplied_responses(
    config: SnapshotConfig,
    *,
    metadata_response_bytes: bytes,
    observations_response_bytes: bytes,
    metadata_content_type: str = "application/json",
    observations_content_type: str = "application/json",
) -> Mapping[str, Any]:
    config.validate()
    load_and_validate_contract()
    request_metadata = build_request_metadata(config.snapshot_date)
    _validate_json_content_type(metadata_content_type, "metadata")
    _validate_json_content_type(observations_content_type, "observations")
    retrieved_at = _utc_timestamp(config.retrieved_at)
    entries = [
        canonical_archive_entry(
            metadata_response_bytes,
            source_id=SOURCE_ID,
            canonical_url=request_metadata["metadata_public_url"],
            retrieved_at=retrieved_at,
            content_type=metadata_content_type,
            logical_payload_name="DEXUSEU-series-metadata",
            retrieval_batch_id=config.retrieval_batch_id,
            research_profile_id=config.owner_profile_id,
        ),
        canonical_archive_entry(
            observations_response_bytes,
            source_id=SOURCE_ID,
            canonical_url=request_metadata["observations_public_url"],
            retrieved_at=retrieved_at,
            content_type=observations_content_type,
            logical_payload_name="DEXUSEU-current-observations",
            retrieval_batch_id=config.retrieval_batch_id,
            research_profile_id=config.owner_profile_id,
        ),
    ]
    manifest = build_raw_source_manifest(entries)
    package = build_raw_source_package(manifest, entries)
    verify_raw_source_package(package)
    metadata_summary = validate_series_metadata(
        metadata_response_bytes, snapshot_date=config.snapshot_date
    )
    observation_summary = validate_observations(
        observations_response_bytes, snapshot_date=config.snapshot_date
    )

    version_directory = Path(
        "market-data/dexuseu-current-history"
    ) / config.retrieval_batch_id
    archive_path = _secure_private_path(
        config, version_directory / "raw-source-package.json"
    )
    _ensure_private_directories(config, archive_path)
    expected_package_bytes = canonical_bytes(package) + b"\n"
    if archive_path.exists():
        _secure_immutable_write(archive_path, expected_package_bytes)
        archive_binding = {
            "package_file_sha256": hashlib.sha256(expected_package_bytes).hexdigest(),
        }
    else:
        archive_binding = write_raw_source_package(package, archive_path)
        os.chmod(archive_path, 0o600)

    dates = observation_summary["eligible_observation_dates"]
    dates_bytes = date_payload(dates)
    dates_path = _secure_private_path(
        config, version_directory / "eligible-observation-dates.csv"
    )
    _ensure_private_directories(config, dates_path)
    _secure_immutable_write(dates_path, dates_bytes)
    root = config.private_truth_root.expanduser().resolve()
    return {
        "schema_version": "1.0",
        "artifact": "stage3_dexuseu_current_history_snapshot_date_attestation",
        "contract_version": CONTRACT_VERSION,
        "status": "supplied_bytes_validated_and_privately_sealed_downstream_use_closed",
        "owner_profile_id": config.owner_profile_id,
        "snapshot_date": config.snapshot_date,
        "retrieved_at": retrieved_at,
        "retrieval_batch_id": config.retrieval_batch_id,
        "request_metadata_sans_API_key": request_metadata,
        "validated_series_identity_units_frequency_and_start": metadata_summary == {
            "series_id": SERIES_ID,
            "observation_start": OBSERVATION_START,
            "observation_end": metadata_summary["observation_end"],
            "frequency": "Daily",
            "units": "U.S. Dollars to One Euro",
        },
        "eligible_observation_dates": dates,
        "eligible_observation_count": observation_summary["eligible_observation_count"],
        "missing_observation_count": observation_summary["missing_observation_count"],
        "first_eligible_observation_date": observation_summary["first_eligible_observation_date"],
        "last_eligible_observation_date": observation_summary["last_eligible_observation_date"],
        "raw_archive": {
            "manifest_hash": manifest["manifest_hash"],
            "package_payload_hash": package["package_payload_hash"],
            "package_file_sha256": archive_binding["package_file_sha256"],
            "private_relative_path": str(archive_path.relative_to(root)),
            "payload_sha256s": {
                entry["logical_payload_name"]: entry["payload_sha256"] for entry in entries
            },
        },
        "date_payload": {
            "private_relative_path": str(dates_path.relative_to(root)),
            "sha256": hashlib.sha256(dates_bytes).hexdigest(),
            "format": "RFC4180_CSV_single_observation_date_column_CRLF",
        },
        "FX_values_outward": False,
        "raw_response_bytes_outward": False,
        "historical_vintage_claim": False,
        "authority": dict(AUTHORITY),
    }

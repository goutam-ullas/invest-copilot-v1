"""Offline implementation foundation for the accepted Stage 3 FX v3 policy."""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections.abc import Mapping, Sequence
from datetime import date, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import bindparam, text

from app.fund_policy.macro_vintage_manifest import verify_stored_vintage_manifest
from app.fund_policy.outcome_fx_policy_v3 import load_and_validate_outcome_fx_policy_v3


REPO_ROOT = Path(__file__).resolve().parents[4]
OWNER_ACCEPTANCE_PATH = REPO_ROOT / "docs/fund/stage3-outcome-FX-policy-v3-owner-acceptance-2026-08-09.json"
OWNER_ACCEPTANCE_SHA256 = "21fcc9c958a4518e29c53b8d843391c6f4decf6c380d07c52a307e4e7338e66d"
MANIFEST_HASH = "a8bdcb6ad17735fce5242f3f69d77656782ead3a8c378e5750bdbcdeab8c0a96"
DATASET_HASH = "4b533e49327fe50f715c4de8e5d10d25abd915923c95ca7e4e4b932d70112da5"
MANIFEST_ROW_COUNT = 27365
PROFILE_ID = "account_independent_v1"
REGISTRY_HASH = "f6b0d1709b1b4a5317e8d2dac1bd22d9171052d8f5e330ce547d320f50c9ec07"
SOURCE_ID = "fred_alfred"
SERIES_ID = "DEXUSEU"
CUTOFF = "2026-08-06T23:59:59.999999+00:00"
RUN_ACTIVATION_SHA256: str | None = None
_HASH = re.compile(r"^[0-9a-f]{64}$")
_ROW_FIELDS = {
    "research_profile_id", "source_registry_hash", "source_id", "series_id",
    "observation_date", "available_at", "retrieved_at", "release_id", "revision_id",
    "value", "source_payload_hash",
}

ENDPOINT_QUERY = """
SELECT research_profile_id, source_registry_hash, source_id, series_id,
       observation_date, available_at, retrieved_at, release_id, revision_id,
       value, source_payload_hash
FROM fund_macro_source_vintages
WHERE research_profile_id = :research_profile_id
  AND source_registry_hash = :source_registry_hash
  AND source_id = :source_id
  AND series_id = :series_id
  AND observation_date IN :observation_dates
  AND available_at <= :manifest_cutoff
  AND retrieved_at <= :manifest_cutoff
ORDER BY observation_date, available_at, revision_id, source_payload_hash, retrieved_at
""".strip()
ENDPOINT_QUERY_SHA256 = hashlib.sha256(ENDPOINT_QUERY.encode()).hexdigest()


class FXRunActivationClosed(RuntimeError):
    pass


def _file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _canonical_hash(value: Any) -> str:
    return hashlib.sha256(
        json.dumps(value, allow_nan=False, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def _validate_construction_authority() -> None:
    load_and_validate_outcome_fx_policy_v3()
    if _file_hash(OWNER_ACCEPTANCE_PATH) != OWNER_ACCEPTANCE_SHA256:
        raise ValueError("FX v3 owner acceptance is missing or changed")
    acceptance = json.loads(OWNER_ACCEPTANCE_PATH.read_text())
    if acceptance["accepted_request"]["sha256"] != (
        "10abb63828214bc654dd82c0548059cad6c58b6a2c6ab02bcdce191ac056ad5f"
    ):
        raise ValueError("FX v3 owner acceptance request differs")
    authority = acceptance["authorization"]
    if authority["implementation"] is not True or authority["synthetic_tests"] is not True:
        raise ValueError("FX v3 construction authority is absent")
    prohibited = set(authority) - {"implementation", "synthetic_tests", "independent_implementation_review"}
    if any(authority[key] is not False for key in prohibited):
        raise ValueError("FX v3 owner acceptance opens prohibited authority")


def execute_authorized_outcome_fx_reconciliation() -> None:
    """Fail before environment or database access until a later exact run gate exists."""
    _validate_construction_authority()
    if RUN_ACTIVATION_SHA256 is None:
        raise FXRunActivationClosed("FX v3 database and value execution remains closed")
    raise FXRunActivationClosed("FX v3 run activation validator is not implemented")


def _parse_timestamp(value: Any) -> datetime:
    parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("FX row timestamp is not timezone aware")
    return parsed


def _normalize_complete_rows(
    rows: Sequence[Mapping[str, Any]], *, requested_dates: tuple[str, str]
) -> list[dict[str, Any]]:
    if len(requested_dates) != 2 or tuple(sorted(set(requested_dates))) != requested_dates:
        raise ValueError("FX endpoint dates must be two unique sorted ISO dates")
    for value in requested_dates:
        if date.fromisoformat(value).isoformat() != value:
            raise ValueError("FX endpoint date is not canonical")
    cutoff = _parse_timestamp(CUTOFF)
    normalized: list[dict[str, Any]] = []
    for raw in rows:
        if set(raw) != _ROW_FIELDS:
            raise ValueError("FX endpoint row fields differ")
        row = dict(raw)
        if (
            row["research_profile_id"] != PROFILE_ID
            or row["source_registry_hash"] != REGISTRY_HASH
            or row["source_id"] != SOURCE_ID
            or row["series_id"] != SERIES_ID
            or row["observation_date"] not in requested_dates
            or not str(row["release_id"])
            or not str(row["revision_id"])
            or not _HASH.fullmatch(str(row["source_payload_hash"]))
            or _parse_timestamp(row["available_at"]) > cutoff
            or _parse_timestamp(row["retrieved_at"]) > cutoff
        ):
            raise ValueError("FX endpoint row is outside the exact universe")
        numeric = float(row["value"])
        if not math.isfinite(numeric) or numeric <= 0:
            raise ValueError("FX endpoint value is not positive and finite")
        normalized.append(row)
    if not normalized:
        raise ValueError("FX endpoint universe is empty")
    return normalized


def _select_one_endpoint(rows: Sequence[Mapping[str, Any]], observation_date: str) -> dict[str, Any]:
    candidates = [dict(row) for row in rows if row["observation_date"] == observation_date]
    if not candidates:
        raise ValueError("FX endpoint is missing")
    latest = max(_parse_timestamp(row["available_at"]) for row in candidates)
    latest_rows = [row for row in candidates if _parse_timestamp(row["available_at"]) == latest]
    revision_ids = {str(row["revision_id"]) for row in latest_rows}
    if len(revision_ids) != 1:
        raise ValueError("FX endpoint has ambiguous latest revision IDs")
    semantic_fields = sorted(_ROW_FIELDS - {"retrieved_at"})
    semantic_hashes = {
        _canonical_hash({field: row[field] for field in semantic_fields}) for row in latest_rows
    }
    if len(semantic_hashes) != 1:
        raise ValueError("FX endpoint has conflicting winning semantic content")
    selected = min(latest_rows, key=lambda row: str(row["retrieved_at"]))
    return {
        "value": float(selected["value"]),
        "proof": {
            "complete_candidate_count": len(candidates),
            "latest_available_at_count": len(latest_rows),
            "distinct_revision_id_count_at_latest_available_at": 1,
            "winning_revision_row_count": len(latest_rows),
            "semantic_identity_hash": next(iter(semantic_hashes)),
            "selected_revision_id": selected["revision_id"],
            "selected_available_at": selected["available_at"],
            "selected_retrieved_at": selected["retrieved_at"],
            "selected_source_payload_hash": selected["source_payload_hash"],
            "manifest_verification_hash": MANIFEST_HASH,
            "query_contract_hash": ENDPOINT_QUERY_SHA256,
        },
    }


def _select_complete_universe_for_synthetic_test(
    rows: Sequence[Mapping[str, Any]], *, requested_dates: tuple[str, str]
) -> dict[str, dict[str, Any]]:
    normalized = _normalize_complete_rows(rows, requested_dates=requested_dates)
    return {value: _select_one_endpoint(normalized, value) for value in requested_dates}


def _verify_and_query_complete_universe(conn, *, requested_dates: tuple[str, str]):
    """Private future runtime primitive; callers cannot supply rows, scope, or query."""
    verification = verify_stored_vintage_manifest(conn, MANIFEST_HASH)
    if verification != {
        "verified": True, "manifest_hash": MANIFEST_HASH,
        "dataset_hash": DATASET_HASH, "row_count": MANIFEST_ROW_COUNT,
    }:
        raise ValueError("sealed FX manifest did not rebuild exactly")
    params = {
        "research_profile_id": PROFILE_ID, "source_registry_hash": REGISTRY_HASH,
        "source_id": SOURCE_ID, "series_id": SERIES_ID,
        "observation_dates": requested_dates, "manifest_cutoff": CUTOFF,
    }
    query = text(ENDPOINT_QUERY).bindparams(bindparam("observation_dates", expanding=True))
    rows = list(conn.execute(query, params).mappings())
    return _select_complete_universe_for_synthetic_test(rows, requested_dates=requested_dates)

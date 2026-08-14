"""Fail-closed validation and synthetic revision selection for FX policy v2."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

from app.fund_policy.outcome_fx_policy import validate_outcome_fx_policy


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_POLICY_PATH = REPO_ROOT / "docs/fund/stage3-outcome-FX-policy-proposal-v2-2026-08-09.json"
EXPECTED_FILE_SHA256 = "2d2c7bdb80e958024ecf2bc96ee8eeadcab04362985857e75c796ba0c7f292f6"
EXPECTED_CANONICAL_SHA256 = "724a5d146ea30ecda5d0d862631294506fd61f37ce82f4aeedb22cc2d7e02745"
CUTOFF = "2026-08-06T23:59:59.999999+00:00"
SOURCE_REGISTRY_HASH = "f6b0d1709b1b4a5317e8d2dac1bd22d9171052d8f5e330ce547d320f50c9ec07"
EXPECTED_BINDINGS = {
    "v1_proposal": ("docs/fund/stage3-outcome-FX-policy-proposal-2026-08-06.json", "baeee2a212ddb12effd749e80d8a3d0a7b3222bd99b4c962c4f0c4ab90c710a5"),
    "v1_independent_review": ("docs/fund/stage3-outcome-FX-policy-proposal-independent-review-2026-08-09.json", "3a72d6be460f94c7ad9822226816843dfbfe01c3b967fe752ed0e575aae71060"),
    "DEXUSEU_date_export_attestation": ("docs/fund/stage3-dexuseu-date-export-attestation-2026-08-08.json", "2bfb4fa9b245697dc14c3d546106b51700da1ec45acf2cacaa766c467bb43a8c"),
    "DEXUSEU_attestation_independent_review": ("docs/fund/stage3-stage4-exact-date-eligibility-v2-independent-review-2026-08-08.json", "d98182d5eb4d880a8b64631c6979d26ed390f22344d59b5094843087276c7952"),
    "macro_vintage_foundation_status": ("docs/fund/stage3-pit-vintage-foundation-status-2026-08-06.json", "207b0fbd84a9190fa9cfbac717a18aa2dd7daedd496d5ee20ae5c10832dea34c"),
    "macro_vintage_manifest_implementation": ("services/api/app/fund_policy/macro_vintage_manifest.py", "c0fc4f737e2660b9b097db0f5e249b3f3a52c2e4e1995111abb11c2c3d28bb5f"),
    "archived_source_registry": ("services/api/config/fund_research/source_registries/account_independent_v1-f6b0d170.json", "76338c1357c3b9a2965cff691947bf95f7dad4acc1d01be301774d6442ddc2d4"),
}
_HASH = re.compile(r"^[0-9a-f]{64}$")
_ROW_FIELDS = {
    "research_profile_id", "source_registry_hash", "source_id", "series_id",
    "observation_date", "available_at", "retrieved_at", "release_id", "revision_id",
    "value", "source_payload_hash",
}


def _file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _canonical_hash(value: Any) -> str:
    encoded = json.dumps(
        value, allow_nan=False, ensure_ascii=True, sort_keys=True, separators=(",", ":")
    ).encode("ascii")
    return hashlib.sha256(encoded).hexdigest()


def _timestamp(value: Any) -> datetime:
    parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("FX revision timestamp must be timezone aware")
    return parsed


def validate_outcome_fx_policy_v2(
    payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT
) -> dict[str, Any]:
    """Authenticate the exact v2 proposal and all repository dependencies."""
    if _canonical_hash(payload) != EXPECTED_CANONICAL_SHA256:
        raise ValueError("outcome FX v2 proposal differs from frozen content")
    bindings = payload.get("bindings")
    if not isinstance(bindings, Mapping) or set(bindings) != set(EXPECTED_BINDINGS):
        raise ValueError("outcome FX v2 bindings differ")
    for key, (path, expected_hash) in EXPECTED_BINDINGS.items():
        if bindings[key] != {"path": path, "sha256": expected_hash}:
            raise ValueError(f"outcome FX v2 binding differs: {key}")
        candidate = repo_root / path
        if not candidate.is_file() or _file_hash(candidate) != expected_hash:
            raise ValueError(f"outcome FX v2 repository binding missing or changed: {key}")
    v1_payload = json.loads((repo_root / EXPECTED_BINDINGS["v1_proposal"][0]).read_text())
    validate_outcome_fx_policy(v1_payload, repo_root=repo_root)
    if payload["source_chain"]["sealed_manifest_as_of_timestamp"] != CUTOFF:
        raise ValueError("outcome FX v2 cutoff differs")
    if payload["source_chain"]["source_registry_content_hash"] != SOURCE_REGISTRY_HASH:
        raise ValueError("outcome FX v2 source registry differs")
    if payload["owner_decision"]["status"] != "pending":
        raise ValueError("outcome FX v2 owner decision is not pending")
    if any(value is not False for value in payload["authority"].values()):
        raise ValueError("outcome FX v2 opens authority")
    return {
        "valid": True,
        "repository_bindings_verified": True,
        "owner_decision": "pending",
        "outcome_value_access_authorized": False,
        "historical_PIT_input_authorized": False,
        "content_hash": EXPECTED_CANONICAL_SHA256,
    }


def load_and_validate_outcome_fx_policy_v2(
    path: Path = DEFAULT_POLICY_PATH, *, repo_root: Path = REPO_ROOT
) -> dict[str, Any]:
    if path.resolve() != DEFAULT_POLICY_PATH.resolve():
        raise ValueError("governance loader requires the exact v2 policy path")
    if _file_hash(path) != EXPECTED_FILE_SHA256:
        raise ValueError("outcome FX v2 exact file bytes differ")
    return validate_outcome_fx_policy_v2(json.loads(path.read_text()), repo_root=repo_root)


def select_revision_from_verified_manifest_rows(
    rows: Sequence[Mapping[str, Any]], *, observation_date: str
) -> dict[str, Any]:
    """Select lineage from already manifest-verified rows; synthetic use needs no authority."""
    if not rows:
        raise ValueError("missing FX endpoint")
    normalized: list[dict[str, Any]] = []
    cutoff = _timestamp(CUTOFF)
    for raw in rows:
        if set(raw) != _ROW_FIELDS:
            raise ValueError("FX revision row fields differ")
        row = dict(raw)
        if (
            row["research_profile_id"] != "account_independent_v1"
            or row["source_registry_hash"] != SOURCE_REGISTRY_HASH
            or row["source_id"] != "fred_alfred"
            or row["series_id"] != "DEXUSEU"
            or row["observation_date"] != observation_date
            or not str(row["release_id"])
            or not str(row["revision_id"])
            or not _HASH.fullmatch(str(row["source_payload_hash"]))
        ):
            raise ValueError("FX revision row is outside the exact source scope")
        if _timestamp(row["available_at"]) > cutoff or _timestamp(row["retrieved_at"]) > cutoff:
            raise ValueError("FX revision row exceeds the sealed cutoff")
        normalized.append(row)
    best_available = max(_timestamp(row["available_at"]) for row in normalized)
    available_winners = [row for row in normalized if _timestamp(row["available_at"]) == best_available]
    best_revision = max(str(row["revision_id"]) for row in available_winners)
    winners = [row for row in available_winners if str(row["revision_id"]) == best_revision]
    semantic_fields = sorted(_ROW_FIELDS - {"retrieved_at"})
    semantic_hashes = {
        _canonical_hash({field: row[field] for field in semantic_fields}) for row in winners
    }
    if len(semantic_hashes) != 1:
        raise ValueError("ambiguous FX revisions share the winning rank")
    selected = min(winners, key=lambda row: str(row["retrieved_at"]))
    return {
        "candidate_count": len(normalized),
        "winning_rank_count": len(winners),
        "semantic_identity_hash": next(iter(semantic_hashes)),
        "selected_revision_id": selected["revision_id"],
        "selected_available_at": selected["available_at"],
        "selected_retrieved_at": selected["retrieved_at"],
        "selected_source_payload_hash": selected["source_payload_hash"],
    }

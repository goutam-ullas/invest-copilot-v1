"""Validate owner-approved market-data evidence rebinds."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping

from app.integrations.ibkr.market_data import load_market_data_registry


ARTIFACT = "v22_layer1_rank3_market_data_recovery_rebind_owner_authorization"
STATUS = "versioned_recovery_rebind_approved_and_applied_no_selection"


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _load(path: Path) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("market-data rebind authorization must be a JSON object")
    return payload


def _reference(item: Mapping[str, Any], label: str) -> tuple[str, str]:
    reference = item.get("reference") or item.get("path")
    digest = item.get("sha256")
    if (
        not isinstance(reference, str)
        or not reference
        or not isinstance(digest, str)
        or len(digest) != 64
        or any(character not in "0123456789abcdef" for character in digest)
    ):
        raise ValueError(f"{label} rebind reference is invalid")
    return reference, digest


def _bound_file(repo_root: Path, item: Mapping[str, Any], label: str) -> Path:
    reference, digest = _reference(item, label)
    root = repo_root.resolve()
    path = (root / reference).resolve()
    if not path.is_relative_to(root) or not path.is_file():
        raise ValueError(f"{label} rebind reference is missing")
    if _sha256(path) != digest:
        raise ValueError(f"{label} rebind hash mismatch")
    return path


def rebind_input_reference(
    authorization: Mapping[str, Any], key: str
) -> tuple[str, str]:
    inputs = authorization.get("input_references") or {}
    raw = inputs.get(key)
    if not isinstance(raw, Mapping):
        raise ValueError(f"market-data rebind input missing: {key}")
    return _reference(raw, key)


def validate_market_data_rebind_authorization(
    path: Path,
    *,
    repo_root: Path,
    owner_profile_id: str,
    accepted_registry_reference: str | None = None,
    accepted_registry_sha256: str | None = None,
) -> dict[str, Any]:
    """Validate the narrow V22 recovery bridge without granting investment authority."""
    authorization = _load(path)
    if (
        authorization.get("schema_version") != "1.0"
        or authorization.get("artifact") != ARTIFACT
        or authorization.get("owner_profile_id") != owner_profile_id
        or authorization.get("status") != STATUS
    ):
        raise ValueError("market-data rebind authorization identity or status is invalid")

    owner = authorization.get("owner_authorization") or {}
    if (
        owner.get("recorded_from_plain_english_chat") is not True
        or owner.get("normalized_response") != "APPROVE_VERSIONED_RECOVERY_REBIND"
    ):
        raise ValueError("market-data rebind owner authorization is invalid")

    effects = authorization.get("rebind_effects") or {}
    rebound = (
        effects.get("registry_rebound_to_versioned_recovery_files") is True
        or effects.get("registry_rebound_to_versioned_compatibility_recovery_files")
        is True
    )
    if (
        not rebound
        or effects.get("ibkr_invoked") is not False
        or effects.get("private_raw_rows_published") is not False
        or effects.get("candidate_admission_granted") is not False
        or effects.get("capital_deployment_authorized") is not False
        or effects.get("orders_authorized") is not False
        or effects.get("trades_authorized") is not False
    ):
        raise ValueError("market-data rebind effects are unsafe")

    quality = authorization.get("quality_controls") or {}
    if (
        quality.get("market_data_registry_validates") is not True
        or quality.get("capital_authority_absent") is not True
    ):
        raise ValueError("market-data rebind quality controls are incomplete")

    registry_reference, registry_sha256 = rebind_input_reference(
        authorization, "market_data_registry"
    )
    if accepted_registry_reference is not None and registry_reference != accepted_registry_reference:
        raise ValueError("market-data rebind does not match schedule registry reference")
    if accepted_registry_sha256 is not None and registry_sha256 != accepted_registry_sha256:
        raise ValueError("market-data rebind does not match schedule registry hash")
    registry_path = _bound_file(
        repo_root, (authorization.get("input_references") or {})["market_data_registry"],
        "current market-data registry",
    )
    load_market_data_registry(
        registry_path, owner_profile_id=owner_profile_id, repo_root=repo_root,
    )

    superseded_reference, superseded_sha256 = rebind_input_reference(
        authorization, "superseded_stage2_market_data_registry"
    )
    if (
        superseded_reference != registry_reference
        or superseded_sha256 == registry_sha256
    ):
        raise ValueError("market-data rebind supersession is invalid")

    for key in (
        "recovery_private_payload",
        "recovery_summary",
        "rebind_listing_proposal",
        "rebind_independent_review",
        "rebind_owner_acceptance",
        "superseded_stage2_listing_proposal",
        "superseded_stage2_listing_owner_acceptance",
    ):
        _bound_file(repo_root, (authorization.get("input_references") or {})[key], key)
    return authorization

"""Validate the narrow owner acceptance of hybrid foundation v6."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / "docs/fund/stage4-hybrid-foundation-v6-owner-acceptance-2026-08-07.json"
ARTIFACT_SHA256 = "ababe09192f9a0acd2a7fa1f8f5b4702ef7d036313170c44fe988dfad1f2374e"
FOUNDATION_SHA256 = "9344fea3cc657693ddb2b97bf44de899a2a2c54a4154b7c061dc45929f599a3d"
REVIEW_SHA256 = "4849ec4bdd262764d8c981c467c778f00b68f56c1513513ba7a7bbd50a187452"
AUTHORIZED_SCOPE_KEYS = {
    "canonical_real_outcome_input_construction",
    "canonical_forward_prior_input_construction",
    "scoped_real_outcome_access_for_evidence_construction",
    "scoped_forward_prior_access_for_evidence_construction",
    "deterministic_recomputation_artifact_construction",
    "post_outcome_execution_manifest_construction",
    "independent_evidence_review",
}
PROHIBITED_AUTHORITY_KEYS = {
    "real_evidence_consumption_for_inference_authorized",
    "empirical_candidate_selection_authorized",
    "owner_option_recommendation_authorized",
    "risk_mandate_amendment_authorized",
    "policy_weights_approved",
    "active_overlay_approved",
    "instrument_selection_authorized",
    "allocation_authorized",
    "capital_deployment_authorized",
    "orders_authorized",
    "trades_authorized",
}


def _strict_json(raw: bytes) -> Mapping[str, Any]:
    def pairs(items: list[tuple[str, Any]]) -> dict[str, Any]:
        value: dict[str, Any] = {}
        for key, item in items:
            if key in value:
                raise ValueError(f"duplicate JSON key: {key}")
            value[key] = item
        return value

    value = json.loads(
        raw.decode("ascii"),
        object_pairs_hook=pairs,
        parse_constant=lambda token: (_ for _ in ()).throw(ValueError(token)),
    )
    if not isinstance(value, dict):
        raise ValueError("owner acceptance must be a JSON object")
    return value


def validate_raw(raw: bytes, *, repo_root: Path = REPO_ROOT) -> Mapping[str, Any]:
    if hashlib.sha256(raw).hexdigest() != ARTIFACT_SHA256:
        raise ValueError("owner acceptance exact artifact differs")
    payload = _strict_json(raw)
    if (
        payload.get("schema_version"),
        payload.get("artifact"),
        payload.get("owner_profile_id"),
        payload.get("decision"),
    ) != (
        "1.0",
        "stage4_hybrid_foundation_v6_owner_acceptance",
        "pilot_project_owner_personal_fund",
        "accept_v6_for_canonical_real_outcome_and_forward_prior_evidence_construction_and_independent_review_only",
    ):
        raise ValueError("owner acceptance identity or decision differs")

    foundation = payload["accepted_foundation"]
    review = payload["accepted_independent_review"]
    if foundation["sha256"] != FOUNDATION_SHA256 or review["sha256"] != REVIEW_SHA256:
        raise ValueError("accepted foundation or review identity differs")
    for binding in (foundation, review):
        bound = repo_root / binding["path"]
        if hashlib.sha256(bound.read_bytes()).hexdigest() != binding["sha256"]:
            raise ValueError("accepted bound artifact differs")
    if (review["P0_findings"], review["P1_findings"], review["disposition"]) != (
        0,
        0,
        "accepted_for_owner_consideration_only",
    ):
        raise ValueError("accepted review verdict differs")
    scope = payload["authorized_scope"]
    if set(scope) != AUTHORIZED_SCOPE_KEYS or not all(scope.values()):
        raise ValueError("evidence-construction scope differs")
    authority = payload["authority"]
    if authority.get("v6_foundation_owner_accepted") is not True:
        raise ValueError("v6 owner acceptance missing")
    if any(authority.get(key) is not False for key in PROHIBITED_AUTHORITY_KEYS):
        raise ValueError("policy or capital authority opened")
    return {
        "valid": True,
        "evidence_construction_authorized": True,
        "independent_evidence_review_authorized": True,
        "real_evidence_consumption_for_inference_authorized": False,
        "policy_weights_approved": False,
        "trades_authorized": False,
    }


def load_and_validate(path: Path = DEFAULT_PATH) -> Mapping[str, Any]:
    return validate_raw(path.read_bytes())

"""Fail-closed validation for the results-blind Stage 3 outcome FX proposal."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_POLICY_PATH = (
    REPO_ROOT / "docs/fund/stage3-outcome-FX-policy-proposal-2026-08-06.json"
)
POLICY_VERSION = "stage3-outcome-fx-policy:v1"
EXPECTED_POLICY_CANONICAL_SHA256 = (
    "b0c579401c154f9c7759d5a32df88ca8cbb0cf30590a8a0fb976dd7b0e2f7d3b"
)
EXPECTED_POLICY_FILE_SHA256 = (
    "baeee2a212ddb12effd749e80d8a3d0a7b3222bd99b4c962c4f0c4ab90c710a5"
)
FRED_MANIFEST_HASH = "a8bdcb6ad17735fce5242f3f69d77656782ead3a8c378e5750bdbcdeab8c0a96"
EXPECTED_BINDINGS = {
    "outcome_source_manifest": (
        "docs/fund/stage3-existing-outcome-source-manifest-2026-08-06.json",
        "18ea77633ddff8d2a6f8e0ea42ed0b4401900e8632b18b26c916ca6a141e55e9",
    ),
    "outcome_reconciliation_methodology": (
        "docs/fund/stage3-outcome-reconciliation-methodology-2026-08-06.json",
        "d359d731b2feef0c5e227fde55da291eab6b47c6f0f945aaf7c8d918f5bae0ea",
    ),
    "outcome_methodology_independent_review": (
        "docs/fund/stage3-outcome-source-and-methodology-independent-review-2026-08-06.json",
        "4065e7f2a6b83d7e5616118084ee0e919c50881a06e6669dc226f4043fd6d610",
    ),
    "issuer_source_definitions": (
        "services/api/app/fund_policy/issuer_history.py",
        "2ec905ea6a4b83363eed83560fd75dfff0166d036cc5eb8b06a75ba53de5b5df",
    ),
    "measurement_policy": (
        "services/api/config/fund_measurement/pilot_project_owner_personal_fund.json",
        "192b79a6764de90a68d0875b8556fce8bc52cf5462ca827b4d81731a07059109",
    ),
}
EXPECTED_ISSUERS = {
    "cash-xtrackers-eur-overnight-1c": ("cash", "DWS Xtrackers", "EUR", False),
    "commodities-ishares-diversified-swap-de": (
        "broad_commodities", "BlackRock iShares", "EUR", False,
    ),
    "global-equity-spdr-acwi-imi-acc": (
        "global_equity", "State Street Global Advisors", "USD", True,
    ),
    "gold-ishares-physical-gold-etc": ("gold", "BlackRock iShares", "USD", True),
    "inflation-bonds-ishares-eur-linked": (
        "inflation_linked_bonds", "BlackRock iShares", "EUR", False,
    ),
    "nominal-government-bonds-ishares-core-eur": (
        "nominal_government_bonds", "BlackRock iShares", "EUR", False,
    ),
}
_TOP_FIELDS = {
    "schema_version", "artifact", "policy_version", "as_of_date", "owner_profile_id",
    "status", "purpose", "bindings", "results_blind_attestation", "issuer_scope",
    "route_comparison", "recommendation", "deterministic_policy",
    "fallback_and_abstention", "exact_lineage_requirements", "owner_decision", "authority",
}
_ISSUER_FIELDS = {
    "sleeve", "instrument_id", "provider", "currency", "series_semantics",
    "normalized_sha256", "lineage_sha256", "fx_translation_required",
}
_FORBIDDEN_RESULT_KEYS = {
    "observations", "prices", "return_values", "returns", "results", "outcomes",
    "empirical_results", "empirical_outcomes", "scenario_outcomes", "calibration_results",
}


def canonical_hash(payload: Any) -> str:
    return hashlib.sha256(json.dumps(
        payload, allow_nan=False, ensure_ascii=True, sort_keys=True, separators=(",", ":")
    ).encode("ascii")).hexdigest()


def file_hash(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _reject_result_payloads(value: Any) -> None:
    if isinstance(value, Mapping):
        for key, nested in value.items():
            if str(key).lower() in _FORBIDDEN_RESULT_KEYS:
                raise ValueError(f"outcome or result payload is prohibited: {key}")
            _reject_result_payloads(nested)
    elif isinstance(value, list):
        for nested in value:
            _reject_result_payloads(nested)


def _verify_binding(path: str, sha256: str, *, repo_root: Path) -> None:
    relative = Path(path)
    if relative.is_absolute() or ".." in relative.parts:
        raise ValueError("repository binding path is unsafe")
    candidate = repo_root / relative
    if not candidate.is_file() or file_hash(candidate) != sha256:
        raise ValueError(f"repository binding is missing or changed: {path}")


def validate_outcome_fx_policy(
    payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT,
    verify_repository_bindings: bool = True,
) -> dict[str, Any]:
    """Validate the proposal without reading issuer observations or outcome values."""
    if not isinstance(payload, Mapping) or set(payload) != _TOP_FIELDS:
        raise ValueError("outcome FX proposal fields differ from the exact contract")
    _reject_result_payloads(payload)
    if canonical_hash(payload) != EXPECTED_POLICY_CANONICAL_SHA256:
        raise ValueError("outcome FX proposal differs from frozen canonical content")
    identity = {
        "schema_version": "1.0",
        "artifact": "stage3_outcome_fx_policy_proposal",
        "policy_version": POLICY_VERSION,
        "as_of_date": "2026-08-06",
        "owner_profile_id": "pilot_project_owner_personal_fund",
        "status": "results_blind_proposal_pending_independent_review_and_owner_decision",
        "purpose": "resolve_the_USD_issuer_outcome_translation_convention_before_any_outcome_value_access_or_calibration",
    }
    for field, expected in identity.items():
        if payload[field] != expected:
            raise ValueError(f"outcome FX proposal identity differs: {field}")

    bindings = payload["bindings"]
    if not isinstance(bindings, Mapping) or set(bindings) != set(EXPECTED_BINDINGS):
        raise ValueError("outcome FX repository bindings differ")
    for key, (expected_path, expected_hash) in EXPECTED_BINDINGS.items():
        if bindings[key] != {"path": expected_path, "sha256": expected_hash}:
            raise ValueError(f"outcome FX repository binding differs: {key}")
        if verify_repository_bindings:
            _verify_binding(expected_path, expected_hash, repo_root=repo_root)

    attestation = payload["results_blind_attestation"]
    if not isinstance(attestation, Mapping) or not attestation or any(
        value is not False for value in attestation.values()
    ):
        raise ValueError("results-blind attestation grants activity or access")

    series = payload["issuer_scope"]
    if not isinstance(series, list) or len(series) != 6:
        raise ValueError("outcome FX proposal must bind exactly six issuer sources")
    observed: dict[str, Mapping[str, Any]] = {}
    for item in series:
        if not isinstance(item, Mapping) or set(item) != _ISSUER_FIELDS:
            raise ValueError("issuer source fields differ")
        instrument_id = str(item["instrument_id"])
        if instrument_id in observed or instrument_id not in EXPECTED_ISSUERS:
            raise ValueError("issuer source identity is duplicate or unknown")
        sleeve, provider, currency, requires_fx = EXPECTED_ISSUERS[instrument_id]
        if (
            item["sleeve"], item["provider"], item["currency"],
            item["fx_translation_required"],
        ) != (sleeve, provider, currency, requires_fx):
            raise ValueError(f"issuer source association differs: {instrument_id}")
        for field in ("normalized_sha256", "lineage_sha256"):
            value = item[field]
            if not isinstance(value, str) or len(value) != 64:
                raise ValueError(f"issuer source hash is malformed: {instrument_id}.{field}")
        observed[instrument_id] = item
    if set(observed) != set(EXPECTED_ISSUERS):
        raise ValueError("issuer source set differs")
    if {item["sleeve"] for item in series if item["fx_translation_required"]} != {
        "global_equity", "gold",
    }:
        raise ValueError("USD issuer FX scope differs")

    routes = payload["route_comparison"]
    if not isinstance(routes, list) or [route.get("route_id") for route in routes] != [
        "exact_issuer_nav_timestamp_binding",
        "fixed_reference_h10_noon_new_york_exact_calendar_date",
    ]:
        raise ValueError("outcome FX route comparison differs")
    if routes[0]["currently_executable_results_blind"] is not False or routes[1][
        "currently_executable_results_blind"
    ] is not True:
        raise ValueError("outcome FX route feasibility differs")
    recommendation = payload["recommendation"]
    if recommendation["route_id"] != "fixed_reference_h10_noon_new_york_exact_calendar_date":
        raise ValueError("outcome FX recommendation differs")

    policy = payload["deterministic_policy"]
    fx = policy["fx_source"]
    if (
        policy["applies_only_to_sleeves"] != ["global_equity", "gold"]
        or fx["source_id"] != "fred_alfred"
        or fx["series_id"] != "DEXUSEU"
        or fx["quote_convention"] != "USD_per_EUR"
        or fx["fixing_timezone"] != "America/New_York"
        or fx["manifest_hash"] != FRED_MANIFEST_HASH
        or policy["calendar_date_tolerance_days"] != 0
        or any(policy[field] is not False for field in (
            "carry_forward_permitted", "backfill_permitted", "interpolation_permitted",
            "nearest_fixing_substitution_permitted", "one_sleeve_fallback_permitted",
        ))
        or "not_claimed_to_match" not in policy["timestamp_interpretation"]
    ):
        raise ValueError("deterministic outcome FX policy differs")
    fallback = payload["fallback_and_abstention"]
    if not all("abstain" in fallback[key] for key in (
        "missing_exact_date_DEXUSEU", "missing_either_FX_endpoint",
        "missing_or_ambiguous_issuer_currency", "missing_issuer_or_FX_hash_lineage",
    )):
        raise ValueError("outcome FX fallback does not abstain")
    lineage = payload["exact_lineage_requirements"]
    if (
        lineage["historical_known_by_input_authority"] is not False
        or lineage["outcome_role"] != "final_corrected_evaluation_target_candidate_only"
        or not lineage["per_translated_level"]
        or not lineage["per_joint_window"]
    ):
        raise ValueError("outcome FX lineage requirements differ")
    if payload["owner_decision"]["status"] != "pending":
        raise ValueError("owner decision must remain pending")
    authority = payload["authority"]
    if not isinstance(authority, Mapping) or not authority or any(
        value is not False for value in authority.values()
    ):
        raise ValueError("outcome FX proposal grants authority")
    return {
        "valid": True,
        "results_blind": True,
        "issuer_source_count": 6,
        "translated_sleeves": ["global_equity", "gold"],
        "recommended_route": "fixed_reference_h10_noon_new_york_exact_calendar_date",
        "owner_decision": "pending",
        "outcome_value_access_authorized": False,
        "calibration_authorized": False,
        "content_hash": EXPECTED_POLICY_CANONICAL_SHA256,
    }


def load_and_validate_outcome_fx_policy(
    path: Path = DEFAULT_POLICY_PATH, *, verify_repository_bindings: bool = True,
) -> dict[str, Any]:
    return validate_outcome_fx_policy(
        json.loads(path.read_text(encoding="utf-8")),
        verify_repository_bindings=verify_repository_bindings,
    )

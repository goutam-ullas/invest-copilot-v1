"""Fail-closed validation for the cross-country coverage independent review."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / "docs/fund/stage3-cross-country-history-coverage-independent-review-2026-08-07.json"
CANONICAL_SHA256 = "98186080cdd01b9b5f7ff81236a8a8d49521ec14861498e9c6110987e0b29c2c"

EXPECTED_IDENTITY = {
    "schema_version": "1.0",
    "artifact": "stage3_cross_country_history_coverage_independent_review",
    "as_of_date": "2026-08-07",
    "owner_profile_id": "pilot_project_owner_personal_fund",
    "status": "independent_review_complete_provider_shortlist_only_feasibility_not_established",
    "purpose": "preserve_the_cross_country_source_shortlist_while_correcting_its_completion_claim_and_requiring_results_blind_series_level_data_governance_before_any_value_or_vendor_access",
    "additive_review_only": True,
}

EXPECTED_BINDINGS = {
    "coverage_shortlist": {
        "path": "docs/fund/stage3-cross-country-history-coverage-matrix-2026-08-07.json",
        "sha256": "9766e0058b19abaa6cbd0a28e4ff55fc6ab9afd005d6b12ca08662cbbd05e6ea",
        "role": "reviewed_metadata_only_provider_shortlist",
    },
    "market_lineage_final_overlay": {
        "path": "docs/fund/stage3-existing-market-lineage-inventory-v3-2026-08-06.json",
        "sha256": "d6c8001cc64aebd24f8064cbf9b863a8d2af586082fd470c1c93a9beaa8869e0",
        "role": "bound_existing_market_and_macro_entitlement_inventory",
    },
    "market_lineage_clean_review": {
        "path": "docs/fund/stage3-existing-market-lineage-inventory-independent-review-v3-2026-08-06.json",
        "sha256": "7893f5d2f93376581422fc4cad4604f3f60ca4f395cfecec76193549d54bfaec",
        "role": "bound_independent_lineage_inventory_review",
    },
    "outcome_source_manifest": {
        "path": "docs/fund/stage3-existing-outcome-source-manifest-2026-08-06.json",
        "sha256": "18ea77633ddff8d2a6f8e0ea42ed0b4401900e8632b18b26c916ca6a141e55e9",
        "role": "bound_exact_six_sleeve_owner_outcome_sources",
    },
    "outcome_reconciliation_methodology": {
        "path": "docs/fund/stage3-outcome-reconciliation-methodology-2026-08-06.json",
        "sha256": "d359d731b2feef0c5e227fde55da291eab6b47c6f0f945aaf7c8d918f5bae0ea",
        "role": "bound_results_blind_owner_outcome_contract",
    },
    "outcome_fx_policy_proposal": {
        "path": "docs/fund/stage3-outcome-FX-policy-proposal-2026-08-06.json",
        "sha256": "baeee2a212ddb12effd749e80d8a3d0a7b3222bd99b4c962c4f0c4ab90c710a5",
        "role": "bound_EUR_translation_policy_candidate",
    },
}

EXPECTED_REVIEW_BOUNDARY = {
    "source_scope": "bound_repository_artifacts_and_previously_recorded_public_metadata_claims_only",
    "additional_external_access_performed": False,
    "series_values_accessed": False,
    "outcome_values_accessed": False,
    "scenario_results_accessed": False,
    "private_databases_accessed": False,
    "provider_series_endpoints_accessed": False,
    "vendor_trials_accessed": False,
    "calibration_run": False,
    "parameters_selected_from_results": False,
    "files_outside_this_additive_record_validator_and_tests_modified": False,
}

EXPECTED_CLASSIFICATION = {
    "accepted_classification": "metadata_only_provider_shortlist",
    "rejected_classification": "complete_cross_country_feasibility_matrix",
    "provider_count_establishes_series_coverage": False,
    "long_history_establishes_point_in_time_authority": False,
    "cross_country_rows_establish_independent_outcomes": False,
    "metadata_shortlist_may_support_results_blind_successor_design": True,
    "original_matrix_must_remain_unchanged": True,
}

EXPECTED_LICENSE_STATES = [
    "cleared", "personal_only", "research_only", "commercial_clearance_required",
    "AI_or_ML_prohibited", "post_termination_nonreproducible", "rejected",
]
EXPECTED_VINTAGE_STATES = [
    "actual_historical_snapshot", "release_sequence_only", "reconstructed_vintage",
    "current_or_reconstructed_history", "unknown",
]
EXPECTED_PREDICTORS = ["growth", "inflation", "credit_spreads", "real_yield"]
EXPECTED_SLEEVES = [
    "cash", "broad_commodities", "global_equity", "gold",
    "inflation_linked_bonds", "nominal_government_bonds",
]
EXPECTED_GATES = {
    "vendor_metadata_trial_authorized": False,
    "vendor_purchase_authorized": False,
    "series_value_fetch_authorized": False,
    "private_database_access_authorized": False,
    "outcome_value_access_authorized": False,
    "calibration_authorized": False,
    "factor_admission_authorized": False,
    "allocation_authorized": False,
    "capital_deployment_authorized": False,
    "orders_authorized": False,
    "trades_authorized": False,
}
EXPECTED_SECTION_HASHES = {
    "required_successor_artifact": "cb2249b27d2043a315c1f68970067f379b8f4076559e65f480a09d6b48e43f51",
    "license_gate": "508cadc137584fa10ae802616a155529f566a44a0a42f0b6969fbca5e6632ead",
    "outcome_topology_gate": "5e696360b43d8b00dafea1f65c753506adcc8fc7fe2ca1154a59aa31616fe7d2",
    "existing_entitlement_gate": "4e599714b643fb0781bb8a69c621cb8a214866a9d12e3a45cd16c9c3416db55e",
    "vintage_authority_gate": "7842669ed6012802208dc955010f1f9e19ca2f2f87269b04189624005bb000e4",
    "panel_gate": "001fd490fff887f871cb4f92d129f4c80bb2f60a6a28de9230ec64b835fdb84f",
    "EUR_transfer_gate": "3c0687ffa4205ee49b20ec8bfcfe63d9fe4c46284c18526f2ed946e0f0f90e85",
    "verdict": "62a1bf35a03199a2fbfc768063e558032563feec60b02f79f6e2c63843538e50",
}


def canonical_hash(payload: Any) -> str:
    encoded = json.dumps(
        payload, allow_nan=False, ensure_ascii=True, sort_keys=True, separators=(",", ":")
    ).encode("ascii")
    return hashlib.sha256(encoded).hexdigest()


def _strict_equal(actual: Any, expected: Any) -> bool:
    if type(actual) is not type(expected):
        return False
    if isinstance(expected, dict):
        return set(actual) == set(expected) and all(
            _strict_equal(actual[key], expected[key]) for key in expected
        )
    if isinstance(expected, list):
        return len(actual) == len(expected) and all(
            _strict_equal(left, right) for left, right in zip(actual, expected)
        )
    return actual == expected


def _require_exact(actual: Any, expected: Any, label: str) -> None:
    if not _strict_equal(actual, expected):
        raise ValueError(f"cross-country coverage review {label} differs")


def _validate_binding_files(bindings: Mapping[str, Any], repo_root: Path) -> None:
    _require_exact(bindings, EXPECTED_BINDINGS, "bindings")
    resolved_root = repo_root.resolve()
    for binding in bindings.values():
        relative = Path(binding["path"])
        candidate = repo_root / relative
        if (
            relative.is_absolute()
            or ".." in relative.parts
            or candidate.is_symlink()
            or resolved_root not in candidate.resolve().parents
            or not candidate.is_file()
            or hashlib.sha256(candidate.read_bytes()).hexdigest() != binding["sha256"]
        ):
            raise ValueError("cross-country coverage review binding is missing or changed")


def validate_cross_country_coverage_review(
    payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT
) -> dict[str, Any]:
    expected_top_level = {
        *EXPECTED_IDENTITY,
        "bindings", "review_boundary", "classification_correction",
        "required_successor_artifact", "license_gate", "outcome_topology_gate",
        "existing_entitlement_gate", "vintage_authority_gate", "panel_gate",
        "EUR_transfer_gate", "verdict", "preserved_gates",
    }
    if not isinstance(payload, Mapping) or set(payload) != expected_top_level:
        raise ValueError("cross-country coverage review fields differ")
    if canonical_hash(payload) != CANONICAL_SHA256:
        raise ValueError("cross-country coverage review differs from frozen content")

    _require_exact(
        {key: payload.get(key) for key in EXPECTED_IDENTITY}, EXPECTED_IDENTITY, "identity"
    )
    bindings = payload.get("bindings")
    if not isinstance(bindings, Mapping):
        raise ValueError("cross-country coverage review bindings differ")
    _validate_binding_files(bindings, repo_root)
    _require_exact(payload.get("review_boundary"), EXPECTED_REVIEW_BOUNDARY, "review boundary")
    _require_exact(
        payload.get("classification_correction"), EXPECTED_CLASSIFICATION, "classification"
    )

    successor = payload.get("required_successor_artifact")
    if not isinstance(successor, Mapping):
        raise ValueError("cross-country coverage review successor artifact differs")
    _require_exact(successor.get("required_predictor_concepts"), EXPECTED_PREDICTORS, "predictors")
    _require_exact(successor.get("required_sleeves"), EXPECTED_SLEEVES, "sleeves")
    for flag in (
        "zero_unresolved_required_cells_before_power_claim",
        "results_blind_power_design_required",
        "independent_review_required",
        "owner_acceptance_required_before_any_value_or_vendor_access",
    ):
        if successor.get(flag) is not True:
            raise ValueError("cross-country coverage review successor gate weakened")

    license_gate = payload.get("license_gate")
    if not isinstance(license_gate, Mapping):
        raise ValueError("cross-country coverage review license gate differs")
    _require_exact(license_gate.get("enforceable_states"), EXPECTED_LICENSE_STATES, "license states")
    if license_gate.get("public_availability_implies_model_use_permission") is not False:
        raise ValueError("cross-country coverage review license gate weakened")
    if license_gate.get("unresolved_or_incompatible_state_action") != "exclude_from_successor_design_and_abstain":
        raise ValueError("cross-country coverage review license gate weakened")

    topology = payload.get("outcome_topology_gate")
    if not isinstance(topology, Mapping):
        raise ValueError("cross-country coverage review topology gate differs")
    if topology.get("country_local_panel", {}).get("duplicate_global_outcome_across_country_rows_permitted") is not False:
        raise ValueError("cross-country coverage review topology gate weakened")
    if topology.get("global_time_series", {}).get("country_replication_permitted") is not False:
        raise ValueError("cross-country coverage review topology gate weakened")
    if topology.get("owner_instrument_bridge", {}).get("one_owner_vehicle_may_not_be_repeated_as_country_local_outcomes") is not True:
        raise ValueError("cross-country coverage review topology gate weakened")

    entitlement = payload.get("existing_entitlement_gate")
    if not isinstance(entitlement, Mapping) or entitlement.get("phase_zero_required") is not True:
        raise ValueError("cross-country coverage review entitlement gate weakened")
    if entitlement.get("vendor_first_gap_definition_permitted") is not False:
        raise ValueError("cross-country coverage review entitlement gate weakened")

    vintage = payload.get("vintage_authority_gate")
    if not isinstance(vintage, Mapping):
        raise ValueError("cross-country coverage review vintage gate differs")
    _require_exact(vintage.get("permitted_states"), EXPECTED_VINTAGE_STATES, "vintage states")
    if vintage.get("authority_unit") != "series_id_by_coverage_period":
        raise ValueError("cross-country coverage review vintage gate weakened")
    if vintage.get("provider_level_true_vintage_label_is_sufficient") is not False:
        raise ValueError("cross-country coverage review vintage gate weakened")
    if vintage.get("reconstructed_or_unknown_values_may_enter_strict_PIT_inputs") is not False:
        raise ValueError("cross-country coverage review vintage gate weakened")

    panel = payload.get("panel_gate")
    if not isinstance(panel, Mapping):
        raise ValueError("cross-country coverage review panel gate differs")
    if panel.get("two_way_clustered_standard_errors_alone_always_sufficient") is not False:
        raise ValueError("cross-country coverage review panel gate weakened")
    if panel.get("few_global_episodes_may_authorize_panel_claim") is not False:
        raise ValueError("cross-country coverage review panel gate weakened")

    eur_transfer = payload.get("EUR_transfer_gate")
    if not isinstance(eur_transfer, Mapping):
        raise ValueError("cross-country coverage review EUR transfer gate differs")
    for flag in (
        "named_geography_required", "named_time_holdout_required",
        "Netherlands_or_euro_area_relevance_must_be_explicit",
        "accepted_owner_FX_policy_must_be_bound",
        "local_real_base_currency_and_hedging_rules_must_be_frozen",
    ):
        if eur_transfer.get(flag) is not True:
            raise ValueError("cross-country coverage review EUR transfer gate weakened")
    if eur_transfer.get("foreign_or_global_fit_alone_establishes_EUR_transferability") is not False:
        raise ValueError("cross-country coverage review EUR transfer gate weakened")

    verdict = payload.get("verdict")
    if not isinstance(verdict, Mapping):
        raise ValueError("cross-country coverage review verdict differs")
    required_false = (
        "metadata_matrix_complete_claim_accepted", "series_level_coverage_verified",
        "cross_country_feasibility_established", "country_independence_established",
        "license_compatibility_established", "EUR_transferability_established",
    )
    if any(verdict.get(field) is not False for field in required_false):
        raise ValueError("cross-country coverage review verdict weakened")
    if verdict.get("provider_shortlist_retained") is not True or verdict.get("successor_results_blind_design_required") is not True:
        raise ValueError("cross-country coverage review verdict weakened")

    for section, expected_hash in EXPECTED_SECTION_HASHES.items():
        if canonical_hash(payload.get(section)) != expected_hash:
            raise ValueError(f"cross-country coverage review {section} semantics differ")

    _require_exact(payload.get("preserved_gates"), EXPECTED_GATES, "preserved gates")
    return {
        "valid": True,
        "classification": "metadata_only_provider_shortlist",
        "cross_country_feasibility": "not_established",
        "successor_grid_required": True,
        "vendor_access_authorized": False,
        "series_value_fetch_authorized": False,
        "allocation_authorized": False,
        "trades_authorized": False,
    }


def load_and_validate_cross_country_coverage_review(path: Path = DEFAULT_PATH) -> dict[str, Any]:
    return validate_cross_country_coverage_review(json.loads(path.read_text(encoding="utf-8")))

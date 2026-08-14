"""Fail-closed validation for the cross-country required-coverage grid."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / "docs/fund/stage3-cross-country-required-coverage-grid-2026-08-07.json"
CANONICAL_SHA256 = "ef12ad7e2de8787cba731a61703bfa0a3c616631d618059f24d24af6e5063b63"

EXPECTED_IDENTITY = {
    "schema_version": "1.0",
    "artifact": "stage3_cross_country_required_coverage_grid",
    "as_of_date": "2026-08-07",
    "owner_profile_id": "pilot_project_owner_personal_fund",
    "status": "results_blind_requirements_grid_only_all_coverage_and_authority_claims_closed",
    "purpose": "freeze_the_country_concept_sleeve_period_metadata_requirements_and_gap_ledger_before_existing_entitlement_reconciliation_vendor_contact_or_series_value_access",
}
EXPECTED_BINDINGS = {
    "coverage_independent_review": {
        "path": "docs/fund/stage3-cross-country-history-coverage-independent-review-2026-08-07.json",
        "sha256": "d056ed31b433a6af5d5d3212188c8188b67b4f5ae1f9808145d0bebb6e2c4fb6",
        "role": "governing_adversarial_review_and_successor_requirements",
    },
    "provider_shortlist": {
        "path": "docs/fund/stage3-cross-country-history-coverage-matrix-2026-08-07.json",
        "sha256": "9766e0058b19abaa6cbd0a28e4ff55fc6ab9afd005d6b12ca08662cbbd05e6ea",
        "role": "candidate_provider_shortlist_not_evidence_of_series_coverage",
    },
    "existing_lineage_inventory": {
        "path": "docs/fund/stage3-existing-market-lineage-inventory-v3-2026-08-06.json",
        "sha256": "d6c8001cc64aebd24f8064cbf9b863a8d2af586082fd470c1c93a9beaa8869e0",
        "role": "existing_entitlement_and_archive_reconciliation_input",
    },
    "owner_outcome_manifest": {
        "path": "docs/fund/stage3-existing-outcome-source-manifest-2026-08-06.json",
        "sha256": "18ea77633ddff8d2a6f8e0ea42ed0b4401900e8632b18b26c916ca6a141e55e9",
        "role": "exact_six_sleeve_owner_bridge_input_without_value_access",
    },
    "outcome_fx_policy_proposal": {
        "path": "docs/fund/stage3-outcome-FX-policy-proposal-2026-08-06.json",
        "sha256": "baeee2a212ddb12effd749e80d8a3d0a7b3222bd99b4c962c4f0c4ab90c710a5",
        "role": "pending_EUR_translation_contract_not_accepted_authority",
    },
}
EXPECTED_TOP_LEVEL = {
    *EXPECTED_IDENTITY,
    "bindings", "research_boundary", "grid_schema",
    "series_period_vintage_authority_enum", "license_state_enum", "topology_rules",
    "required_target_cells", "phase_zero_existing_entitlement_reconciliation",
    "explicit_gap_ledger", "completion_and_abstention_rules", "authority",
}
EXPECTED_PREDICTORS = ["growth", "inflation", "credit_spreads", "real_yield"]
EXPECTED_SLEEVES = [
    "cash", "broad_commodities", "global_equity", "gold",
    "inflation_linked_bonds", "nominal_government_bonds", "managed_futures_research_only",
]
EXPECTED_VINTAGE_STATES = [
    "actual_historical_snapshot", "release_sequence_only", "reconstructed_vintage",
    "current_or_reconstructed_history", "unknown",
]
EXPECTED_LICENSE_STATES = [
    "cleared", "personal_only", "research_only", "commercial_clearance_required",
    "AI_or_ML_prohibited", "post_termination_nonreproducible", "rejected",
]
EXPECTED_TARGET_IDS = [
    "predictors_country_panel_strict_PIT", "local_outcomes_country_panel",
    "global_outcomes_time_series", "exact_owner_six_sleeve_bridge",
]
EXPECTED_GAP_IDS = [
    "G01_credit_spreads_PIT_cross_country", "G02_real_yields_PIT_cross_country",
    "G03_inflation_linked_bond_total_returns", "G04_cash_negative_rate_history",
    "G05_commodity_total_returns", "G06_managed_futures_history",
    "G07_survivorship_closure_successors", "G08_bond_defaults_and_restructurings",
]
EXPECTED_AUTHORITY = {
    "grid_schema_frozen": False,
    "phase_zero_reconciliation_authorized": False,
    "provider_metadata_access_authorized": False,
    "vendor_contact_or_trial_authorized": False,
    "vendor_purchase_authorized": False,
    "series_value_fetch_authorized": False,
    "private_database_access_authorized": False,
    "outcome_value_access_authorized": False,
    "power_analysis_authorized": False,
    "calibration_authorized": False,
    "factor_or_sleeve_admission_authorized": False,
    "allocation_authorized": False,
    "capital_deployment_authorized": False,
    "orders_authorized": False,
    "trades_authorized": False,
}


def canonical_hash(payload: Any) -> str:
    encoded = json.dumps(
        payload, allow_nan=False, ensure_ascii=True, sort_keys=True, separators=(",", ":")
    ).encode("ascii")
    return hashlib.sha256(encoded).hexdigest()


def _same_type_and_value(actual: Any, expected: Any) -> bool:
    if type(actual) is not type(expected):
        return False
    if isinstance(expected, dict):
        return set(actual) == set(expected) and all(
            _same_type_and_value(actual[key], expected[key]) for key in expected
        )
    if isinstance(expected, list):
        return len(actual) == len(expected) and all(
            _same_type_and_value(left, right) for left, right in zip(actual, expected)
        )
    return actual == expected


def _strict_equal(actual: Any, expected: Any, label: str) -> None:
    if not _same_type_and_value(actual, expected):
        raise ValueError(f"cross-country required grid {label} differs")


def _validate_bindings(bindings: Any, repo_root: Path) -> None:
    _strict_equal(bindings, EXPECTED_BINDINGS, "bindings")
    root = repo_root.resolve()
    for binding in bindings.values():
        relative = Path(binding["path"])
        candidate = repo_root / relative
        if (
            relative.is_absolute()
            or ".." in relative.parts
            or candidate.is_symlink()
            or root not in candidate.resolve().parents
            or not candidate.is_file()
            or hashlib.sha256(candidate.read_bytes()).hexdigest() != binding["sha256"]
        ):
            raise ValueError("cross-country required grid binding missing or changed")


def validate_cross_country_required_grid(
    payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT
) -> dict[str, Any]:
    if not isinstance(payload, Mapping) or set(payload) != EXPECTED_TOP_LEVEL:
        raise ValueError("cross-country required grid top-level fields differ")
    if canonical_hash(payload) != CANONICAL_SHA256:
        raise ValueError("cross-country required grid differs from frozen content")
    _strict_equal({key: payload[key] for key in EXPECTED_IDENTITY}, EXPECTED_IDENTITY, "identity")
    _validate_bindings(payload["bindings"], repo_root)

    boundary = payload["research_boundary"]
    expected_boundary = {
        "requirements_only": True,
        "bound_artifact_metadata_read": True,
        "provider_or_series_values_accessed": False,
        "private_database_queried": False,
        "provider_series_endpoint_queried": False,
        "vendor_contact_or_trial_performed": False,
        "coverage_or_entitlement_claim_made": False,
        "country_universe_frozen": False,
        "power_or_feasibility_claim_made": False,
        "calibration_or_allocation_run": False,
    }
    _strict_equal(boundary, expected_boundary, "research boundary")

    schema = payload["grid_schema"]
    _strict_equal(
        schema.get("primary_key"),
        ["country_or_global_unit", "concept_or_sleeve", "series_id", "coverage_period"],
        "primary key",
    )
    _strict_equal(schema.get("required_predictor_concepts"), EXPECTED_PREDICTORS, "predictors")
    _strict_equal(schema.get("required_outcome_sleeves"), EXPECTED_SLEEVES, "sleeves")
    required_fields = schema.get("required_metadata_fields")
    if not isinstance(required_fields, list) or len(required_fields) != 20 or len(set(required_fields)) != 20:
        raise ValueError("cross-country required grid metadata fields differ")
    for required in (
        "publication_lag_and_known_by_rule", "series_period_vintage_authority",
        "license_state_and_permitted_uses", "existing_entitlement_and_archive_status",
        "missingness_break_closure_default_and_successor_rules",
    ):
        if required not in required_fields:
            raise ValueError("cross-country required grid metadata fields differ")
    if schema.get("zero_unresolved_required_cells_before_power_claim") is not True:
        raise ValueError("cross-country required grid unresolved-cell gate weakened")

    vintage = payload["series_period_vintage_authority_enum"]
    _strict_equal(vintage.get("states"), EXPECTED_VINTAGE_STATES, "vintage states")
    _strict_equal(vintage.get("strict_point_in_time_admissible_states"), ["actual_historical_snapshot"], "PIT vintage states")
    if vintage.get("authority_unit") != "series_id_by_coverage_period":
        raise ValueError("cross-country required grid vintage authority unit differs")
    for flag in ("provider_level_label_sufficient", "observation_start_substitutes_for_vintage_start", "reconstructed_or_unknown_strict_PIT_admissible"):
        if vintage.get(flag) is not False:
            raise ValueError("cross-country required grid vintage gate weakened")

    license_enum = payload["license_state_enum"]
    _strict_equal(license_enum.get("states"), EXPECTED_LICENSE_STATES, "license states")
    if license_enum.get("public_availability_implies_model_permission") is not False:
        raise ValueError("cross-country required grid license gate weakened")
    if license_enum.get("unresolved_or_incompatible_action") != "exclude_and_abstain":
        raise ValueError("cross-country required grid license gate weakened")

    topology = payload["topology_rules"]
    if topology["country_local_panel"]["duplicate_global_outcome_across_countries_permitted"] is not False:
        raise ValueError("cross-country required grid local topology weakened")
    if topology["country_local_panel"]["currency_translation_creates_independent_outcome"] is not False:
        raise ValueError("cross-country required grid local topology weakened")
    if topology["global_time_series"]["country_replication_permitted"] is not False:
        raise ValueError("cross-country required grid global topology weakened")
    if topology["owner_instrument_bridge"]["pending_FX_proposal_confers_authority"] is not False:
        raise ValueError("cross-country required grid owner bridge weakened")

    cells = payload["required_target_cells"]
    if not isinstance(cells, list) or [cell.get("target_id") for cell in cells] != EXPECTED_TARGET_IDS:
        raise ValueError("cross-country required grid target cells differ")
    for cell in cells:
        if cell.get("coverage_verified") is not False:
            raise ValueError("cross-country required grid coverage claim opened")
        if cell.get("requirement_status") not in {"required_unresolved", "phase_zero_reconciliation_required"}:
            raise ValueError("cross-country required grid target status differs")
        if not isinstance(cell.get("concept_or_sleeve"), list) or not cell["concept_or_sleeve"]:
            raise ValueError("cross-country required grid target dimensions differ")

    phase_zero = payload["phase_zero_existing_entitlement_reconciliation"]
    if phase_zero.get("status") != "required_not_executed" or phase_zero.get("must_precede_vendor_contact_or_purchase") is not True:
        raise ValueError("cross-country required grid phase zero gate weakened")
    if phase_zero.get("vendor_first_gap_definition_permitted") is not False:
        raise ValueError("cross-country required grid phase zero gate weakened")
    if phase_zero.get("completion_authorized") is not False:
        raise ValueError("cross-country required grid phase zero authority opened")
    actions = phase_zero.get("required_actions")
    if not isinstance(actions, list) or len(actions) != 6 or len(actions) != len(set(actions)):
        raise ValueError("cross-country required grid phase zero actions differ")

    gaps = payload["explicit_gap_ledger"]
    if not isinstance(gaps, list) or [gap.get("gap_id") for gap in gaps] != EXPECTED_GAP_IDS:
        raise ValueError("cross-country required grid gap ledger differs")
    for gap in gaps:
        if not str(gap.get("current_state", "")).startswith("unresolved"):
            raise ValueError("cross-country required grid gap improperly resolved")
        if not isinstance(gap.get("blocks"), list) or not gap["blocks"]:
            raise ValueError("cross-country required grid gap blockers differ")

    completion = payload["completion_and_abstention_rules"]
    if completion.get("requirements_grid_complete") is not True:
        raise ValueError("cross-country required grid requirements status differs")
    for flag in (
        "metadata_cells_populated", "series_level_coverage_verified", "license_compatibility_verified",
        "country_and_time_independence_established", "EUR_transferability_established",
        "power_feasibility_established",
    ):
        if completion.get(flag) is not False:
            raise ValueError("cross-country required grid completion claim opened")
    if completion.get("strategic_allocation_anchor_retained") is not True:
        raise ValueError("cross-country required grid abstention fallback weakened")

    _strict_equal(payload["authority"], EXPECTED_AUTHORITY, "authority")
    return {
        "valid": True,
        "classification": "requirements_grid_only",
        "target_groups": 4,
        "explicit_gaps": 8,
        "phase_zero_status": "required_not_executed",
        "coverage_verified": False,
        "value_access_authorized": False,
        "allocation_authorized": False,
        "trades_authorized": False,
    }


def load_and_validate_cross_country_required_grid(path: Path = DEFAULT_PATH) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    return validate_cross_country_required_grid(payload)

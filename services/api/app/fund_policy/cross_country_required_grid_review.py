"""Fail-closed validation for the required-coverage-grid independent review."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / "docs/fund/stage3-cross-country-required-coverage-grid-independent-review-2026-08-07.json"
CANONICAL_SHA256 = "64cfac219093a09a4dbe95fa047d1c4d3b043e1a9c5206fe937b46ce00bb6937"

EXPECTED_IDENTITY = {
    "schema_version": "1.0",
    "artifact": "stage3_cross_country_required_coverage_grid_independent_review",
    "as_of_date": "2026-08-07",
    "owner_profile_id": "pilot_project_owner_personal_fund",
    "status": "independent_review_complete_candidate_rejected_as_frozen_foundation_v2_required",
    "purpose": "preserve_the_fail_closed_candidate_while_rejecting_it_as_a_frozen_requirements_foundation_and_requiring_an_atomic_semantically_enforced_v2_before_reconciliation_or_access",
    "additive_review_only": True,
}
EXPECTED_BINDINGS = {
    "candidate_required_grid": {
        "path": "docs/fund/stage3-cross-country-required-coverage-grid-2026-08-07.json",
        "sha256": "14caa23c60ba1b46519984bcc9478958b077a7714c4c0741a9dfff63c91130a2",
        "role": "reviewed_candidate_preserved_unchanged",
    },
    "candidate_validator": {
        "path": "services/api/app/fund_policy/cross_country_required_grid.py",
        "sha256": "28253556ba7c2320af44b15b48dfa4b45c6168576519c28d84ffeaa12e3d69a2",
        "role": "reviewed_candidate_validation_surface",
    },
    "candidate_tests": {
        "path": "services/api/tests/test_cross_country_required_grid.py",
        "sha256": "ccd658f4dde115a24f65302c48d3dea1d987957e6161905cc9c1546aa87b2367",
        "role": "reviewed_candidate_mutation_and_binding_tests",
    },
    "provider_shortlist": {
        "path": "docs/fund/stage3-cross-country-history-coverage-matrix-2026-08-07.json",
        "sha256": "9766e0058b19abaa6cbd0a28e4ff55fc6ab9afd005d6b12ca08662cbbd05e6ea",
        "role": "metadata_only_provider_shortlist_not_coverage_evidence",
    },
    "shortlist_independent_review": {
        "path": "docs/fund/stage3-cross-country-history-coverage-independent-review-2026-08-07.json",
        "sha256": "d056ed31b433a6af5d5d3212188c8188b67b4f5ae1f9808145d0bebb6e2c4fb6",
        "role": "governing_predecessor_review_and_successor_requirements",
    },
    "market_lineage_final_overlay": {
        "path": "docs/fund/stage3-existing-market-lineage-inventory-v3-2026-08-06.json",
        "sha256": "d6c8001cc64aebd24f8064cbf9b863a8d2af586082fd470c1c93a9beaa8869e0",
        "role": "existing_entitlement_and_archive_reconciliation_input",
    },
    "market_lineage_clean_review": {
        "path": "docs/fund/stage3-existing-market-lineage-inventory-independent-review-v3-2026-08-06.json",
        "sha256": "7893f5d2f93376581422fc4cad4604f3f60ca4f395cfecec76193549d54bfaec",
        "role": "independent_lineage_inventory_review",
    },
    "owner_outcome_manifest": {
        "path": "docs/fund/stage3-existing-outcome-source-manifest-2026-08-06.json",
        "sha256": "18ea77633ddff8d2a6f8e0ea42ed0b4401900e8632b18b26c916ca6a141e55e9",
        "role": "exact_six_sleeve_owner_bridge_input_without_value_access",
    },
    "outcome_reconciliation_methodology": {
        "path": "docs/fund/stage3-outcome-reconciliation-methodology-2026-08-06.json",
        "sha256": "d359d731b2feef0c5e227fde55da291eab6b47c6f0f945aaf7c8d918f5bae0ea",
        "role": "results_blind_owner_outcome_contract",
    },
    "outcome_fx_policy_proposal": {
        "path": "docs/fund/stage3-outcome-FX-policy-proposal-2026-08-06.json",
        "sha256": "baeee2a212ddb12effd749e80d8a3d0a7b3222bd99b4c962c4f0c4ab90c710a5",
        "role": "pending_EUR_translation_contract_without_accepted_authority",
    },
    "pit_v5_feature_contract": {
        "path": "docs/fund/stage3-pit-v5-forecast-origin-feature-contract-2026-08-07.json",
        "sha256": "94a97f15c009ff46cab19fbe421836d6dd38ae76e33d4d07a839e96f87adb81a",
        "role": "current_forecast_origin_feature_requirements",
    },
    "calendar_fold_contract": {
        "path": "docs/fund/stage3-stage4-calendar-fold-contract-2026-08-07.json",
        "sha256": "7c33fbaa1ca3619e235e7f61d1e314756b5b987cd62e317435f2f311de308529",
        "role": "current_metadata_only_history_and_fold_feasibility_constraints",
    },
}
EXPECTED_BOUNDARY = {
    "source_scope": "bound_repository_artifacts_only",
    "candidate_modified": False,
    "external_access_performed": False,
    "provider_metadata_fetched": False,
    "provider_or_series_values_accessed": False,
    "private_database_queried": False,
    "outcome_values_accessed": False,
    "quarantined_results_accessed": False,
    "vendor_contact_trial_or_purchase_performed": False,
    "calibration_or_allocation_run": False,
    "files_outside_this_additive_record_validator_and_tests_modified": False,
}
EXPECTED_FINDING_IDS = [f"P1-CCRG-{number:03d}" for number in range(1, 7)]
EXPECTED_AUTHORITY = {
    "candidate_foundation_accepted": False,
    "v2_foundation_accepted": False,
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
EXPECTED_SECTION_HASHES = {
    "verdict": "e651bc14063721dd3853fc2602409b1bdd717b7ee96fac59a1956a5507d3d2f0",
    "ranked_findings": "df79a22a83a589e784180b4bd5a11e86292e8ce005d4794118b3c25eb4dab810",
    "required_v2_atomic_cell_template": "0007ea44d553f3993a247668e71a84cecbc82bda80360947dcf83f16ce84afb2",
    "multidimensional_vintage_contract": "bb458ca1509566a061c7d2e2626803f93f79a33ef02286a51b5944c56b7962af",
    "multidimensional_license_contract": "e44ef961baf1f5b0cf48f8d0e76ddfae768c9eb6216e4487f9620eb6b1962068",
    "required_v2_gap_taxonomy": "175fa0dd5b27e2b4000ced0d7650b22fc901be412c6d8754f407be20314c168e",
    "required_v2_bindings": "503ba10df43812c0a7dc87aeea4e95b34f6ce6a58d6764077c06f8949cd7e190",
    "required_v2_semantic_validation": "86f8024d17348b4a390e5c4901a6f3d4282f7f43e10f97b3b8a56f9397520824",
    "completion_sequence": "272742870accad2a9ff9dee070ba7e7a8ffa62f81563ed19d57509fb14de4513",
    "authority": "b6ac121765b596b2c33bd0f56d0c1e6d9e8924e21b131529884fd40ca10ed351",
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
        raise ValueError(f"cross-country required grid review {label} differs")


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
            raise ValueError("cross-country required grid review binding missing or changed")


def validate_cross_country_required_grid_review(
    payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT
) -> dict[str, Any]:
    expected_top_level = {
        *EXPECTED_IDENTITY,
        "bindings",
        "review_boundary",
        *EXPECTED_SECTION_HASHES,
    }
    if not isinstance(payload, Mapping) or set(payload) != expected_top_level:
        raise ValueError("cross-country required grid review top-level fields differ")
    if canonical_hash(payload) != CANONICAL_SHA256:
        raise ValueError("cross-country required grid review differs from frozen content")
    _strict_equal(
        {key: payload[key] for key in EXPECTED_IDENTITY}, EXPECTED_IDENTITY, "identity"
    )
    _validate_bindings(payload["bindings"], repo_root)
    _strict_equal(payload["review_boundary"], EXPECTED_BOUNDARY, "review boundary")

    for section, expected_hash in EXPECTED_SECTION_HASHES.items():
        if canonical_hash(payload[section]) != expected_hash:
            raise ValueError(f"cross-country required grid review {section} semantics differ")

    verdict = payload["verdict"]
    if verdict["accepted_as_frozen_requirements_foundation"] is not False:
        raise ValueError("cross-country required grid review rejection weakened")
    if verdict["v2_atomic_requirements_foundation_required"] is not True:
        raise ValueError("cross-country required grid review v2 requirement weakened")

    findings = payload["ranked_findings"]
    if [item.get("finding_id") for item in findings] != EXPECTED_FINDING_IDS:
        raise ValueError("cross-country required grid review findings differ")
    if [item.get("rank") for item in findings] != list(range(1, 7)):
        raise ValueError("cross-country required grid review finding ranks differ")
    if any(item.get("severity") != "P1" for item in findings):
        raise ValueError("cross-country required grid review finding severity differs")

    atomic = payload["required_v2_atomic_cell_template"]
    for flag in (
        "scalar_key_fields_only",
        "unique_primary_keys_required",
        "half_open_coverage_periods_required",
        "zero_unresolved_required_cells_before_power_or_value_access",
    ):
        if atomic.get(flag) is not True:
            raise ValueError("cross-country required grid review atomic template weakened")
    if "local_equity_total_return" not in atomic["country_panel_outcomes"]:
        raise ValueError("cross-country required grid review equity topology differs")
    if "global_equity" in atomic["country_panel_outcomes"]:
        raise ValueError("cross-country required grid review equity topology weakened")

    vintage = payload["multidimensional_vintage_contract"]
    if len(vintage["required_facets"]) != 9:
        raise ValueError("cross-country required grid review vintage facets differ")
    for flag in (
        "provider_level_label_sufficient",
        "actual_snapshot_alone_confers_PIT_authority",
        "release_sequence_alone_is_always_inadmissible",
        "future_or_reconstructed_information_may_enter_strict_PIT_feature",
    ):
        if vintage.get(flag) is not False:
            raise ValueError("cross-country required grid review vintage contract weakened")

    license_contract = payload["multidimensional_license_contract"]
    if len(license_contract["required_activity_permissions"]) != 12:
        raise ValueError("cross-country required grid review license dimensions differ")
    if license_contract["single_exclusive_license_state_sufficient"] is not False:
        raise ValueError("cross-country required grid review license contract weakened")
    if license_contract["public_availability_implies_permission"] is not False:
        raise ValueError("cross-country required grid review license contract weakened")

    gaps = payload["required_v2_gap_taxonomy"]
    if len(gaps["required_gap_ids"]) != 20 or len(set(gaps["required_gap_ids"])) != 20:
        raise ValueError("cross-country required grid review gap taxonomy differs")
    for flag in (
        "every_unresolved_atomic_cell_requires_gap_id",
        "every_gap_requires_blocked_authorities_and_resolution_evidence",
        "zero_unresolved_required_gaps_before_power_or_value_access",
    ):
        if gaps.get(flag) is not True:
            raise ValueError("cross-country required grid review gap gate weakened")

    semantic = payload["required_v2_semantic_validation"]
    if semantic["canonical_hash_alone_sufficient"] is not False:
        raise ValueError("cross-country required grid review semantic validation weakened")
    if not all(value is True for key, value in semantic.items() if key != "canonical_hash_alone_sufficient"):
        raise ValueError("cross-country required grid review semantic validation weakened")

    _strict_equal(payload["authority"], EXPECTED_AUTHORITY, "authority")
    return {
        "valid": True,
        "classification": "additive_independent_review",
        "candidate_foundation": "rejected",
        "candidate_preserved": True,
        "v2_atomic_foundation_required": True,
        "findings": 6,
        "external_access_performed": False,
        "value_access_authorized": False,
        "allocation_authorized": False,
        "trades_authorized": False,
    }


def load_and_validate_cross_country_required_grid_review(
    path: Path = DEFAULT_PATH,
) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    return validate_cross_country_required_grid_review(payload)

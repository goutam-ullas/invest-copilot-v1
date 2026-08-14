"""Strict validator for the additive independent PIT v6 feature review."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / "docs/fund/stage3-pit-v6-sealed-feature-adapter-independent-review-2026-08-07.json"
CANONICAL_SHA256 = "7adc6fa7db0a7cef0a2eb1ee882ae3c7c0c683df8bef73d4df66f19585413b70"

EXPECTED_IDENTITY = {
    "schema_version": "1.0",
    "artifact": "stage3_pit_v6_sealed_feature_adapter_independent_review",
    "review_version": "stage3-pit-v6-sealed-feature-review:v1",
    "as_of_date": "2026-08-07",
    "owner_profile_id": "pilot_project_owner_personal_fund",
    "reviewer": "independent_codex_adversarial_reviewer",
    "status": "independent_review_complete_v6_rejected_as_results_blind_feature_foundation",
    "purpose": "record_an_additive_exact_bundle_results_blind_adversarial_review_of_PIT_v6_without_mutating_v6_or_opening_any_data_model_or_investment_authority",
    "additive_review_only": True,
}

EXPECTED_BINDINGS = {
    "pit_v6_contract": {"path": "docs/fund/stage3-pit-v6-sealed-feature-adapter-2026-08-07.json", "sha256": "83c3aabe8cb4e5fdc3a8691426c4354f6b0176097638a4170d569ec44038bfc9", "role": "reviewed_v6_contract_unchanged"},
    "pit_v6_adapter": {"path": "services/api/app/fund_policy/pit_v6_feature_adapter.py", "sha256": "38100fe110e9e86abde3c959df34326411c233d0ea4cc3426412d9668168f1db", "role": "reviewed_v6_sealed_adapter_and_validator_unchanged"},
    "pit_v6_tests": {"path": "services/api/tests/test_pit_v6_feature_adapter.py", "sha256": "fc32631d9fb803eab38e9f12337cbd093a8d1dd2131d714c6ef8051f3865c61a", "role": "reviewed_v6_existing_adversarial_tests_unchanged"},
    "pit_v5_independent_review": {"path": "docs/fund/stage3-pit-v5-feature-contract-independent-review-2026-08-07.json", "sha256": "1659abf2821ef9e1f0208d10b6db03d2bc80578857bdebfa568754f9aaddde8a", "role": "reviewed_predecessor_rejection_and_v6_remediation_requirements"},
    "pit_v5_contract": {"path": "docs/fund/stage3-pit-v5-forecast-origin-feature-contract-2026-08-07.json", "sha256": "94a97f15c009ff46cab19fbe421836d6dd38ae76e33d4d07a839e96f87adb81a", "role": "reviewed_rejected_predecessor_formulas_only"},
    "successor_factor_binding_v3": {"path": "services/api/config/fund_factor_bindings/pilot_project_owner_personal_fund-successor-v3.json", "sha256": "ab1c46afea5ed2be5b4aa3db8e30e7264fe7509d07a2bc734c8e60d1f03db640", "role": "reviewed_series_identity_predecessor_without_admission_authority"},
    "vintage_foundation_status": {"path": "docs/fund/stage3-pit-vintage-foundation-status-2026-08-06.json", "sha256": "207b0fbd84a9190fa9cfbac717a18aa2dd7daedd496d5ee20ae5c10832dea34c", "role": "reviewed_current_manifest_inventory_and_closed_authority"},
    "vintage_foundation_prior_review": {"path": "docs/fund/stage3-pit-vintage-foundation-independent-review-2026-08-06.json", "sha256": "7265f88029aa16122c7cee594eb8d2f3b54694989f7c1dd4b08e4e3fc11f3a8f", "role": "reviewed_stale_prior_foundation_review_disclosure"},
    "fred_alfred_ingestion_inventory": {"path": "docs/fund/fred-alfred-vintage-ingestion-2026-08-04.json", "sha256": "23a3b558004f8bcbe1ee56ad75f4636fd96b695514d1d2aae1be119166455cdd", "role": "reviewed_metadata_only_revision_coverage_evidence"},
    "macro_vintage_manifest": {"path": "services/api/app/fund_policy/macro_vintage_manifest.py", "sha256": "c0fc4f737e2660b9b097db0f5e249b3f3a52c2e4e1995111abb11c2c3d28bb5f", "role": "reviewed_governed_manifest_row_and_dataset_hash_semantics"},
    "fred_vintage_ingestion": {"path": "services/api/app/fund_policy/fred_vintages.py", "sha256": "3c9231d26a0687e336faf745cd6c642713aa5740cd7cf9e8accebe2dbed4eebc", "role": "reviewed_date_only_availability_and_revision_ingestion_semantics"},
}

EXPECTED_BOUNDARY = {
    "source_scope": "exact_bound_files_metadata_only_fields_and_synthetic_in_memory_attacks",
    "real_predictor_values_accessed": False,
    "outcome_values_accessed": False,
    "database_rows_accessed": False,
    "provider_endpoints_accessed": False,
    "provider_series_values_fetched": False,
    "private_payload_bytes_accessed": False,
    "quarantined_results_accessed": False,
    "calibration_run": False,
    "backtest_run": False,
    "allocation_run": False,
    "reviewed_v6_files_edited": False,
    "synthetic_in_memory_attacks_run": True,
    "metadata_only_hashes_counts_and_statuses_read": True,
}

EXPECTED_BUNDLE_CLOSURE = {
    "v6_contract_code_and_tests_bound_by_this_review": True,
    "all_v6_declared_upstream_bindings_rebound_by_this_review": True,
    "all_bound_file_hashes_verified": True,
    "v6_itself_contains_a_mutual_binding_to_this_review": False,
    "review_closure_changes_v6_acceptance": False,
}

EXPECTED_VERDICT = {
    "v6_may_remain_as_synthetic_results_blind_scaffold": True,
    "v6_accepted_as_results_blind_feature_foundation": False,
    "v6_sealed_lineage_adapter_accepted": False,
    "v6_production_dataset_consumption_accepted": False,
    "v6_predictor_value_access_accepted": False,
    "v6_model_or_calibration_use_accepted": False,
    "required_disposition": "build_a_v7_successor_with_trusted_manifest_resolution_conservative_availability_governed_revision_order_complete_semantic_validation_bounded_numeric_scale_and_evidence_backed_revision_staleness_gates_then_obtain_new_independent_review",
}

EXPECTED_ATTACKS = {
    "caller_invented_manifest_archive_and_payload_hashes": "accepted_by_v6_self_sealed_descriptor",
    "sealed_at_1900_with_rows_retrieved_2020": "accepted_by_v6",
    "february_1_plus_14_timestamp_at_january_31_origin": "normalized_to_january_31_and_candidate_calculated",
    "same_date_revision_ids_r9_and_r10": "r9_selected_lexicographically_over_r10",
    "credit_observation_120_years_old": "candidate_calculated_without_staleness_gate",
    "decimal_1e_minus_100000": "accepted_and_expanded_to_100002_character_string",
    "semantic_mutations_after_canonical_rebinding": [
        "future_input_formula",
        "reversed_revision_selection",
        "removed_hash_rule",
        "weakened_numeric_policy",
        "empty_results_blind_boundary",
        "removed_authority_keys",
        "removed_revision_completeness_gate",
        "production_trading_purpose",
    ],
    "all_semantic_mutations_above_passed_v6_validator": True,
    "duplicate_conflicts_fail_closed": True,
    "dataset_multiplicity_changes_hash": True,
    "formula_nonfinite_and_absolute_bounds_fail_closed": True,
    "all_v6_downstream_authorities_observed_closed": True,
}

EXPECTED_FINDING_IDS = {
    "P0": ["P0_caller_self_asserted_lineage_and_hashes", "P0_v6_not_a_self_contained_hash_closed_package"],
    "P1": [
        "P1_timezone_availability_rollback",
        "P1_ungoverned_revision_precedence",
        "P1_incomplete_seal_and_temporal_chronology",
        "P1_semantic_validator_incomplete",
        "P1_decimal_exponent_memory_amplification",
        "P1_revision_completeness_not_evidence_backed",
        "P1_staleness_and_joint_coverage_not_enforced",
    ],
    "P2": ["P2_manifest_and_dataset_identity_not_connected", "P2_numeric_policy_text_and_runtime_diverge"],
}

EXPECTED_FINDING_HASHES = {
    "P0_caller_self_asserted_lineage_and_hashes": "f0786f62c09a04ad62e173d991a395d275b1105839262e2d5c77931faca5a1de",
    "P0_v6_not_a_self_contained_hash_closed_package": "ba64d1b20ca5b5df5a12c1d8d25162b94fa82c6348434c294fba30ad6455803c",
    "P1_timezone_availability_rollback": "0b8058f6a0b242fa56c75f228d6bc492069b2f9f15f96bcd7e136f987f4cc0fc",
    "P1_ungoverned_revision_precedence": "e293694cb9d35a289c9acbaf370b470a7d4a7a6098bc1eb165ca22aff2faf87f",
    "P1_incomplete_seal_and_temporal_chronology": "b5c26db056773b490028917e12358fe47906dc4eb5ba458981c0e740b17fd9d7",
    "P1_semantic_validator_incomplete": "a26cc0605c21a8982a81f8e275115927686da1fb738ef41a5e928e5cf43dbdbe",
    "P1_decimal_exponent_memory_amplification": "383c159f804e77dbdf3f17a4d89eafa8c6499eaaa17a512294d8aa8cdd3e7c02",
    "P1_revision_completeness_not_evidence_backed": "9e374a8a56b593251a0bf4ca0643e7db726a4edd0460fc61a84b727c1fc48cd2",
    "P1_staleness_and_joint_coverage_not_enforced": "d34d9b30e947bfe83da1d5fba72b9d44b54dc486c81d31cc77dbedf2be9c3d60",
    "P2_manifest_and_dataset_identity_not_connected": "8b4762ccaf016adfcccf01d9b2ac679c9b8f5f9181383a060f32251fba016b4a",
    "P2_numeric_policy_text_and_runtime_diverge": "83f767ab24f8ad44098e426b28bd5d7d73962a79f424b25ea3a9b1b71df3cc33",
}

REQUIRED_GATES = {
    "trusted_manifest_resolution_and_descriptor_authentication",
    "exact_successor_bundle_and_acceptance_binding",
    "conservative_source_specific_availability_date",
    "governed_revision_sequence_and_conflict_policy",
    "complete_seal_release_and_manifest_chronology",
    "full_semantic_validator_and_mutation_coverage",
    "bounded_numeric_precision_scale_exponent_and_length",
    "evidence_backed_series_period_revision_completeness",
    "source_specific_staleness_and_joint_coverage",
    "verified_manifest_dataset_registry_archive_and_payload_bridge",
}

EXPECTED_AUTHORITIES = {
    "v6_mutation_authorized_by_this_review": False,
    "foundation_contract_acceptance_authorized": False,
    "feature_contract_acceptance_authorized": False,
    "sealed_production_dataset_consumption_authorized": False,
    "source_value_fetch_authorized": False,
    "predictor_value_access_authorized": False,
    "outcome_value_access_authorized": False,
    "model_specification_authorized": False,
    "calibration_authorized": False,
    "backtest_authorized": False,
    "live_prediction_authorized": False,
    "factor_or_model_admission_authorized": False,
    "allocation_authorized": False,
    "capital_deployment_authorized": False,
    "orders_authorized": False,
    "trades_authorized": False,
}

EXPECTED_VERIFICATION = {
    "bound_artifact_hashes_verified": 11,
    "upstream_focused_tests_passed_before_review_artifact": 91,
    "synthetic_attacks_used_only_in_memory_data": True,
    "v6_contract_code_and_tests_remain_byte_identical": True,
    "real_values_or_external_endpoints_used": False,
}


def canonical_hash(payload: Any) -> str:
    encoded = json.dumps(payload, allow_nan=False, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("ascii")
    return hashlib.sha256(encoded).hexdigest()


def _strict_equal(actual: Any, expected: Any) -> bool:
    if type(actual) is not type(expected):
        return False
    if isinstance(expected, dict):
        return set(actual) == set(expected) and all(_strict_equal(actual[key], expected[key]) for key in expected)
    if isinstance(expected, list):
        return len(actual) == len(expected) and all(_strict_equal(left, right) for left, right in zip(actual, expected))
    return actual == expected


def _require_exact(actual: Any, expected: Any, label: str) -> None:
    if not _strict_equal(actual, expected):
        raise ValueError(f"PIT v6 feature review {label} differs")


def _validate_bindings(bindings: Any, repo_root: Path) -> None:
    _require_exact(bindings, EXPECTED_BINDINGS, "bindings")
    root = repo_root.resolve()
    for binding in bindings.values():
        relative = Path(binding["path"])
        path = repo_root / relative
        if (
            relative.is_absolute()
            or ".." in relative.parts
            or path.is_symlink()
            or root not in path.resolve().parents
            or not path.is_file()
            or hashlib.sha256(path.read_bytes()).hexdigest() != binding["sha256"]
        ):
            raise ValueError("PIT v6 feature review binding is missing or changed")


def _validate_findings(findings: Any) -> None:
    if not isinstance(findings, Mapping) or set(findings) != set(EXPECTED_FINDING_IDS):
        raise ValueError("PIT v6 feature review findings differ")
    fields = {"finding_id", "severity", "finding", "evidence", "required_remediation"}
    for severity, expected_ids in EXPECTED_FINDING_IDS.items():
        entries = findings[severity]
        if not isinstance(entries, list) or [item.get("finding_id") for item in entries] != expected_ids:
            raise ValueError(f"PIT v6 feature review {severity} finding registry differs")
        for item in entries:
            if set(item) != fields or item.get("severity") != severity:
                raise ValueError(f"PIT v6 feature review {severity} finding semantics differ")
            if canonical_hash(item) != EXPECTED_FINDING_HASHES[item["finding_id"]]:
                raise ValueError(f"PIT v6 feature review {severity} finding content differs")


def validate_pit_v6_feature_review(payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT) -> dict[str, Any]:
    fields = {
        "schema_version", "artifact", "review_version", "as_of_date", "owner_profile_id",
        "reviewer", "status", "purpose", "additive_review_only", "bindings", "review_boundary",
        "exact_bundle_closure", "verdict", "synthetic_attack_evidence", "findings",
        "required_successor_gates", "preserved_authorities", "verification",
    }
    if not isinstance(payload, Mapping) or set(payload) != fields:
        raise ValueError("PIT v6 feature review top-level fields differ")
    if canonical_hash(payload) != CANONICAL_SHA256:
        raise ValueError("PIT v6 feature review differs from canonical content")
    _require_exact({key: payload[key] for key in EXPECTED_IDENTITY}, EXPECTED_IDENTITY, "identity")
    _validate_bindings(payload["bindings"], repo_root)
    _require_exact(payload["review_boundary"], EXPECTED_BOUNDARY, "review boundary")
    _require_exact(payload["exact_bundle_closure"], EXPECTED_BUNDLE_CLOSURE, "bundle closure")
    _require_exact(payload["verdict"], EXPECTED_VERDICT, "rejection verdict")
    _require_exact(payload["synthetic_attack_evidence"], EXPECTED_ATTACKS, "attack evidence")
    _validate_findings(payload["findings"])
    gates = payload["required_successor_gates"]
    if not isinstance(gates, Mapping) or set(gates) != REQUIRED_GATES or any(value != "required_unmet" for value in gates.values()):
        raise ValueError("PIT v6 feature review successor gates differ")
    _require_exact(payload["preserved_authorities"], EXPECTED_AUTHORITIES, "authorities")
    _require_exact(payload["verification"], EXPECTED_VERIFICATION, "verification")
    return {
        "valid": True,
        "verdict": "v6_rejected_as_results_blind_feature_foundation",
        "P0_findings": 2,
        "P1_findings": 7,
        "P2_findings": 2,
        "successor_gates_unmet": 10,
        "predictor_value_access_authorized": False,
        "allocation_authorized": False,
        "trades_authorized": False,
    }


def load_and_validate_pit_v6_feature_review(path: Path = DEFAULT_PATH) -> dict[str, Any]:
    return validate_pit_v6_feature_review(json.loads(path.read_text(encoding="utf-8")))

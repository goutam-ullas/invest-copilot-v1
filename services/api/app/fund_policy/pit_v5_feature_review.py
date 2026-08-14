"""Strict validator for the additive independent PIT v5 feature-contract review."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / "docs/fund/stage3-pit-v5-feature-contract-independent-review-2026-08-07.json"
CANONICAL_SHA256 = "9f34e2b56ad47aea091630e49e8ae9c3b0e073f3083b702fa02898c926516407"

EXPECTED_IDENTITY = {
    "schema_version": "1.0",
    "artifact": "stage3_pit_v5_feature_contract_independent_review",
    "review_version": "stage3-pit-v5-feature-contract-review:v1",
    "as_of_date": "2026-08-07",
    "owner_profile_id": "pilot_project_owner_personal_fund",
    "reviewer": "independent_codex_adversarial_reviewer",
    "status": "independent_review_complete_v5_rejected_as_foundation_contract_remediation_required",
    "purpose": "record_an_additive_results_blind_adversarial_review_of_the_PIT_v5_feature_contract_without_mutating_v5_or_opening_any_value_or_investment_authority",
    "additive_review_only": True,
}

EXPECTED_BINDINGS = {
    "pit_v5_contract": {"path": "docs/fund/stage3-pit-v5-forecast-origin-feature-contract-2026-08-07.json", "sha256": "94a97f15c009ff46cab19fbe421836d6dd38ae76e33d4d07a839e96f87adb81a", "role": "reviewed_results_blind_candidate_unchanged"},
    "pit_v5_constructor_validator": {"path": "services/api/app/fund_policy/pit_v5_feature_contract.py", "sha256": "9fba3bb334df194c79a587b2b712205165857082d6961b7385c34d0952657416", "role": "reviewed_constructor_and_contract_validator_unchanged"},
    "pit_v5_tests": {"path": "services/api/tests/test_pit_v5_feature_contract.py", "sha256": "bce68809479188951fa2755618dfa8cfd9a06697a71770d2c861117a8b61eeec", "role": "reviewed_existing_mutation_and_formula_tests_unchanged"},
    "successor_factor_binding_v3": {"path": "services/api/config/fund_factor_bindings/pilot_project_owner_personal_fund-successor-v3.json", "sha256": "ab1c46afea5ed2be5b4aa3db8e30e7264fe7509d07a2bc734c8e60d1f03db640", "role": "reviewed_factor_identity_transformation_and_closed_authority_predecessor"},
    "vintage_foundation_status": {"path": "docs/fund/stage3-pit-vintage-foundation-status-2026-08-06.json", "sha256": "207b0fbd84a9190fa9cfbac717a18aa2dd7daedd496d5ee20ae5c10832dea34c", "role": "reviewed_current_sealed_manifest_status"},
    "vintage_foundation_prior_review": {"path": "docs/fund/stage3-pit-vintage-foundation-independent-review-2026-08-06.json", "sha256": "7265f88029aa16122c7cee594eb8d2f3b54694989f7c1dd4b08e4e3fc11f3a8f", "role": "reviewed_prior_review_and_detected_stale_internal_bindings"},
    "fred_alfred_ingestion_inventory": {"path": "docs/fund/fred-alfred-vintage-ingestion-2026-08-04.json", "sha256": "23a3b558004f8bcbe1ee56ad75f4636fd96b695514d1d2aae1be119166455cdd", "role": "reviewed_metadata_only_revision_and_coverage_counts_no_values"},
    "macro_vintage_manifest": {"path": "services/api/app/fund_policy/macro_vintage_manifest.py", "sha256": "c0fc4f737e2660b9b097db0f5e249b3f3a52c2e4e1995111abb11c2c3d28bb5f", "role": "reviewed_canonical_row_type_and_lineage_semantics"},
    "fred_vintage_ingestion": {"path": "services/api/app/fund_policy/fred_vintages.py", "sha256": "3c9231d26a0687e336faf745cd6c642713aa5740cd7cf9e8accebe2dbed4eebc", "role": "reviewed_revision_ingestion_and_date_only_availability_semantics"},
}

EXPECTED_BOUNDARY = {
    "source_scope": "bound_contract_code_tests_and_metadata_artifacts_plus_synthetic_in_memory_attacks_only",
    "predictor_values_accessed": False,
    "outcome_values_accessed": False,
    "database_rows_accessed": False,
    "provider_series_values_fetched": False,
    "provider_value_endpoints_queried": False,
    "quarantined_results_accessed": False,
    "calibration_run": False,
    "backtest_run": False,
    "allocation_run": False,
    "reviewed_files_edited": False,
    "synthetic_in_memory_attacks_run": True,
    "metadata_only_counts_and_hashes_read": True,
}

EXPECTED_VERDICT = {
    "v5_may_remain_as_withheld_results_blind_scaffold": True,
    "v5_accepted_as_foundation_contract": False,
    "v5_feature_contract_accepted": False,
    "v5_source_adapter_accepted": False,
    "v5_predictor_value_access_accepted": False,
    "v5_model_or_calibration_use_accepted": False,
    "required_disposition": "build_a_new_results_blind_successor_with_a_sealed_lineage_adapter_and_close_every_finding_then_obtain_new_independent_review_before_acceptance_or_value_access",
}

EXPECTED_FINDING_IDS = {
    "P0": ["P0_numeric_representation_incompatibility", "P0_missing_sealed_lineage_adapter"],
    "P1": ["P1_stale_independent_review_binding", "P1_duplicate_conflict_order_dependence", "P1_nonfinite_computed_output", "P1_revision_completeness_not_demonstrated", "P1_schema_and_label_prohibition_not_enforced"],
    "P2": ["P2_future_metadata_mutation_breaks_invariance", "P2_impossible_temporal_rows_not_rejected", "P2_availability_precision_overstated"],
}

EXPECTED_FINDING_HASHES = {
    "P0_numeric_representation_incompatibility": "c682d2c3dddf49dbb3567ffc1be3bbc598e7afba49cd735077ef90d9a8a46283",
    "P0_missing_sealed_lineage_adapter": "4d863968e62bf26c3449fe00d421b88fc9d5bcbcc1abe5e545951c43e6e9a060",
    "P1_stale_independent_review_binding": "058fea3d4b62b0d8ccaf316f5ed4170fefd7455cb6c4553ad83fdf3db49cc2b4",
    "P1_duplicate_conflict_order_dependence": "7c6fd28eda4208ae453726c0fae05721e9c6beca773b219985f171c169527140",
    "P1_nonfinite_computed_output": "cac13fca094f973eb898bef2f1ab20067f8cd1196e6b10a0f7e3301c4f5e53b4",
    "P1_revision_completeness_not_demonstrated": "9792097139af2ce8bdcf5051fd37728065e79989f62133087cb3f5a3371eee75",
    "P1_schema_and_label_prohibition_not_enforced": "1c3352f1a7452a800e76b7e0a19e845a0d0aa04187dac0aa55d7bc2da163ba30",
    "P2_future_metadata_mutation_breaks_invariance": "38c5593ec527201c021da10f91b5c70b94441b36cbb8e1175722bb009a89e7fb",
    "P2_impossible_temporal_rows_not_rejected": "fc83ffc1b98f43968d32d39f6c91ed26f03da498f3ebcdaa7a8615b3e1b404c0",
    "P2_availability_precision_overstated": "8546c5ec8d47ffc42bd4d6e1b47168b64a3b5970e7649b6c8184b50d43004f37",
}

REQUIRED_GATES = {
    "canonical_numeric_adapter_and_type_contract",
    "sealed_manifest_lineage_adapter",
    "current_bundle_independent_review",
    "duplicate_conflict_fail_closed_policy",
    "post_formula_finiteness_and_range_controls",
    "series_period_revision_completeness_gate",
    "exact_input_schema_and_label_exclusion",
    "future_metadata_invariance_contract",
    "source_specific_temporal_invariants",
    "availability_granularity_and_cutoff_contract",
}

EXPECTED_AUTHORITIES = {
    "v5_mutation_authorized_by_this_review": False,
    "foundation_contract_acceptance_authorized": False,
    "feature_contract_acceptance_authorized": False,
    "source_adapter_acceptance_authorized": False,
    "source_value_fetch_authorized": False,
    "predictor_value_access_authorized": False,
    "outcome_value_access_authorized": False,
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
    "focused_tests_passed": 79,
    "focused_tests_skipped": 1,
    "synthetic_attacks_used_only_in_memory_data": True,
    "review_created_without_altering_v5": True,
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
        raise ValueError(f"PIT v5 feature review {label} differs")


def _validate_bindings(bindings: Any, repo_root: Path) -> None:
    _require_exact(bindings, EXPECTED_BINDINGS, "bindings")
    resolved_root = repo_root.resolve()
    for binding in bindings.values():
        relative = Path(binding["path"])
        path = repo_root / relative
        if (
            relative.is_absolute()
            or ".." in relative.parts
            or path.is_symlink()
            or resolved_root not in path.resolve().parents
            or not path.is_file()
            or hashlib.sha256(path.read_bytes()).hexdigest() != binding["sha256"]
        ):
            raise ValueError("PIT v5 feature review binding is missing or changed")


def _validate_findings(findings: Any) -> None:
    if not isinstance(findings, Mapping) or set(findings) != set(EXPECTED_FINDING_IDS):
        raise ValueError("PIT v5 feature review findings differ")
    required_fields = {"finding_id", "severity", "finding", "evidence", "required_remediation"}
    for severity, expected_ids in EXPECTED_FINDING_IDS.items():
        entries = findings[severity]
        if not isinstance(entries, list) or [item.get("finding_id") for item in entries] != expected_ids:
            raise ValueError(f"PIT v5 feature review {severity} finding registry differs")
        for item in entries:
            if set(item) != required_fields or item.get("severity") != severity:
                raise ValueError(f"PIT v5 feature review {severity} finding semantics differ")
            if canonical_hash(item) != EXPECTED_FINDING_HASHES[item["finding_id"]]:
                raise ValueError(f"PIT v5 feature review {severity} finding content differs")


def validate_pit_v5_feature_review(payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT) -> dict[str, Any]:
    fields = {"schema_version", "artifact", "review_version", "as_of_date", "owner_profile_id", "reviewer", "status", "purpose", "additive_review_only", "bindings", "review_boundary", "verdict", "findings", "required_remediation_gates", "preserved_authorities", "verification"}
    if not isinstance(payload, Mapping) or set(payload) != fields:
        raise ValueError("PIT v5 feature review top-level fields differ")
    if canonical_hash(payload) != CANONICAL_SHA256:
        raise ValueError("PIT v5 feature review differs from canonical content")
    identity = {key: payload[key] for key in EXPECTED_IDENTITY}
    _require_exact(identity, EXPECTED_IDENTITY, "identity")
    _validate_bindings(payload["bindings"], repo_root)
    _require_exact(payload["review_boundary"], EXPECTED_BOUNDARY, "review boundary")
    _require_exact(payload["verdict"], EXPECTED_VERDICT, "rejection verdict")
    _validate_findings(payload["findings"])
    gates = payload["required_remediation_gates"]
    if not isinstance(gates, Mapping) or set(gates) != REQUIRED_GATES or any(value != "required_unmet" for value in gates.values()):
        raise ValueError("PIT v5 feature review remediation gates differ")
    _require_exact(payload["preserved_authorities"], EXPECTED_AUTHORITIES, "authorities")
    _require_exact(payload["verification"], EXPECTED_VERIFICATION, "verification")
    return {
        "valid": True,
        "verdict": "v5_rejected_as_foundation_contract",
        "P0_findings": 2,
        "P1_findings": 5,
        "P2_findings": 3,
        "remediation_gates_unmet": 10,
        "predictor_value_access_authorized": False,
        "allocation_authorized": False,
        "trades_authorized": False,
    }


def load_and_validate_pit_v5_feature_review(path: Path = DEFAULT_PATH) -> dict[str, Any]:
    return validate_pit_v5_feature_review(json.loads(path.read_text(encoding="utf-8")))

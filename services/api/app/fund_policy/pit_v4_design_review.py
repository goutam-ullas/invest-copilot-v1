"""Fail-closed validator for the additive independent PIT v4 design review."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / "docs/fund/stage3-pit-v4-continuous-forecast-independent-review-2026-08-07.json"
CANONICAL_SHA256 = "3fa98ebcdb120c0c3957ec0ddf9c90692d1b811c576e2cb326b12823d888c6ba"

EXPECTED_BINDINGS = {
    "pit_v4_design_candidate": ("docs/fund/stage3-pit-v4-continuous-forecast-design-2026-08-07.json", "78451fed8b5296eb63faaace792234b0ef93d99ab9ab0c59d5f63ec603f9e3aa", "reviewed_candidate_unchanged"),
    "v3_power_correction": ("docs/fund/stage3-pit-v3-power-feasibility-independent-review-2026-08-07.json", "67d6e20bbe7e0a7db8ddfde10c3a0c4ce9ee99cb1f9024214208f8de09f44ce0", "prior_rejection_and_v4_minimum_requirements"),
    "v3_specification": ("docs/fund/stage3-pit-calibration-methodology-prereg-v3-2026-08-06.json", "f07cd96ad9f7cfeafd5a66c73e145137a32f2e9cf0e2a2b0214849f07ec76bc8", "superseded_specification_audit_input"),
    "successor_factor_binding": ("services/api/config/fund_factor_bindings/pilot_project_owner_personal_fund-successor-v3.json", "ab1c46afea5ed2be5b4aa3db8e30e7264fe7509d07a2bc734c8e60d1f03db640", "reviewed_predictor_operator_and_known_by_contract"),
    "walk_forward_design": ("docs/fund/stage3-pit-walk-forward-oos-design-2026-08-06.json", "9b9bd02235e8b3b8a520da466a485bf45cb7942d967edb32fd74b735ec643af4", "reviewed_temporal_validation_predecessor"),
    "outcome_methodology": ("docs/fund/stage3-outcome-reconciliation-methodology-2026-08-06.json", "d359d731b2feef0c5e227fde55da291eab6b47c6f0f945aaf7c8d918f5bae0ea", "reviewed_six_sleeve_outcome_contract"),
    "FX_policy_proposal": ("docs/fund/stage3-outcome-FX-policy-proposal-2026-08-06.json", "baeee2a212ddb12effd749e80d8a3d0a7b3222bd99b4c962c4f0c4ab90c710a5", "reviewed_pending_currency_translation_policy"),
    "outcome_source_manifest": ("docs/fund/stage3-existing-outcome-source-manifest-2026-08-06.json", "18ea77633ddff8d2a6f8e0ea42ed0b4401900e8632b18b26c916ca6a141e55e9", "metadata_only_sample_ceiling_and_prior_processing_disclosure"),
    "cross_country_coverage_matrix": ("docs/fund/stage3-cross-country-history-coverage-matrix-2026-08-07.json", "9766e0058b19abaa6cbd0a28e4ff55fc6ab9afd005d6b12ca08662cbbd05e6ea", "metadata_only_external_robustness_input"),
}

REQUIRED_GATES = {
    "forecast_origin_feature_contract",
    "future_information_mutation_golden_tests",
    "metadata_only_eligibility_calendar",
    "minimum_outer_fold_and_partial_block_rule",
    "exact_nested_walk_forward_refit_purge_embargo_and_holdout_schedule",
    "small_sample_HAC_size_calibration_and_lag_rule",
    "null_centered_studentized_bootstrap_and_block_rule",
    "joint_false_positive_and_power_simulation",
    "minimum_effective_sample_and_power_gate",
    "economically_minimum_worthwhile_effect_after_cost_tax_and_turnover",
    "exact_six_output_objective_regularization_and_variance_scale_floor",
    "simultaneous_six_sleeve_harm_budgets",
    "primary_sensitivity_harm_and_diagnostic_multiplicity_registry",
    "exact_12_month_outcome_compounding_and_complete_case_rule",
    "accepted_FX_and_exact_outcome_lineage",
    "product_selection_survivorship_and_benchmark_role_control",
    "cross_country_country_universe_series_manifest_dependence_and_transferability_preregistration",
    "conforming_implementation_with_complete_semantic_validator_and_mutation_tests",
    "new_independent_statistical_and_code_review",
    "owner_acceptance_after_all_results_blind_gates",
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


def _validate_bindings(bindings: Any, repo_root: Path) -> None:
    if not isinstance(bindings, Mapping) or set(bindings) != set(EXPECTED_BINDINGS):
        raise ValueError("PIT v4 review binding registry differs")
    for key, (expected_path, expected_sha, expected_role) in EXPECTED_BINDINGS.items():
        binding = bindings[key]
        expected = {"path": expected_path, "sha256": expected_sha, "role": expected_role}
        if not _strict_equal(binding, expected):
            raise ValueError("PIT v4 review binding identity differs")
        relative = Path(expected_path)
        path = repo_root / relative
        resolved_root = repo_root.resolve()
        resolved_path = path.resolve()
        if (
            relative.is_absolute()
            or ".." in relative.parts
            or path.is_symlink()
            or resolved_root not in resolved_path.parents
            or not path.is_file()
            or hashlib.sha256(path.read_bytes()).hexdigest() != expected_sha
        ):
            raise ValueError("PIT v4 review binding is missing or changed")


def validate_pit_v4_design_review(payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT) -> dict[str, Any]:
    expected_fields = {
        "schema_version", "artifact", "as_of_date", "owner_profile_id", "reviewer", "status", "purpose",
        "additive_review_only", "bindings", "review_boundary", "verdict", "P0_findings", "sample_feasibility",
        "required_remediation_gates", "additional_findings", "preserved_authority",
    }
    if not isinstance(payload, Mapping) or set(payload) != expected_fields:
        raise ValueError("PIT v4 review fields differ")
    if canonical_hash(payload) != CANONICAL_SHA256:
        raise ValueError("PIT v4 review differs from canonical content")

    identity = {key: payload[key] for key in ("schema_version", "artifact", "as_of_date", "owner_profile_id", "reviewer", "status", "additive_review_only")}
    expected_identity = {
        "schema_version": "1.0",
        "artifact": "stage3_pit_v4_continuous_forecast_independent_review",
        "as_of_date": "2026-08-07",
        "owner_profile_id": "pilot_project_owner_personal_fund",
        "reviewer": "independent_codex_statistical_reviewer",
        "status": "independent_review_complete_executable_preregistration_rejected_remediation_required",
        "additive_review_only": True,
    }
    if not _strict_equal(identity, expected_identity):
        raise ValueError("PIT v4 review identity differs")
    _validate_bindings(payload["bindings"], repo_root)

    boundary = payload["review_boundary"]
    forbidden_access = (
        "outcome_observation_values_accessed", "returns_or_scenario_results_accessed", "database_rows_read",
        "quarantined_result_package_accessed", "provider_series_values_fetched", "provider_value_endpoints_queried",
        "calibration_or_empirical_backtest_run",
    )
    if any(boundary.get(key) is not False for key in forbidden_access):
        raise ValueError("PIT v4 review no-outcome-access attestation differs")
    if boundary.get("metadata_only_sample_arithmetic_performed") is not True or boundary.get("prior_machine_processing_disclosed_by_bound_manifest") is not True:
        raise ValueError("PIT v4 review boundary disclosure differs")

    verdict = payload["verdict"]
    expected_verdict = {
        "design_candidate_may_remain_as_results_blind_scaffold": True,
        "executable_preregistration_accepted": False,
        "outcome_access_accepted": False,
        "calibration_accepted": False,
        "statistical_admission_accepted": False,
        "required_disposition": "remediate_and_obtain_new_independent_review_before_owner_acceptance_or_any_outcome_access",
    }
    if not _strict_equal(verdict, expected_verdict):
        raise ValueError("PIT v4 review rejection verdict differs")

    p0 = payload["P0_findings"]
    expected_ids = ["P0_forecast_feature_lookahead_risk", "P0_current_six_sleeve_sample_infeasible"]
    if not isinstance(p0, list) or [finding.get("finding_id") for finding in p0] != expected_ids or any(finding.get("severity") != "P0" for finding in p0):
        raise ValueError("PIT v4 review P0 findings differ")
    if "t_plus_h" not in p0[0].get("finding", "") or "future" not in p0[0].get("required_remediation", ""):
        raise ValueError("PIT v4 review lookahead finding differs")

    expected_sample = {
        "earliest_binding_sleeve": "global_equity", "earliest_binding_date": "2011-05-16",
        "latest_eligible_month_end": "2026-07-31", "maximum_monthly_anchors_before_missingness": 183,
        "maximum_12_month_forecast_origins_before_missingness": 171,
        "origins_after_120_initial_training_and_24_final_holdout": 27,
        "maximum_complete_12_month_development_outer_blocks": 2, "prior_minimum_evaluable_outer_folds": 3,
        "predictor_lag_missingness_and_purge_can_only_reduce_counts": True, "current_design_sample_gate_passed": False,
    }
    if not _strict_equal(payload["sample_feasibility"], expected_sample):
        raise ValueError("PIT v4 review sample infeasibility differs")

    gates = payload["required_remediation_gates"]
    if not isinstance(gates, Mapping) or set(gates) != REQUIRED_GATES or any(value != "required_unmet" for value in gates.values()):
        raise ValueError("PIT v4 review remediation gates differ")

    authority = payload["preserved_authority"]
    expected_authority = {
        "candidate_mutation_authorized": False, "executable_preregistration_authorized": False,
        "source_value_fetch_authorized": False, "outcome_value_access_authorized": False,
        "calibration_authorized": False, "final_holdout_access_authorized": False,
        "factor_or_model_admission_authorized": False, "regime_timing_deployable_weight": 0.0,
        "allocation_authorized": False, "capital_deployment_authorized": False,
        "orders_authorized": False, "trades_authorized": False,
    }
    if not _strict_equal(authority, expected_authority):
        raise ValueError("PIT v4 review authority differs")
    return {
        "valid": True,
        "verdict": "executable_preregistration_rejected",
        "P0_findings": 2,
        "remediation_gates_unmet": len(REQUIRED_GATES),
        "outcome_access_authorized": False,
        "regime_timing_weight": 0.0,
        "trades_authorized": False,
    }


def load_and_validate_pit_v4_design_review(path: Path = DEFAULT_PATH) -> dict[str, Any]:
    return validate_pit_v4_design_review(json.loads(path.read_text(encoding="utf-8")))

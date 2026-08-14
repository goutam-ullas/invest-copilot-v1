"""Strict validator for the additive proxy-extension requirements review."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping

from app.fund_policy import calendar_fold_contract_v4 as folds


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / (
    "docs/fund/stage3-stage4-proxy-extension-requirements-independent-review-2026-08-07.json"
)
CANONICAL_SHA256 = "b09f042fa0777734c005e824019e8acb3d334593dffb1d5fb30d731ab7c92b90"

EXPECTED_IDENTITY = {
    "schema_version": "1.0",
    "artifact": "stage3_stage4_proxy_extension_requirements_independent_review",
    "as_of_date": "2026-08-07",
    "owner_profile_id": "pilot_project_owner_personal_fund",
    "reviewer": "independent_codex_proxy_extension_requirements_reviewer",
    "status": "independent_review_complete_proxy_requirements_rejected_as_accepted_metadata_RFI_foundation",
    "purpose": "Record an additive results-blind adversarial review of the proxy-extension requirements package and correct its strategic history interpretation without authorizing data access or procurement.",
    "additive_review_only": True,
}

EXPECTED_BINDINGS = {
    "proxy_requirements_json": ("docs/fund/stage3-stage4-proxy-extension-requirements-2026-08-07.json", "b91f9c4398300cfab178bc91b54340e9f176514bb163ac8ae1ec4577d7398bc1", "reviewed_proxy_requirements_candidate_json_exact_bytes"),
    "proxy_requirements_validator": ("services/api/app/fund_policy/proxy_extension_requirements.py", "a55846735b668e596c1c2b98fd9be978d3dc7437f513ee34cdca1ac4784e22c8", "reviewed_proxy_requirements_candidate_validator_exact_bytes"),
    "proxy_requirements_tests": ("services/api/tests/test_proxy_extension_requirements.py", "eccc002bfc249af7f09f0a7e1c9add14441d18acb1b13975119ce48e435d11b0", "reviewed_proxy_requirements_candidate_tests_exact_bytes"),
    "strategic_v3_json": ("docs/fund/stage4-strategic-allocation-tournament-prereg-v3-2026-08-07.json", "5b7a3107ef860d66fad6bffdca46462e1a108d0d3c938ee5ae687551190c1a92", "current_strategic_v3_preregistration_exact_bytes"),
    "strategic_v3_validator": ("services/api/app/fund_policy/strategic_tournament_v3.py", "2436c7031fa916a3951b89473f0364a8ace41c497b39bcc81e639e75a0a18db2", "current_strategic_v3_validator_exact_bytes"),
    "strategic_v3_tests": ("services/api/tests/test_strategic_tournament_v3.py", "416880812064b7784f266abc4e3077d878c8b698b062649abfe380e2fe983146", "current_strategic_v3_tests_exact_bytes"),
    "accepted_fold_v4_json": ("docs/fund/stage3-stage4-calendar-fold-contract-v4-2026-08-07.json", "3ca7c93b016470ca47799e8728570ee1cb494fd7869e79e1547856692fa4bf5b", "accepted_date_only_fold_arithmetic_exact_bytes"),
    "accepted_fold_v4_review": ("docs/fund/stage3-stage4-calendar-fold-contract-v4-independent-review-2026-08-07.json", "f5f0bb67fb30c8ed88478ff0db1fb7a9916b9408d6580db6939250d776727f54", "independent_date_only_fold_acceptance_exact_bytes"),
}

EXPECTED_BOUNDARY = {
    "source_scope": "bound_JSON_validator_tests_and_synthetic_date_only_fold_arithmetic",
    "web_accessed": False,
    "provider_endpoints_accessed": False,
    "observation_or_return_values_accessed": False,
    "database_rows_accessed": False,
    "account_or_holdings_values_accessed": False,
    "quarantined_results_accessed": False,
    "empirical_backtest_or_calibration_run": False,
    "reviewed_package_files_edited": False,
    "intentional_in_memory_canonical_rebind_attacks_performed": True,
}

EXPECTED_VERDICT = {
    "accepted_as_metadata_only_RFI_requirements_foundation": False,
    "retained_as_fail_closed_draft": True,
    "strategic_proxy_extension_required_for_current_v3_calendar_feasibility": False,
    "PIT_proxy_extension_or_redesign_still_required": True,
    "provider_contact_or_procurement_accepted": False,
    "value_access_or_proxy_research_accepted": False,
    "disposition": "reject_acceptance_require_semantically_strict_successor_bound_to_current_strategic_v3",
}

EXPECTED_ARITHMETIC = {
    "exact_product_history": {"full_common_month_ceiling_before_exclusions": 182, "actual_eligible_common_months_proven": False},
    "current_strategic_v3": {"maximum_lookback_months": 60, "minimum_full_common_months_for_five_date_only_outer_folds": 172, "complete_outer_folds_at_N_182": 5, "additional_months_required_for_calendar_feasibility_at_N_182": 0, "date_only_calendar_feasible_at_N_182": True, "actual_date_eligibility_proven": False},
    "older_strategic_design": {"maximum_lookback_months": 84, "minimum_full_common_months_for_five_date_only_outer_folds": 208, "additional_months_relative_to_N_182": 26, "status": "optional_older_design_or_longer_history_robustness_target_not_current_v3_minimum"},
    "PIT_design": {"minimum_eligible_full_common_months_for_three_strictly_isolated_folds": 213, "additional_eligible_months_relative_to_N_182_ceiling": 31, "target_interpretation": "eligible_after_alignment_missingness_FX_publication_staleness_and_all_other_exclusions", "complete_folds_at_N_182": 0, "calendar_feasible_at_N_182": False},
}

EXPECTED_FINDINGS = {
    "strategic_requirement_is_stale": ("P1", "Separate current strategic v3 calendar feasibility from an optional older-design or longer-history robustness target and bind the exact current v3 package."),
    "semantic_RFI_validation_is_incomplete": ("P1", "Freeze exact schemas and exact semantic values for every authority-relevant requirement and add one rebind mutation test per requirement."),
    "PIT_shortfall_must_be_eligible_after_exclusions": ("P1", "Freeze the common-calendar eligibility algorithm, required earliest month, exclusion ledger, and residual shortfall recomputation before provider contact."),
    "overlap_and_transferability_are_not_executable": ("P1", "Preregister overlap power or equivalence logic, confirmation separation, economic thresholds, uncertainty, multiplicity, and fail-closed proxy-chain admission rules before values."),
    "sleeve_requirements_need_procurement_precision": ("P2", "Add exact metadata fields and admissibility states for every sleeve and product bridge."),
    "independent_regime_warning_is_sound": ("P2", "Retain separate episode, dependence, and effective-cluster analysis for any future PIT power claim."),
    "candidate_package_is_not_sufficient_for_procurement": ("P2", "Independently review and accept a corrected successor before metadata outreach, samples, trials, purchase, or value access."),
}

EXPECTED_ACCEPTED = {
    "six_current_strategic_sleeves_present": True,
    "managed_futures_excluded_from_current_strategic_v3": True,
    "older_proxy_then_exact_product_direction_is_results_blind": True,
    "level_splicing_prohibited": True,
    "backfill_interpolation_prohibited": True,
    "survivorship_corporate_action_FX_duration_and_fee_topics_present": True,
    "calendar_extension_does_not_imply_independent_regimes": True,
    "all_candidate_operational_gates_are_closed": True,
}

EXPECTED_SUCCESSOR = [
    "bind_exact_current_strategic_v3_JSON_validator_and_tests",
    "label_N172_as_current_v3_date_only_five_fold_minimum_and_N182_as_current_feasible_ceiling",
    "label_N208_and_26_months_as_optional_older_design_or_longer_history_robustness_only",
    "define_PIT_N213_as_eligible_common_months_after_all_exclusions_and_recompute_the_residual_shortfall",
    "freeze_exact_RFI_fields_sleeve_metadata_semantics_and_license_states",
    "preregister_overlap_equivalence_transferability_uncertainty_and_acceptance_rules",
    "retain_separate_independent_episode_and_dependence_analysis",
    "complete_independent_review_before_provider_contact_procurement_or_value_access",
]

EXPECTED_AUTHORITY = {
    "owner_acceptance_authorized": False,
    "metadata_reconciliation_authorized": False,
    "RFI_drafting_authorized": False,
    "provider_contact_authorized": False,
    "trial_or_sample_values_authorized": False,
    "procurement_authorized": False,
    "series_or_provider_value_access_authorized": False,
    "proxy_splice_authorized": False,
    "proxy_extension_research_authorized": False,
    "calibration_authorized": False,
    "development_tournament_authorized": False,
    "holdout_access_authorized": False,
    "winner_selection_authorized": False,
    "allocation_authorized": False,
    "capital_deployment_authorized": False,
    "orders_authorized": False,
    "trades_authorized": False,
}


def canonical_hash(payload: Any) -> str:
    encoded = json.dumps(payload, allow_nan=False, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("ascii")
    return hashlib.sha256(encoded).hexdigest()


def _strict_equal(actual: Any, expected: Any) -> bool:
    if type(actual) is not type(expected):
        return False
    if isinstance(expected, dict):
        return set(actual) == set(expected) and all(_strict_equal(actual[key], value) for key, value in expected.items())
    if isinstance(expected, list):
        return len(actual) == len(expected) and all(_strict_equal(left, right) for left, right in zip(actual, expected))
    return actual == expected


def _require(actual: Any, expected: Any, label: str) -> None:
    if not _strict_equal(actual, expected):
        raise ValueError(f"proxy requirements review {label} differs")


def _validate_bindings(bindings: Any, repo_root: Path) -> None:
    expected = {name: {"path": path, "sha256": sha, "role": role} for name, (path, sha, role) in EXPECTED_BINDINGS.items()}
    _require(bindings, expected, "bindings")
    root = repo_root.resolve()
    for path_text, sha, _ in EXPECTED_BINDINGS.values():
        relative = Path(path_text)
        path = repo_root / relative
        if relative.is_absolute() or ".." in relative.parts or path.is_symlink() or root not in path.resolve().parents or not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != sha:
            raise ValueError("proxy requirements review bound file is missing or changed")


def _strategic_kwargs(lookback: int, inner_validation: int) -> dict[str, int]:
    return {
        "effective_lookback": lookback,
        "inner_folds": 2,
        "inner_validation": inner_validation,
        "outer_validation": 12,
        "outer_step": 12,
        "holdout_return_months": 36,
        "inner_label_overlap_purge": 1,
        "inner_publication_gap": 1,
        "outer_label_overlap_purge": 1,
        "outer_publication_gap": 1,
        "pre_holdout_seal": 0,
    }


def _validate_arithmetic() -> None:
    current = _strategic_kwargs(60, 6)
    older = _strategic_kwargs(84, 12)
    pit = {"horizon": 12, "minimum_mature_labels": 120, "validation_origins": 12, "step_origins": 12, "holdout_quantity": 24, "holdout_unit": "forecast_origins", "label_overlap_purge": 0, "publication_gap": 0, "pre_holdout_seal": 0}
    if (
        folds.strategic_minimum_n(outer_folds=5, **current) != 172
        or folds.strategic_fold_count(n_returns=182, **current) != 5
        or folds.strategic_minimum_n(outer_folds=5, **older) != 208
        or folds.strategic_fold_count(n_returns=182, **older) != 2
        or folds.pit_minimum_n(folds=3, **pit) != 213
        or folds.pit_fold_count(n_returns=182, **pit) != 0
        or 208 - 182 != 26
        or 213 - 182 != 31
    ):
        raise ValueError("proxy requirements review executable arithmetic differs")


def _validate_findings(actual: Any) -> None:
    if not isinstance(actual, Mapping) or set(actual) != set(EXPECTED_FINDINGS):
        raise ValueError("proxy requirements review findings differ")
    for name, (severity, correction) in EXPECTED_FINDINGS.items():
        row = actual[name]
        if not isinstance(row, Mapping) or set(row) != {"severity", "finding", "required_correction"}:
            raise ValueError("proxy requirements review finding schema differs")
        if row["severity"] != severity or not isinstance(row["finding"], str) or not row["finding"] or row["required_correction"] != correction:
            raise ValueError("proxy requirements review finding semantics differ")


def validate_proxy_extension_requirements_review(payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT) -> dict[str, Any]:
    expected_top = set(EXPECTED_IDENTITY) | {"bindings", "review_boundary", "severity_counts", "verdict", "arithmetic_disposition", "findings", "accepted_components", "successor_requirements", "authority"}
    if not isinstance(payload, Mapping) or set(payload) != expected_top:
        raise ValueError("proxy requirements review fields differ")
    if canonical_hash(payload) != CANONICAL_SHA256:
        raise ValueError("proxy requirements review canonical content differs")
    _require({key: payload[key] for key in EXPECTED_IDENTITY}, EXPECTED_IDENTITY, "identity")
    _validate_bindings(payload["bindings"], repo_root)
    _require(payload["review_boundary"], EXPECTED_BOUNDARY, "no-access boundary")
    _require(payload["severity_counts"], {"P0": 0, "P1": 4, "P2": 3, "P3": 0}, "severity counts")
    _require(payload["verdict"], EXPECTED_VERDICT, "verdict")
    _require(payload["arithmetic_disposition"], EXPECTED_ARITHMETIC, "arithmetic disposition")
    _validate_findings(payload["findings"])
    _require(payload["accepted_components"], EXPECTED_ACCEPTED, "accepted components")
    _require(payload["successor_requirements"], EXPECTED_SUCCESSOR, "successor requirements")
    _require(payload["authority"], EXPECTED_AUTHORITY, "authority")
    _validate_arithmetic()
    return {"valid": True, "verdict": "rejected", "strategic_v3_minimum": 172, "strategic_v3_folds_at_182": 5, "older_design_robustness_target": 208, "older_design_additional_months": 26, "PIT_eligible_target": 213, "PIT_additional_months_from_ceiling": 31, "all_gates_closed": True}


def load_and_validate_proxy_extension_requirements_review(path: Path = DEFAULT_PATH) -> dict[str, Any]:
    return validate_proxy_extension_requirements_review(json.loads(path.read_text(encoding="utf-8")))


__all__ = ["CANONICAL_SHA256", "DEFAULT_PATH", "REPO_ROOT", "canonical_hash", "load_and_validate_proxy_extension_requirements_review", "validate_proxy_extension_requirements_review"]

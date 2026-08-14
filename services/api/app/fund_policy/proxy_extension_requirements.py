"""Results-blind metadata requirements for exact-product proxy extension."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / "docs/fund/stage3-stage4-proxy-extension-requirements-2026-08-07.json"
CANONICAL_SHA256 = "7d077a3efa80a8f1aedec27b194e43f9a3d075165f7b47c10f21644657721dc8"

EXPECTED_IDENTITY = {
    "schema_version": "1.0",
    "artifact": "stage3_stage4_proxy_extension_requirements",
    "as_of_date": "2026-08-07",
    "owner_profile_id": "pilot_project_owner_personal_fund",
    "status": "results_blind_metadata_only_proxy_extension_requirements_and_withheld_splice_candidate",
    "purpose": "Define the exact-product proxy-extension metadata requirements needed to assess calendar feasibility without accessing series or provider values.",
}
EXPECTED_BINDINGS = {
    "date_only_ceiling": ("7c106a9f050d650c40c10a1d92514beb55ce7ef70c72986563445e9ee768c3cf", "binding_exact_product_metadata_ceiling"),
    "accepted_fold_v4": ("3ca7c93b016470ca47799e8728570ee1cb494fd7869e79e1547856692fa4bf5b", "accepted_date_only_fold_arithmetic_foundation"),
    "accepted_fold_v4_independent_review": ("f5f0bb67fb30c8ed88478ff0db1fb7a9916b9408d6580db6939250d776727f54", "independent_acceptance_limited_to_date_only_fold_foundation"),
    "exact_product_source_manifest": ("18ea77633ddff8d2a6f8e0ea42ed0b4401900e8632b18b26c916ca6a141e55e9", "metadata_only_exact_product_sleeve_identity_and_date_lineage"),
}
EXPECTED_SLEEVES = [
    "cash", "commodities", "global_equity", "gold",
    "inflation_linked_bonds", "nominal_government_bonds",
]
EXPECTED_AUTHORITY = {
    "requirements_contract_complete": True,
    "metadata_reconciliation_authorized": True,
    "RFI_drafting_authorized": True,
    "provider_contact_authorized": False,
    "series_or_provider_value_access_authorized": False,
    "proxy_splice_admitted": False,
    "proxy_extension_research_authorized": False,
    "procurement_authorized": False,
    "calibration_authorized": False,
    "development_tournament_authorized": False,
    "holdout_access_authorized": False,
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


def _exact_keys(value: Any, expected: set[str], label: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping) or set(value) != expected:
        raise ValueError(f"{label} fields differ")
    return value


def _validate_binding(binding: Mapping[str, Any], *, name: str, repo_root: Path) -> None:
    _exact_keys(binding, {"path", "sha256", "role"}, f"{name} binding")
    expected_sha, expected_role = EXPECTED_BINDINGS[name]
    if binding["sha256"] != expected_sha or binding["role"] != expected_role:
        raise ValueError(f"{name} binding semantics differ")
    relative = Path(binding["path"])
    path = repo_root / relative
    if (
        relative.is_absolute()
        or ".." in relative.parts
        or path.is_symlink()
        or repo_root.resolve() not in path.resolve().parents
        or not path.is_file()
        or hashlib.sha256(path.read_bytes()).hexdigest() != expected_sha
    ):
        raise ValueError(f"{name} binding is missing or changed")


def validate_proxy_extension_requirements(
    payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT
) -> dict[str, Any]:
    top = set(EXPECTED_IDENTITY) | {
        "bindings", "results_blind_boundary", "history_requirements",
        "common_proxy_requirements", "sleeve_requirements", "splice_method_candidate",
        "admission_gates", "transferability_contract", "metadata_reconciliation_and_RFI",
        "authority",
    }
    _exact_keys(payload, top, "proxy extension")
    if canonical_hash(payload) != CANONICAL_SHA256:
        raise ValueError("proxy extension canonical content differs")
    for key, expected in EXPECTED_IDENTITY.items():
        if payload[key] != expected:
            raise ValueError("proxy extension identity differs")

    bindings = _exact_keys(payload["bindings"], set(EXPECTED_BINDINGS), "bindings")
    for name, binding in bindings.items():
        _validate_binding(binding, name=name, repo_root=repo_root)

    boundary = _exact_keys(
        payload["results_blind_boundary"],
        {"permitted_inputs", "prohibited_inputs", "series_or_provider_values_accessed",
         "database_value_rows_accessed", "return_values_computed", "procurement_authorized",
         "permitted_work"},
        "results blind boundary",
    )
    if any(boundary[key] is not False for key in (
        "series_or_provider_values_accessed", "database_value_rows_accessed",
        "return_values_computed", "procurement_authorized",
    )):
        raise ValueError("results blind boundary opened")
    if boundary["permitted_work"] != [
        "reconcile_existing_metadata_and_entitlements",
        "prepare_results_blind_request_for_information",
    ]:
        raise ValueError("permitted metadata work differs")
    prohibited = set(boundary["prohibited_inputs"])
    if not {"prices", "NAVs", "returns", "index_levels", "FX_observations", "quarantined_results"} <= prohibited:
        raise ValueError("prohibited value inputs differ")

    history = _exact_keys(
        payload["history_requirements"],
        {"exact_product_full_common_month_ceiling", "ceiling_interpretation",
         "strategic_minimum_full_common_months", "strategic_status",
         "strategic_minimum_additional_full_common_months_before_missingness",
         "PIT_minimum_full_common_months", "PIT_minimum_additional_full_common_months_before_missingness",
         "shortfall_formula", "joint_feasibility_floor_full_common_months",
         "extension_months_are_calendar_support_not_independent_regimes",
         "proxy_extension_can_create_independent_regimes"},
        "history requirements",
    )
    if (
        history["exact_product_full_common_month_ceiling"] != 182
        or history["strategic_minimum_full_common_months"] != 208
        or history["strategic_minimum_additional_full_common_months_before_missingness"] != 26
        or history["PIT_minimum_full_common_months"] != 213
        or history["PIT_minimum_additional_full_common_months_before_missingness"] != 31
        or history["joint_feasibility_floor_full_common_months"] != 213
        or history["strategic_status"] != "provisional_declared_gap_mapping_not_future_design_authority"
        or history["extension_months_are_calendar_support_not_independent_regimes"] is not True
        or history["proxy_extension_can_create_independent_regimes"] is not False
    ):
        raise ValueError("history arithmetic or regime limitation differs")
    if 208 - 182 != 26 or 213 - 182 != 31:
        raise AssertionError("internal history arithmetic differs")

    common = _exact_keys(
        payload["common_proxy_requirements"],
        {"benchmark_identity", "total_return", "currency", "fees", "index_methodology",
         "survivorship", "calendar", "values_permitted_during_this_stage"},
        "common proxy requirements",
    )
    if common["values_permitted_during_this_stage"] is not False:
        raise ValueError("proxy values permitted")
    for required in ("total_return", "currency", "fees", "index_methodology", "survivorship"):
        if not isinstance(common[required], str) or not common[required]:
            raise ValueError("common proxy gate missing")

    sleeves = payload["sleeve_requirements"]
    if not isinstance(sleeves, list) or [row.get("sleeve") for row in sleeves] != EXPECTED_SLEEVES:
        raise ValueError("sleeve requirements differ")
    sleeve_fields = {"sleeve", "proxy_family", "product_bridge", "duration_requirement", "special_requirements"}
    for row in sleeves:
        _exact_keys(row, sleeve_fields, f"{row.get('sleeve')} sleeve")
        if not all(isinstance(row[key], str) and row[key] for key in ("proxy_family", "product_bridge", "duration_requirement")):
            raise ValueError("sleeve proxy identity differs")
        if not isinstance(row["special_requirements"], list) or len(row["special_requirements"]) < 3:
            raise ValueError("sleeve special requirements differ")

    splice = _exact_keys(
        payload["splice_method_candidate"],
        {"status", "direction", "splice_boundary", "return_construction", "overlap_requirement",
         "fee_bridge", "currency_bridge", "methodology_break_rule", "missing_data_rule",
         "candidate_multiplicity_rule", "splice_values_or_parameters_fitted"},
        "splice candidate",
    )
    if (
        splice["status"] != "withheld_metadata_only_candidate_not_accepted_for_value_access_or_research"
        or splice["direction"] != "older_proxy_history_then_exact_product_history"
        or splice["splice_values_or_parameters_fitted"] is not False
        or "without_level_splicing" not in splice["return_construction"]
        or "no_backfill_interpolation" not in splice["missing_data_rule"]
    ):
        raise ValueError("splice candidate semantics differ")
    overlap = _exact_keys(
        splice["overlap_requirement"],
        {"minimum_complete_common_overlap_months", "overlap_must_precede_any_outcome_or_model_access",
         "same_calendar_currency_and_total_return_semantics_required", "overlap_values_authorized_now"},
        "overlap requirement",
    )
    if overlap != {
        "minimum_complete_common_overlap_months": 36,
        "overlap_must_precede_any_outcome_or_model_access": True,
        "same_calendar_currency_and_total_return_semantics_required": True,
        "overlap_values_authorized_now": False,
    }:
        raise ValueError("splice overlap gate differs")

    gates = payload["admission_gates"]
    expected_gate_names = {
        "metadata_identity_complete", "total_return_semantics_equivalent_or_bridge_frozen",
        "currency_and_hedging_bridge_accepted", "duration_or_exposure_comparability_accepted",
        "fee_and_structural_drag_bridge_accepted", "index_methodology_versions_reconciled",
        "survivorship_and_corporate_action_policy_accepted", "minimum_overlap_metadata_feasible",
        "overlap_diagnostics_preregistered", "transferability_test_preregistered",
        "independent_review_accepted", "all_six_sleeves_admitted",
    }
    _exact_keys(gates, expected_gate_names, "admission gates")
    if any(value is not False for value in gates.values()):
        raise ValueError("proxy admission gate opened")

    transfer = _exact_keys(
        payload["transferability_contract"],
        {"required_tests_before_admission", "tests_must_be_preregistered_before_values",
         "minimum_economic_thresholds_frozen", "failure_disposition",
         "calendar_extension_implies_regime_independence", "regime_count_requires_separate_episode_and_dependence_analysis"},
        "transferability contract",
    )
    if (
        len(transfer["required_tests_before_admission"]) != 5
        or transfer["tests_must_be_preregistered_before_values"] is not True
        or transfer["minimum_economic_thresholds_frozen"] is not False
        or transfer["calendar_extension_implies_regime_independence"] is not False
        or transfer["regime_count_requires_separate_episode_and_dependence_analysis"] is not True
        or transfer["failure_disposition"] != "reject_affected_proxy_chain_and_retain_exact_product_only_history"
    ):
        raise ValueError("transferability or regime gate differs")

    rfi = _exact_keys(
        payload["metadata_reconciliation_and_RFI"],
        {"sequence", "RFI_permitted_fields", "provider_contact_authorized",
         "trial_or_sample_values_authorized", "purchase_or_subscription_authorized",
         "procurement_decision_authorized"},
        "metadata reconciliation and RFI",
    )
    if rfi["sequence"][-1] != "independent_review_before_any_provider_contact_or_value_access":
        raise ValueError("RFI sequence differs")
    if any(rfi[key] is not False for key in (
        "provider_contact_authorized", "trial_or_sample_values_authorized",
        "purchase_or_subscription_authorized", "procurement_decision_authorized",
    )):
        raise ValueError("RFI or procurement authority opened")
    if payload["authority"] != EXPECTED_AUTHORITY:
        raise ValueError("proxy extension authority differs")

    return {
        "valid": True,
        "exact_product_ceiling_months": 182,
        "strategic_minimum_months_provisional": 208,
        "strategic_additional_months_before_missingness": 26,
        "PIT_minimum_months": 213,
        "PIT_additional_months_before_missingness": 31,
        "sleeves": 6,
        "splice_status": "withheld_metadata_only",
        "metadata_reconciliation_authorized": True,
        "procurement_authorized": False,
        "value_access_authorized": False,
        "trades_authorized": False,
    }


def load_and_validate_proxy_extension_requirements(path: Path = DEFAULT_PATH) -> dict[str, Any]:
    return validate_proxy_extension_requirements(json.loads(path.read_text(encoding="utf-8")))

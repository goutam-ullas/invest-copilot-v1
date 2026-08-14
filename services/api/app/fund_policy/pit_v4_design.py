"""Fail-closed validator for the results-blind PIT v4 design candidate."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / "docs/fund/stage3-pit-v4-continuous-forecast-design-2026-08-07.json"
CANONICAL_SHA256 = "17849da88eb2809958c760fe321d5fa8923d0a68b0ace5cf34939951a19cf721"
ORDERED_PREDICTORS = ["credit_spreads", "growth", "inflation", "real_yield"]
ORDERED_OUTCOMES = ["broad_commodities", "cash", "global_equity", "gold", "inflation_linked_bonds", "nominal_government_bonds"]


def canonical_hash(payload: Any) -> str:
    return hashlib.sha256(json.dumps(payload, allow_nan=False, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("ascii")).hexdigest()


def _strict_equal(actual: Any, expected: Any) -> bool:
    if type(actual) is not type(expected):
        return False
    if isinstance(expected, dict):
        return set(actual) == set(expected) and all(_strict_equal(actual[key], expected[key]) for key in expected)
    if isinstance(expected, list):
        return len(actual) == len(expected) and all(_strict_equal(left, right) for left, right in zip(actual, expected))
    return actual == expected


def validate_pit_v4_design(payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT) -> dict[str, Any]:
    expected_fields = {"schema_version", "artifact", "methodology_version", "as_of_date", "owner_profile_id", "status", "purpose", "bindings", "results_blind_boundary", "primary_research_question", "walk_forward_contract", "loss_and_inference_candidate", "sleeve_harm_controls", "scenario_diagnostics", "cross_country_external_robustness", "decision_mapping", "completion_sequence", "authority"}
    if not isinstance(payload, Mapping) or set(payload) != expected_fields:
        raise ValueError("PIT v4 design fields differ")
    if canonical_hash(payload) != CANONICAL_SHA256:
        raise ValueError("PIT v4 design differs from frozen candidate content")
    identity = {key: payload[key] for key in ("schema_version", "artifact", "methodology_version", "as_of_date", "owner_profile_id", "status")}
    expected_identity = {"schema_version": "1.0", "artifact": "stage3_pit_v4_continuous_forecast_design", "methodology_version": "stage3-pit-continuous-forecast:v4-design", "as_of_date": "2026-08-07", "owner_profile_id": "pilot_project_owner_personal_fund", "status": "results_blind_design_candidate_withheld_pending_power_simulation_economic_effect_binding_independent_review_and_owner_acceptance"}
    if not _strict_equal(identity, expected_identity):
        raise ValueError("PIT v4 identity differs")
    for binding in payload["bindings"].values():
        if set(binding) != {"path", "sha256", "role"}:
            raise ValueError("PIT v4 binding schema differs")
        relative = Path(binding["path"]); path = repo_root / relative
        if relative.is_absolute() or ".." in relative.parts or path.is_symlink() or repo_root.resolve() not in path.resolve().parents or not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != binding["sha256"]:
            raise ValueError("PIT v4 binding is missing or changed")
    if not _strict_equal(payload["results_blind_boundary"], {"outcome_values_accessed": False, "scenario_results_accessed": False, "database_rows_read": False, "provider_series_values_fetched": False, "calibration_run": False, "power_parameters_selected_from_results": False, "economic_effect_selected_from_results": False}):
        raise ValueError("PIT v4 results-blind boundary differs")
    primary = payload["primary_research_question"]
    if primary["ordered_predictors"] != ORDERED_PREDICTORS or primary["ordered_outcomes"] != ORDERED_OUTCOMES or primary["primary_hypothesis_count"] != 1 or primary["scenario_bins_used_for_primary_training_or_testing"] is not False or primary["outcome_interval_semantics"] != "half_open_episode_start_inclusive_outcome_end_exclusive":
        raise ValueError("PIT v4 primary question differs")
    walk = payload["walk_forward_contract"]
    if walk["initial_training_months"] != 120 or walk["final_holdout_months"] != 24 or walk["regularization_grid"] != [0.01, 0.1, 1.0, 10.0, 100.0] or walk["training_only_standardization"] is not True or walk["training_only_regularization_selection"] is not True or walk["final_holdout_opened_more_than_once"] is not False:
        raise ValueError("PIT v4 walk-forward contract differs")
    inference = payload["loss_and_inference_candidate"]
    for unresolved in ("HAC_and_bootstrap_joint_pass_rule_frozen", "small_sample_calibration_simulation_complete", "minimum_effective_sample_or_power_gate_frozen", "economic_minimum_worthwhile_loss_improvement_frozen"):
        if inference[unresolved] is not False:
            raise ValueError("PIT v4 prematurely freezes inference")
    if payload["scenario_diagnostics"]["scenario_specific_tilt_authority"] is not False or payload["scenario_diagnostics"]["scenario_diagnostics_can_change_primary_rank_or_gate"] is not False:
        raise ValueError("PIT v4 scenario authority differs")
    panel = payload["cross_country_external_robustness"]
    if panel["value_acquisition_authorized"] is not False or panel["duplicating_one_global_sleeve_return_across_countries_permitted"] is not False or panel["panel_can_directly_validate_exact_UCITS_product_history"] is not False:
        raise ValueError("PIT v4 panel authority differs")
    mapping = payload["decision_mapping"]
    if mapping["historical_model_can_authorize_tactical_allocation_under_this_design_candidate"] is not False or mapping["deployable_regime_timing_weight"] != 0.0 or mapping["strategic_allocation_remains_the_capital_anchor"] is not True:
        raise ValueError("PIT v4 decision mapping differs")
    expected_authority = {"design_candidate_complete": True, "preregistration_v4_frozen": False, "source_value_fetch_authorized": False, "outcome_value_access_authorized": False, "calibration_authorized": False, "live_prediction_authorized": False, "factor_or_model_admission_authorized": False, "allocation_authorized": False, "capital_deployment_authorized": False, "orders_authorized": False, "trades_authorized": False}
    if not _strict_equal(payload["authority"], expected_authority):
        raise ValueError("PIT v4 authority differs")
    return {"valid": True, "status": "withheld_design_candidate", "primary_hypotheses": 1, "outcomes": 6, "source_value_fetch_authorized": False, "outcome_access_authorized": False, "regime_timing_weight": 0.0}


def load_and_validate_pit_v4_design(path: Path = DEFAULT_PATH) -> dict[str, Any]:
    return validate_pit_v4_design(json.loads(path.read_text(encoding="utf-8")))

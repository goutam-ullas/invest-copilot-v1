"""Validate owner-scoped reconciliation governance proposals without activating them."""

from __future__ import annotations

import hashlib
import json
import math
from datetime import date
from pathlib import Path
from typing import Any, Mapping

from app.fund_policy.market_data_rebind import rebind_input_reference
from app.integrations.ibkr.market_data import load_market_data_registry


EXPECTED_MANAGED_EVIDENCE_ROLES = {
    "sleeve_review", "due_diligence_register", "execution_candidate_approval",
    "execution_registry", "market_data_registry", "listing_proposal",
    "listing_independent_review", "listing_owner_acceptance",
    "market_data_acquisition", "post_acquisition_review",
    "reconciliation_summary", "reconciliation_independent_review",
}
RETURN_MEASUREMENT_DEFINITION = {
    "issuer_return": "arithmetic_total_return_issuer_level_t_divided_by_t_minus_1_minus_1",
    "exchange_return": "arithmetic_total_return_ibkr_adjusted_last_t_divided_by_t_minus_1_minus_1",
    "residual_bps": "10000_times_exchange_return_minus_issuer_return_over_identical_interval_endpoints",
    "cumulative_endpoint_divergence_bps": "10000 * abs(exchange_growth / issuer_growth - 1)",
    "maximum_path_divergence_bps": "max_t(10000 * abs(exchange_growth_to_t / issuer_growth_to_t - 1))",
    "common_date_coverage": "matched_common_level_dates_divided_by_issuer_level_dates_within_window",
    "nonuniform_gap_policy": "retain_and_label_calendar_gap_days_but_do_not_mix_gap_lengths_in_a_single_fixed_horizon_statistic",
    "fixed_horizon_anchor": "first_eligible_common_date_after_bound_window_start",
    "overlapping_fixed_horizon_returns_permitted_for_gate": False,
}
ROLE_ARTIFACTS = {
    "sleeve_review": "stage2_remaining_sleeves_review",
    "due_diligence_register": "stage2_exact_instrument_due_diligence_register",
    "execution_candidate_approval": "stage2_execution_candidate_approvals",
    "listing_independent_review": "stage2_ibkr_market_data_independent_review",
    "listing_owner_acceptance": "stage2_ibkr_market_data_listing_owner_acceptance",
    "market_data_acquisition": "stage2_ibkr_private_market_data_acquisition_summary",
    "post_acquisition_review": "stage2_ibkr_market_data_post_acquisition_independent_review",
    "reconciliation_summary": "stage2_ibkr_issuer_reconciliation_summary",
    "reconciliation_independent_review": "stage2_ibkr_issuer_reconciliation_independent_review",
}


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _bound_path(repo_root: Path, reference: str) -> Path:
    repo_root = repo_root.resolve()
    path = (repo_root / reference).resolve()
    if repo_root not in path.parents or not path.is_file():
        raise ValueError("governance evidence reference escapes or is missing")
    return path


def _verify_evidence(repo_root: Path, item: Mapping[str, Any]) -> None:
    path = _bound_path(repo_root, str(item.get("reference") or ""))
    if _sha256(path) != item.get("sha256"):
        raise ValueError("governance evidence hash mismatch")


def _load(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        raise ValueError("governance evidence must be valid JSON") from None
    if not isinstance(payload, dict):
        raise ValueError("governance proposal must be a JSON object")
    return payload


def _validate_role_identity(role: str, payload: Mapping[str, Any], owner_profile_id: str) -> None:
    if payload.get("owner_profile_id") != owner_profile_id:
        raise ValueError("governance evidence owner mismatch")
    expected_artifact = ROLE_ARTIFACTS.get(role)
    if expected_artifact and payload.get("artifact") != expected_artifact:
        raise ValueError("governance evidence role artifact mismatch")
    if role == "execution_registry" and not (
        isinstance(payload.get("candidates"), list) and isinstance(payload.get("evidence"), list)
    ):
        raise ValueError("execution registry role is invalid")
    if role == "market_data_registry" and payload.get("status") != "owner_accepted_research_listings":
        raise ValueError("market-data registry role is invalid")
    if role == "listing_proposal" and payload.get("status") != "proposed_research_listings_pending_review_and_owner_acceptance":
        raise ValueError("listing proposal role is invalid")


def _require_role_binding(
    evidence: list[Mapping[str, Any]], embedded_role: str, proposal_item: Mapping[str, Any]
) -> None:
    matches = [item for item in evidence if item.get("role") == embedded_role]
    if len(matches) != 1 or any(
        matches[0].get(key) != proposal_item.get(key) for key in ("reference", "sha256")
    ):
        raise ValueError("governance cross-role evidence binding mismatch")


def _matches_rebind_input(
    authorization: Mapping[str, Any] | None,
    key: str,
    item: Mapping[str, Any],
) -> bool:
    if authorization is None:
        return False
    reference, digest = rebind_input_reference(authorization, key)
    return item.get("reference") == reference and item.get("sha256") == digest


def _verify_evidence_or_rebind(
    repo_root: Path,
    role: str,
    item: Mapping[str, Any],
    authorization: Mapping[str, Any] | None,
) -> None:
    if (
        role == "market_data_registry"
        and _matches_rebind_input(
            authorization, "superseded_stage2_market_data_registry", item,
        )
    ):
        return
    _verify_evidence(repo_root, item)


def validate_managed_futures_refresh_proposal(
    path: Path, *, repo_root: Path, owner_profile_id: str,
    market_data_rebind_authorization: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    proposal = _load(path)
    if (
        proposal.get("artifact")
        != "stage2_managed_futures_paper_only_evidence_refresh_proposal"
        or proposal.get("owner_profile_id") != owner_profile_id
        or proposal.get("status")
        != "proposal_pending_independent_review_and_owner_acceptance"
        or proposal.get("decision_change") != "none"
    ):
        raise ValueError("managed-futures refresh proposal identity or status is invalid")
    _verify_evidence(repo_root, proposal.get("superseded_acceptance") or {})
    evidence = proposal.get("current_evidence") or []
    roles = {item.get("role") for item in evidence}
    if roles != EXPECTED_MANAGED_EVIDENCE_ROLES or len(roles) != len(evidence):
        raise ValueError("managed-futures refresh evidence must be complete and unique")
    for item in evidence:
        _verify_evidence_or_rebind(
            repo_root, str(item["role"]), item, market_data_rebind_authorization,
        )
        _validate_role_identity(
            str(item["role"]), _load(_bound_path(repo_root, str(item["reference"]))),
            owner_profile_id,
        )
    by_role = {item["role"]: item for item in evidence}
    market_registry_path = _bound_path(repo_root, by_role["market_data_registry"]["reference"])
    market_registry, _ = load_market_data_registry(
        market_registry_path, owner_profile_id=owner_profile_id, repo_root=repo_root
    )
    for embedded_role, proposal_role in (
        ("execution_registry", "execution_registry"),
        ("candidate_approval", "execution_candidate_approval"),
        ("listing_proposal", "listing_proposal"),
        ("owner_listing_acceptance", "listing_owner_acceptance"),
    ):
        if market_data_rebind_authorization is not None and proposal_role in {
            "listing_proposal", "listing_owner_acceptance",
        }:
            rebind_key = {
                "listing_proposal": "superseded_stage2_listing_proposal",
                "listing_owner_acceptance": "superseded_stage2_listing_owner_acceptance",
            }[proposal_role]
            if not _matches_rebind_input(
                market_data_rebind_authorization, rebind_key, by_role[proposal_role],
            ):
                raise ValueError("governance rebind legacy listing evidence mismatch")
            continue
        _require_role_binding(
            market_registry.get("evidence", []), embedded_role, by_role[proposal_role]
        )
    execution_registry = _load(_bound_path(
        repo_root, by_role["execution_registry"]["reference"]
    ))
    execution_bindings = {
        (item.get("reference"), item.get("sha256"))
        for item in execution_registry.get("evidence", [])
    }
    required_execution_bindings = {
        (by_role[role]["reference"], by_role[role]["sha256"])
        for role in (
            "sleeve_review", "due_diligence_register", "execution_candidate_approval"
        )
    }
    if execution_bindings != required_execution_bindings:
        raise ValueError("execution registry evidence does not match proposal roles")
    expected_candidates = {
        item["instrument_id"]: item["isin"]
        for item in market_registry["instruments"]
        if item["sleeve"] == "managed_futures"
    }
    expected_candidates.update({
        item["instrument_id"]: item["isin"]
        for item in market_registry.get("non_listed_research_candidates", [])
    })
    candidates = proposal.get("candidate_disposition") or []
    candidate_identity = {item.get("instrument_id"): item.get("isin") for item in candidates}
    if candidate_identity != expected_candidates or len(candidates) != len(expected_candidates) or any(
        item.get("deployable_weight") != 0
        or not str(item.get("status") or "").startswith("paper_only_")
        for item in candidates
    ):
        raise ValueError("managed-futures candidates must remain exactly and uniquely zero-weight")
    listing_acceptance = _load(_bound_path(repo_root, by_role["listing_owner_acceptance"]["reference"]))
    if (
        listing_acceptance.get("accepted_proposal_reference")
        != by_role["listing_proposal"]["reference"]
        or listing_acceptance.get("independent_review_reference")
        != by_role["listing_independent_review"]["reference"]
    ):
        raise ValueError("listing acceptance cross-role references are invalid")
    for reference_key, hash_key in (
        ("accepted_proposal_reference", "accepted_proposal_sha256"),
        ("independent_review_reference", "independent_review_sha256"),
    ):
        _verify_evidence(repo_root, {
            "reference": listing_acceptance.get(reference_key),
            "sha256": listing_acceptance.get(hash_key),
        })
    if listing_acceptance.get("owner_response") != "accepted":
        raise ValueError("market-data listing acceptance is not owner-bound")
    acquisition_path = _bound_path(repo_root, by_role["market_data_acquisition"]["reference"])
    acquisition = _load(acquisition_path)
    expected_acquisition_registry_hash = (
        by_role["market_data_registry"]["sha256"]
        if market_data_rebind_authorization is not None
        else _sha256(market_registry_path)
    )
    if acquisition.get("accepted_registry_sha256") != expected_acquisition_registry_hash:
        raise ValueError("acquisition is not bound to accepted market-data registry")
    post_review = _load(_bound_path(repo_root, by_role["post_acquisition_review"]["reference"]))
    if not any(
        item.get("reference") == by_role["market_data_acquisition"]["reference"]
        and item.get("sha256") == _sha256(acquisition_path)
        for item in post_review.get("reviewed_artifacts", [])
    ) or post_review.get("final_disposition") != "clean_no_remaining_actionable_findings":
        raise ValueError("acquisition post-review lineage is invalid")
    reconciliation_path = _bound_path(repo_root, by_role["reconciliation_summary"]["reference"])
    reconciliation_review = _load(_bound_path(
        repo_root, by_role["reconciliation_independent_review"]["reference"]
    ))
    if not any(
        item.get("reference") == by_role["reconciliation_summary"]["reference"]
        and item.get("sha256") == _sha256(reconciliation_path)
        for item in reconciliation_review.get("reviewed_artifacts", [])
    ) or reconciliation_review.get("final_disposition") != "clean_no_remaining_actionable_findings":
        raise ValueError("reconciliation review lineage is invalid")
    controls = proposal.get("controls") or {}
    if (
        proposal.get("proposed_decision")
        != "continue_research_and_paper_monitoring_only_at_zero_deployable_weight"
        or proposal.get("owner_decision_requested")
        != "accept_refreshed_evidence_binding_with_paper_only_zero_weight_unchanged"
        or set(proposal.get("unchanged_admission_requirements") or [])
        != {
            "official_vehicle_history_or_independently_approved_governed_splice",
            "net_of_all_cost_portfolio_benefit_versus_omitting_the_sleeve",
            "simultaneous_listing_spread_depth_turnover_and_premium_discount_evidence",
            "dutch_tax_and_vehicle_structure_review",
            "independent_admission_review",
            "separate_owner_admission_acceptance",
        }
        or controls.get("proposal_only") is not True
        or controls.get("research_accepted_by_this_artifact") is not False
        or any(controls.get(key) is not False for key in (
            "candidate_admission_granted", "capital_deployment_authorized",
            "orders_authorized", "trades_authorized",
        ))
    ):
        raise ValueError("managed-futures refresh controls are unsafe")
    return proposal


def validate_reconciliation_protocol_proposal(
    path: Path, *, repo_root: Path, owner_profile_id: str
) -> dict[str, Any]:
    proposal = _load(path)
    if (
        proposal.get("schema_version") != "2.0"
        or proposal.get("artifact")
        != "stage2_reconciliation_methodology_development_proposal"
        or proposal.get("owner_profile_id") != owner_profile_id
        or proposal.get("status")
        != "proposal_pending_independent_review_and_owner_acceptance"
    ):
        raise ValueError("reconciliation protocol proposal identity or status is invalid")
    if (
        proposal.get("purpose")
        != "authorize_locked_methodology_development_and_data_collection_without_defining_or_passing_admission_thresholds"
        or proposal.get("owner_decision_requested")
        != "accept_methodology_development_and_locked_data_collection_only"
    ):
        raise ValueError("reconciliation proposal authority is invalid")
    calibration = proposal.get("calibration_lock") or {}
    _verify_evidence(repo_root, calibration)
    if (
        date.fromisoformat(str(calibration.get("through_date")))
        != date.fromisoformat(str(proposal.get("as_of_date")))
        or set(calibration.get("permitted_uses") or [])
        != {"measurement_error_model_design", "anomaly_catalogue", "power_analysis_design", "paper_research"}
        or set(calibration.get("prohibited_uses") or [])
        != {"threshold_pass", "instrument_admission", "allocation_approval", "capital_deployment"}
    ):
        raise ValueError("historical calibration lock is incomplete")
    temporal = proposal.get("temporal_state_model") or {}
    development = temporal.get("methodology_development_window") or {}
    validation = temporal.get("validation_window") or {}
    if (
        temporal.get("date_rule")
        != "all_boundaries_are_derived_from_the_future_owner_acceptance_timestamp_not_hard_coded"
        or development.get("starts_first_complete_session_after_owner_acceptance") is not True
        or int(development.get("minimum_common_return_intervals", 0)) < 252
        or int(development.get("minimum_calendar_days", 0)) < 365
        or development.get("closing_boundary_rule")
        != "first_date_on_which_both_minimum_common_intervals_and_minimum_calendar_days_are_complete"
        or development.get("freeze_artifact_required_within_business_days") != 1
        or development.get("observations_after_boundary_eligible_for_development") is not False
        or development.get("gate_eligible") is not False
        or validation.get("status")
        != "cannot_start_until_separate_threshold_protocol_is_independently_reviewed_and_owner_accepted"
        or validation.get("minimum_size")
        != "determined_by_preregistered_power_analysis_not_this_proposal"
        or validation.get("reuses_methodology_development_observations") is not False
        or validation.get("resets_on_method_threshold_source_or_alignment_change") is not True
    ):
        raise ValueError("methodology and validation windows are not sufficiently locked")
    required_outputs = set(proposal.get("required_methodology_outputs_before_threshold_proposal") or [])
    if required_outputs != {
        "instrument_specific_measurement_error_model",
        "economic_loss_budget_for_tracking_and_execution_error",
        "power_analysis_and_minimum_effective_sample_size",
        "confidence_interval_or_equivalence_test_rule",
        "multiple_testing_and_missing_data_policy",
        "fixed_interval_anchor_and_nonuniform_calendar_gap_policy",
        "provider_restatement_and_versioning_policy",
        "independent_review",
    }:
        raise ValueError("methodology output requirements are incomplete")
    measurement = proposal.get("return_measurement_definition") or {}
    if measurement != RETURN_MEASUREMENT_DEFINITION:
        raise ValueError("return measurement definitions are incomplete")
    quantitative = proposal.get("quantitative_gate_status") or {}
    if (
        quantitative.get("thresholds_defined") is not False
        or quantitative.get("historical_or_development_window_can_pass") is not False
        or quantitative.get("separate_threshold_proposal_review_and_owner_acceptance_required") is not True
    ):
        raise ValueError("quantitative gates must remain undefined and nonoperative")
    event = proposal.get("deterministic_identity_and_event_workstream") or {}
    if (
        event.get("gate_eligible_before_quantitative_protocol") is not False
        or set(event.get("required_identity") or [])
        != {"isin", "conid", "share_class", "listing_currency", "primary_exchange", "income_treatment", "hedge_policy"}
        or set(event.get("required_event_fields") or [])
        != {"event_type", "ex_date", "effective_date", "pay_date_if_applicable", "currency", "gross_amount_if_applicable", "split_ratio_if_applicable", "source_reference", "source_sha256"}
        or event.get("event_sources")
        != "official_issuer_distribution_and_corporate_action_records_plus_hash_bound_ibkr_adjustment_evidence"
        or event.get("amount_rule")
        != "reconcile_to_official_issuer_published_precision_with_no_unexplained_difference"
        or event.get("date_rule")
        != "exact_effective_date_unless_listing_closed_then_first_subsequent_open_session_must_be_documented"
        or event.get("unexplained_events_permitted") != 0
    ):
        raise ValueError("identity and event workstream is incomplete")
    cash = proposal.get("cash_mechanical_workstream") or {}
    if (
        cash.get("correlation_threshold_permitted") is not False
        or set(cash.get("required_bridge") or [])
        != {"reference_index_daily_accrual", "fund_fee_accrual", "swap_tracking_difference", "holiday_accrual", "issuer_nav", "exchange_premium_discount", "distributions_if_any"}
        or cash.get("unexplained_bridge_items_permitted") != 0
        or cash.get("numeric_tolerances")
        != "deferred_to_separate_power_and_economic_loss_budget_proposal"
    ):
        raise ValueError("cash mechanical workstream is incomplete")
    fx = proposal.get("fx_alignment_workstream") or {}
    if (
        fx.get("status") != "unresolved_separate_methodology_required"
        or set(fx.get("required_specification") or [])
        != {"source", "quote_convention", "fixing_or_venue_timestamp", "timezone", "holiday_policy", "staleness_limit", "alignment_tolerance", "version_lineage"}
        or fx.get("non_eur_issuer_series_gate_eligible_before_acceptance") is not False
    ):
        raise ValueError("FX alignment workstream is incomplete")
    execution = proposal.get("execution_evidence_collection_design") or {}
    quote_age = float(execution.get("maximum_quote_age_seconds", math.nan))
    timestamp_skew = float(
        execution.get("maximum_bid_ask_timestamp_skew_seconds", math.nan)
    )
    if (
        execution.get("gate_eligible_under_this_proposal") is not False
        or execution.get("historical_bid_ask_bar_closes_eligible") is not False
        or execution.get("sampling_schedule")
        != "automated_preregistered_regular_session_fractions_25_50_and_75_percent"
        or int(execution.get("minimum_regular_sessions", 0)) < 20
        or int(execution.get("minimum_calendar_days", 0)) < 30
        or not math.isfinite(timestamp_skew) or not 0 <= timestamp_skew <= 1
        or not math.isfinite(quote_age) or not 0 <= quote_age <= 2
        or execution.get("month_end_or_index_rebalance_sessions_reported_separately") is not True
        or execution.get("stress_sessions_if_observed_reported_separately") is not True
        or execution.get("level1_size_is_depth_evidence") is not False
        or execution.get("order_book_depth_required_for_planned_tranche") is not True
        or execution.get("quote_scope") != "SMART_and_primary_venue_reported_separately_when_entitled"
        or execution.get("locked_or_crossed_quotes")
        != "retain_flag_and_exclude_from_spread_estimate_without_deletion"
        or execution.get("planned_tranche_definition")
        != "derived_from_separately_accepted_allocation_and_rebalance_policy"
        or execution.get("premium_discount_rule")
        != "requires_synchronized_executable_midpoint_and_same_timestamp_official_nav_or_indicative_value"
        or execution.get("thresholds")
        != "deferred_to_separate_transaction_cost_capacity_power_and_loss_budget_proposal"
    ):
        raise ValueError("execution evidence remains insufficiently separated")
    controls = proposal.get("controls") or {}
    if (
        controls.get("proposal_only") is not True
        or controls.get("methodology_development_accepted") is not False
        or controls.get("threshold_protocol_accepted") is not False
        or controls.get("historical_calibration_classified_as_pass") is not False
        or any(controls.get(key) is not False for key in (
            "candidate_admission_granted", "capital_deployment_authorized",
            "orders_authorized", "trades_authorized",
        ))
    ):
        raise ValueError("reconciliation proposal controls are unsafe")
    return proposal

"""Configurable, fail-closed Stage 2 measurement contracts."""

from __future__ import annotations

import json
import hashlib
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping


MEASUREMENT_PROFILE_SCHEMA_VERSION = "1.0"
DEFAULT_MEASUREMENT_PROFILE_PATH = (
    Path(__file__).resolve().parents[2]
    / "config"
    / "fund_measurement"
    / "pilot_project_owner_personal_fund.json"
)
REQUIRED_SLEEVES = {
    "global_equity",
    "cash",
    "nominal_government_bonds",
    "inflation_linked_bonds",
    "gold",
    "broad_commodities",
    "managed_futures",
}
REQUIRED_COST_COMPONENTS = {
    "fund_expense_ratio",
    "bid_ask_spread",
    "commissions_and_fees",
    "market_impact",
    "fx_conversion",
    "withholding_tax",
    "financing_and_collateral",
    "borrow_cost",
    "option_premium",
}
REQUIRED_LEDGER_FORMULAS = {
    "nav",
    "external_flow",
    "time_weighted_return",
    "money_weighted_return",
    "benchmark_return",
    "real_return",
    "correction_policy",
}
_DECISION_STATUSES = {"accepted", "proposed", "unresolved"}
_COMPONENT_STATUSES = {"modeled", "not_applicable", "unresolved"}
_SOURCE_PRIORITY = [
    "existing_licensed_neon_exact_instrument_data",
    "issuer_official_nav_and_distributions",
    "ibkr_tws_api_optional_validation_and_gap_fill",
    "new_paid_provider_only_after_owner_approval",
]
_REPO_ROOT = Path(__file__).resolve().parents[4]


@dataclass(frozen=True)
class MeasurementProfile:
    profile_id: str
    owner_profile_id: str
    policy_currency: str
    tax_residence_country_code: str
    payload: Mapping[str, Any]
    source_path: str


def _mapping(value: Any, field: str, issues: list[str]) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        issues.append(f"{field}_object_required")
        return {}
    return value


def _unique_named_items(value: Any, field: str, required: set[str], issues: list[str]) -> None:
    if not isinstance(value, list):
        issues.append(f"{field}_list_required")
        return
    names = [item.get("id") for item in value if isinstance(item, Mapping)]
    if len(names) != len(value):
        issues.append(f"{field}_objects_required")
        return
    if len(names) != len(set(names)):
        issues.append(f"{field}_duplicate_ids")
    if set(names) != required:
        issues.append(f"{field}_must_match_required_set")


def validate_measurement_profile(payload: Mapping[str, Any]) -> tuple[str, ...]:
    """Validate structure; unresolved investment decisions are allowed but cannot pass Stage 2."""
    issues: list[str] = []
    if payload.get("schema_version") != MEASUREMENT_PROFILE_SCHEMA_VERSION:
        issues.append("unsupported_schema_version")
    for field in ("profile_id", "owner_profile_id"):
        if not str(payload.get(field) or "").strip():
            issues.append(f"{field}_required")
    for field in ("policy_currency", "tax_residence_country_code"):
        length = 3 if field == "policy_currency" else 2
        if len(str(payload.get(field) or "").strip()) != length:
            issues.append(f"invalid_{field}")

    architecture = _mapping(
        payload.get("measurement_architecture"), "measurement_architecture", issues
    )
    if architecture:
        if architecture.get("status") != "owner_accepted":
            issues.append("measurement_architecture_owner_acceptance_required")
        if architecture.get("measurement_basis") != "exact_investable_instruments":
            issues.append("invalid_measurement_architecture_basis")
        if architecture.get("source_priority") != _SOURCE_PRIORITY:
            issues.append("invalid_measurement_source_priority")
        if architecture.get("primary_market_data_route") != _SOURCE_PRIORITY[0]:
            issues.append("invalid_primary_market_data_route")
        if architecture.get("ibkr_route_role") != "optional_validation_and_gap_fill":
            issues.append("invalid_ibkr_route_role")
        if architecture.get("ibkr_entitlement_scope") != "personal_noncommercial_nontransferable":
            issues.append("invalid_ibkr_entitlement_scope")
        if architecture.get("future_owner_entitlements") != "separate_per_owner":
            issues.append("future_owner_entitlements_must_be_separate")
        if architecture.get("new_subscription_requires_separate_owner_approval") is not True:
            issues.append("new_subscription_owner_approval_required")
        if architecture.get("raw_ibkr_market_data_committed") is not False:
            issues.append("raw_ibkr_market_data_must_not_be_committed")
        for field in ("issuer_validation_required", "official_macro_sources_required"):
            if architecture.get(field) is not True:
                issues.append(f"measurement_architecture_{field}_must_be_true")
        if not str(architecture.get("owner_acceptance_reference") or "").strip():
            issues.append("measurement_architecture_owner_acceptance_reference_required")
        if not re.fullmatch(
            r"[0-9a-f]{64}", str(architecture.get("owner_acceptance_sha256") or "")
        ):
            issues.append("measurement_architecture_owner_acceptance_sha256_required")
        for field in (
            "superseded_owner_acceptance_sha256",
            "existing_market_data_audit_sha256",
            "official_issuer_history_sha256",
        ):
            if not re.fullmatch(r"[0-9a-f]{64}", str(architecture.get(field) or "")):
                issues.append(f"measurement_architecture_{field}_required")
        if not str(architecture.get("existing_market_data_audit_reference") or "").strip():
            issues.append("measurement_architecture_existing_market_data_audit_reference_required")
        if not str(architecture.get("official_issuer_history_reference") or "").strip():
            issues.append("measurement_architecture_official_issuer_history_reference_required")

    returns = _mapping(payload.get("return_policy"), "return_policy", issues)
    if returns:
        for field in ("total_return_required", "price_only_prohibited", "distribution_reinvestment_required"):
            if returns.get(field) is not True:
                issues.append(f"return_policy_{field}_must_be_true")
        if returns.get("valuation_frequency") != "daily":
            issues.append("daily_valuation_required")
        if returns.get("evaluation_frequency") != "monthly":
            issues.append("monthly_evaluation_required")
        fx = _mapping(returns.get("currency_translation"), "currency_translation", issues)
        if fx:
            if fx.get("quote_convention") != "policy_currency_per_asset_currency":
                issues.append("invalid_fx_quote_convention")
            if fx.get("same_valuation_timestamp_required") is not True:
                issues.append("same_valuation_timestamp_required")
            if fx.get("research_alignment_owner_accepted") is True:
                if not str(fx.get("research_alignment_acceptance_reference") or "").strip():
                    issues.append("research_alignment_acceptance_reference_required")
                if not re.fullmatch(
                    r"[0-9a-f]{64}",
                    str(fx.get("research_alignment_acceptance_sha256") or ""),
                ):
                    issues.append("research_alignment_acceptance_sha256_required")
            if fx.get("unhedged_return_formula") != "(1 + local_total_return) * (1 + fx_return) - 1":
                issues.append("invalid_unhedged_return_formula")
            for field in ("fx_series_lineage_required", "hedge_cost_required"):
                if fx.get(field) is not True:
                    issues.append(f"currency_translation_{field}_must_be_true")
            if fx.get("fully_hedged_return_formula") != "unhedged_return + hedge_return - hedge_cost":
                issues.append("invalid_fully_hedged_return_formula")
            if fx.get("hedge_rebalance_frequency") not in {"monthly", "quarterly"}:
                issues.append("invalid_hedge_rebalance_frequency")

    hurdles = _mapping(payload.get("hurdles"), "hurdles", issues)
    for hurdle_id in ("cash", "inflation"):
        hurdle = _mapping(hurdles.get(hurdle_id), f"hurdles_{hurdle_id}", issues)
        if hurdle:
            for field in ("provider", "series_id", "source_url"):
                if not str(hurdle.get(field) or "").strip():
                    issues.append(f"{hurdle_id}_{field}_required")
            if hurdle.get("decision_status") not in _DECISION_STATUSES:
                issues.append(f"invalid_{hurdle_id}_decision_status")
    inflation = hurdles.get("inflation") if isinstance(hurdles.get("inflation"), Mapping) else {}
    if inflation:
        if inflation.get("first_release_required") is not True:
            issues.append("inflation_first_release_required")
        if inflation.get("revised_series_parallel_required") is not True:
            issues.append("inflation_revised_series_parallel_required")

    benchmarks = payload.get("policy_benchmarks")
    _unique_named_items(benchmarks, "policy_benchmarks", REQUIRED_SLEEVES, issues)
    if isinstance(benchmarks, list):
        for item in benchmarks:
            if not isinstance(item, Mapping):
                continue
            sleeve = str(item.get("id") or "unknown")
            if item.get("decision_status") not in _DECISION_STATUSES:
                issues.append(f"invalid_benchmark_decision_status:{sleeve}")
            if item.get("total_return") is not True:
                issues.append(f"benchmark_total_return_required:{sleeve}")
            if item.get("hedge_policy") not in {"unhedged", "fully_hedged_to_policy_currency", "not_applicable"}:
                issues.append(f"invalid_benchmark_hedge_policy:{sleeve}")
            if str(item.get("currency") or "").upper() != str(payload.get("policy_currency") or "").upper():
                issues.append(f"benchmark_currency_must_match_policy_currency:{sleeve}")
            for field in ("provider", "series_id", "return_variant", "currency", "source_url"):
                if not str(item.get(field) or "").strip():
                    issues.append(f"benchmark_{field}_required:{sleeve}")

    costs = _mapping(payload.get("cost_model"), "cost_model", issues)
    components = costs.get("components") if costs else None
    _unique_named_items(components, "cost_components", REQUIRED_COST_COMPONENTS, issues)
    if isinstance(components, list):
        for item in components:
            if not isinstance(item, Mapping):
                continue
            if item.get("status") not in _COMPONENT_STATUSES:
                issues.append(f"invalid_cost_component_status:{item.get('id')}")
            if not str(item.get("methodology") or "").strip():
                issues.append(f"cost_component_methodology_required:{item.get('id')}")

    tax = _mapping(payload.get("tax_measurement"), "tax_measurement", issues)
    if tax:
        if tax.get("specialist_confirmation_status") not in {"confirmed", "pending"}:
            issues.append("invalid_tax_specialist_confirmation_status")
        if tax.get("research_measurement_status") not in {
            "owner_accepted_provisional", "pending"
        }:
            issues.append("invalid_tax_research_measurement_status")
        if tax.get("confirmation_basis") not in {
            "owner_accepted_provisional_assumption", "specialist_evidence_pending"
        }:
            issues.append("invalid_tax_confirmation_basis")
        if tax.get("account_specific_evidence_required") is not True:
            issues.append("account_specific_tax_evidence_required")
        if tax.get("model_may_infer_tax_law") is not False:
            issues.append("model_tax_law_inference_prohibited")
        if tax.get("research_measurement_status") == "owner_accepted_provisional":
            if tax.get("specialist_confirmation_status") != "pending":
                issues.append("provisional_tax_measurement_requires_pending_specialist_status")
            if tax.get("confirmation_basis") != "owner_accepted_provisional_assumption":
                issues.append("provisional_tax_measurement_confirmation_basis_invalid")
            if not str(tax.get("owner_acceptance_reference") or "").strip():
                issues.append("tax_owner_acceptance_reference_required")
            if not re.fullmatch(
                r"[0-9a-f]{64}", str(tax.get("owner_acceptance_sha256") or "")
            ):
                issues.append("tax_owner_acceptance_sha256_required")
            if tax.get("specialist_advice_claimed") is not False:
                issues.append("tax_specialist_advice_claim_must_be_false")
            if tax.get("vehicle_admission_authorized") is not False:
                issues.append("tax_measurement_cannot_authorize_vehicle_admission")
            if tax.get("annual_refresh_required") is not True:
                issues.append("provisional_tax_measurement_annual_refresh_required")

    ledger = _mapping(payload.get("ledger_contract"), "ledger_contract", issues)
    formulas = ledger.get("formulas") if ledger else None
    if not isinstance(formulas, Mapping) or set(formulas) != REQUIRED_LEDGER_FORMULAS:
        issues.append("ledger_formulas_must_match_required_set")
    elif any(not str(value or "").strip() for value in formulas.values()):
        issues.append("ledger_formula_values_required")
    if ledger and ledger.get("versioned_corrections_required") is not True:
        issues.append("versioned_ledger_corrections_required")

    acceptance = _mapping(payload.get("acceptance"), "acceptance", issues)
    for field in ("data_access_confirmed", "owner_accepted", "independent_review_passed"):
        if acceptance and not isinstance(acceptance.get(field), bool):
            issues.append(f"acceptance_{field}_boolean_required")
    return tuple(sorted(set(issues)))


def measurement_profile_from_payload(
    payload: Mapping[str, Any], *, source_path: str = "<memory>"
) -> MeasurementProfile:
    issues = validate_measurement_profile(payload)
    if issues:
        raise ValueError("invalid measurement profile: " + "; ".join(issues))
    return MeasurementProfile(
        profile_id=str(payload["profile_id"]),
        owner_profile_id=str(payload["owner_profile_id"]),
        policy_currency=str(payload["policy_currency"]).upper(),
        tax_residence_country_code=str(payload["tax_residence_country_code"]).upper(),
        payload=dict(payload),
        source_path=source_path,
    )


def load_measurement_profile(
    path: str | Path = DEFAULT_MEASUREMENT_PROFILE_PATH,
) -> MeasurementProfile:
    source = Path(path).expanduser().resolve()
    payload = json.loads(source.read_text(encoding="utf-8"))
    return measurement_profile_from_payload(payload, source_path=str(source))


def assess_measurement_profile(profile: MeasurementProfile, owner_profile: Any) -> dict[str, Any]:
    """Assess decision completeness and owner binding without authorizing later gates."""
    payload = profile.payload
    blockers: list[str] = []
    if profile.owner_profile_id != owner_profile.profile_id:
        blockers.append("measurement_contract_owner_profile_mismatch")
    if profile.policy_currency != owner_profile.objective_currency:
        blockers.append("measurement_contract_policy_currency_mismatch")
    if profile.tax_residence_country_code != owner_profile.tax_residence_country_code:
        blockers.append("measurement_contract_tax_residence_mismatch")

    architecture = payload["measurement_architecture"]
    issuer_reference = str(architecture.get("official_issuer_history_reference") or "")
    issuer_path = (_REPO_ROOT / issuer_reference).resolve()
    issuer_hash_valid = False
    try:
        issuer_hash_valid = (
            issuer_path.is_relative_to(_REPO_ROOT)
            and issuer_path.is_file()
            and hashlib.sha256(issuer_path.read_bytes()).hexdigest()
            == architecture.get("official_issuer_history_sha256")
        )
    except OSError:
        issuer_hash_valid = False
    if not issuer_hash_valid:
        blockers.append("measurement_contract_official_issuer_history_evidence_invalid")

    fx = payload["return_policy"]["currency_translation"]
    if fx.get("research_alignment_owner_accepted") is True:
        acceptance_path = (
            _REPO_ROOT / str(fx.get("research_alignment_acceptance_reference") or "")
        ).resolve()
        acceptance_hash_valid = False
        try:
            acceptance_hash_valid = (
                acceptance_path.is_relative_to(_REPO_ROOT)
                and acceptance_path.is_file()
                and hashlib.sha256(acceptance_path.read_bytes()).hexdigest()
                == fx.get("research_alignment_acceptance_sha256")
            )
        except OSError:
            acceptance_hash_valid = False
        if not acceptance_hash_valid:
            blockers.append("research_alignment_acceptance_evidence_invalid")

    hurdles = payload["hurdles"]
    for hurdle_id in ("cash", "inflation"):
        if hurdles[hurdle_id]["decision_status"] != "accepted":
            blockers.append(f"{hurdle_id}_hurdle_not_accepted")
    if hurdles["cash"].get("history_chain_status") != "complete":
        blockers.append("cash_hurdle_history_chain_incomplete")

    benchmarks = payload["policy_benchmarks"]
    for benchmark in benchmarks:
        if benchmark["decision_status"] != "accepted":
            blockers.append(f"policy_benchmark_not_accepted:{benchmark['id']}")
        if benchmark.get("data_access_status") != "confirmed":
            blockers.append(f"policy_benchmark_data_access_unconfirmed:{benchmark['id']}")
        placeholder_text = " ".join(
            str(benchmark.get(field) or "").lower()
            for field in ("provider", "series_id", "return_variant")
        )
        if "unresolved" in placeholder_text or "to_be_confirmed" in placeholder_text:
            blockers.append(f"policy_benchmark_placeholder_prohibited:{benchmark['id']}")

    for component in payload["cost_model"]["components"]:
        if component["status"] == "unresolved":
            blockers.append(f"cost_component_unresolved:{component['id']}")
    tax = payload["tax_measurement"]
    tax_acceptance_hash_valid = False
    if tax.get("research_measurement_status") == "owner_accepted_provisional":
        acceptance_path = (
            _REPO_ROOT / str(tax.get("owner_acceptance_reference") or "")
        ).resolve()
        try:
            acceptance_payload = json.loads(acceptance_path.read_text(encoding="utf-8"))
            accepted_measurement = acceptance_payload.get(
                "accepted_measurement_evidence"
            ) or {}
            measurement_evidence_path = (
                _REPO_ROOT / str(accepted_measurement.get("reference") or "")
            ).resolve()
            measurement_evidence_payload = json.loads(
                measurement_evidence_path.read_text(encoding="utf-8")
            )
            accepted_scope = acceptance_payload.get("accepted_scope") or {}
            limitations = acceptance_payload.get("preserved_limitations") or {}
            refresh_policy = acceptance_payload.get("refresh_policy") or {}
            acceptance_controls = acceptance_payload.get("controls") or {}
            required_refresh = {
                "annual_refresh_required",
                "refresh_on_material_dutch_tax_law_change",
                "refresh_on_owner_household_or_outside_asset_assumption_change",
                "refresh_on_account_or_vehicle_structure_change",
            }
            tax_acceptance_hash_valid = (
                acceptance_path.is_relative_to(_REPO_ROOT)
                and hashlib.sha256(acceptance_path.read_bytes()).hexdigest()
                == tax.get("owner_acceptance_sha256")
                and measurement_evidence_path.is_relative_to(_REPO_ROOT)
                and hashlib.sha256(measurement_evidence_path.read_bytes()).hexdigest()
                == accepted_measurement.get("sha256")
                and measurement_evidence_payload.get("artifact")
                == "provisional_nl_box3_tax_reserve"
                and measurement_evidence_payload.get("owner_profile_id")
                == profile.owner_profile_id
                and acceptance_payload.get("artifact")
                == "stage2_dutch_tax_measurement_owner_acceptance"
                and acceptance_payload.get("owner_profile_id") == profile.owner_profile_id
                and acceptance_payload.get("decision")
                == "accepted_for_stage2_provisional_research_measurement"
                and accepted_scope.get("pre_tax_performance_reporting") is True
                and accepted_scope.get("provisional_after_tax_sensitivity") is True
                and accepted_scope.get("after_tax_candidate_ranking") is False
                and accepted_scope.get("stage2_provisional_research_measurement") is True
                and limitations.get("specialist_confirmation_present") is False
                and limitations.get("qualified_tax_advice_claimed") is False
                and limitations.get("tax_return_preparation_authorized") is False
                and limitations.get("vehicle_specific_tax_admission_authorized") is False
                and limitations.get("future_tax_year_assumptions_frozen") is False
                and limitations.get("owner_profile_reuse_authorized") is False
                and limitations.get("model_may_infer_tax_law") is False
                and set(refresh_policy) == required_refresh
                and all(refresh_policy[key] is True for key in required_refresh)
                and acceptance_controls.get("research_tax_measurement_owner_accepted") is True
                and acceptance_controls.get("specialist_confirmation_status") == "pending"
                and acceptance_controls.get(
                    "measurement_profile_reference_update_authorized"
                ) is True
                and acceptance_controls.get("canonical_tax_methodology_confirmed") is False
                and acceptance_controls.get("canonical_database_publication_authorized") is False
                and acceptance_controls.get("after_tax_candidate_selection_authorized") is False
                and acceptance_controls.get("vehicle_admission_authorized") is False
                and acceptance_controls.get("stage2_final_acceptance_authorized") is False
                and acceptance_controls.get("capital_deployment_authorized") is False
                and acceptance_controls.get("orders_authorized") is False
                and acceptance_controls.get("trades_authorized") is False
            )
        except (OSError, ValueError, TypeError):
            tax_acceptance_hash_valid = False
        if not tax_acceptance_hash_valid:
            blockers.append("tax_measurement_owner_acceptance_evidence_invalid")
    else:
        blockers.append("tax_measurement_owner_acceptance_pending")
    if tax.get("specialist_confirmation_status") != "confirmed":
        blockers.append("tax_measurement_specialist_confirmation_pending")
    blockers.append("tax_measurement_authenticated_specialist_evidence_validation_required")
    acceptance = payload["acceptance"]
    for field in ("data_access_confirmed", "owner_accepted", "independent_review_passed"):
        if acceptance[field] is not True:
            blockers.append(f"measurement_contract_{field}_required")
    for field in ("data_access_evidence_reference", "owner_acceptance_reference", "independent_review_reference"):
        if not str(acceptance.get(field) or "").strip():
            blockers.append(f"measurement_contract_{field}_required")
    blockers.extend((
        "measurement_contract_authenticated_data_access_evidence_validation_required",
        "measurement_contract_distinct_owner_acceptance_validation_required",
        "measurement_contract_process_separated_review_validation_required",
    ))

    return {
        "id": "owner_bound_measurement_contract",
        "status": "pass" if not blockers else "fail",
        "evidence": {
            "schema_version": payload["schema_version"],
            "profile_id": profile.profile_id,
            "owner_profile_id": profile.owner_profile_id,
            "policy_currency": profile.policy_currency,
            "tax_residence_country_code": profile.tax_residence_country_code,
            "benchmark_count": len(benchmarks),
            "measurement_architecture": architecture["measurement_basis"],
            "primary_market_data_route": architecture["primary_market_data_route"],
            "ibkr_route_role": architecture["ibkr_route_role"],
            "new_subscription_requires_separate_owner_approval": architecture[
                "new_subscription_requires_separate_owner_approval"
            ],
            "architecture_owner_accepted": architecture["status"] == "owner_accepted",
            "official_issuer_history_evidence_hash_valid": issuer_hash_valid,
            "accepted_benchmark_count": sum(item["decision_status"] == "accepted" for item in benchmarks),
            "confirmed_benchmark_data_count": sum(item.get("data_access_status") == "confirmed" for item in benchmarks),
            "unresolved_cost_components": sorted(
                item["id"] for item in payload["cost_model"]["components"] if item["status"] == "unresolved"
            ),
            "account_specific_tax_evidence_required": True,
            "model_may_infer_tax_law": False,
            "tax_research_measurement_status": tax.get("research_measurement_status"),
            "tax_owner_acceptance_hash_valid": tax_acceptance_hash_valid,
            "tax_specialist_confirmation_status": tax.get(
                "specialist_confirmation_status"
            ),
            "tax_vehicle_admission_authorized": False,
            "capital_deployment_authorized": False,
        },
        "blockers": sorted(set(blockers)),
    }

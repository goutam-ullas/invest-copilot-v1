"""Reusable owner configuration for foundation-stage fund work.

Profiles contain mandate facts and database lookup references, never broker
credentials. A new owner should require a new validated JSON profile, not
source-code changes to the foundation audits.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping


OWNER_PROFILE_SCHEMA_VERSION = "1.3"
DEFAULT_OWNER_PROFILE_PATH = (
    Path(__file__).resolve().parents[2]
    / "config"
    / "fund_owners"
    / "pilot_project_owner_personal_fund.json"
)
_PROHIBITED_KEY_PARTS = ("password", "secret", "token", "api_key", "private_key")
INSTRUMENT_CATEGORIES = (
    "individual_public_stocks",
    "etfs_and_mutual_funds",
    "government_and_corporate_bonds",
    "gold_and_commodities",
    "reits",
    "cryptoassets",
    "private_and_illiquid_investments",
    "short_selling",
    "margin_and_leverage",
    "options",
    "futures_and_other_derivatives",
)
PERMISSION_STATUSES = {"allowed_subject_to_policy_and_gates", "research_only", "prohibited"}


@dataclass(frozen=True)
class OwnerProfile:
    profile_id: str
    owner_reference: str
    beneficial_owner_type: str
    primary_portfolio_email: str
    capital_scope_mode: str
    exact_deployable_capital: float | None
    planning_range_currency: str
    planning_range_upper_reference: float | None
    planning_range_binding: bool
    base_currency: str
    tax_residence_country_code: str
    tax_residence_label: str
    other_tax_jurisdictions: tuple[str, ...]
    account_owner_is_taxpayer: bool
    liabilities_confirmed: bool
    relevant_liabilities: tuple[Mapping[str, Any], ...]
    liquidity_needs_confirmed: bool
    planned_withdrawals: tuple[Mapping[str, Any], ...]
    minimum_owner_liquidity_reserve_amount: float
    minimum_owner_liquidity_reserve_currency: str
    emergency_reserve_location: str
    primary_objective: str
    objective_currency: str
    measurement_horizon_years: int
    cash_hurdle_reference: str
    cash_hurdle_spread: float
    inflation_hurdle_reference: str
    inflation_hurdle_spread: float
    evaluation_rolling_years: int
    evaluate_complete_market_cycles: bool
    target_annualized_volatility: float
    hard_annualized_volatility_ceiling: float
    portfolio_drawdown_review_limit: float
    pilot_drawdown_stop_and_review: float
    single_issuer_limit_after_transition: float
    leverage_requires_separate_approval: bool
    derivatives_require_separate_approval: bool
    shorting_requires_separate_approval: bool
    owner_is_sole_decision_maker: bool
    owner_is_sole_execution_authority: bool
    other_owners_or_approval_authorities: tuple[str, ...]
    instrument_permissions: Mapping[str, str]
    legal_structure: str
    additional_capital_source: str
    future_owner_structure: str
    pooled_outside_capital_intended: bool
    review_model_type: str
    review_is_advisory_only: bool
    owner_has_final_decision_authority: bool
    separate_review_task_required: bool
    frozen_evidence_required: bool
    written_findings_and_disposition_required: bool
    review_cannot_substitute_for: tuple[str, ...]
    review_required_before: tuple[str, ...]
    custodians: tuple[Mapping[str, Any], ...]
    source_path: str

    def mandate_inputs(self):
        """Translate confirmed profile facts into the existing policy boundary."""
        from .policy import MandateInputs

        return MandateInputs(
            capital=self.exact_deployable_capital,
            base_currency=self.base_currency,
            tax_jurisdiction=self.tax_residence_country_code,
            liabilities_confirmed=self.liabilities_confirmed,
            liquidity_needs_confirmed=self.liquidity_needs_confirmed,
        )


def _find_prohibited_keys(value: Any, prefix: str = "") -> list[str]:
    found: list[str] = []
    if isinstance(value, Mapping):
        for key, child in value.items():
            path = f"{prefix}.{key}" if prefix else str(key)
            normalized = str(key).lower()
            if any(part in normalized for part in _PROHIBITED_KEY_PARTS):
                found.append(path)
            found.extend(_find_prohibited_keys(child, path))
    elif isinstance(value, list):
        for index, child in enumerate(value):
            found.extend(_find_prohibited_keys(child, f"{prefix}[{index}]"))
    return found


def _required_mapping(payload: Mapping[str, Any], key: str) -> Mapping[str, Any]:
    value = payload.get(key)
    if not isinstance(value, Mapping):
        raise ValueError(f"owner profile requires object: {key}")
    return value


def validate_owner_profile(payload: Mapping[str, Any]) -> tuple[str, ...]:
    issues: list[str] = []
    if payload.get("schema_version") != OWNER_PROFILE_SCHEMA_VERSION:
        issues.append("unsupported_schema_version")
    if not str(payload.get("profile_id") or "").strip():
        issues.append("profile_id_required")
    prohibited = _find_prohibited_keys(payload)
    issues.extend(f"credential_key_prohibited:{path}" for path in prohibited)

    try:
        owner = _required_mapping(payload, "owner")
        mandate = _required_mapping(payload, "mandate")
        capital = _required_mapping(mandate, "capital_scope")
        planning = _required_mapping(capital, "planning_range")
        tax = _required_mapping(mandate, "tax")
        objective = _required_mapping(mandate, "objective")
        risk = _required_mapping(mandate, "risk_limits")
    except ValueError as exc:
        issues.append(str(exc))
        return tuple(issues)

    if not str(owner.get("reference") or "").strip():
        issues.append("owner_reference_required")
    if not str(owner.get("beneficial_owner_type") or "").strip():
        issues.append("beneficial_owner_type_required")
    if capital.get("mode") not in {
        "starting_portfolios_only",
        "starting_portfolios_plus_future_committed_capital",
        "enumerated_accounts_and_cash",
    }:
        issues.append("invalid_capital_scope_mode")
    exact = capital.get("exact_deployable_capital")
    if exact is not None and (not isinstance(exact, (int, float)) or exact <= 0):
        issues.append("invalid_exact_deployable_capital")
    upper = planning.get("upper_reference")
    if upper is not None and (not isinstance(upper, (int, float)) or upper <= 0):
        issues.append("invalid_planning_range_upper_reference")
    if not isinstance(planning.get("binding"), bool):
        issues.append("planning_range_binding_boolean_required")
    for field, value in (
        ("base_currency", mandate.get("base_currency")),
        ("planning_range_currency", planning.get("currency")),
    ):
        if len(str(value or "").strip()) != 3:
            issues.append(f"invalid_{field}")
    if len(str(tax.get("residence_country_code") or "").strip()) != 2:
        issues.append("invalid_tax_residence_country_code")
    if not str(tax.get("residence_label") or "").strip():
        issues.append("tax_residence_label_required")
    if not isinstance(tax.get("other_jurisdictions"), list):
        issues.append("other_tax_jurisdictions_list_required")
    if not isinstance(tax.get("account_owner_is_taxpayer"), bool):
        issues.append("account_owner_is_taxpayer_boolean_required")
    if objective.get("primary") != "maximize_after_cost_after_tax_real_geometric_return":
        issues.append("invalid_primary_objective")
    if str(objective.get("currency") or "").upper() != str(mandate.get("base_currency") or "").upper():
        issues.append("objective_currency_must_match_base_currency")
    horizon = objective.get("measurement_horizon_years")
    if not isinstance(horizon, int) or isinstance(horizon, bool) or horizon <= 0:
        issues.append("invalid_measurement_horizon_years")
    for name in ("cash_hurdle", "inflation_hurdle"):
        hurdle = objective.get(name)
        if not isinstance(hurdle, Mapping):
            issues.append(f"{name}_object_required")
            continue
        if not str(hurdle.get("reference") or "").strip():
            issues.append(f"{name}_reference_required")
        spread = hurdle.get("annualized_spread")
        if not isinstance(spread, (int, float)) or isinstance(spread, bool) or spread < 0:
            issues.append(f"invalid_{name}_annualized_spread")
    evaluation = objective.get("evaluation")
    if not isinstance(evaluation, Mapping):
        issues.append("objective_evaluation_object_required")
    else:
        rolling = evaluation.get("rolling_years")
        if not isinstance(rolling, int) or isinstance(rolling, bool) or rolling <= 0:
            issues.append("invalid_evaluation_rolling_years")
        if not isinstance(evaluation.get("complete_market_cycles"), bool):
            issues.append("complete_market_cycles_boolean_required")
    risk_fraction_fields = (
        "target_annualized_volatility",
        "hard_annualized_volatility_ceiling",
        "portfolio_drawdown_review_limit",
        "pilot_drawdown_stop_and_review",
        "single_issuer_limit_after_transition",
    )
    for field in risk_fraction_fields:
        value = risk.get(field)
        if not isinstance(value, (int, float)) or isinstance(value, bool) or not 0 < value < 1:
            issues.append(f"invalid_{field}")
    target_vol = risk.get("target_annualized_volatility")
    ceiling_vol = risk.get("hard_annualized_volatility_ceiling")
    if (
        isinstance(target_vol, (int, float))
        and not isinstance(target_vol, bool)
        and isinstance(ceiling_vol, (int, float))
        and not isinstance(ceiling_vol, bool)
        and target_vol > ceiling_vol
    ):
        issues.append("target_volatility_exceeds_hard_ceiling")
    for field in (
        "leverage_requires_separate_approval",
        "derivatives_require_separate_approval",
        "shorting_requires_separate_approval",
    ):
        if risk.get(field) is not True:
            issues.append(f"{field}_must_be_true")
    liabilities = mandate.get("liabilities")
    if not isinstance(liabilities, Mapping):
        issues.append("liabilities_object_required")
    else:
        if not isinstance(liabilities.get("confirmed"), bool):
            issues.append("liabilities_confirmed_boolean_required")
        if not isinstance(liabilities.get("relevant_obligations"), list):
            issues.append("relevant_obligations_list_required")
    liquidity = mandate.get("liquidity")
    if not isinstance(liquidity, Mapping):
        issues.append("liquidity_object_required")
    else:
        if not isinstance(liquidity.get("confirmed"), bool):
            issues.append("liquidity_needs_confirmed_boolean_required")
        if not isinstance(liquidity.get("planned_withdrawals_next_24_months"), list):
            issues.append("planned_withdrawals_list_required")
        reserve = liquidity.get("minimum_owner_reserve")
        if not isinstance(reserve, Mapping):
            issues.append("minimum_owner_reserve_object_required")
        else:
            amount = reserve.get("amount")
            if not isinstance(amount, (int, float)) or amount < 0:
                issues.append("invalid_minimum_owner_reserve_amount")
            if len(str(reserve.get("currency") or "")) != 3:
                issues.append("invalid_minimum_owner_reserve_currency")
        if liquidity.get("emergency_reserve_location") not in {"inside_mandate", "outside_mandate", "mixed"}:
            issues.append("invalid_emergency_reserve_location")

    portfolios = payload.get("starting_portfolios")
    if not isinstance(portfolios, list) or not portfolios:
        issues.append("starting_portfolio_required")
    else:
        primary = [item for item in portfolios if isinstance(item, Mapping) and item.get("primary") is True]
        if len(primary) != 1:
            issues.append("exactly_one_primary_starting_portfolio_required")
        else:
            lookup = primary[0].get("lookup")
            if not isinstance(lookup, Mapping) or lookup.get("type") != "email" or not lookup.get("value"):
                issues.append("primary_starting_portfolio_email_lookup_required")
    if not isinstance(payload.get("custodians"), list):
        issues.append("custodians_list_required")
    governance = payload.get("governance")
    if not isinstance(governance, Mapping):
        issues.append("governance_object_required")
    else:
        if not isinstance(governance.get("owner_is_sole_decision_maker"), bool):
            issues.append("sole_decision_maker_boolean_required")
        if not isinstance(governance.get("owner_is_sole_execution_authority"), bool):
            issues.append("sole_execution_authority_boolean_required")
        if not isinstance(governance.get("other_owners_or_approval_authorities"), list):
            issues.append("other_authorities_list_required")
        review = governance.get("independent_review")
        if not isinstance(review, Mapping):
            issues.append("independent_review_object_required")
        else:
            if review.get("model") != "process_separated_codex_adversarial_review":
                issues.append("invalid_independent_review_model")
            for field in (
                "advisory_only",
                "owner_final_decision_authority",
                "separate_task_required",
                "frozen_evidence_required",
                "written_findings_and_disposition_required",
            ):
                if review.get(field) is not True:
                    issues.append(f"independent_review_{field}_must_be_true")
            for field in ("cannot_substitute_for", "required_before"):
                if not isinstance(review.get(field), list) or not review.get(field):
                    issues.append(f"independent_review_{field}_nonempty_list_required")
    permissions = payload.get("instrument_permissions")
    if not isinstance(permissions, Mapping):
        issues.append("instrument_permissions_object_required")
    else:
        missing = set(INSTRUMENT_CATEGORIES) - set(permissions)
        extra = set(permissions) - set(INSTRUMENT_CATEGORIES)
        if missing:
            issues.append("missing_instrument_permissions:" + ",".join(sorted(missing)))
        if extra:
            issues.append("unexpected_instrument_permissions:" + ",".join(sorted(extra)))
        for category, status in permissions.items():
            if status not in PERMISSION_STATUSES:
                issues.append(f"invalid_instrument_permission:{category}")
    structure = payload.get("structure")
    if not isinstance(structure, Mapping):
        issues.append("structure_object_required")
    else:
        if structure.get("legal_structure") not in {
            "personal_individual_brokerage_mandate",
            "legal_entity_own_capital_mandate",
            "pooled_fund",
        }:
            issues.append("invalid_legal_structure")
        if structure.get("additional_capital_source") not in {
            "same_owner_only",
            "same_legal_owner_only",
            "outside_capital_subject_to_new_structure",
        }:
            issues.append("invalid_additional_capital_source")
        if structure.get("future_owner_structure") not in {"separate_owner_mandates", "pooled_vehicle"}:
            issues.append("invalid_future_owner_structure")
        if not isinstance(structure.get("pooled_outside_capital_intended"), bool):
            issues.append("pooled_outside_capital_intended_boolean_required")
    return tuple(issues)


def load_owner_profile(path: str | Path = DEFAULT_OWNER_PROFILE_PATH) -> OwnerProfile:
    source = Path(path).expanduser().resolve()
    payload = json.loads(source.read_text(encoding="utf-8"))
    issues = validate_owner_profile(payload)
    if issues:
        raise ValueError("invalid owner profile: " + "; ".join(issues))
    owner = payload["owner"]
    mandate = payload["mandate"]
    capital = mandate["capital_scope"]
    planning = capital["planning_range"]
    tax = mandate["tax"]
    liabilities = mandate["liabilities"]
    liquidity = mandate["liquidity"]
    objective = mandate["objective"]
    cash_hurdle = objective["cash_hurdle"]
    inflation_hurdle = objective["inflation_hurdle"]
    evaluation = objective["evaluation"]
    risk = mandate["risk_limits"]
    reserve = liquidity["minimum_owner_reserve"]
    governance = payload["governance"]
    review = governance["independent_review"]
    structure = payload["structure"]
    primary = next(item for item in payload["starting_portfolios"] if item["primary"] is True)
    return OwnerProfile(
        profile_id=str(payload["profile_id"]),
        owner_reference=str(owner["reference"]),
        beneficial_owner_type=str(owner["beneficial_owner_type"]),
        primary_portfolio_email=str(primary["lookup"]["value"]).strip().lower(),
        capital_scope_mode=str(capital["mode"]),
        exact_deployable_capital=(
            float(capital["exact_deployable_capital"])
            if capital.get("exact_deployable_capital") is not None else None
        ),
        planning_range_currency=str(planning["currency"]).upper(),
        planning_range_upper_reference=(
            float(planning["upper_reference"])
            if planning.get("upper_reference") is not None else None
        ),
        planning_range_binding=bool(planning["binding"]),
        base_currency=str(mandate["base_currency"]).upper(),
        tax_residence_country_code=str(tax["residence_country_code"]).upper(),
        tax_residence_label=str(tax["residence_label"]),
        other_tax_jurisdictions=tuple(str(item) for item in tax["other_jurisdictions"]),
        account_owner_is_taxpayer=bool(tax["account_owner_is_taxpayer"]),
        liabilities_confirmed=bool(liabilities["confirmed"]),
        relevant_liabilities=tuple(dict(item) for item in liabilities["relevant_obligations"]),
        liquidity_needs_confirmed=bool(liquidity["confirmed"]),
        planned_withdrawals=tuple(dict(item) for item in liquidity["planned_withdrawals_next_24_months"]),
        minimum_owner_liquidity_reserve_amount=float(reserve["amount"]),
        minimum_owner_liquidity_reserve_currency=str(reserve["currency"]).upper(),
        emergency_reserve_location=str(liquidity["emergency_reserve_location"]),
        primary_objective=str(objective["primary"]),
        objective_currency=str(objective["currency"]).upper(),
        measurement_horizon_years=int(objective["measurement_horizon_years"]),
        cash_hurdle_reference=str(cash_hurdle["reference"]),
        cash_hurdle_spread=float(cash_hurdle["annualized_spread"]),
        inflation_hurdle_reference=str(inflation_hurdle["reference"]),
        inflation_hurdle_spread=float(inflation_hurdle["annualized_spread"]),
        evaluation_rolling_years=int(evaluation["rolling_years"]),
        evaluate_complete_market_cycles=bool(evaluation["complete_market_cycles"]),
        target_annualized_volatility=float(risk["target_annualized_volatility"]),
        hard_annualized_volatility_ceiling=float(risk["hard_annualized_volatility_ceiling"]),
        portfolio_drawdown_review_limit=float(risk["portfolio_drawdown_review_limit"]),
        pilot_drawdown_stop_and_review=float(risk["pilot_drawdown_stop_and_review"]),
        single_issuer_limit_after_transition=float(risk["single_issuer_limit_after_transition"]),
        leverage_requires_separate_approval=bool(risk["leverage_requires_separate_approval"]),
        derivatives_require_separate_approval=bool(risk["derivatives_require_separate_approval"]),
        shorting_requires_separate_approval=bool(risk["shorting_requires_separate_approval"]),
        owner_is_sole_decision_maker=bool(governance["owner_is_sole_decision_maker"]),
        owner_is_sole_execution_authority=bool(governance["owner_is_sole_execution_authority"]),
        other_owners_or_approval_authorities=tuple(
            str(item) for item in governance["other_owners_or_approval_authorities"]
        ),
        instrument_permissions=dict(payload["instrument_permissions"]),
        legal_structure=str(structure["legal_structure"]),
        additional_capital_source=str(structure["additional_capital_source"]),
        future_owner_structure=str(structure["future_owner_structure"]),
        pooled_outside_capital_intended=bool(structure["pooled_outside_capital_intended"]),
        review_model_type=str(review["model"]),
        review_is_advisory_only=bool(review["advisory_only"]),
        owner_has_final_decision_authority=bool(review["owner_final_decision_authority"]),
        separate_review_task_required=bool(review["separate_task_required"]),
        frozen_evidence_required=bool(review["frozen_evidence_required"]),
        written_findings_and_disposition_required=bool(
            review["written_findings_and_disposition_required"]
        ),
        review_cannot_substitute_for=tuple(str(item) for item in review["cannot_substitute_for"]),
        review_required_before=tuple(str(item) for item in review["required_before"]),
        custodians=tuple(dict(item) for item in payload["custodians"]),
        source_path=str(source),
    )

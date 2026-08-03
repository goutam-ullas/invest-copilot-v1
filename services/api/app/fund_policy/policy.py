"""Executable policy-portfolio specification for master-plan v2.

This module encodes planning policy, validation gates, and exposure-accounting
rules. It does not select securities, authorize capital, or provide trading
advice. Percentages are decimal fractions of NAV unless explicitly identified
as notional, risk contribution, or annual premium.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
import math
from typing import Any, Iterable


POLICY_VERSION = "master-plan-v3.0-2026-08-03"
POLICY_PURPOSE = "planning_policy_not_trading_advice"
_TOLERANCE = 1e-9


@dataclass(frozen=True)
class Band:
    minimum: float
    target: float
    maximum: float
    unit: str


@dataclass(frozen=True)
class NavSleeve:
    sleeve_id: str
    label: str
    role: str
    band: Band
    liquid_collateral_eligible: bool = False
    authorization_status: str = "model_eligible"


@dataclass(frozen=True)
class AumTier:
    tier_id: str
    minimum_aum: float
    maximum_aum: float
    minimum_inclusive: bool
    maximum_inclusive: bool
    nav_allocation: tuple[NavSleeve, ...]
    direct_futures_permitted: bool
    maximum_single_issuer_nav: float
    maximum_equity_nav: float


@dataclass(frozen=True)
class MandateInputs:
    """Facts that must be confirmed before policy approval can be considered."""

    capital: float | None = None
    base_currency: str | None = None
    tax_jurisdiction: str | None = None
    liabilities_confirmed: bool = False
    liquidity_needs_confirmed: bool = False
    primary_objective: str | None = None
    objective_currency: str | None = None
    measurement_horizon_years: int | None = None
    cash_hurdle_reference: str | None = None
    cash_hurdle_spread: float | None = None
    inflation_hurdle_reference: str | None = None
    inflation_hurdle_spread: float | None = None
    evaluation_rolling_years: int | None = None
    evaluate_complete_market_cycles: bool | None = None
    target_annualized_volatility: float | None = None
    hard_annualized_volatility_ceiling: float | None = None
    portfolio_drawdown_review_limit: float | None = None
    pilot_drawdown_stop_and_review: float | None = None
    single_issuer_limit_after_transition: float | None = None
    leverage_requires_separate_approval: bool | None = None
    derivatives_require_separate_approval: bool | None = None
    shorting_requires_separate_approval: bool | None = None


@dataclass(frozen=True)
class ValidationIssue:
    code: str
    field: str
    message: str

    def to_dict(self) -> dict[str, str]:
        return asdict(self)


@dataclass(frozen=True)
class PolicySnapshot:
    policy_version: str
    purpose: str
    status: str
    inputs: MandateInputs
    aum_tier: AumTier | None
    nav_allocation: tuple[NavSleeve, ...]
    futures_collateral: Band
    overlay_gross_notional: Band
    portfolio_volatility: Band
    annual_option_premium: Band
    risk_budget: dict[str, Any]
    policy_benchmark: dict[str, Any]
    cash_plus_hurdle: dict[str, Any]
    caps: dict[str, float] | None
    authorization: dict[str, Any]
    validation_errors: tuple[ValidationIssue, ...]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _sleeve(
    sleeve_id: str,
    label: str,
    role: str,
    minimum: float,
    target: float,
    maximum: float,
    collateral_eligible: bool = False,
    authorization_status: str = "model_eligible",
) -> NavSleeve:
    return NavSleeve(
        sleeve_id=sleeve_id,
        label=label,
        role=role,
        band=Band(minimum, target, maximum, "funded_nav"),
        liquid_collateral_eligible=collateral_eligible,
        authorization_status=authorization_status,
    )


TIER_1_NAV: tuple[NavSleeve, ...] = (
    _sleeve("liquidity_collateral_reserve", "Treasury-bill liquidity reserve", "liquidity", 0.10, 0.15, 0.25, True),
    _sleeve("global_equity_core", "Diversified global equity core", "growth", 0.45, 0.55, 0.60),
    _sleeve("active_long_only", "Active long-only", "alpha", 0.00, 0.00, 0.05, authorization_status="evidence_required"),
    _sleeve("nominal_treasuries", "Intermediate nominal Treasuries", "diversification", 0.05, 0.10, 0.15, True),
    _sleeve("tips", "TIPS", "diversification", 0.05, 0.10, 0.15, True),
    _sleeve("gold", "Gold", "hedge", 0.05, 0.075, 0.10),
    _sleeve("broad_commodities", "Broad commodities", "hedge", 0.00, 0.025, 0.05),
    _sleeve("funded_trend_vehicle", "Funded trend vehicle", "diversification", 0.00, 0.00, 0.05, authorization_status="evidence_required"),
    _sleeve("hedge_premium_reserve", "Hedge-premium reserve", "hedge", 0.00, 0.00, 0.01, True, "evidence_required"),
    _sleeve("research_transition_reserve", "Research and transition reserve", "research", 0.00, 0.00, 0.05, True),
)

TIER_2_NAV: tuple[NavSleeve, ...] = (
    _sleeve("liquidity_collateral_reserve", "Treasury-bill liquidity reserve", "liquidity", 0.08, 0.125, 0.20, True),
    _sleeve("global_equity_core", "Diversified global equity core", "growth", 0.40, 0.50, 0.55),
    _sleeve("active_long_only", "Active long-only", "alpha", 0.00, 0.05, 0.08, authorization_status="evidence_required"),
    _sleeve("nominal_treasuries", "Intermediate nominal Treasuries", "diversification", 0.05, 0.10, 0.15, True),
    _sleeve("tips", "TIPS", "diversification", 0.05, 0.10, 0.15, True),
    _sleeve("gold", "Gold", "hedge", 0.05, 0.075, 0.10),
    _sleeve("broad_commodities", "Broad commodities", "hedge", 0.00, 0.025, 0.05),
    _sleeve("funded_trend_vehicle", "Funded trend vehicle", "diversification", 0.00, 0.025, 0.05, authorization_status="evidence_required"),
    _sleeve("hedge_premium_reserve", "Hedge-premium reserve", "hedge", 0.00, 0.00, 0.01, True, "evidence_required"),
    _sleeve("research_transition_reserve", "Research and transition reserve", "research", 0.00, 0.00, 0.05, True),
)

AUM_TIERS: tuple[AumTier, ...] = (
    AumTier(
        tier_id="tier_1_below_500k",
        minimum_aum=0.0,
        maximum_aum=500_000.0,
        minimum_inclusive=False,
        maximum_inclusive=False,
        nav_allocation=TIER_1_NAV,
        direct_futures_permitted=False,
        maximum_single_issuer_nav=0.05,
        maximum_equity_nav=0.55,
    ),
    AumTier(
        tier_id="tier_2_500k_to_1m",
        minimum_aum=500_000.0,
        maximum_aum=1_000_000.0,
        minimum_inclusive=True,
        maximum_inclusive=True,
        nav_allocation=TIER_2_NAV,
        direct_futures_permitted=False,
        maximum_single_issuer_nav=0.05,
        maximum_equity_nav=0.55,
    ),
)

# Direct futures are not authorized for this mandate. These quantities remain
# explicit so a future, separately approved derivatives policy cannot be
# confused with funded NAV.
FUTURES_COLLATERAL = Band(0.00, 0.00, 0.00, "nav_reserved_subset")
OVERLAY_GROSS_NOTIONAL = Band(0.00, 0.00, 0.00, "gross_notional_over_nav")
PORTFOLIO_VOLATILITY = Band(0.00, 0.08, 0.10, "annualized_volatility")
ANNUAL_OPTION_PREMIUM = Band(0.00, 0.00, 0.005, "annual_premium_over_nav")
ABSOLUTE_OPTION_PREMIUM_CEILING = 0.02

RISK_BUDGET: dict[str, Any] = {
    "status": "pending_scenario_validation_and_owner_approval_after_codex_challenge",
    "accounting_unit": "share_of_total_portfolio_risk",
    "required_measures": [
        "forecast_volatility_contribution",
        "realized_volatility_contribution",
        "expected_shortfall_contribution",
        "scenario_loss_contribution",
    ],
    "portfolio_volatility_target": 0.08,
    "portfolio_volatility_ceiling": 0.10,
    "portfolio_drawdown_limit": 0.20,
    "first_real_capital_pilot_stop_and_review": 0.15,
    "sleeve_risk_budgets": {},
}

POLICY_BENCHMARK: dict[str, Any] = {
    "benchmark_id": "master_plan_v3_tier_1_strategic_composite",
    "status": "provisional_pending_policy_approval",
    "scope": "tier_1_strategic_target_before_regime_tilts",
    "linking_policy": "link_history_when_approved_weights_change_without_rewriting_prior_policy",
    "components": [
        {"benchmark": "MSCI ACWI Net Total Return", "weight": 0.55},
        {"benchmark": "FTSE 3-Month U.S. Treasury Bill Index", "weight": 0.15},
        {"benchmark": "Bloomberg U.S. Treasury 7-10 Year Index", "weight": 0.10},
        {"benchmark": "Bloomberg U.S. TIPS 1-10 Year Index", "weight": 0.10},
        {"benchmark": "LBMA Gold Price PM in USD", "weight": 0.075},
        {"benchmark": "Bloomberg Commodity Total Return Index", "weight": 0.025},
    ],
    "portfolio_cost_attribution": {
        "actual_hedge_premium_spend": {
            "benchmark_treatment": "excluded_from_benchmark_return",
            "portfolio_treatment": "reported_separately_as_cost_and_attribution_item",
            "unit": "annual_premium_over_nav",
        },
    },
    "secondary_comparators": [
        "60/40 MSCI ACWI/U.S. Treasury portfolio",
        "starting account",
    ],
}

CASH_PLUS_HURDLE: dict[str, Any] = {
    "cash_proxy": "policy_currency_cash_or_short_government_bills",
    "annualized_spread": 0.025,
    "measurement_window_years": 7,
    "measurement_period": "rolling_seven_years_and_complete_market_cycles",
    "basis": "after_cost_after_tax_policy_currency_geometric_return",
    "inflation_proxy": "owner_residence_or_policy_currency_inflation",
    "inflation_annualized_spread": 0.03,
    "comparison": "annualized_geometric_return",
}

AUTHORIZATION_POLICY: dict[str, Any] = {
    "automatic_authorization": False,
    "capital_deployment_authorized": False,
    "model_allocation_available": True,
    "trade_execution_authorized": False,
    "tier_movement_authorizes_sleeves": False,
    "unresolved_sleeve_destination": "liquidity_or_diversified_core_subject_to_approved_ips",
    "required_before_account_implementation": [
        "account_truth_sufficient_for_safe_sequencing",
        "approved_investment_policy_statement",
        "approved_policy_benchmark_and_risk_limits",
        "tax_aware_transition",
        "owner_approval_after_codex_challenge_for_active_or_hedge_sleeves",
    ],
}


def policy_for_aum(aum: float) -> AumTier | None:
    """Return a configured v3 tier; larger AUM requires a separately defined tier."""
    if (
        not isinstance(aum, (int, float))
        or isinstance(aum, bool)
        or not math.isfinite(aum)
        or aum <= 0
        or aum > 1_000_000
    ):
        return None
    return AUM_TIERS[0] if aum < 500_000 else AUM_TIERS[1]


def _validate_band(name: str, band: Band) -> list[ValidationIssue]:
    issues: list[ValidationIssue] = []
    if band.minimum < 0 or band.maximum < 0:
        issues.append(ValidationIssue("negative_band", name, "Band values cannot be negative."))
    if not band.minimum <= band.target <= band.maximum:
        issues.append(ValidationIssue("invalid_band_order", name, "Band must satisfy minimum <= target <= maximum."))
    return issues


def _sum_targets(items: Iterable[NavSleeve]) -> float:
    return sum(item.band.target for item in items)


def _validate_tier(tier: AumTier) -> list[ValidationIssue]:
    issues: list[ValidationIssue] = []
    prefix = f"aum_tiers.{tier.tier_id}"
    for sleeve in tier.nav_allocation:
        issues.extend(_validate_band(f"{prefix}.{sleeve.sleeve_id}", sleeve.band))
        if sleeve.band.unit != "funded_nav":
            issues.append(ValidationIssue("invalid_nav_unit", sleeve.sleeve_id, "Funded NAV sleeves must use the funded_nav unit."))
        if sleeve.authorization_status not in {"model_eligible", "evidence_required"}:
            issues.append(ValidationIssue("invalid_sleeve_status", sleeve.sleeve_id, "Sleeves must be model eligible or require evidence."))
    if abs(_sum_targets(tier.nav_allocation) - 1.0) > _TOLERANCE:
        issues.append(ValidationIssue("nav_targets_do_not_sum_to_one", prefix, "Tier funded-NAV targets must sum to 100%."))
    if sum(s.band.minimum for s in tier.nav_allocation) > 1.0 + _TOLERANCE:
        issues.append(ValidationIssue("nav_minimums_exceed_nav", prefix, "Funded-NAV minimums cannot exceed 100%."))
    if sum(s.band.maximum for s in tier.nav_allocation) < 1.0 - _TOLERANCE:
        issues.append(ValidationIssue("nav_maximums_below_nav", prefix, "Funded-NAV maximums must permit a 100% allocation."))
    if tier.direct_futures_permitted:
        issues.append(ValidationIssue("direct_futures_not_authorized", prefix, "Master-plan v3 does not authorize direct futures within the current mandate."))
    return issues


def validate_policy_definition(
    aum_tiers: tuple[AumTier, ...] = AUM_TIERS,
    futures_collateral: Band = FUTURES_COLLATERAL,
    overlay_gross_notional: Band = OVERLAY_GROSS_NOTIONAL,
    portfolio_volatility: Band = PORTFOLIO_VOLATILITY,
    annual_option_premium: Band = ANNUAL_OPTION_PREMIUM,
    benchmark: dict[str, Any] = POLICY_BENCHMARK,
    authorization: dict[str, Any] = AUTHORIZATION_POLICY,
) -> list[ValidationIssue]:
    """Validate v3 consistency, accounting separation, and execution authority."""
    issues: list[ValidationIssue] = []
    if len(aum_tiers) != 2:
        issues.append(ValidationIssue("invalid_tier_count", "aum_tiers", "The current initial architecture must have exactly two configured tiers."))
    for tier in aum_tiers:
        issues.extend(_validate_tier(tier))

    if len(aum_tiers) == 2:
        first, second = aum_tiers
        if not (
            first.minimum_aum == 0.0
            and first.maximum_aum == 500_000.0
            and not first.minimum_inclusive
            and not first.maximum_inclusive
            and second.minimum_aum == 500_000.0
            and second.maximum_aum == 1_000_000.0
            and second.minimum_inclusive
            and second.maximum_inclusive
        ):
            issues.append(ValidationIssue("invalid_tier_boundaries", "aum_tiers", "Tiers must be <500K and 500K-1M inclusive."))
        first_ids = tuple(s.sleeve_id for s in first.nav_allocation)
        second_ids = tuple(s.sleeve_id for s in second.nav_allocation)
        if first_ids != second_ids or len(first_ids) != 10:
            issues.append(ValidationIssue("inconsistent_tier_sleeves", "aum_tiers", "Both tiers must contain the same ten master-plan v3 sleeves."))

    for name, band in (
        ("futures_collateral", futures_collateral),
        ("overlay_gross_notional", overlay_gross_notional),
        ("portfolio_volatility", portfolio_volatility),
        ("annual_option_premium", annual_option_premium),
    ):
        issues.extend(_validate_band(name, band))
    if futures_collateral.unit != "nav_reserved_subset":
        issues.append(ValidationIssue("collateral_must_be_subset", "futures_collateral", "Collateral must be a reserved subset of funded NAV."))
    if overlay_gross_notional.unit != "gross_notional_over_nav":
        issues.append(ValidationIssue("invalid_notional_unit", "overlay_gross_notional", "Derivative notional must remain outside funded-NAV weights."))
    if annual_option_premium.unit != "annual_premium_over_nav":
        issues.append(ValidationIssue("invalid_premium_unit", "annual_option_premium", "Option premium must be annual spend over NAV."))
    if futures_collateral.maximum != 0 or overlay_gross_notional.maximum != 0:
        issues.append(ValidationIssue("derivatives_require_separate_policy", "derivatives", "Current policy cannot authorize direct-futures collateral or derivative notional."))
    if annual_option_premium.maximum > 0.005 + _TOLERANCE:
        issues.append(ValidationIssue("initial_premium_ceiling_exceeded", "annual_option_premium", "Initial annual option-premium ceiling is 0.50% of NAV."))

    benchmark_weight = sum(float(component["weight"]) for component in benchmark.get("components", []))
    if abs(benchmark_weight - 1.0) > _TOLERANCE:
        issues.append(ValidationIssue("benchmark_does_not_sum_to_one", "policy_benchmark", "Benchmark component weights must sum to 100%."))
    if benchmark.get("status") != "provisional_pending_policy_approval":
        issues.append(ValidationIssue("benchmark_not_provisional", "policy_benchmark", "The master-plan v3 benchmark remains provisional."))
    benchmark_names = [component.get("benchmark", "") for component in benchmark.get("components", [])]
    if any("hedge-premium spend" in name.lower() for name in benchmark_names):
        issues.append(ValidationIssue("endogenous_benchmark_component", "policy_benchmark", "Actual hedge-premium spend cannot alter benchmark returns."))
    hedge_attribution = benchmark.get("portfolio_cost_attribution", {}).get("actual_hedge_premium_spend", {})
    if hedge_attribution.get("benchmark_treatment") != "excluded_from_benchmark_return":
        issues.append(ValidationIssue("missing_hedge_cost_separation", "policy_benchmark", "Hedge-premium spend must be excluded from the benchmark and reported separately."))
    if authorization.get("automatic_authorization") is not False or authorization.get("capital_deployment_authorized") is not False:
        issues.append(ValidationIssue("automatic_authorization", "authorization", "Policy construction cannot authorize capital deployment."))
    return issues


def validate_mandate(inputs: MandateInputs) -> list[ValidationIssue]:
    issues: list[ValidationIssue] = []
    if inputs.capital is None:
        issues.append(ValidationIssue("required", "capital", "Confirm deployable capital."))
    elif (
        not isinstance(inputs.capital, (int, float))
        or isinstance(inputs.capital, bool)
        or not math.isfinite(inputs.capital)
    ):
        issues.append(ValidationIssue("invalid_capital", "capital", "Deployable capital must be a finite number."))
    elif inputs.capital <= 0:
        issues.append(ValidationIssue("invalid_capital", "capital", "Deployable capital must be greater than zero."))
    elif inputs.capital > 1_000_000:
        issues.append(ValidationIssue(
            "outside_configured_aum_tiers",
            "capital",
            "Capital exceeds the currently implemented tiers; define and approve an additional tier before model allocation.",
        ))
    if not isinstance(inputs.base_currency, str) or not inputs.base_currency.strip():
        issues.append(ValidationIssue("required", "base_currency", "Confirm the policy base currency."))
    elif len(inputs.base_currency.strip()) != 3 or not inputs.base_currency.strip().isalpha():
        issues.append(ValidationIssue("invalid_currency", "base_currency", "Base currency must be a three-letter code."))
    if not isinstance(inputs.tax_jurisdiction, str) or not inputs.tax_jurisdiction.strip():
        issues.append(ValidationIssue("required", "tax_jurisdiction", "Confirm the applicable tax jurisdiction."))
    elif len(inputs.tax_jurisdiction.strip()) != 2 or not inputs.tax_jurisdiction.strip().isalpha():
        issues.append(ValidationIssue("invalid", "tax_jurisdiction", "Tax jurisdiction must be a two-letter country code."))
    if not isinstance(inputs.liabilities_confirmed, bool):
        issues.append(ValidationIssue("invalid", "liabilities", "Liability confirmation must be boolean."))
    elif inputs.liabilities_confirmed is not True:
        issues.append(ValidationIssue("unconfirmed", "liabilities", "Confirm liabilities and off-portfolio obligations."))
    if not isinstance(inputs.liquidity_needs_confirmed, bool):
        issues.append(ValidationIssue("invalid", "liquidity_needs", "Liquidity confirmation must be boolean."))
    elif inputs.liquidity_needs_confirmed is not True:
        issues.append(ValidationIssue("unconfirmed", "liquidity_needs", "Confirm 24-month operating and emergency liquidity needs."))
    required_policy_fields = (
        "primary_objective",
        "objective_currency",
        "measurement_horizon_years",
        "cash_hurdle_reference",
        "cash_hurdle_spread",
        "inflation_hurdle_reference",
        "inflation_hurdle_spread",
        "evaluation_rolling_years",
        "evaluate_complete_market_cycles",
        "target_annualized_volatility",
        "hard_annualized_volatility_ceiling",
        "portfolio_drawdown_review_limit",
        "pilot_drawdown_stop_and_review",
        "single_issuer_limit_after_transition",
        "leverage_requires_separate_approval",
        "derivatives_require_separate_approval",
        "shorting_requires_separate_approval",
    )
    for field in required_policy_fields:
        if getattr(inputs, field) is None:
            issues.append(ValidationIssue("required", field, f"Confirm mandate policy field: {field}."))
    allowed_objectives = {
        "maximize_after_cost_after_tax_real_geometric_return",
        "preserve_capital_and_maximize_after_cost_real_geometric_return",
        "maximize_after_cost_nominal_geometric_return",
    }
    if inputs.primary_objective is not None and (
        not isinstance(inputs.primary_objective, str)
        or inputs.primary_objective not in allowed_objectives
    ):
        issues.append(ValidationIssue("invalid", "primary_objective", "Objective type is not supported."))
    if inputs.objective_currency is not None and (
        not isinstance(inputs.objective_currency, str)
        or len(inputs.objective_currency.strip()) != 3
        or not inputs.objective_currency.strip().isalpha()
    ):
        issues.append(ValidationIssue("invalid", "objective_currency", "Objective currency must be a three-letter code."))
    if inputs.objective_currency and inputs.base_currency and inputs.objective_currency != inputs.base_currency:
        issues.append(ValidationIssue("currency_mismatch", "objective_currency", "Objective currency must match base currency."))
    for field in ("cash_hurdle_reference", "inflation_hurdle_reference"):
        value = getattr(inputs, field)
        if value is not None and (not isinstance(value, str) or not value.strip()):
            issues.append(ValidationIssue("invalid", field, f"{field} must be a nonempty string."))
    if (
        inputs.evaluate_complete_market_cycles is not None
        and not isinstance(inputs.evaluate_complete_market_cycles, bool)
    ):
        issues.append(ValidationIssue(
            "invalid",
            "evaluate_complete_market_cycles",
            "Complete-market-cycle evaluation flag must be boolean.",
        ))
    for field in ("measurement_horizon_years", "evaluation_rolling_years"):
        value = getattr(inputs, field)
        if value is not None and (
            not isinstance(value, int) or isinstance(value, bool) or value <= 0
        ):
            issues.append(ValidationIssue("invalid", field, f"{field} must be a positive integer."))
    for field in ("cash_hurdle_spread", "inflation_hurdle_spread"):
        value = getattr(inputs, field)
        if value is not None and (
            not isinstance(value, (int, float))
            or isinstance(value, bool)
            or not math.isfinite(value)
            or value < 0
        ):
            issues.append(ValidationIssue("invalid", field, f"{field} must be finite and nonnegative."))
    for field in (
        "target_annualized_volatility",
        "hard_annualized_volatility_ceiling",
        "portfolio_drawdown_review_limit",
        "pilot_drawdown_stop_and_review",
        "single_issuer_limit_after_transition",
    ):
        value = getattr(inputs, field)
        if value is not None and (
            not isinstance(value, (int, float))
            or isinstance(value, bool)
            or not math.isfinite(value)
            or not 0 < value < 1
        ):
            issues.append(ValidationIssue("invalid", field, f"{field} must be a finite fraction between zero and one."))
    for field in (
        "leverage_requires_separate_approval",
        "derivatives_require_separate_approval",
        "shorting_requires_separate_approval",
    ):
        if getattr(inputs, field) is not None and getattr(inputs, field) is not True:
            issues.append(ValidationIssue("invalid", field, f"{field} must be true for this policy engine."))
    if (
        isinstance(inputs.target_annualized_volatility, (int, float))
        and not isinstance(inputs.target_annualized_volatility, bool)
        and math.isfinite(inputs.target_annualized_volatility)
        and isinstance(inputs.hard_annualized_volatility_ceiling, (int, float))
        and not isinstance(inputs.hard_annualized_volatility_ceiling, bool)
        and math.isfinite(inputs.hard_annualized_volatility_ceiling)
        and inputs.target_annualized_volatility > inputs.hard_annualized_volatility_ceiling
    ):
        issues.append(ValidationIssue("invalid_limit_order", "portfolio_volatility", "Target volatility cannot exceed its hard ceiling."))
    if (
        isinstance(inputs.pilot_drawdown_stop_and_review, (int, float))
        and not isinstance(inputs.pilot_drawdown_stop_and_review, bool)
        and math.isfinite(inputs.pilot_drawdown_stop_and_review)
        and isinstance(inputs.portfolio_drawdown_review_limit, (int, float))
        and not isinstance(inputs.portfolio_drawdown_review_limit, bool)
        and math.isfinite(inputs.portfolio_drawdown_review_limit)
        and inputs.pilot_drawdown_stop_and_review > inputs.portfolio_drawdown_review_limit
    ):
        issues.append(ValidationIssue("invalid_limit_order", "pilot_drawdown", "Pilot review level cannot exceed the portfolio review limit."))
    return issues


def _caps_for_tier(
    tier: AumTier | None, maximum_single_issuer_nav: float | None = None
) -> dict[str, float] | None:
    if tier is None:
        return None
    sleeves = {s.sleeve_id: s for s in tier.nav_allocation}
    return {
        "minimum_liquidity_nav": sleeves["liquidity_collateral_reserve"].band.minimum,
        "maximum_single_issuer_nav": (
            maximum_single_issuer_nav
            if maximum_single_issuer_nav is not None
            else tier.maximum_single_issuer_nav
        ),
        "maximum_equity_nav": tier.maximum_equity_nav,
        "maximum_active_nav": sleeves["active_long_only"].band.maximum,
        "maximum_funded_trend_nav": sleeves["funded_trend_vehicle"].band.maximum,
        "maximum_hedge_reserve_nav": sleeves["hedge_premium_reserve"].band.maximum,
        "maximum_annual_option_premium_nav": ANNUAL_OPTION_PREMIUM.maximum,
        "absolute_option_premium_ceiling_requiring_owner_approval_after_codex_challenge": ABSOLUTE_OPTION_PREMIUM_CEILING,
        "maximum_research_transition_nav": sleeves["research_transition_reserve"].band.maximum,
    }


def build_policy_snapshot(inputs: MandateInputs) -> PolicySnapshot:
    """Build a serializable snapshot that never authorizes capital automatically."""
    tier = policy_for_aum(inputs.capital) if inputs.capital is not None else None
    target_volatility = (
        float(inputs.target_annualized_volatility)
        if isinstance(inputs.target_annualized_volatility, (int, float))
        and not isinstance(inputs.target_annualized_volatility, bool)
        and math.isfinite(inputs.target_annualized_volatility)
        else 0.0
    )
    volatility_ceiling = (
        float(inputs.hard_annualized_volatility_ceiling)
        if isinstance(inputs.hard_annualized_volatility_ceiling, (int, float))
        and not isinstance(inputs.hard_annualized_volatility_ceiling, bool)
        and math.isfinite(inputs.hard_annualized_volatility_ceiling)
        else 0.0
    )
    portfolio_volatility = Band(
        0.0,
        target_volatility,
        volatility_ceiling,
        "annualized_volatility",
    )
    issues = validate_mandate(inputs) + validate_policy_definition(
        portfolio_volatility=portfolio_volatility
    )
    risk_budget = {
        **RISK_BUDGET,
        "portfolio_volatility_target": inputs.target_annualized_volatility,
        "portfolio_volatility_ceiling": inputs.hard_annualized_volatility_ceiling,
        "portfolio_drawdown_limit": inputs.portfolio_drawdown_review_limit,
        "first_real_capital_pilot_stop_and_review": inputs.pilot_drawdown_stop_and_review,
    }
    cash_plus_hurdle = {
        **CASH_PLUS_HURDLE,
        "objective": inputs.primary_objective,
        "currency": inputs.objective_currency,
        "cash_proxy": inputs.cash_hurdle_reference,
        "annualized_spread": inputs.cash_hurdle_spread,
        "inflation_proxy": inputs.inflation_hurdle_reference,
        "inflation_annualized_spread": inputs.inflation_hurdle_spread,
        "measurement_horizon_years": inputs.measurement_horizon_years,
        "measurement_window_years": inputs.evaluation_rolling_years,
        "complete_market_cycles": inputs.evaluate_complete_market_cycles,
    }
    return PolicySnapshot(
        policy_version=POLICY_VERSION,
        purpose=POLICY_PURPOSE,
        status="blocked" if issues else "model_portfolio_ready",
        inputs=inputs,
        aum_tier=tier,
        nav_allocation=tier.nav_allocation if tier is not None else (),
        futures_collateral=FUTURES_COLLATERAL,
        overlay_gross_notional=OVERLAY_GROSS_NOTIONAL,
        portfolio_volatility=portfolio_volatility,
        annual_option_premium=ANNUAL_OPTION_PREMIUM,
        risk_budget=risk_budget,
        policy_benchmark=POLICY_BENCHMARK,
        cash_plus_hurdle=cash_plus_hurdle,
        caps=_caps_for_tier(tier, inputs.single_issuer_limit_after_transition),
        authorization=AUTHORIZATION_POLICY,
        validation_errors=tuple(issues),
    )

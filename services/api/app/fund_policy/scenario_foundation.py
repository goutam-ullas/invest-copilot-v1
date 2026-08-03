"""Fail-closed scenario and regime foundation for the lean fund.

Scenario shocks are research definitions, not forecasts. Portfolio losses are
evidence only when supplied from a dated current-account calculation.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import date, datetime
from typing import Any, Mapping, Sequence


FOUNDATION_VERSION = "stage3-scenario-foundation:v1"
GATE_1_STATUS = "closed_pending_independent_acceptance"
MAX_REGIME_AGE_DAYS = 14

REQUIRED_SHOCKS = (
    "growth",
    "inflation",
    "policy_rate",
    "ten_year_yield",
    "credit_spreads",
    "global_equity",
    "technology_equity",
    "energy_commodities",
    "gold",
    "market_liquidity",
)

REQUIRED_ACCOUNT_MEASURES = (
    "portfolio_loss_pct",
    "portfolio_loss_amount",
    "sleeve_loss_contributions_pct",
    "largest_position_loss_pct",
    "expected_shortfall_97_5_pct",
    "forecast_volatility_pct",
    "liquid_assets_after_stress_pct",
    "days_to_liquidate_95_pct",
)

REQUIRED_REGIME_FIELDS = (
    "as_of_date",
    "growth_state",
    "inflation_state",
    "regime_confidence",
    "regime_dimensions",
)


@dataclass(frozen=True)
class Shock:
    direction: str
    severity: str
    measure: str


@dataclass(frozen=True)
class ScenarioDefinition:
    scenario_id: str
    label: str
    family: str
    horizon: str
    growth_state: str
    inflation_state: str
    shocks: Mapping[str, Shock]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _shock(direction: str, severity: str, measure: str) -> Shock:
    return Shock(direction=direction, severity=severity, measure=measure)


def _shocks(**overrides: tuple[str, str, str]) -> dict[str, Shock]:
    base = {
        "growth": _shock("unchanged", "reference", "real_growth_direction_and_acceleration"),
        "inflation": _shock("unchanged", "reference", "inflation_direction_and_acceleration"),
        "policy_rate": _shock("unchanged", "reference", "parallel_change_bps"),
        "ten_year_yield": _shock("unchanged", "reference", "change_bps"),
        "credit_spreads": _shock("unchanged", "reference", "change_bps"),
        "global_equity": _shock("unchanged", "reference", "total_return_pct"),
        "technology_equity": _shock("unchanged", "reference", "total_return_pct"),
        "energy_commodities": _shock("unchanged", "reference", "total_return_pct"),
        "gold": _shock("unchanged", "reference", "total_return_pct"),
        "market_liquidity": _shock("unchanged", "reference", "bid_ask_and_haircut_change_pct"),
    }
    for key, spec in overrides.items():
        base[key] = _shock(*spec)
    return base


SCENARIO_REGISTRY: tuple[ScenarioDefinition, ...] = (
    ScenarioDefinition(
        "goldilocks", "Goldilocks", "growth_inflation_quadrant", "12_month",
        "rising", "falling",
        _shocks(
            growth=("up", "moderate", "real_growth_direction_and_acceleration"),
            inflation=("down", "moderate", "inflation_direction_and_acceleration"),
            policy_rate=("down", "moderate", "parallel_change_bps"),
            ten_year_yield=("down", "mild", "change_bps"),
            credit_spreads=("tighter", "moderate", "change_bps"),
            global_equity=("up", "moderate", "total_return_pct"),
            technology_equity=("up", "moderate", "total_return_pct"),
        ),
    ),
    ScenarioDefinition(
        "reflation", "Reflation", "growth_inflation_quadrant", "12_month",
        "rising", "rising",
        _shocks(
            growth=("up", "moderate", "real_growth_direction_and_acceleration"),
            inflation=("up", "moderate", "inflation_direction_and_acceleration"),
            policy_rate=("up", "moderate", "parallel_change_bps"),
            ten_year_yield=("up", "moderate", "change_bps"),
            global_equity=("up", "mild", "total_return_pct"),
            energy_commodities=("up", "moderate", "total_return_pct"),
            gold=("up", "mild", "total_return_pct"),
        ),
    ),
    ScenarioDefinition(
        "stagflation", "Stagflation", "growth_inflation_quadrant", "12_month",
        "falling", "rising",
        _shocks(
            growth=("down", "severe", "real_growth_direction_and_acceleration"),
            inflation=("up", "severe", "inflation_direction_and_acceleration"),
            policy_rate=("up", "moderate", "parallel_change_bps"),
            ten_year_yield=("up", "moderate", "change_bps"),
            credit_spreads=("wider", "severe", "change_bps"),
            global_equity=("down", "severe", "total_return_pct"),
            technology_equity=("down", "severe", "total_return_pct"),
            energy_commodities=("up", "severe", "total_return_pct"),
            gold=("up", "moderate", "total_return_pct"),
            market_liquidity=("worse", "moderate", "bid_ask_and_haircut_change_pct"),
        ),
    ),
    ScenarioDefinition(
        "recession_disinflation", "Recession and disinflation", "growth_inflation_quadrant", "12_month",
        "falling", "falling",
        _shocks(
            growth=("down", "severe", "real_growth_direction_and_acceleration"),
            inflation=("down", "severe", "inflation_direction_and_acceleration"),
            policy_rate=("down", "severe", "parallel_change_bps"),
            ten_year_yield=("down", "severe", "change_bps"),
            credit_spreads=("wider", "severe", "change_bps"),
            global_equity=("down", "severe", "total_return_pct"),
            technology_equity=("down", "moderate", "total_return_pct"),
            energy_commodities=("down", "severe", "total_return_pct"),
            market_liquidity=("worse", "moderate", "bid_ask_and_haircut_change_pct"),
        ),
    ),
    ScenarioDefinition(
        "fiscal_bond_selloff", "Fiscal bond selloff", "named_tail", "3_to_12_month",
        "mixed", "rising",
        _shocks(
            inflation=("up", "moderate", "inflation_direction_and_acceleration"),
            policy_rate=("up", "mild", "parallel_change_bps"),
            ten_year_yield=("up", "severe", "change_bps"),
            credit_spreads=("wider", "moderate", "change_bps"),
            global_equity=("down", "moderate", "total_return_pct"),
            technology_equity=("down", "severe", "total_return_pct"),
            gold=("up", "moderate", "total_return_pct"),
            market_liquidity=("worse", "moderate", "bid_ask_and_haircut_change_pct"),
        ),
    ),
    ScenarioDefinition(
        "technology_drawdown", "Technology drawdown", "named_tail", "1_to_6_month",
        "mixed", "mixed",
        _shocks(
            credit_spreads=("wider", "moderate", "change_bps"),
            global_equity=("down", "moderate", "total_return_pct"),
            technology_equity=("down", "extreme", "total_return_pct"),
            market_liquidity=("worse", "moderate", "bid_ask_and_haircut_change_pct"),
        ),
    ),
    ScenarioDefinition(
        "energy_shock", "Energy supply shock", "named_tail", "3_to_12_month",
        "falling", "rising",
        _shocks(
            growth=("down", "moderate", "real_growth_direction_and_acceleration"),
            inflation=("up", "severe", "inflation_direction_and_acceleration"),
            policy_rate=("up", "moderate", "parallel_change_bps"),
            ten_year_yield=("up", "moderate", "change_bps"),
            credit_spreads=("wider", "moderate", "change_bps"),
            global_equity=("down", "moderate", "total_return_pct"),
            technology_equity=("down", "moderate", "total_return_pct"),
            energy_commodities=("up", "extreme", "total_return_pct"),
            gold=("up", "moderate", "total_return_pct"),
        ),
    ),
    ScenarioDefinition(
        "liquidity_crisis", "Liquidity crisis", "named_tail", "days_to_3_month",
        "falling", "falling",
        _shocks(
            growth=("down", "severe", "real_growth_direction_and_acceleration"),
            inflation=("down", "moderate", "inflation_direction_and_acceleration"),
            policy_rate=("down", "severe", "parallel_change_bps"),
            ten_year_yield=("down", "moderate", "change_bps"),
            credit_spreads=("wider", "extreme", "change_bps"),
            global_equity=("down", "extreme", "total_return_pct"),
            technology_equity=("down", "extreme", "total_return_pct"),
            energy_commodities=("down", "severe", "total_return_pct"),
            gold=("mixed", "severe", "total_return_pct"),
            market_liquidity=("worse", "extreme", "bid_ask_and_haircut_change_pct"),
        ),
    ),
)


def _parse_date(value: Any) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if value:
        try:
            return date.fromisoformat(str(value)[:10])
        except ValueError:
            return None
    return None


def validate_registry(registry: Sequence[ScenarioDefinition] = SCENARIO_REGISTRY) -> dict[str, Any]:
    expected = {scenario.scenario_id for scenario in SCENARIO_REGISTRY}
    seen: set[str] = set()
    issues: list[str] = []
    for scenario in registry:
        if scenario.scenario_id in seen:
            issues.append(f"duplicate_scenario:{scenario.scenario_id}")
        seen.add(scenario.scenario_id)
        missing = set(REQUIRED_SHOCKS) - set(scenario.shocks)
        if missing:
            issues.append(f"missing_shocks:{scenario.scenario_id}:{','.join(sorted(missing))}")
        for shock_id, shock in scenario.shocks.items():
            if not shock.direction or not shock.severity or not shock.measure:
                issues.append(f"incomplete_shock:{scenario.scenario_id}:{shock_id}")
    missing_scenarios = expected - seen
    extra_scenarios = seen - expected
    if missing_scenarios:
        issues.append(f"missing_scenarios:{','.join(sorted(missing_scenarios))}")
    if extra_scenarios:
        issues.append(f"unexpected_scenarios:{','.join(sorted(extra_scenarios))}")
    return {
        "complete": not issues,
        "scenario_count": len(registry),
        "scenario_ids": sorted(seen),
        "required_shocks": list(REQUIRED_SHOCKS),
        "issues": issues,
    }


def validate_account_results(evidence: Mapping[str, Any] | None) -> dict[str, Any]:
    issues: list[str] = []
    if not evidence:
        return {
            "complete": False,
            "issues": ["current_account_scenario_evidence_absent"],
            "required_measures": list(REQUIRED_ACCOUNT_MEASURES),
            "covered_scenarios": [],
        }
    for field in ("user_id", "account_id", "as_of_date", "nav", "position_snapshot_id", "model_version"):
        if evidence.get(field) in (None, ""):
            issues.append(f"missing_account_evidence_field:{field}")
    results = evidence.get("scenario_results")
    if not isinstance(results, Sequence) or isinstance(results, (str, bytes)):
        results = []
        issues.append("scenario_results_missing_or_invalid")
    by_id = {row.get("scenario_id"): row for row in results if isinstance(row, Mapping)}
    for scenario in SCENARIO_REGISTRY:
        row = by_id.get(scenario.scenario_id)
        if not row:
            issues.append(f"missing_account_scenario:{scenario.scenario_id}")
            continue
        measures = row.get("measures") if isinstance(row.get("measures"), Mapping) else {}
        for measure in REQUIRED_ACCOUNT_MEASURES:
            if measures.get(measure) is None:
                issues.append(f"missing_account_measure:{scenario.scenario_id}:{measure}")
    return {
        "complete": not issues,
        "issues": issues,
        "required_measures": list(REQUIRED_ACCOUNT_MEASURES),
        "covered_scenarios": sorted(key for key in by_id if key),
    }


def validate_regime_evidence(
    evidence: Mapping[str, Any] | None,
    *,
    as_of_date: date | None = None,
    max_age_days: int = MAX_REGIME_AGE_DAYS,
) -> dict[str, Any]:
    issues: list[str] = []
    as_of_date = as_of_date or date.today()
    if not evidence:
        return {
            "complete": False,
            "fresh": False,
            "age_days": None,
            "issues": ["deployed_regime_evidence_absent"],
            "required_fields": list(REQUIRED_REGIME_FIELDS),
        }
    for field in REQUIRED_REGIME_FIELDS:
        if evidence.get(field) in (None, "", {}):
            issues.append(f"missing_regime_field:{field}")
    evidence_date = _parse_date(evidence.get("as_of_date"))
    age_days = (as_of_date - evidence_date).days if evidence_date else None
    fresh = age_days is not None and 0 <= age_days <= max_age_days
    if not fresh:
        issues.append("regime_evidence_stale_or_future_dated")
    dimensions = evidence.get("regime_dimensions")
    if isinstance(dimensions, Mapping):
        if dimensions.get("evidence_asof_date") in (None, ""):
            issues.append("missing_regime_evidence_vintage")
        if dimensions.get("unresolved_dimensions"):
            issues.append("regime_dimensions_unresolved")
        observations = dimensions.get("observations")
        if not isinstance(observations, Mapping) or not observations.get("growth") or not observations.get("inflation"):
            issues.append("regime_observations_incomplete")
    elif dimensions not in (None, {}):
        issues.append("regime_dimensions_invalid")
    return {
        "complete": not issues,
        "fresh": fresh,
        "age_days": age_days,
        "max_age_days": max_age_days,
        "issues": issues,
        "required_fields": list(REQUIRED_REGIME_FIELDS),
    }


def validate_scenario_foundation(
    *,
    registry: Sequence[ScenarioDefinition] = SCENARIO_REGISTRY,
    account_evidence: Mapping[str, Any] | None = None,
    regime_evidence: Mapping[str, Any] | None = None,
    as_of_date: date | None = None,
) -> dict[str, Any]:
    registry_result = validate_registry(registry)
    account_result = validate_account_results(account_evidence)
    regime_result = validate_regime_evidence(regime_evidence, as_of_date=as_of_date)
    ready = all((registry_result["complete"], account_result["complete"], regime_result["complete"]))
    return {
        "foundation_version": FOUNDATION_VERSION,
        "purpose": "research_control_not_trade_authorization",
        "registry": registry_result,
        "current_account_results": account_result,
        "deployed_regime_evidence": regime_result,
        "foundation_ready_for_independent_review": ready,
        "gate_1": {
            "status": GATE_1_STATUS,
            "opened_by_this_validator": False,
            "reason": "software validation cannot substitute for independent risk acceptance",
        },
    }


def registry_manifest() -> list[dict[str, Any]]:
    return [scenario.to_dict() for scenario in SCENARIO_REGISTRY]

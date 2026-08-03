"""Fail-closed scenario and regime foundation for the lean fund.

Scenario shocks are research definitions, not forecasts. Portfolio losses are
evidence only when supplied from a dated current-account calculation.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import base64
import binascii
from dataclasses import asdict, dataclass
from datetime import date, datetime, timedelta
from typing import Any, Mapping, Sequence

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey


FOUNDATION_VERSION = "stage3-scenario-foundation:v3"
SCENARIO_REGISTRY_VERSION = "quantitative-registry:2026-08-03:v1"
GATE_1_STATUS = "closed_pending_independent_acceptance"
MAX_REGIME_AGE_DAYS = 14
MAX_OBSERVATION_AGE_DAYS = 180
MAX_ACCOUNT_EVIDENCE_AGE_DAYS = 1
GROWTH_REGIME_STATES = {"expansion", "contraction", "mixed"}
INFLATION_REGIME_STATES = {"high", "low", "stable"}
REFERENCE_SLEEVES = {
    "global_equity", "nominal_bonds", "inflation_linked_bonds", "cash", "gold", "broad_commodities",
}

REQUIRED_SHOCKS = (
    "growth",
    "inflation",
    "policy_rate",
    "cash_rate",
    "ten_year_yield",
    "curve_2s10s",
    "real_yield",
    "breakeven_inflation",
    "sovereign_spreads",
    "investment_grade_spreads",
    "high_yield_spreads",
    "credit_spreads",
    "global_equity",
    "technology_equity",
    "regional_equity",
    "equity_value_factor",
    "equity_volatility",
    "reits",
    "energy_commodities",
    "broad_commodities",
    "gold",
    "eur_fx",
    "market_liquidity",
)

FACTOR_CONTRACT: Mapping[str, tuple[str, str]] = {
    "growth": ("percentage_point", "real_growth_direction_and_acceleration"),
    "inflation": ("percentage_point", "inflation_direction_and_acceleration"),
    "policy_rate": ("basis_points", "parallel_change_bps"),
    "cash_rate": ("basis_points", "change_bps"),
    "ten_year_yield": ("basis_points", "change_bps"),
    "curve_2s10s": ("basis_points", "change_bps"),
    "real_yield": ("basis_points", "change_bps"),
    "breakeven_inflation": ("basis_points", "change_bps"),
    "sovereign_spreads": ("basis_points", "change_bps"),
    "investment_grade_spreads": ("basis_points", "change_bps"),
    "high_yield_spreads": ("basis_points", "change_bps"),
    "credit_spreads": ("basis_points", "change_bps"),
    "global_equity": ("decimal_return", "total_return_pct"),
    "technology_equity": ("decimal_return", "total_return_pct"),
    "regional_equity": ("decimal_return", "total_return_pct"),
    "equity_value_factor": ("decimal_return", "factor_return_pct"),
    "equity_volatility": ("volatility_points", "level_change_points"),
    "reits": ("decimal_return", "total_return_pct"),
    "energy_commodities": ("decimal_return", "total_return_pct"),
    "broad_commodities": ("decimal_return", "total_return_pct"),
    "gold": ("decimal_return", "total_return_pct"),
    "eur_fx": ("decimal_return", "eur_trade_weighted_return_pct"),
    "market_liquidity": ("decimal_change", "bid_ask_and_haircut_change_pct"),
}
ALLOWED_HORIZONS = {"12_month", "3_to_12_month", "1_to_6_month", "days_to_3_month"}
ALLOWED_STATES = {"rising", "falling", "mixed", "high", "low", "stable", "insufficient_data"}
ALLOWED_DIRECTIONS = {"up", "down", "tighter", "wider", "better", "worse", "mixed", "unchanged"}
ALLOWED_SEVERITIES = {"reference", "mild", "moderate", "severe", "extreme"}
ALLOWED_EMPIRICAL_CALIBRATION_METHODS = {
    "empirical_point_in_time_historical_quantiles",
    "empirical_historical_quantiles_with_forward_anchor",
}
_UNIT_SCALE = {
    "percentage_point": {"mild": 0.25, "moderate": 0.75, "severe": 1.5, "extreme": 2.5},
    "basis_points": {"mild": 50.0, "moderate": 100.0, "severe": 200.0, "extreme": 400.0},
    "decimal_return": {"mild": 0.05, "moderate": 0.10, "severe": 0.20, "extreme": 0.35},
    "volatility_points": {"mild": 5.0, "moderate": 10.0, "severe": 20.0, "extreme": 35.0},
    "decimal_change": {"mild": 0.10, "moderate": 0.25, "severe": 0.50, "extreme": 1.00},
}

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
    unit: str
    point: float
    lower: float
    upper: float
    calibration_method: str
    source_vintage: str
    confidence: float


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


def _shock(factor: str, direction: str, severity: str, measure: str) -> Shock:
    unit, expected_measure = FACTOR_CONTRACT[factor]
    if measure != expected_measure:
        raise ValueError(f"measure mismatch for {factor}: {measure}")
    magnitude = 0.0 if severity == "reference" else _UNIT_SCALE[unit][severity]
    sign = -1.0 if direction in {"down", "tighter", "better"} else 1.0
    if direction in {"unchanged", "mixed"}:
        sign = 0.0
    point = sign * magnitude
    width = magnitude * 0.25
    if direction == "mixed":
        width = _UNIT_SCALE[unit]["mild"]
    return Shock(
        direction=direction,
        severity=severity,
        measure=measure,
        unit=unit,
        point=point,
        lower=point - width,
        upper=point + width,
        calibration_method="provisional_heuristic_pending_empirical_calibration",
        source_vintage="2026-08-03",
        confidence=0.25,
    )


def _shocks(**overrides: tuple[str, str, str]) -> dict[str, Shock]:
    base = {
        factor: _shock(factor, "unchanged", "reference", measure)
        for factor, (_unit, measure) in FACTOR_CONTRACT.items()
    }
    for key, spec in overrides.items():
        base[key] = _shock(key, *spec)
    if "policy_rate" in overrides:
        direction, severity, _measure = overrides["policy_rate"]
        base["cash_rate"] = _shock("cash_rate", direction, severity, FACTOR_CONTRACT["cash_rate"][1])
    if "ten_year_yield" in overrides:
        direction, severity, _measure = overrides["ten_year_yield"]
        base["real_yield"] = _shock("real_yield", direction, severity, FACTOR_CONTRACT["real_yield"][1])
    if "inflation" in overrides:
        direction, severity, _measure = overrides["inflation"]
        base["breakeven_inflation"] = _shock(
            "breakeven_inflation", direction, severity, FACTOR_CONTRACT["breakeven_inflation"][1]
        )
    if "credit_spreads" in overrides:
        direction, severity, _measure = overrides["credit_spreads"]
        for factor in ("sovereign_spreads", "investment_grade_spreads", "high_yield_spreads"):
            base[factor] = _shock(factor, direction, severity, FACTOR_CONTRACT[factor][1])
    if "global_equity" in overrides:
        direction, severity, _measure = overrides["global_equity"]
        for factor in ("regional_equity", "reits"):
            base[factor] = _shock(factor, direction, severity, FACTOR_CONTRACT[factor][1])
        volatility_direction = "up" if direction == "down" else "down" if direction == "up" else "mixed"
        base["equity_volatility"] = _shock(
            "equity_volatility", volatility_direction, severity, FACTOR_CONTRACT["equity_volatility"][1]
        )
    if "energy_commodities" in overrides:
        direction, severity, _measure = overrides["energy_commodities"]
        base["broad_commodities"] = _shock(
            "broad_commodities", direction, severity, FACTOR_CONTRACT["broad_commodities"][1]
        )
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


REFERENCE_PORTFOLIOS: Mapping[str, Mapping[str, float]] = {
    "equity_heavy": {"global_equity": 0.70, "nominal_bonds": 0.20, "cash": 0.10},
    "balanced": {"global_equity": 0.50, "nominal_bonds": 0.30, "inflation_linked_bonds": 0.10, "cash": 0.10},
    "inflation_aware": {"global_equity": 0.35, "nominal_bonds": 0.15, "inflation_linked_bonds": 0.20, "gold": 0.10, "broad_commodities": 0.15, "cash": 0.05},
    "defensive": {"global_equity": 0.25, "nominal_bonds": 0.40, "inflation_linked_bonds": 0.15, "gold": 0.05, "cash": 0.15},
    "diversified_multi_asset": {"global_equity": 0.40, "nominal_bonds": 0.20, "inflation_linked_bonds": 0.15, "gold": 0.10, "broad_commodities": 0.10, "cash": 0.05},
}


def _sleeve_scenario_return(sleeve: str, scenario: ScenarioDefinition) -> float:
    shock = scenario.shocks
    if sleeve == "global_equity":
        return shock["global_equity"].point
    if sleeve == "nominal_bonds":
        return -7.0 * shock["ten_year_yield"].point / 10_000 - 5.0 * shock["sovereign_spreads"].point / 10_000
    if sleeve == "inflation_linked_bonds":
        return -7.0 * shock["real_yield"].point / 10_000 + 5.0 * shock["breakeven_inflation"].point / 10_000
    if sleeve == "cash":
        return shock["cash_rate"].point / 10_000
    if sleeve == "gold":
        return shock["gold"].point
    if sleeve == "broad_commodities":
        direct = shock["broad_commodities"].point
        return direct if direct else 0.5 * shock["energy_commodities"].point
    raise ValueError(f"unsupported reference sleeve: {sleeve}")


def run_reference_portfolio_scenarios(
    portfolios: Mapping[str, Mapping[str, float]] = REFERENCE_PORTFOLIOS,
    registry: Sequence[ScenarioDefinition] = SCENARIO_REGISTRY,
    *,
    calibration_accepted: bool = False,
) -> dict[str, Any]:
    """Run deterministic linear stresses on synthetic EUR reference portfolios."""
    issues: list[str] = []
    results: dict[str, Any] = {}
    expected_portfolios = set(REFERENCE_PORTFOLIOS)
    if set(portfolios) != expected_portfolios:
        issues.append("reference_portfolio_set_mismatch")
    expected_scenarios = {scenario.scenario_id for scenario in SCENARIO_REGISTRY}
    supplied_scenarios = [scenario.scenario_id for scenario in registry]
    if len(supplied_scenarios) != len(set(supplied_scenarios)) or set(supplied_scenarios) != expected_scenarios:
        issues.append("reference_scenario_set_mismatch")
    for portfolio_id, weights in portfolios.items():
        numeric_weights = all(
            isinstance(weight, (int, float)) and not isinstance(weight, bool) and math.isfinite(weight)
            for weight in weights.values()
        ) if isinstance(weights, Mapping) else False
        if not isinstance(weights, Mapping) or not weights or not numeric_weights:
            issues.append(f"reference_portfolio_weight_nonfinite_or_invalid:{portfolio_id}")
            continue
        if set(weights) - REFERENCE_SLEEVES:
            issues.append(f"reference_portfolio_unsupported_sleeve:{portfolio_id}")
            continue
        if abs(sum(weights.values()) - 1.0) > 1e-12:
            issues.append(f"reference_portfolio_weights_invalid:{portfolio_id}")
            continue
        if any(weight < 0 for weight in weights.values()):
            issues.append(f"reference_portfolio_weight_nonfinite_or_negative:{portfolio_id}")
            continue
        scenario_results = []
        for scenario in registry:
            try:
                contributions = {
                    sleeve: weight * _sleeve_scenario_return(sleeve, scenario)
                    for sleeve, weight in weights.items()
                }
            except (KeyError, TypeError, ValueError, OverflowError):
                issues.append(f"reference_scenario_calculation_failed:{portfolio_id}:{scenario.scenario_id}")
                continue
            portfolio_return = sum(contributions.values())
            reconciles = (
                math.isfinite(portfolio_return)
                and all(math.isfinite(value) for value in contributions.values())
                and abs(sum(contributions.values()) - portfolio_return) <= 1e-12
            )
            if not reconciles:
                issues.append(f"reference_result_invalid:{portfolio_id}:{scenario.scenario_id}")
            scenario_results.append({
                "scenario_id": scenario.scenario_id,
                "portfolio_return": portfolio_return,
                "portfolio_loss": max(-portfolio_return, 0.0),
                "sleeve_contributions": contributions,
                "contributions_reconcile": reconciles,
                "policy_currency": "EUR",
                "calibration_accepted": calibration_accepted,
            })
        results[portfolio_id] = {"weights": dict(weights), "scenario_results": scenario_results}
    encoded = json.dumps(results, sort_keys=True, separators=(",", ":"))
    return {
        "complete": not issues,
        "issues": issues,
        "engine_version": "reference-linear-stress:v1",
        "result_hash": hashlib.sha256(encoded.encode("utf-8")).hexdigest(),
        "calibration_accepted": calibration_accepted,
        "capital_deployment_authorized": False,
        "portfolios": results,
    }


def _parse_date(value: Any) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if value:
        try:
            return date.fromisoformat(str(value))
        except (TypeError, ValueError):
            return None
    return None


def verify_signed_acceptance(
    acceptance: Mapping[str, Any] | None,
    trusted_reviewer_keys: Mapping[str, Any] | None,
) -> bool:
    if not isinstance(acceptance, Mapping) or not isinstance(trusted_reviewer_keys, Mapping):
        return False
    key_id = str(acceptance.get("reviewer_key_id") or "")
    trusted_entry = trusted_reviewer_keys.get(key_id)
    if not isinstance(trusted_entry, Mapping):
        return False
    encoded_key = trusted_entry.get("public_key")
    trusted_identity = str(trusted_entry.get("identity") or "")
    trusted_roles = trusted_entry.get("roles")
    encoded_signature = acceptance.get("signature")
    if (
        not encoded_key
        or not encoded_signature
        or not trusted_identity
        or acceptance.get("reviewer_identity") != trusted_identity
        or not isinstance(trusted_roles, Sequence)
        or isinstance(trusted_roles, (str, bytes))
        or acceptance.get("reviewer_role") not in trusted_roles
    ):
        return False
    payload = {key: value for key, value in acceptance.items() if key != "signature"}
    message = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    try:
        public_key = Ed25519PublicKey.from_public_bytes(base64.b64decode(encoded_key, validate=True))
        public_key.verify(base64.b64decode(str(encoded_signature), validate=True), message)
    except (ValueError, TypeError, binascii.Error, InvalidSignature):
        return False
    return True


def validate_registry(
    registry: Sequence[ScenarioDefinition] = SCENARIO_REGISTRY,
    *,
    calibration_acceptance: Mapping[str, Any] | None = None,
    calibration_evidence: bytes | None = None,
    trusted_reviewer_keys: Mapping[str, str] | None = None,
    as_of_date: date | None = None,
) -> dict[str, Any]:
    validation_date = as_of_date or date.today()
    expected = {scenario.scenario_id for scenario in SCENARIO_REGISTRY}
    seen: set[str] = set()
    issues: list[str] = []
    for scenario in registry:
        if scenario.scenario_id in seen:
            issues.append(f"duplicate_scenario:{scenario.scenario_id}")
        seen.add(scenario.scenario_id)
        if scenario.horizon not in ALLOWED_HORIZONS:
            issues.append(f"invalid_horizon:{scenario.scenario_id}")
        if scenario.family not in {"growth_inflation_quadrant", "named_tail"} or not scenario.label.strip():
            issues.append(f"invalid_scenario_metadata:{scenario.scenario_id}")
        if scenario.growth_state not in ALLOWED_STATES or scenario.inflation_state not in ALLOWED_STATES:
            issues.append(f"invalid_scenario_state:{scenario.scenario_id}")
        missing = set(REQUIRED_SHOCKS) - set(scenario.shocks)
        extra = set(scenario.shocks) - set(REQUIRED_SHOCKS)
        if missing:
            issues.append(f"missing_shocks:{scenario.scenario_id}:{','.join(sorted(missing))}")
        if extra:
            issues.append(f"unexpected_shocks:{scenario.scenario_id}:{','.join(sorted(extra))}")
        for shock_id, shock in scenario.shocks.items():
            factor_contract = FACTOR_CONTRACT.get(shock_id)
            if not shock.direction or not shock.severity or not shock.measure:
                issues.append(f"incomplete_shock:{scenario.scenario_id}:{shock_id}")
                continue
            if shock.direction not in ALLOWED_DIRECTIONS or shock.severity not in ALLOWED_SEVERITIES:
                issues.append(f"invalid_shock_enum:{scenario.scenario_id}:{shock_id}")
            if factor_contract and (shock.unit, shock.measure) != factor_contract:
                issues.append(f"shock_unit_or_measure_mismatch:{scenario.scenario_id}:{shock_id}")
            numeric = (shock.point, shock.lower, shock.upper, shock.confidence)
            if not all(isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) for value in numeric):
                issues.append(f"nonfinite_shock_value:{scenario.scenario_id}:{shock_id}")
            elif not shock.lower <= shock.point <= shock.upper:
                issues.append(f"invalid_shock_range:{scenario.scenario_id}:{shock_id}")
            if shock.direction in {"up", "wider", "worse"} and shock.point <= 0:
                issues.append(f"shock_direction_sign_mismatch:{scenario.scenario_id}:{shock_id}")
            if shock.direction in {"down", "tighter", "better"} and shock.point >= 0:
                issues.append(f"shock_direction_sign_mismatch:{scenario.scenario_id}:{shock_id}")
            if shock.direction == "unchanged" and any(value != 0 for value in (shock.lower, shock.point, shock.upper)):
                issues.append(f"unchanged_shock_must_be_zero:{scenario.scenario_id}:{shock_id}")
            if shock.direction == "mixed" and not shock.lower < shock.point == 0 < shock.upper:
                issues.append(f"mixed_shock_range_invalid:{scenario.scenario_id}:{shock_id}")
            if shock.severity == "reference" and shock.direction != "unchanged":
                issues.append(f"reference_shock_direction_invalid:{scenario.scenario_id}:{shock_id}")
            if not 0 <= shock.confidence <= 1:
                issues.append(f"invalid_shock_confidence:{scenario.scenario_id}:{shock_id}")
            vintage = _parse_date(shock.source_vintage)
            if vintage is None or vintage > validation_date or not shock.calibration_method:
                issues.append(f"shock_lineage_missing:{scenario.scenario_id}:{shock_id}")
    missing_scenarios = expected - seen
    extra_scenarios = seen - expected
    if missing_scenarios:
        issues.append(f"missing_scenarios:{','.join(sorted(missing_scenarios))}")
    if extra_scenarios:
        issues.append(f"unexpected_scenarios:{','.join(sorted(extra_scenarios))}")
    manifest = [scenario.to_dict() for scenario in registry]
    content_hash = hashlib.sha256(
        json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    structurally_complete = not issues
    acceptance_issues: list[str] = []
    if not isinstance(calibration_acceptance, Mapping):
        acceptance_issues.append("scenario_calibration_not_independently_accepted")
    else:
        accepted_at = _parse_date(calibration_acceptance.get("accepted_at"))
        evidence_hash = hashlib.sha256(calibration_evidence).hexdigest() if calibration_evidence is not None else None
        acceptance_valid = (
            calibration_acceptance.get("artifact_type") == "scenario_calibration_independent_acceptance"
            and calibration_acceptance.get("decision") == "accepted"
            and calibration_acceptance.get("reviewer_role") == "independent_codex_reviewer"
            and verify_signed_acceptance(calibration_acceptance, trusted_reviewer_keys)
            and bool(str(calibration_acceptance.get("calibration_author_identity") or "").strip())
            and calibration_acceptance.get("reviewer_identity") != calibration_acceptance.get("calibration_author_identity")
            and calibration_acceptance.get("registry_version") == SCENARIO_REGISTRY_VERSION
            and calibration_acceptance.get("registry_content_hash") == content_hash
            and calibration_acceptance.get("calibration_evidence_hash") == evidence_hash
            and accepted_at is not None
            and accepted_at <= validation_date
        )
        if not acceptance_valid:
            acceptance_issues.append("scenario_calibration_acceptance_invalid_or_unbound")
    calibration_accepted = not acceptance_issues
    if calibration_accepted and any(
        shock.calibration_method not in ALLOWED_EMPIRICAL_CALIBRATION_METHODS
        for scenario in registry for shock in scenario.shocks.values()
    ):
        calibration_accepted = False
        acceptance_issues.append("scenario_calibration_method_not_empirical")
    return {
        "complete": structurally_complete,
        "ready_for_use": structurally_complete and calibration_accepted,
        "calibration_accepted": calibration_accepted,
        "registry_version": SCENARIO_REGISTRY_VERSION,
        "content_hash": content_hash,
        "scenario_count": len(registry),
        "scenario_ids": sorted(seen),
        "required_shocks": list(REQUIRED_SHOCKS),
        "issues": issues + acceptance_issues,
    }


def validate_account_results(
    evidence: Mapping[str, Any] | None,
    *,
    as_of_date: date | None = None,
    expected_owner_profile_id: str | None = None,
    expected_account_scope_hash: str | None = None,
    expected_sleeve_taxonomy_hash: str | None = None,
    expected_sleeve_ids: set[str] | None = None,
    stage1_acceptance: Mapping[str, Any] | None = None,
    expected_stage1_artifact_hash: str | None = None,
    expected_registry_hash: str | None = None,
    trusted_reviewer_keys: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    issues: list[str] = []
    if not evidence:
        return {
            "complete": False,
            "issues": ["current_account_scenario_evidence_absent"],
            "required_measures": list(REQUIRED_ACCOUNT_MEASURES),
            "covered_scenarios": [],
        }
    for field in (
        "owner_profile_id", "account_scope_hash", "as_of_date", "nav", "policy_currency",
        "position_snapshot_id", "position_snapshot_hash", "model_version", "model_content_hash",
        "scenario_registry_hash", "sleeve_taxonomy_hash",
    ):
        if evidence.get(field) in (None, ""):
            issues.append(f"missing_account_evidence_field:{field}")
    evidence_date = _parse_date(evidence.get("as_of_date"))
    if evidence_date is None or (as_of_date is not None and not 0 <= (as_of_date - evidence_date).days <= MAX_ACCOUNT_EVIDENCE_AGE_DAYS):
        issues.append("account_evidence_date_invalid_or_future")
    if expected_owner_profile_id is None or evidence.get("owner_profile_id") != expected_owner_profile_id:
        issues.append("account_evidence_owner_profile_mismatch")
    if expected_account_scope_hash is None or evidence.get("account_scope_hash") != expected_account_scope_hash:
        issues.append("account_evidence_stage1_scope_mismatch")
    if evidence.get("policy_currency") != "EUR":
        issues.append("account_evidence_policy_currency_invalid")
    for field in ("position_snapshot_hash", "model_content_hash", "scenario_registry_hash"):
        if not re.fullmatch(r"[0-9a-f]{64}", str(evidence.get(field) or "")):
            issues.append(f"account_evidence_hash_invalid:{field}")
    if expected_registry_hash is None or evidence.get("scenario_registry_hash") != expected_registry_hash:
        issues.append("account_evidence_registry_hash_mismatch")
    if (
        expected_sleeve_taxonomy_hash is None
        or evidence.get("sleeve_taxonomy_hash") != expected_sleeve_taxonomy_hash
        or not re.fullmatch(r"[0-9a-f]{64}", str(evidence.get("sleeve_taxonomy_hash") or ""))
    ):
        issues.append("account_evidence_sleeve_taxonomy_unbound")
    if not isinstance(stage1_acceptance, Mapping) or not (
        verify_signed_acceptance(stage1_acceptance, trusted_reviewer_keys)
        and stage1_acceptance.get("artifact_type") == "stage1_reconciliation_independent_acceptance"
        and stage1_acceptance.get("decision") == "accepted"
        and stage1_acceptance.get("signed_reconciliation") is True
        and stage1_acceptance.get("owner_profile_id") == expected_owner_profile_id
        and stage1_acceptance.get("account_scope_hash") == expected_account_scope_hash
        and stage1_acceptance.get("position_snapshot_hash") == evidence.get("position_snapshot_hash")
        and stage1_acceptance.get("stage1_artifact_hash") == expected_stage1_artifact_hash
    ):
        issues.append("stage1_acceptance_missing_invalid_or_unbound")
    nav = evidence.get("nav")
    if not isinstance(nav, (int, float)) or isinstance(nav, bool) or not math.isfinite(nav) or nav <= 0:
        issues.append("account_evidence_nav_invalid")
    if not re.fullmatch(r"[0-9a-f]{64}", str(evidence.get("account_scope_hash") or "")):
        issues.append("account_scope_hash_invalid")
    results = evidence.get("scenario_results")
    if not isinstance(results, Sequence) or isinstance(results, (str, bytes)):
        results = []
        issues.append("scenario_results_missing_or_invalid")
    scenario_ids = [row.get("scenario_id") for row in results if isinstance(row, Mapping)]
    if len(scenario_ids) != len(set(scenario_ids)):
        issues.append("duplicate_account_scenario_ids")
    expected_ids = {scenario.scenario_id for scenario in SCENARIO_REGISTRY}
    unexpected_ids = {str(item) for item in scenario_ids if item not in expected_ids}
    if unexpected_ids:
        issues.append(f"unexpected_account_scenarios:{','.join(sorted(unexpected_ids))}")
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
        scalar_bounds = {
            "portfolio_loss_pct": (0.0, 1.0),
            "portfolio_loss_amount": (0.0, float(nav) if isinstance(nav, (int, float)) else 0.0),
            "largest_position_loss_pct": (0.0, 1.0),
            "expected_shortfall_97_5_pct": (0.0, 1.0),
            "forecast_volatility_pct": (0.0, 2.0),
            "liquid_assets_after_stress_pct": (0.0, 1.0),
            "days_to_liquidate_95_pct": (0.0, 3650.0),
        }
        for measure, (lower, upper) in scalar_bounds.items():
            value = measures.get(measure)
            if (
                not isinstance(value, (int, float))
                or isinstance(value, bool)
                or not math.isfinite(value)
                or not lower <= value <= upper
            ):
                issues.append(f"invalid_account_measure:{scenario.scenario_id}:{measure}")
        contributions = measures.get("sleeve_loss_contributions_pct")
        if (
            not isinstance(contributions, Mapping)
            or not contributions
            or expected_sleeve_ids is None
            or not set(contributions).issubset(expected_sleeve_ids)
            or any(
                not isinstance(value, (int, float))
                or isinstance(value, bool)
                or not math.isfinite(value)
                for value in contributions.values()
            )
            or (
                isinstance(measures.get("portfolio_loss_pct"), (int, float))
                and abs(sum(float(value) for value in contributions.values()) - float(measures["portfolio_loss_pct"])) > 1e-8
            )
        ):
            issues.append(f"invalid_account_measure:{scenario.scenario_id}:sleeve_loss_contributions_pct")
        loss_pct = measures.get("portfolio_loss_pct")
        loss_amount = measures.get("portfolio_loss_amount")
        if all(isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) for value in (nav, loss_pct, loss_amount)):
            if abs(float(loss_amount) - float(nav) * float(loss_pct)) > max(0.01, float(nav) * 1e-10):
                issues.append(f"account_loss_amount_not_reconciled:{scenario.scenario_id}")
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
    lineage_acceptance: Mapping[str, Any] | None = None,
    source_registry: bytes | None = None,
    trusted_reviewer_keys: Mapping[str, str] | None = None,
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
    generated_date = _parse_date(evidence.get("generated_at"))
    if generated_date is None or evidence_date is None or not evidence_date <= generated_date <= as_of_date:
        issues.append("regime_generation_date_invalid")
    if evidence.get("growth_state") not in GROWTH_REGIME_STATES or evidence.get("inflation_state") not in INFLATION_REGIME_STATES:
        issues.append("invalid_regime_state")
    confidence = evidence.get("regime_confidence")
    if not isinstance(confidence, (int, float)) or isinstance(confidence, bool) or not math.isfinite(confidence) or not 0 <= confidence <= 1:
        issues.append("invalid_regime_confidence")
    dimensions = evidence.get("regime_dimensions")
    source_registry_hash = ""
    if isinstance(dimensions, Mapping):
        source_registry_hash = str(dimensions.get("source_registry_hash") or "")
        if not re.fullmatch(r"[0-9a-f]{64}", source_registry_hash):
            issues.append("regime_source_registry_unbound")
        vintage_date = _parse_date(dimensions.get("evidence_asof_date"))
        if vintage_date is None:
            issues.append("missing_regime_evidence_vintage")
        elif evidence_date is None or vintage_date != evidence_date:
            issues.append("regime_evidence_vintage_mismatch")
        if dimensions.get("unresolved_dimensions"):
            issues.append("regime_dimensions_unresolved")
        if dimensions.get("growth_state") != evidence.get("growth_state") or dimensions.get("inflation_state") != evidence.get("inflation_state"):
            issues.append("regime_dimension_state_mismatch")
        observations = dimensions.get("observations")
        if not isinstance(observations, Mapping):
            issues.append("regime_observations_incomplete")
        else:
            for dimension_id in ("growth", "inflation"):
                indicators = observations.get(dimension_id)
                if not isinstance(indicators, Mapping) or len(indicators) < 2:
                    issues.append(f"regime_observation_coverage_insufficient:{dimension_id}")
                    continue
                for indicator_id, observation in indicators.items():
                    if not isinstance(observation, Mapping):
                        issues.append(f"regime_observation_invalid:{dimension_id}:{indicator_id}")
                        continue
                    value = observation.get("value")
                    observation_date = _parse_date(observation.get("observation_date"))
                    available_at = _parse_date(observation.get("available_at"))
                    retrieved_at = _parse_date(observation.get("retrieved_at"))
                    source_payload_hash = str(observation.get("source_payload_hash") or "")
                    if (
                        not isinstance(value, (int, float))
                        or isinstance(value, bool)
                        or not math.isfinite(value)
                        or observation_date is None
                        or available_at is None
                        or retrieved_at is None
                        or evidence_date is None
                        or observation_date > available_at
                        or available_at > evidence_date
                        or retrieved_at > evidence_date
                        or available_at > retrieved_at
                        or (evidence_date - available_at).days > MAX_OBSERVATION_AGE_DAYS
                        or not str(observation.get("source") or "").strip()
                        or not str(observation.get("series_id") or "").strip()
                        or not str(observation.get("release_id") or "").strip()
                        or not str(observation.get("revision_id") or "").strip()
                        or not re.fullmatch(r"[0-9a-f]{64}", source_payload_hash)
                        or observation.get("source_registry_hash") != source_registry_hash
                    ):
                        issues.append(f"regime_observation_invalid:{dimension_id}:{indicator_id}")
    elif dimensions not in (None, {}):
        issues.append("regime_dimensions_invalid")
    structurally_complete = not issues
    evidence_hash = hashlib.sha256(
        json.dumps(evidence, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
    ).hexdigest()
    acceptance_valid = isinstance(lineage_acceptance, Mapping) and (
        lineage_acceptance.get("artifact_type") == "regime_point_in_time_lineage_acceptance"
        and lineage_acceptance.get("decision") == "accepted"
        and lineage_acceptance.get("reviewer_role") == "independent_codex_reviewer"
        and verify_signed_acceptance(lineage_acceptance, trusted_reviewer_keys)
        and bool(str(lineage_acceptance.get("producer_identity") or "").strip())
        and lineage_acceptance.get("reviewer_identity") != lineage_acceptance.get("producer_identity")
        and lineage_acceptance.get("regime_evidence_hash") == evidence_hash
        and lineage_acceptance.get("source_registry_hash") == source_registry_hash
        and source_registry is not None
        and hashlib.sha256(source_registry).hexdigest() == source_registry_hash
        and (_parse_date(lineage_acceptance.get("accepted_at")) or date.max) <= as_of_date
    )
    if not acceptance_valid:
        issues.append("regime_point_in_time_lineage_not_independently_accepted")
    return {
        "complete": structurally_complete and acceptance_valid,
        "structurally_complete": structurally_complete,
        "point_in_time_lineage_accepted": acceptance_valid,
        "evidence_hash": evidence_hash,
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
    expected_owner_profile_id: str | None = None,
    expected_account_scope_hash: str | None = None,
    expected_sleeve_taxonomy_hash: str | None = None,
    expected_sleeve_ids: set[str] | None = None,
    stage1_acceptance: Mapping[str, Any] | None = None,
    stage1_artifact_hash: str | None = None,
    calibration_acceptance: Mapping[str, Any] | None = None,
    calibration_evidence: bytes | None = None,
    regime_lineage_acceptance: Mapping[str, Any] | None = None,
    regime_source_registry: bytes | None = None,
    trusted_reviewer_keys: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    registry_result = validate_registry(
        registry,
        calibration_acceptance=calibration_acceptance,
        calibration_evidence=calibration_evidence,
        trusted_reviewer_keys=trusted_reviewer_keys,
        as_of_date=as_of_date,
    )
    reference_result = run_reference_portfolio_scenarios(
        registry=registry, calibration_accepted=registry_result["calibration_accepted"]
    )
    account_result = validate_account_results(
        account_evidence,
        as_of_date=as_of_date,
        expected_owner_profile_id=expected_owner_profile_id,
        expected_account_scope_hash=expected_account_scope_hash,
        expected_sleeve_taxonomy_hash=expected_sleeve_taxonomy_hash,
        expected_sleeve_ids=expected_sleeve_ids,
        stage1_acceptance=stage1_acceptance,
        expected_stage1_artifact_hash=stage1_artifact_hash,
        expected_registry_hash=registry_result["content_hash"],
        trusted_reviewer_keys=trusted_reviewer_keys,
    )
    regime_result = validate_regime_evidence(
        regime_evidence,
        as_of_date=as_of_date,
        lineage_acceptance=regime_lineage_acceptance,
        source_registry=regime_source_registry,
        trusted_reviewer_keys=trusted_reviewer_keys,
    )
    ready = all((
        registry_result["ready_for_use"],
        reference_result["complete"],
        reference_result["calibration_accepted"],
        account_result["complete"],
        regime_result["complete"],
    ))
    return {
        "foundation_version": FOUNDATION_VERSION,
        "purpose": "research_control_not_trade_authorization",
        "registry": registry_result,
        "reference_portfolios": reference_result,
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

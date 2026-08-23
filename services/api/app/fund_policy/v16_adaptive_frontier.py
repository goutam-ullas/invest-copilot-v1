"""Pure V16 forward, continuous-state, adaptive, and dense-frontier helpers."""

from __future__ import annotations

import math
from typing import Any, Mapping, Sequence


SLEEVES = (
    "global_equity",
    "nominal_bonds",
    "inflation_linked_bonds",
    "gold",
    "broad_commodities",
    "cash",
)
REQUIRED_ADAPTIVE_DIMENSIONS = (
    "growth",
    "inflation",
    "rates",
    "credit_liquidity",
    "stock_bond_dependence",
)


def _finite(value: Any, name: str) -> float:
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"{name} must be finite")
    return number


def interpolate_number(left: float, right: float, fraction: float = 0.5) -> float:
    fraction = _finite(fraction, "fraction")
    if not 0.0 <= fraction <= 1.0:
        raise ValueError("fraction must be between zero and one")
    return _finite(left, "left") + fraction * (_finite(right, "right") - float(left))


def interpolate_weights(
    left: Mapping[str, float], right: Mapping[str, float], fraction: float = 0.5
) -> dict[str, float]:
    if set(left) != set(SLEEVES) or set(right) != set(SLEEVES):
        raise ValueError("weight sleeve set differs")
    result = {name: interpolate_number(left[name], right[name], fraction) for name in SLEEVES}
    if any(value < 0 for value in result.values()):
        raise ValueError("interpolated weights must be long only")
    if not math.isclose(math.fsum(result.values()), 1.0, rel_tol=0, abs_tol=1e-12):
        raise ValueError("interpolated weights must sum to one")
    return result


def continuous_pressure(quarterly_rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Describe continuous growth/inflation pressure without probabilities."""
    if len(quarterly_rows) < 3:
        raise ValueError("three quarterly records are required")
    current = quarterly_rows[-1]
    middle = quarterly_rows[-2]
    lagged = quarterly_rows[-3]

    def month_number(row: Mapping[str, Any]) -> int:
        year, month = (int(part) for part in str(row["month"]).split("-"))
        if month < 1 or month > 12:
            raise ValueError("quarter month is invalid")
        return year * 12 + month - 1

    months = [month_number(row) for row in (lagged, middle, current)]
    if months[1] - months[0] != 3 or months[2] - months[1] != 3:
        raise ValueError("latest records are not exact consecutive quarters")

    def raw(row: Mapping[str, Any], left: str, right: str) -> float:
        scores = row.get("scores") or {}
        return math.fsum((_finite(scores[left], left), _finite(scores[right], right))) / 2.0

    growth_now = raw(current, "short_growth_score", "persistent_growth_score")
    growth_then = raw(lagged, "short_growth_score", "persistent_growth_score")
    inflation_now = raw(current, "inflation_gap_score", "inflation_trend_score")
    inflation_then = raw(lagged, "inflation_gap_score", "inflation_trend_score")
    growth_bounded = math.tanh(growth_now / 2.0)
    inflation_bounded = math.tanh(inflation_now / 2.0)
    growth_change = growth_bounded - math.tanh(growth_then / 2.0)
    inflation_change = inflation_bounded - math.tanh(inflation_then / 2.0)
    intensity = min(1.0, math.hypot(growth_change, inflation_change) / 2.0)
    return {
        "as_of_month": current["month"],
        "information_cutoff": current["information_cutoff"],
        "hard_label_context_only": current.get("state"),
        "growth": {
            "raw": growth_now,
            "bounded": growth_bounded,
            "two_quarter_change": growth_change,
        },
        "inflation": {
            "raw": inflation_now,
            "bounded": inflation_bounded,
            "two_quarter_change": inflation_change,
        },
        "transition_intensity": intensity,
        "probability_interpretation_permitted": False,
        "unavailable_dimensions": ["rates", "credit_liquidity", "stock_bond_dependence", "valuation"],
    }


def forward_reliability(f9: Mapping[str, Any], f10: Mapping[str, Any]) -> dict[str, Any]:
    tests = f10.get("component_tests") or {}
    structural = ((f9.get("summaries") or {}).get("all_countries") or {}).get("models", {}).get("structural", {})
    coverage = _finite(structural["coverage_90"], "coverage_90")
    return {
        "nominal_bonds": {
            "label": "HISTORICALLY_SUPPORTED_ANCHOR",
            "decade_win_rate": _finite(tests["rates_bonds"]["decade_win_rate"], "bond win rate"),
        },
        "cash": {
            "label": "HISTORICALLY_SUPPORTED_ANCHOR",
            "decade_win_rate": _finite(tests["rates_cash"]["decade_win_rate"], "cash win rate"),
        },
        "inflation_linked_bonds": {"label": "CURRENT_OBSERVABLE_ANCHOR"},
        "global_equity": {
            "label": "ASSUMPTION_SENSITIVITY",
            "income_growth_decade_win_rate": _finite(tests["equity_income_growth"]["decade_win_rate"], "equity win rate"),
            "valuation_decade_win_rate": _finite(tests["valuation_normalization"]["decade_win_rate"], "valuation win rate"),
        },
        "gold": {"label": "STRESS_ONLY"},
        "broad_commodities": {"label": "STRESS_ONLY"},
        "historical_90_interval_coverage": coverage,
        "coverage_shortfall": 0.90 - coverage,
        "calibrated_interval_claim_permitted": False,
    }


def adaptive_readiness(
    available_dimensions: Sequence[str], confirmations: int, *, pit_bound: bool = False,
    template_preregistered: bool = False, risk_checks_available: bool = False,
) -> dict[str, Any]:
    available = set(available_dimensions)
    missing = [name for name in REQUIRED_ADAPTIVE_DIMENSIONS if name not in available]
    blockers = [f"missing_dimension:{name}" for name in missing]
    if confirmations < 2:
        blockers.append("fewer_than_two_quarterly_confirmations")
    if not pit_bound:
        blockers.append("point_in_time_bindings_incomplete")
    if not template_preregistered:
        blockers.append("economic_template_not_preregistered")
    if not risk_checks_available:
        blockers.append("fixed_risk_checks_unavailable")
    return {
        "status": "READY_FOR_HISTORICAL_TEMPLATE_TEST" if not blockers else "ABSTAIN_INCOMPLETE_RISK_STATE",
        "missing_dimensions": missing,
        "confirmations": int(confirmations),
        "target_weights_emitted": False,
        "blockers": blockers,
    }


def apply_defensive_step(
    anchor: Mapping[str, float], sleeve_changes: Mapping[str, float], *, maximum_step: float = 0.02
) -> dict[str, float]:
    """Apply a synthetic defensive step while keeping equity and total mass fixed."""
    if set(anchor) != set(SLEEVES) or set(sleeve_changes) != set(SLEEVES):
        raise ValueError("sleeve set differs")
    if abs(_finite(sleeve_changes["global_equity"], "equity change")) > 1e-15:
        raise ValueError("equity exposure must remain fixed")
    if not math.isclose(math.fsum(float(value) for value in sleeve_changes.values()), 0.0, abs_tol=1e-12):
        raise ValueError("defensive changes must be self funding")
    turnover = math.fsum(abs(float(value)) for value in sleeve_changes.values()) / 2.0
    if turnover > maximum_step + 1e-12:
        raise ValueError("quarterly defensive step exceeds cap")
    result = {name: _finite(anchor[name], name) + _finite(sleeve_changes[name], name) for name in SLEEVES}
    if any(value < -1e-15 for value in result.values()):
        raise ValueError("defensive step must remain long only")
    if not math.isclose(result["global_equity"], float(anchor["global_equity"]), abs_tol=1e-15):
        raise ValueError("equity exposure changed")
    if not math.isclose(math.fsum(result.values()), 1.0, abs_tol=1e-12):
        raise ValueError("result must sum to one")
    return result


def fixed_risk_diagnostics(
    anchor: Mapping[str, float], candidate: Mapping[str, float],
    covariance: Sequence[Sequence[float]], equity_betas: Mapping[str, float],
    durations: Mapping[str, float], *, volatility_tolerance: float = 0.0005,
    beta_tolerance: float = 0.005, duration_tolerance: float = 0.10,
    cumulative_displacement_cap: float = 0.06,
) -> dict[str, Any]:
    """Verify fixed-risk invariants for an already-constructed candidate step."""
    if set(anchor) != set(SLEEVES) or set(candidate) != set(SLEEVES):
        raise ValueError("sleeve set differs")
    if set(equity_betas) != set(SLEEVES) or set(durations) != set(SLEEVES):
        raise ValueError("risk descriptor sleeve set differs")
    if len(covariance) != len(SLEEVES) or any(len(row) != len(SLEEVES) for row in covariance):
        raise ValueError("covariance shape differs")
    left = [_finite(anchor[name], name) for name in SLEEVES]
    right = [_finite(candidate[name], name) for name in SLEEVES]
    matrix = [[_finite(value, "covariance") for value in row] for row in covariance]
    if any(matrix[i][i] < 0 for i in range(len(SLEEVES))):
        raise ValueError("covariance diagonal is negative")
    if any(not math.isclose(matrix[i][j], matrix[j][i], abs_tol=1e-12) for i in range(len(SLEEVES)) for j in range(len(SLEEVES))):
        raise ValueError("covariance is not symmetric")

    def variance(weights: Sequence[float]) -> float:
        return math.fsum(weights[i] * matrix[i][j] * weights[j] for i in range(len(SLEEVES)) for j in range(len(SLEEVES)))

    anchor_var = variance(left)
    candidate_var = variance(right)
    if min(anchor_var, candidate_var) < -1e-12:
        raise ValueError("portfolio variance is negative")
    anchor_vol = math.sqrt(max(0.0, anchor_var))
    candidate_vol = math.sqrt(max(0.0, candidate_var))
    anchor_beta = math.fsum(left[i] * _finite(equity_betas[name], name) for i, name in enumerate(SLEEVES))
    candidate_beta = math.fsum(right[i] * _finite(equity_betas[name], name) for i, name in enumerate(SLEEVES))
    anchor_duration = math.fsum(left[i] * _finite(durations[name], name) for i, name in enumerate(SLEEVES))
    candidate_duration = math.fsum(right[i] * _finite(durations[name], name) for i, name in enumerate(SLEEVES))
    displacement = math.fsum(abs(right[i] - left[i]) for i in range(len(SLEEVES))) / 2.0
    checks = {
        "volatility": abs(candidate_vol - anchor_vol) <= volatility_tolerance + 1e-12,
        "equity_beta": abs(candidate_beta - anchor_beta) <= beta_tolerance + 1e-12,
        "duration": abs(candidate_duration - anchor_duration) <= duration_tolerance + 1e-12,
        "cumulative_displacement": displacement <= cumulative_displacement_cap + 1e-12,
    }
    return {
        "passed": all(checks.values()),
        "checks": checks,
        "anchor_volatility": anchor_vol,
        "candidate_volatility": candidate_vol,
        "volatility_change": candidate_vol - anchor_vol,
        "equity_beta_change": candidate_beta - anchor_beta,
        "duration_change": candidate_duration - anchor_duration,
        "cumulative_displacement": displacement,
    }


__all__ = (
    "REQUIRED_ADAPTIVE_DIMENSIONS",
    "SLEEVES",
    "adaptive_readiness",
    "apply_defensive_step",
    "continuous_pressure",
    "forward_reliability",
    "fixed_risk_diagnostics",
    "interpolate_number",
    "interpolate_weights",
)

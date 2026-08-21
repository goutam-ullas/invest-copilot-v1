"""Pure structural-return arithmetic for F8.2 synthetic and admitted inputs."""

from __future__ import annotations

import math
from typing import Mapping

from app.fund_policy.forward_regime_foundation_v1 import SLEEVES


CASES = ("pessimistic", "central", "optimistic")


def _finite(value: float, name: str) -> float:
    value = float(value)
    if not math.isfinite(value):
        raise ValueError(f"{name} must be finite")
    return value


def equity_nominal_return(
    *,
    dividend_yield: float,
    net_buyback_yield: float,
    real_earnings_growth: float,
    inflation: float,
    annual_valuation_normalization: float,
    fund_fee: float,
    fund_level_tax_tracking_drag: float,
) -> float:
    """Compose an annual nominal equity expectation from declared contributions."""
    return sum((
        _finite(dividend_yield, "dividend_yield"),
        _finite(net_buyback_yield, "net_buyback_yield"),
        _finite(real_earnings_growth, "real_earnings_growth"),
        _finite(inflation, "inflation"),
        _finite(annual_valuation_normalization, "annual_valuation_normalization"),
        -_finite(fund_fee, "fund_fee"),
        -_finite(fund_level_tax_tracking_drag, "fund_level_tax_tracking_drag"),
    ))


def nominal_bond_return(
    *,
    yield_to_maturity: float,
    roll_carry_adjustment: float,
    annual_default_loss: float,
    effective_duration: float,
    terminal_yield_change: float,
    horizon_years: float,
    fees_and_tax: float,
) -> float:
    """Approximate annualized bond return with a disclosed duration bridge."""
    horizon = _finite(horizon_years, "horizon_years")
    if horizon <= 0:
        raise ValueError("horizon_years must be positive")
    duration_effect = -_finite(effective_duration, "effective_duration") * _finite(
        terminal_yield_change, "terminal_yield_change"
    ) / horizon
    return (
        _finite(yield_to_maturity, "yield_to_maturity")
        + _finite(roll_carry_adjustment, "roll_carry_adjustment")
        - _finite(annual_default_loss, "annual_default_loss")
        + duration_effect
        - _finite(fees_and_tax, "fees_and_tax")
    )


def inflation_linked_bond_nominal_return(
    *,
    starting_real_yield: float,
    inflation: float,
    effective_duration: float,
    terminal_real_yield_change: float,
    horizon_years: float,
    fees_and_tax: float,
) -> float:
    """Compose nominal linker return using Fisher compounding plus duration."""
    horizon = _finite(horizon_years, "horizon_years")
    if horizon <= 0:
        raise ValueError("horizon_years must be positive")
    real_yield = _finite(starting_real_yield, "starting_real_yield")
    inflation_value = _finite(inflation, "inflation")
    fisher_return = (1 + real_yield) * (1 + inflation_value) - 1
    duration_effect = -_finite(effective_duration, "effective_duration") * _finite(
        terminal_real_yield_change, "terminal_real_yield_change"
    ) / horizon
    return fisher_return + duration_effect - _finite(fees_and_tax, "fees_and_tax")


def cash_return(*, average_short_rate: float, fees_and_tax: float) -> float:
    return _finite(average_short_rate, "average_short_rate") - _finite(
        fees_and_tax, "fees_and_tax"
    )


def additive_driver_return(*, drivers: Mapping[str, float], implementation_drag: float) -> float:
    """Compose gold, commodity, or currency assumptions without hidden intercepts."""
    if not drivers:
        raise ValueError("drivers must not be empty")
    return sum(_finite(value, name) for name, value in sorted(drivers.items())) - _finite(
        implementation_drag, "implementation_drag"
    )


def frontier_nominal_return(
    *, weights: Mapping[str, float], sleeve_returns: Mapping[str, float]
) -> float:
    """Aggregate one structural case across an exact six-sleeve frontier point."""
    if tuple(weights) != SLEEVES or tuple(sleeve_returns) != SLEEVES:
        raise ValueError("sleeve order differs")
    clean_weights = [_finite(weights[sleeve], f"weight:{sleeve}") for sleeve in SLEEVES]
    if any(weight < 0 for weight in clean_weights):
        raise ValueError("weights must be nonnegative")
    if not math.isclose(sum(clean_weights), 1.0, rel_tol=0, abs_tol=1e-12):
        raise ValueError("weights must sum to one")
    return math.fsum(
        weights[sleeve] * _finite(sleeve_returns[sleeve], f"return:{sleeve}")
        for sleeve in SLEEVES
    )


def validate_ordered_cases(cases: Mapping[str, float]) -> None:
    """Require declared uncertainty cases to be ordered without implying symmetry."""
    if tuple(cases) != CASES:
        raise ValueError("case order differs")
    values = [_finite(cases[case], case) for case in CASES]
    if values != sorted(values):
        raise ValueError("cases are not pessimistic-to-optimistic")


__all__ = (
    "CASES", "additive_driver_return", "cash_return", "equity_nominal_return",
    "frontier_nominal_return", "inflation_linked_bond_nominal_return",
    "nominal_bond_return", "validate_ordered_cases",
)

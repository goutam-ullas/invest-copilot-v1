"""Pure sizing calculations for the MF-Direct contract census."""

from __future__ import annotations

import math


TARGET_STRATEGY_VOLATILITY = 0.10
CLASS_RISK_SHARE = 0.25
MAX_GRANULARITY_RATIO = 1.25


def annualized_return_volatility(prices: list[float], *, periods_per_year: int = 252) -> float:
    if len(prices) < 3 or any(not math.isfinite(value) or value <= 0 for value in prices):
        raise ValueError("prices must contain at least three positive finite values")
    returns = [prices[index] / prices[index - 1] - 1.0 for index in range(1, len(prices))]
    mean = sum(returns) / len(returns)
    variance = sum((value - mean) ** 2 for value in returns) / (len(returns) - 1)
    return math.sqrt(variance * periods_per_year)


def per_market_risk_budget_eur(nav_eur: float, market_count_in_class: int) -> float:
    if not math.isfinite(nav_eur) or nav_eur <= 0 or market_count_in_class <= 0:
        raise ValueError("NAV and class market count must be positive")
    return nav_eur * TARGET_STRATEGY_VOLATILITY * CLASS_RISK_SHARE / market_count_in_class


def contract_sizing(
    *,
    nav_eur: float,
    market_count_in_class: int,
    price: float,
    price_scale: float,
    multiplier: float,
    annualized_volatility: float,
    usd_per_eur: float,
) -> dict[str, float | bool]:
    values = (nav_eur, price, price_scale, multiplier, annualized_volatility, usd_per_eur)
    if any(not math.isfinite(value) or value <= 0 for value in values):
        raise ValueError("sizing inputs must be positive and finite")
    notional_usd = price * price_scale * multiplier
    annual_risk_eur = notional_usd * annualized_volatility / usd_per_eur
    budget_eur = per_market_risk_budget_eur(nav_eur, market_count_in_class)
    ratio = annual_risk_eur / budget_eur
    minimum_nav = (
        annual_risk_eur * market_count_in_class
        / (TARGET_STRATEGY_VOLATILITY * CLASS_RISK_SHARE * MAX_GRANULARITY_RATIO)
    )
    return {
        "notional_usd": notional_usd,
        "one_contract_annual_risk_eur": annual_risk_eur,
        "one_contract_risk_percent_nav": annual_risk_eur / nav_eur,
        "per_market_risk_budget_eur": budget_eur,
        "granularity_ratio": ratio,
        "minimum_nav_for_125_percent_limit_eur": minimum_nav,
        "passes_125_percent_granularity_limit": ratio <= MAX_GRANULARITY_RATIO,
    }

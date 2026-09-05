"""Transparent conditional-return arithmetic for China equity research."""

from __future__ import annotations

import math
from typing import Mapping


def conditional_annual_return(
    *, dividend_yield: float, annual_eps_growth: float, current_forward_pe: float,
    terminal_pe: float, annual_eur_currency_return: float, annual_fee: float,
    horizon_years: int,
) -> float:
    values = (dividend_yield, annual_eps_growth, current_forward_pe, terminal_pe, annual_eur_currency_return, annual_fee)
    if any(not isinstance(value, (int, float)) or not math.isfinite(float(value)) for value in values):
        raise ValueError("scenario inputs must be finite numbers")
    if current_forward_pe <= 0 or terminal_pe <= 0 or horizon_years <= 0:
        raise ValueError("valuation multiples and horizon must be positive")
    valuation_return = (terminal_pe / current_forward_pe) ** (1 / horizon_years) - 1
    return (
        (1 + dividend_yield)
        * (1 + annual_eps_growth)
        * (1 + valuation_return)
        * (1 + annual_eur_currency_return)
        * (1 - annual_fee)
        - 1
    )


def scenario_range(
    scenario: Mapping[str, list[float]], *, dividend_yield: float,
    current_forward_pe: float, annual_fee: float, horizon_years: int,
) -> dict[str, float]:
    required = {"annual_eps_growth", "terminal_pe", "annual_eur_currency_return"}
    if set(scenario) != required or any(len(scenario[key]) != 2 for key in required):
        raise ValueError("scenario must contain exact low/high bands")
    low = conditional_annual_return(
        dividend_yield=dividend_yield,
        annual_eps_growth=scenario["annual_eps_growth"][0],
        current_forward_pe=current_forward_pe,
        terminal_pe=scenario["terminal_pe"][0],
        annual_eur_currency_return=scenario["annual_eur_currency_return"][0],
        annual_fee=annual_fee,
        horizon_years=horizon_years,
    )
    high = conditional_annual_return(
        dividend_yield=dividend_yield,
        annual_eps_growth=scenario["annual_eps_growth"][1],
        current_forward_pe=current_forward_pe,
        terminal_pe=scenario["terminal_pe"][1],
        annual_eur_currency_return=scenario["annual_eur_currency_return"][1],
        annual_fee=annual_fee,
        horizon_years=horizon_years,
    )
    return {"low": low, "high": high}

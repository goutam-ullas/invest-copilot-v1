"""Pure episode calculations for the V14 deep-tail transport sensitivity."""

from __future__ import annotations

import math
from typing import Mapping, Sequence


SLEEVES = (
    "global_equity",
    "nominal_bonds",
    "inflation_linked_bonds",
    "gold",
    "broad_commodities",
    "cash",
)


def compound(values: Sequence[float]) -> float:
    wealth = 1.0
    for value in values:
        value = float(value)
        if not math.isfinite(value) or value <= -1:
            raise ValueError("return must be finite and greater than -100%")
        wealth *= 1 + value
    return wealth - 1


def nominal_to_real(nominal_return: float, inflation: float) -> float:
    if not all(math.isfinite(float(v)) for v in (nominal_return, inflation)):
        raise ValueError("nominal return and inflation must be finite")
    if nominal_return <= -1 or inflation <= -1:
        raise ValueError("nominal return and inflation must exceed -100%")
    return (1 + nominal_return) / (1 + inflation) - 1


def convert_usd_nominal_to_nld_real(
    usd_nominal_return: float,
    nld_currency_per_usd_change_factor: float,
    nld_inflation: float,
) -> float:
    if not math.isfinite(float(nld_currency_per_usd_change_factor)) or nld_currency_per_usd_change_factor <= 0:
        raise ValueError("currency factor must be finite and positive")
    nld_nominal = (1 + float(usd_nominal_return)) * float(nld_currency_per_usd_change_factor) - 1
    return nominal_to_real(nld_nominal, nld_inflation)


def episode_result(
    annual_real_sleeves: Mapping[int, Mapping[str, float]],
    years: Sequence[int],
    weights: Mapping[str, float],
    *,
    linker_mode: str,
) -> dict[str, object]:
    if tuple(weights) != SLEEVES:
        raise ValueError("weights must use the canonical sleeve order")
    if any(not math.isfinite(float(v)) or float(v) < 0 for v in weights.values()):
        raise ValueError("weights must be finite and nonnegative")
    if not math.isclose(sum(float(v) for v in weights.values()), 1.0, abs_tol=1e-12):
        raise ValueError("weights must sum to one")
    if linker_mode not in {"NOMINAL_BOND_PROXY", "ZERO_REAL_PRINCIPAL_PROXY"}:
        raise ValueError("linker mode is invalid")
    required_observed = {"global_equity", "nominal_bonds", "gold", "broad_commodities", "cash"}
    annual_portfolio = []
    annual_components = []
    for year in years:
        row = annual_real_sleeves.get(int(year))
        if row is None or required_observed - set(row):
            raise ValueError(f"episode year is incomplete: {year}")
        if any(not math.isfinite(float(row[sleeve])) or float(row[sleeve]) <= -1 for sleeve in required_observed):
            raise ValueError(f"episode year contains an invalid return: {year}")
        linker = float(row["nominal_bonds"]) if linker_mode == "NOMINAL_BOND_PROXY" else 0.0
        completed = {**{sleeve: float(row[sleeve]) for sleeve in required_observed}, "inflation_linked_bonds": linker}
        portfolio_return = sum(float(weights[sleeve]) * completed[sleeve] for sleeve in SLEEVES)
        if portfolio_return <= -1:
            raise ValueError("portfolio return is at or below -100%")
        annual_portfolio.append(portfolio_return)
        annual_components.append({"year": int(year), **completed, "portfolio": portfolio_return})
    return {
        "linker_mode": linker_mode,
        "years": [int(year) for year in years],
        "cumulative_real_return": compound(annual_portfolio),
        "worst_annual_real_return": min(annual_portfolio),
        "annual_components": annual_components,
    }


def trailing_correlation(values_a: Sequence[float], values_b: Sequence[float]) -> float:
    if len(values_a) != len(values_b) or len(values_a) < 2:
        raise ValueError("correlation inputs must have equal length of at least two")
    mean_a = sum(values_a) / len(values_a)
    mean_b = sum(values_b) / len(values_b)
    da = [value - mean_a for value in values_a]
    db = [value - mean_b for value in values_b]
    denom = math.sqrt(sum(value * value for value in da) * sum(value * value for value in db))
    if denom == 0:
        raise ValueError("correlation is undefined for constant input")
    return sum(a * b for a, b in zip(da, db)) / denom


def select_positive_correlation_worst_window(
    annual_real_sleeves: Mapping[int, Mapping[str, float]],
    *,
    first_year: int = 1962,
    last_year: int = 2020,
    trailing_years: int = 10,
    window_years: int = 3,
) -> dict[str, object]:
    correlations: dict[int, float] = {}
    for year in range(first_year, last_year + 1):
        history = list(range(year - trailing_years, year))
        if not all(y in annual_real_sleeves for y in history):
            continue
        correlations[year] = trailing_correlation(
            [float(annual_real_sleeves[y]["global_equity"]) for y in history],
            [float(annual_real_sleeves[y]["nominal_bonds"]) for y in history],
        )
    candidates = []
    for start in range(first_year, last_year - window_years + 2):
        years = list(range(start, start + window_years))
        if not all(correlations.get(year, 0.0) > 0 for year in years):
            continue
        if not all(year in annual_real_sleeves for year in years):
            continue
        core = [
            0.6 * float(annual_real_sleeves[year]["global_equity"])
            + 0.4 * float(annual_real_sleeves[year]["nominal_bonds"])
            for year in years
        ]
        candidates.append((compound(core), start, years))
    if not candidates:
        raise ValueError("no complete positive-correlation window")
    cumulative, start, years = min(candidates, key=lambda item: (item[0], item[1]))
    return {
        "years": years,
        "selection_metric": "lowest_cumulative_real_60_equity_40_nominal_bonds",
        "selection_metric_value": cumulative,
        "trailing_correlations": {str(year): correlations[year] for year in years},
        "eligible_window_count": len(candidates),
    }


__all__ = (
    "SLEEVES",
    "compound",
    "convert_usd_nominal_to_nld_real",
    "episode_result",
    "nominal_to_real",
    "select_positive_correlation_worst_window",
    "trailing_correlation",
)

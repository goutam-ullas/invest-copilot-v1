"""Pure mechanics for the EQA2 equity-architecture falsification."""

from __future__ import annotations

import math
from statistics import mean, stdev
from typing import Any, Mapping, Sequence

import numpy as np

from app.fund_policy import d4_v6_deep_history as d4
from app.fund_policy import d4g_global_composite as d4g


REGIONS = ("US_LARGE", "DEVELOPED_EX_US", "EMERGING", "US_SMALL")
STATIC_WEIGHTS = {
    "REGIONAL_60_25_10_05": {"US_LARGE": 0.60, "DEVELOPED_EX_US": 0.25, "EMERGING": 0.10, "US_SMALL": 0.05},
    "US_HEAVY_70_15_10_05": {"US_LARGE": 0.70, "DEVELOPED_EX_US": 0.15, "EMERGING": 0.10, "US_SMALL": 0.05},
}
CENTURY_IDS = ("USA_ONLY", "GLOBAL_EQUAL", "GLOBAL_EX_US", "GLOBAL_US50", "GLOBAL_US70")


def capped_inverse_volatility(volatility: Mapping[str, float], cap: float = 0.40) -> dict[str, float]:
    if set(volatility) != set(REGIONS) or cap * len(volatility) < 1:
        raise ValueError("invalid volatility identities or cap")
    if any(not math.isfinite(value) or value <= 0 for value in volatility.values()):
        raise ValueError("positive finite volatility required")
    weights: dict[str, float] = {}
    active = set(volatility)
    remaining = 1.0
    while active:
        inverse = {name: 1 / volatility[name] for name in active}
        denominator = sum(inverse.values())
        proposed = {name: remaining * inverse[name] / denominator for name in active}
        capped = {name for name, value in proposed.items() if value > cap + 1e-12}
        if not capped:
            weights.update(proposed)
            break
        for name in capped:
            weights[name] = cap
            active.remove(name)
            remaining -= cap
    return weights


def lagged_inverse_volatility_returns(
    months: Sequence[str], components: Mapping[str, Sequence[float]], *, lookback: int = 36,
    cap: float = 0.40, trading_cost_bps: float = 10.0,
) -> tuple[dict[str, float], dict[str, dict[str, float]], float]:
    if set(components) != set(REGIONS) or any(len(values) != len(months) for values in components.values()):
        raise ValueError("aligned regional series required")
    weights: dict[str, float] | None = None
    output: dict[str, float] = {}
    rebalance_weights: dict[str, dict[str, float]] = {}
    total_turnover = 0.0
    previous_year = None
    for index, month in enumerate(months):
        if index < lookback:
            continue
        year = month[:4]
        cost = 0.0
        if weights is None or year != previous_year:
            volatility = {name: stdev(components[name][index - lookback:index]) for name in REGIONS}
            target = capped_inverse_volatility(volatility, cap)
            if weights is not None:
                turnover = 0.5 * sum(abs(target[name] - weights[name]) for name in REGIONS)
                total_turnover += turnover
                cost = turnover * trading_cost_bps / 10_000
            weights = target
            rebalance_weights[month] = dict(weights)
            previous_year = year
        gross = sum(weights[name] * components[name][index] for name in REGIONS)
        output[month] = gross - cost
        ending = {name: weights[name] * (1 + components[name][index]) for name in REGIONS}
        denominator = sum(ending.values())
        weights = {name: value / denominator for name, value in ending.items()}
    years = max(1, len(rebalance_weights) - 1)
    return output, rebalance_weights, total_turnover / years


def _compound(values: Sequence[float]) -> float:
    return math.prod(1 + value for value in values) - 1


def _drawdown_underwater(values: Sequence[float]) -> tuple[float, int]:
    wealth = peak = 1.0
    worst = 0.0
    underwater = longest = 0
    for value in values:
        wealth *= 1 + value
        if wealth >= peak:
            peak = wealth
            underwater = 0
        else:
            underwater += 1
            longest = max(longest, underwater)
            worst = min(worst, wealth / peak - 1)
    return worst, longest


def series_metrics(values: Sequence[float], periods_per_year: int) -> dict[str, Any]:
    if len(values) < periods_per_year * 3:
        raise ValueError("insufficient series")
    wealth = 1 + _compound(values)
    drawdown, underwater = _drawdown_underwater(values)
    return {
        "observations": len(values),
        "annualized_return": wealth ** (periods_per_year / len(values)) - 1,
        "annualized_volatility": stdev(values) * math.sqrt(periods_per_year),
        "maximum_drawdown": drawdown,
        "longest_underwater_periods": underwater,
        "content_sanity": {
            "first_3": list(values[:3]), "last_3": list(values[-3:]),
            "minimum": min(values), "maximum": max(values),
            "negative_count": sum(value < 0 for value in values),
            "positive_count": sum(value > 0 for value in values),
        },
    }


def pairwise_regret(
    series: Mapping[str, Sequence[float]], *, horizon: int, periods_per_year: int,
) -> dict[str, Any]:
    names = tuple(series)
    if any(len(series[name]) != len(series[names[0]]) for name in names):
        raise ValueError("regret series must align")
    rows = {}
    for left_index, left in enumerate(names):
        for right in names[left_index + 1:]:
            differences = []
            premiums = []
            for end in range(horizon, len(series[left]) + 1):
                left_wealth = 1 + _compound(series[left][end - horizon:end])
                right_wealth = 1 + _compound(series[right][end - horizon:end])
                differences.append(100 * (left_wealth - right_wealth))
                premiums.append((right_wealth / left_wealth) ** (periods_per_year / horizon) - 1)
            rows[f"{left}__{right}"] = {
                "interpretation": "positive means first-named architecture finishes wealthier",
                "overlapping_window_count": len(differences),
                "effective_nonoverlapping_window_count": len(series[left]) // horizon,
                "first_underperformance_rate": sum(value < 0 for value in differences) / len(differences),
                "median_wealth_difference_per_100": float(np.median(differences)),
                "worst_wealth_difference_per_100": min(differences),
                "best_wealth_difference_per_100": max(differences),
                "annualized_break_even_premium": {
                    "median": float(np.median(premiums)),
                    "minimum": min(premiums),
                    "maximum": max(premiums),
                },
            }
    return rows


def modern_leadership_summary(
    months: Sequence[str], regional: Mapping[str, Sequence[float]], candidates: Mapping[str, Sequence[float]],
) -> dict[str, Any]:
    years = sorted({month[:4] for month in months})
    candidate_years = {name: {year: [] for year in years} for name in candidates}
    regional_years = {name: {year: [] for year in years} for name in regional}
    for index, month in enumerate(months):
        year = month[:4]
        for name in candidates:
            candidate_years[name][year].append(candidates[name][index])
        for name in regional:
            regional_years[name][year].append(regional[name][index])
    states = {"US_LEADS": [], "US_TRAILS": []}
    for year in years:
        if len(regional_years["US_LARGE"][year]) != 12:
            continue
        us = _compound(regional_years["US_LARGE"][year])
        ex_us = mean((_compound(regional_years["DEVELOPED_EX_US"][year]), _compound(regional_years["EMERGING"][year])))
        states["US_LEADS" if us >= ex_us else "US_TRAILS"].append(year)
    return {
        state: {
            "year_count": len(state_years), "years": state_years,
            "candidate_mean_calendar_return": {
                name: (mean(_compound(candidate_years[name][year]) for year in state_years) if state_years else None)
                for name in candidates
            },
        }
        for state, state_years in states.items()
    }


def spyi_decomposition(spyi: Sequence[float], regional: Mapping[str, Sequence[float]]) -> dict[str, Any]:
    y = np.asarray(spyi, dtype=float)
    x = np.asarray([[regional[name][index] for name in REGIONS] for index in range(len(y))], dtype=float)
    simple = np.column_stack([np.ones(len(y)), x[:, 0]])
    simple_beta = np.linalg.lstsq(simple, y, rcond=None)[0]
    simple_fit = simple @ simple_beta
    design = np.column_stack([np.ones(len(y)), x])
    coefficients = np.linalg.lstsq(design, y, rcond=None)[0]
    fitted = design @ coefficients
    residual = y - fitted
    denominator = np.sum((y - y.mean()) ** 2)
    return {
        "spyi_spy_correlation": float(np.corrcoef(y, x[:, 0])[0, 1]),
        "spy_only_r_squared": float(1 - np.sum((y - simple_fit) ** 2) / denominator),
        "four_region_r_squared": float(1 - np.sum(residual ** 2) / denominator),
        "four_region_coefficients": {name: float(coefficients[index + 1]) for index, name in enumerate(REGIONS)},
        "annualized_intercept": float(coefficients[0] * 12),
        "annualized_residual_volatility": float(np.std(residual, ddof=1) * math.sqrt(12)),
        "interpretation": "descriptive return decomposition, not causal weights or expected returns",
    }


def scenario_table(static_weights: Mapping[str, Mapping[str, float]]) -> dict[str, Any]:
    scenarios = {
        "US_LEADS_3PP": {"US_LARGE": 0.08, "DEVELOPED_EX_US": 0.05, "EMERGING": 0.05, "US_SMALL": 0.07},
        "PARITY": {name: 0.06 for name in REGIONS},
        "NON_US_LEADS": {"US_LARGE": 0.04, "DEVELOPED_EX_US": 0.07, "EMERGING": 0.08, "US_SMALL": 0.05},
        "US_VALUATION_COMPRESSION": {"US_LARGE": 0.00, "DEVELOPED_EX_US": 0.05, "EMERGING": 0.06, "US_SMALL": 0.02},
        "GLOBAL_BEAR": {"US_LARGE": -0.10, "DEVELOPED_EX_US": -0.08, "EMERGING": -0.12, "US_SMALL": -0.14},
    }
    return {
        scenario: {
            "assumed_regional_returns": assumptions,
            "architecture_return": {
                name: sum(weights[region] * assumptions[region] for region in REGIONS)
                for name, weights in static_weights.items()
            },
        }
        for scenario, assumptions in scenarios.items()
    }


def century_equity_series(raw_rows: Sequence[Mapping[str, Any]], panel: str) -> tuple[list[int], dict[str, list[float]], dict[str, Any]]:
    lookup, countries, _ = d4g._load(raw_rows)
    span = (1880, 2020) if panel == "AVAILABILITY_CONDITIONED" else (1947, 2017)
    values = {name: [] for name in CENTURY_IDS}
    years = []
    leader = {"USA_LEADS": [], "USA_TRAILS": []}
    memberships = []
    for year in range(span[0], span[1] + 1):
        if panel == "AVAILABILITY_CONDITIONED":
            members = [iso for iso in countries if all(value is not None for value in d4g._converted_assets(lookup, iso, year).values())]
        elif panel == "CLEAN_LAGGED":
            members = [iso for iso in countries if d4g._base_valid(lookup, iso, year - 1)]
            if any(any(value is None for value in d4g._converted_assets(lookup, iso, year).values()) for iso in members):
                raise ValueError("clean lagged membership has missing current return")
        else:
            raise ValueError("unsupported century panel")
        if "USA" not in members or len(members) < 8 or not d4g._nld_valid(lookup, year) or not d4g._nld_valid(lookup, year - 1):
            raise ValueError("century membership differs")
        equity = {iso: float(d4g._converted_assets(lookup, iso, year)["eq_tr"]) for iso in members}
        ex_us = [value for iso, value in equity.items() if iso != "USA"]
        nominal = {
            "USA_ONLY": equity["USA"],
            "GLOBAL_EQUAL": mean(equity.values()),
            "GLOBAL_EX_US": mean(ex_us),
            "GLOBAL_US50": 0.50 * equity["USA"] + 0.50 * mean(ex_us),
            "GLOBAL_US70": 0.70 * equity["USA"] + 0.30 * mean(ex_us),
        }
        inflation = float(lookup["NLD", year]["cpi"]) / float(lookup["NLD", year - 1]["cpi"]) - 1
        real = {name: (1 + value) / (1 + inflation) - 1 for name, value in nominal.items()}
        state = "USA_LEADS" if real["USA_ONLY"] >= real["GLOBAL_EX_US"] else "USA_TRAILS"
        leader[state].append(year)
        for name in values:
            values[name].append(real[name])
        years.append(year)
        memberships.append(len(members))
    leadership = {
        state: {
            "year_count": len(state_years), "years": state_years,
            "candidate_mean_real_return": {
                name: (mean(values[name][years.index(year)] for year in state_years) if state_years else None)
                for name in values
            },
        }
        for state, state_years in leader.items()
    }
    return years, values, {
        "membership_count": {"minimum": min(memberships), "maximum": max(memberships), "mean": mean(memberships)},
        "leadership": leadership,
    }


def century_episodes(years: Sequence[int], series: Mapping[str, Sequence[float]]) -> dict[str, Any]:
    lookup = {year: index for index, year in enumerate(years)}
    output = {}
    for name, episode_years in d4.EPISODES.items():
        if all(year in lookup for year in episode_years):
            output[name] = {
                candidate: _compound([values[lookup[year]] for year in episode_years])
                for candidate, values in series.items()
            }
        else:
            output[name] = None
    return output


__all__ = (
    "CENTURY_IDS", "REGIONS", "STATIC_WEIGHTS", "capped_inverse_volatility",
    "century_episodes", "century_equity_series", "lagged_inverse_volatility_returns",
    "modern_leadership_summary", "pairwise_regret", "scenario_table", "series_metrics",
    "spyi_decomposition",
)

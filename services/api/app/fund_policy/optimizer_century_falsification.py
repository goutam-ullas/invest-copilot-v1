"""One-shot walk-forward optimizer falsification on annual three-asset evidence."""

from __future__ import annotations

import math
from statistics import mean, median, stdev
from typing import Any, Mapping, Sequence

import numpy as np

from app.fund_policy.d4_v6_deep_history import POINTS


TARGETS = {point: int(point[1:]) / 100 for point in POINTS}
TEST_DECADES = tuple(range(1910, 2020, 10))
BONFERRONI_Z = 2.6901


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def grid_weights() -> tuple[tuple[float, float, float], ...]:
    return tuple((equity / 100, bond / 100, (100 - equity - bond) / 100)
                 for equity in range(101) for bond in range(101 - equity))


def _geometric(values: Sequence[float]) -> float:
    wealth = math.prod(1.0 + value for value in values)
    _require(wealth > 0, "optimizer wealth differs")
    return wealth ** (1 / len(values)) - 1.0


def _terminal_wealth(values: Sequence[float]) -> float:
    return math.prod(1.0 + value for value in values)


def _drawdown(values: Sequence[float]) -> float:
    wealth = peak = 1.0
    deepest = 0.0
    for value in values:
        wealth *= 1.0 + value
        peak = max(peak, wealth)
        deepest = min(deepest, wealth / peak - 1.0)
    return deepest


def choose_weights(
    training: np.ndarray,
    target: float,
    prior_weights: Sequence[float],
) -> tuple[float, float, float] | None:
    _require(training.ndim == 2 and training.shape[1] == 3 and training.shape[0] >= 29, "optimizer training panel differs")
    raw_mean = training.mean(axis=0)
    grand_mean = float(raw_mean.mean())
    expected = 0.25 * raw_mean + 0.75 * grand_mean
    covariance = np.cov(training, rowvar=False, ddof=1)
    covariance = 0.5 * covariance + 0.5 * np.diag(np.diag(covariance))
    candidates = []
    for weights in grid_weights():
        vector = np.asarray(weights)
        volatility = math.sqrt(max(0.0, float(vector @ covariance @ vector)))
        if abs(volatility - target) <= 0.02 + 1e-12:
            expected_return = float(vector @ expected)
            turnover = 0.5 * sum(abs(weights[index] - float(prior_weights[index])) for index in range(3))
            candidates.append((-expected_return, turnover, weights))
    return min(candidates)[2] if candidates else None


def run_falsification(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    years = [int(row["year"]) for row in rows]
    _require(years == sorted(years) and len(years) == len(set(years)), "optimizer year panel differs")
    by_year = {int(row["year"]): np.asarray(row["real_assets"], dtype=float) for row in rows}
    _require(all(value.shape == (3,) and np.isfinite(value).all() and (value > -1).all() for value in by_year.values()), "optimizer asset returns differ")
    folds = []
    prior = {point: POINTS[point] for point in POINTS}
    paired = {point: [] for point in POINTS}
    infeasible = {point: 0 for point in POINTS}
    for start in TEST_DECADES:
        training_years = [year for year in years if year < start]
        test_years = list(range(start, start + 10))
        _require(len(training_years) >= 29 and all(year in by_year for year in test_years), "optimizer fold coverage differs")
        training = np.vstack([by_year[year] for year in training_years])
        test = np.vstack([by_year[year] for year in test_years])
        fold_points = {}
        for point in POINTS:
            weights = choose_weights(training, TARGETS[point], prior[point])
            static_weights = np.asarray(POINTS[point])
            static_returns = list(test @ static_weights)
            if weights is None:
                infeasible[point] += 1
                fold_points[point] = {"status": "infeasible"}
                continue
            turnover = 0.5 * sum(abs(weights[index] - float(prior[point][index])) for index in range(3))
            prior[point] = weights
            optimized_returns = list(test @ np.asarray(weights))
            optimized_geometric = _geometric(optimized_returns)
            static_geometric = _geometric(static_returns)
            difference = optimized_geometric - static_geometric
            paired[point].append(difference)
            optimized_vol = stdev(optimized_returns)
            optimized_drawdown = _drawdown(optimized_returns)
            static_ladder = {
                static_point: {
                    "annualized_real_return": _geometric(list(test @ np.asarray(static))),
                    "terminal_real_wealth": _terminal_wealth(list(test @ np.asarray(static))),
                    "realized_volatility": stdev(list(test @ np.asarray(static))),
                    "maximum_real_drawdown": _drawdown(list(test @ np.asarray(static))),
                }
                for static_point, static in POINTS.items()
            }
            dominated = any(
                metrics["annualized_real_return"] >= optimized_geometric
                and metrics["maximum_real_drawdown"] >= optimized_drawdown
                and (
                    metrics["annualized_real_return"] > optimized_geometric
                    or metrics["maximum_real_drawdown"] > optimized_drawdown
                )
                for metrics in static_ladder.values()
            )
            fold_points[point] = {
                "status": "complete",
                "weights": list(weights),
                "optimized_annualized_real_return": optimized_geometric,
                "static_annualized_real_return": static_geometric,
                "paired_difference": difference,
                "optimized_terminal_real_wealth": _terminal_wealth(optimized_returns),
                "optimized_realized_volatility": optimized_vol,
                "optimized_maximum_real_drawdown": optimized_drawdown,
                "boundary_turnover": turnover,
                "static_ladder": static_ladder,
                "dominated_by_any_static_point": dominated,
            }
        folds.append({"test_decade": f"{start}-{start + 9}", "training_year_count": len(training_years), "points": fold_points})
    summaries = {}
    point_decisions = {}
    for point, differences in paired.items():
        if len(differences) != 11:
            summaries[point] = {"status": "insufficient_feasible_folds", "infeasible_folds": infeasible[point]}
            point_decisions[point] = "INCONCLUSIVE_INFEASIBLE"
            continue
        average = mean(differences)
        half_width = BONFERRONI_Z * stdev(differences) / math.sqrt(len(differences))
        interval = [average - half_width, average + half_width]
        if interval[0] > 0 and average >= 0.005:
            decision = "LARGE_ADVANTAGE"
        elif interval[1] < 0 and average <= -0.005:
            decision = "ECONOMICALLY_ADVERSE"
        else:
            decision = "INCONCLUSIVE"
        point_decisions[point] = decision
        summaries[point] = {
            "status": "complete",
            "decision": decision,
            "feasible_folds": len(differences),
            "infeasible_folds": infeasible[point],
            "mean_paired_difference": average,
            "median_paired_difference": median(differences),
            "worst_paired_difference": min(differences),
            "optimistic_normal_bonferroni_interval": interval,
        }
    counts = {decision: list(point_decisions.values()).count(decision) for decision in set(point_decisions.values())}
    if counts.get("INCONCLUSIVE_INFEASIBLE", 0) >= 4:
        conclusion = "FALSIFIED_FEASIBILITY"
    elif counts.get("LARGE_ADVANTAGE", 0) >= 4 and counts.get("ECONOMICALLY_ADVERSE", 0) == 0:
        conclusion = "LARGE_ADVANTAGE_DISCOVERY_ONLY"
    elif counts.get("ECONOMICALLY_ADVERSE", 0) >= 4 and counts.get("LARGE_ADVANTAGE", 0) == 0:
        conclusion = "FALSIFIED"
    else:
        conclusion = "INCONCLUSIVE_UNDERPOWERED"
    return {
        "schema_version": "1.0",
        "artifact": "optimizer_century_falsification_result",
        "status": "TERMINAL_QUESTION_RETIRED",
        "conclusion": conclusion,
        "folds": folds,
        "point_summaries": summaries,
        "point_decisions": point_decisions,
        "power": {
            "fold_count": 11,
            "optimistic_80pct_mde_standard_deviations": 1.0649,
            "conditional_on_unverified_fold_independence": True,
        },
        "limitations": ["NON_PIT_STRESS_GRADE", "LAGGED_ADVERSE_GLOBAL_THREE_ASSET_PROXY", "SMALL_SAMPLE_NORMAL_INTERVAL_IS_OPTIMISTIC"],
        "authority": {"candidate_admission": False, "allocation": False, "deployment": False, "orders": False, "trades": False},
    }


__all__ = ("BONFERRONI_Z", "TARGETS", "TEST_DECADES", "choose_weights", "grid_weights", "run_falsification")

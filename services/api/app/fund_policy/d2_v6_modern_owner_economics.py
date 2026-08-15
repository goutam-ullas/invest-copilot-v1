"""Pure D2-V6 owner-economics and adjacent-regret research kernel."""

from __future__ import annotations

from decimal import Decimal
import math
from typing import Any, Mapping, Sequence

from app.fund_policy import canonical_strategic_runtime_v5 as runtime
from app.fund_policy import strategic_owner_economics_d2a as d2a
from app.fund_policy import strategic_owner_economics_d2b as d2b
from app.fund_policy import strategic_owner_economics_d2c as d2c
from app.fund_policy import v6_modern_seven_point as ledger_api


FIRST_RETURN_MONTH = "2015-12"
LAST_RETURN_MONTH = "2026-07"
RETURN_COUNT = 128
WINDOW_MONTHS = (84, 120)
WINDOW_COUNTS = {84: 45, 120: 9}
REAL_HURDLE = 0.03
CASH_HURDLE_SPREAD = 0.025
DEPLOYABLE_FRACTION = 0.9901246225591781
RESERVE_FRACTION = 0.009875377440821931
PROVISIONAL_TAX_EUR = 3036.01
MANDATE_NAV_EUR = 307432.30
DEPLOYABLE_CAPITAL_EUR = 304396.29
ADJACENT_PAIRS = tuple(zip(ledger_api.POINT_IDS, ledger_api.POINT_IDS[1:]))
RELEASE_TYPES = ("revised", "first_release")


class D2V6ModernOwnerEconomicsError(ValueError):
    """The supplied D2-V6 input or a deterministic invariant differs."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise D2V6ModernOwnerEconomicsError(message)


def _finite(value: Any, message: str) -> float:
    _require(not isinstance(value, bool) and isinstance(value, (int, float)), message)
    number = float(value)
    _require(math.isfinite(number), message)
    return number


def _ledger_returns(values: Any) -> list[float]:
    _require(isinstance(values, list) and all(type(value) is str for value in values), "ledger return representation differs")
    try:
        parsed = [float(Decimal(value)) for value in values]
    except Exception as exc:
        raise D2V6ModernOwnerEconomicsError("ledger return value differs") from exc
    _require(all(math.isfinite(value) and value > -1.0 for value in parsed), "ledger return value differs")
    return parsed


def _percentile(values: Sequence[float], quantile: float) -> float:
    _require(bool(values) and 0.0 <= quantile <= 1.0, "percentile input differs")
    ordered = sorted(_finite(value, "summary value differs") for value in values)
    position = (len(ordered) - 1) * quantile
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return ordered[lower]
    weight = position - lower
    return ordered[lower] * (1.0 - weight) + ordered[upper] * weight


def numeric_summary(values: Sequence[float]) -> dict[str, float | int]:
    """Return the preregistered six-number linear-quantile summary."""

    _require(bool(values), "summary is empty")
    parsed = [_finite(value, "summary value differs") for value in values]
    return {
        "count": len(parsed),
        "minimum": min(parsed),
        "p25": _percentile(parsed, 0.25),
        "median": _percentile(parsed, 0.50),
        "p75": _percentile(parsed, 0.75),
        "maximum": max(parsed),
    }


def annualized_geometric_return(returns: Sequence[float]) -> float:
    _require(bool(returns), "return path is empty")
    parsed = [_finite(value, "return path differs") for value in returns]
    _require(all(value > -1.0 for value in parsed), "return path differs")
    result = math.prod(1.0 + value for value in parsed) ** (12.0 / len(parsed)) - 1.0
    _require(math.isfinite(result), "annualized return differs")
    return result


def _wealth(returns: Sequence[float]) -> float:
    parsed = [_finite(value, "return path differs") for value in returns]
    _require(bool(parsed) and all(value > -1.0 for value in parsed), "return path differs")
    result = math.prod(1.0 + value for value in parsed)
    _require(math.isfinite(result) and result > 0.0, "terminal wealth differs")
    return result


def drawdown_magnitude_and_underwater_months(returns: Sequence[float]) -> tuple[float, int]:
    """Measure positive drawdown magnitude and longest monthly underwater run."""

    wealth = peak = 1.0
    deepest = 0.0
    current = longest = 0
    for value in returns:
        parsed = _finite(value, "return path differs")
        _require(parsed > -1.0, "return path differs")
        wealth *= 1.0 + parsed
        _require(math.isfinite(wealth) and wealth > 0.0, "wealth path differs")
        if wealth >= peak:
            peak = wealth
            current = 0
        else:
            current += 1
            longest = max(longest, current)
            deepest = max(deepest, 1.0 - wealth / peak)
    return deepest, longest


def _real_returns(nominal: Sequence[float], levels: Sequence[float]) -> list[float]:
    _require(len(levels) == len(nominal) + 1, "inflation and return alignment differs")
    result: list[float] = []
    for value, prior, current in zip(nominal, levels[:-1], levels[1:], strict=True):
        inflation = current / prior - 1.0
        real = (1.0 + value) / (1.0 + inflation) - 1.0
        _require(math.isfinite(real) and real > -1.0, "real return differs")
        result.append(real)
    return result


def _windows(values: Sequence[float], length: int) -> list[list[float]]:
    expected = WINDOW_COUNTS[length]
    result = [list(values[start:start + length]) for start in range(len(values) - length + 1)]
    _require(len(result) == expected and all(len(window) == length for window in result), "window coverage differs")
    return result


def _two_level_numeric(rows: Sequence[Sequence[float]]) -> dict[str, Any]:
    _require(bool(rows) and all(bool(row) for row in rows), "two-level input differs")
    counts = {len(row) for row in rows}
    _require(len(counts) == 1, "two-level window count differs")
    inner = {
        "minimum": [min(row) for row in rows],
        "p25": [_percentile(row, 0.25) for row in rows],
        "median": [_percentile(row, 0.50) for row in rows],
        "maximum": [max(row) for row in rows],
    }
    return {
        "variant_count": len(rows),
        "observations_per_variant": next(iter(counts)),
        "across_variant_statistics": {name: numeric_summary(values) for name, values in inner.items()},
    }


def _two_level_share(rows: Sequence[Sequence[bool]]) -> dict[str, Any]:
    _require(bool(rows) and all(bool(row) for row in rows), "two-level share input differs")
    counts = {len(row) for row in rows}
    _require(len(counts) == 1, "two-level window count differs")
    shares = [sum(row) / len(row) for row in rows]
    total = sum(sum(row) for row in rows)
    observations = sum(len(row) for row in rows)
    return {
        "variant_count": len(rows),
        "observations_per_variant": next(iter(counts)),
        "variant_share_summary": numeric_summary(shares),
        "descriptive_total_share": total / observations,
        "descriptive_count": total,
        "variant_window_count": observations,
        "independence_claimed": False,
    }


def _horizon_numeric(paths: Sequence[Sequence[float]], months: int) -> dict[str, Any]:
    rows = [[annualized_geometric_return(window) for window in _windows(path, months)] for path in paths]
    return _two_level_numeric(rows)


def _horizon_clearance(paths: Sequence[Sequence[float]], months: int, threshold: float) -> dict[str, Any]:
    rows = [[annualized_geometric_return(window) >= threshold for window in _windows(path, months)] for path in paths]
    return _two_level_share(rows)


def _cash_horizon(
    paths: Sequence[Sequence[float]], cash_returns: Sequence[float], months: int
) -> tuple[dict[str, Any], dict[str, Any]]:
    cash_windows = _windows(cash_returns, months)
    excess_rows: list[list[float]] = []
    clearance_rows: list[list[bool]] = []
    for path in paths:
        candidate_windows = _windows(path, months)
        excess = [
            annualized_geometric_return(candidate) - annualized_geometric_return(cash) - CASH_HURDLE_SPREAD
            for candidate, cash in zip(candidate_windows, cash_windows, strict=True)
        ]
        excess_rows.append(excess)
        clearance_rows.append([value >= 0.0 for value in excess])
    return _two_level_numeric(excess_rows), _two_level_share(clearance_rows)


def _point_result(
    point_id: str,
    nominal_paths: Sequence[Sequence[float]],
    levels: Mapping[str, Sequence[float]],
    cash_returns: Sequence[float],
) -> dict[str, Any]:
    full_nominal = [annualized_geometric_return(path) for path in nominal_paths]
    release_results: dict[str, Any] = {}
    for release in RELEASE_TYPES:
        real_paths = [_real_returns(path, levels[release]) for path in nominal_paths]
        full_real = [annualized_geometric_return(path) for path in real_paths]
        release_results[release] = {
            "annualized_real_return": {
                "full_period": numeric_summary(full_real),
                "rolling_84m": _horizon_numeric(real_paths, 84),
                "rolling_120m": _horizon_numeric(real_paths, 120),
            },
            "inflation_plus_3_clearance": {
                "full_period": _two_level_share([[value >= REAL_HURDLE] for value in full_real]),
                "rolling_84m": _horizon_clearance(real_paths, 84, REAL_HURDLE),
                "rolling_120m": _horizon_clearance(real_paths, 120, REAL_HURDLE),
            },
        }

    cash_full = annualized_geometric_return(cash_returns)
    full_cash_excess = [value - cash_full - CASH_HURDLE_SPREAD for value in full_nominal]
    cash_84_excess, cash_84_clear = _cash_horizon(nominal_paths, cash_returns, 84)
    cash_120_excess, cash_120_clear = _cash_horizon(nominal_paths, cash_returns, 120)
    reserve_paths = [
        [DEPLOYABLE_FRACTION * value + RESERVE_FRACTION * cash for value, cash in zip(path, cash_returns, strict=True)]
        for path in nominal_paths
    ]
    reserve_cost = {
        "full_period": numeric_summary([
            annualized_geometric_return(path) - annualized_geometric_return(reserve)
            for path, reserve in zip(nominal_paths, reserve_paths, strict=True)
        ]),
        "rolling_84m": _two_level_numeric([
            [annualized_geometric_return(left) - annualized_geometric_return(right)
             for left, right in zip(_windows(path, 84), _windows(reserve, 84), strict=True)]
            for path, reserve in zip(nominal_paths, reserve_paths, strict=True)
        ]),
        "rolling_120m": _two_level_numeric([
            [annualized_geometric_return(left) - annualized_geometric_return(right)
             for left, right in zip(_windows(path, 120), _windows(reserve, 120), strict=True)]
            for path, reserve in zip(nominal_paths, reserve_paths, strict=True)
        ]),
    }
    return {
        "point_id": point_id,
        "status": "AVAILABLE",
        "variant_count": len(nominal_paths),
        "annualized_nominal_return": {
            "full_period": numeric_summary(full_nominal),
            "rolling_84m": _horizon_numeric(nominal_paths, 84),
            "rolling_120m": _horizon_numeric(nominal_paths, 120),
        },
        "release_treatments": release_results,
        "cash_plus_2_5_additive_percentage_points": {
            "full_period_excess": numeric_summary(full_cash_excess),
            "full_period_clearance": _two_level_share([[value >= 0.0] for value in full_cash_excess]),
            "rolling_84m_excess": cash_84_excess,
            "rolling_84m_clearance": cash_84_clear,
            "rolling_120m_excess": cash_120_excess,
            "rolling_120m_clearance": cash_120_clear,
            "d4_multiplicative_bill_comparison_reconciled": False,
        },
        "maintained_weight_reserve_opportunity_cost": reserve_cost,
    }


def _regret_release(
    low_paths: Sequence[Sequence[float]],
    high_paths: Sequence[Sequence[float]],
    levels: Sequence[float],
    variant_ids: Sequence[str],
    months: Sequence[str],
    *,
    include_path_risk: bool,
) -> dict[str, Any]:
    wealth_rows: list[list[float]] = []
    underperformance_rows: list[list[bool]] = []
    tie_rows: list[list[bool]] = []
    break_even_rows: list[list[float]] = []
    drawdown_rows: list[list[float]] = []
    underwater_rows: list[list[float]] = []
    observations: list[tuple[float, int, int]] = []
    for variant_index, (low_nominal, high_nominal) in enumerate(zip(low_paths, high_paths, strict=True)):
        low_real = _real_returns(low_nominal, levels)
        high_real = _real_returns(high_nominal, levels)
        low_windows = _windows(low_real, 120)
        high_windows = _windows(high_real, 120)
        wealth_values: list[float] = []
        underperformance: list[bool] = []
        ties: list[bool] = []
        break_even: list[float] = []
        drawdowns: list[float] = []
        underwater: list[float] = []
        for start, (low_window, high_window) in enumerate(zip(low_windows, high_windows, strict=True)):
            low_wealth = _wealth(low_window)
            high_wealth = _wealth(high_window)
            difference = 100.0 * (high_wealth - low_wealth)
            wealth_values.append(difference)
            underperformance.append(difference < 0.0)
            ties.append(difference == 0.0)
            break_even.append((low_wealth / high_wealth) ** (1.0 / 10.0) - 1.0)
            observations.append((difference, variant_index, start))
            if include_path_risk:
                low_drawdown, low_underwater = drawdown_magnitude_and_underwater_months(low_window)
                high_drawdown, high_underwater = drawdown_magnitude_and_underwater_months(high_window)
                drawdowns.append(high_drawdown - low_drawdown)
                underwater.append(float(high_underwater - low_underwater))
        wealth_rows.append(wealth_values)
        underperformance_rows.append(underperformance)
        tie_rows.append(ties)
        break_even_rows.append(break_even)
        if include_path_risk:
            drawdown_rows.append(drawdowns)
            underwater_rows.append(underwater)

    worst_value, worst_variant, worst_start = min(observations, key=lambda item: (item[0], item[1], item[2]))
    result: dict[str, Any] = {
        "wealth_difference_per_100": _two_level_numeric(wealth_rows),
        "underperformance": _two_level_share(underperformance_rows),
        "tie": _two_level_share(tie_rows),
        "break_even_annual_premium": _two_level_numeric(break_even_rows),
        "global_worst_wealth_observation": {
            "wealth_difference_per_100": worst_value,
            "variant_id": variant_ids[worst_variant],
            "window_start": months[worst_start],
            "window_end": months[worst_start + 119],
        },
    }
    if include_path_risk:
        result["drawdown_magnitude_difference"] = _two_level_numeric(drawdown_rows)
        result["underwater_month_difference"] = _two_level_numeric(underwater_rows)
    return result


def calculate_adjacent_regret(
    low_paths: Sequence[Sequence[float]],
    high_paths: Sequence[Sequence[float]],
    levels: Mapping[str, Sequence[float]],
    cash_returns: Sequence[float],
    variant_ids: Sequence[str],
    months: Sequence[str],
) -> dict[str, Any]:
    """Calculate the preregistered matched two-level 120-month regret."""

    _require(
        len(low_paths) == len(high_paths) == len(variant_ids) > 0
        and len(months) == len(cash_returns) == RETURN_COUNT,
        "adjacent regret comparison set differs",
    )
    for paths in (low_paths, high_paths):
        _require(all(len(path) == RETURN_COUNT for path in paths), "adjacent regret path coverage differs")
    for release in RELEASE_TYPES:
        _require(release in levels and len(levels[release]) == RETURN_COUNT + 1, "HICP release coverage differs")

    base = {
        release: _regret_release(
            low_paths, high_paths, levels[release], variant_ids, months,
            include_path_risk=release == "revised",
        )
        for release in RELEASE_TYPES
    }
    reserve_low = [
        [DEPLOYABLE_FRACTION * value + RESERVE_FRACTION * cash for value, cash in zip(path, cash_returns, strict=True)]
        for path in low_paths
    ]
    reserve_high = [
        [DEPLOYABLE_FRACTION * value + RESERVE_FRACTION * cash for value, cash in zip(path, cash_returns, strict=True)]
        for path in high_paths
    ]
    reserve = {
        release: _regret_release(
            reserve_low, reserve_high, levels[release], variant_ids, months,
            include_path_risk=False,
        )
        for release in RELEASE_TYPES
    }
    return {
        "status": "AVAILABLE",
        "release_treatments": base,
        "maintained_weight_reserve_sensitivity": reserve,
        "variant_count": len(variant_ids),
        "window_count_per_variant": WINDOW_COUNTS[120],
        "variant_window_count": len(variant_ids) * WINDOW_COUNTS[120],
        "independent_observations_claimed": False,
        "historical_start_date_count": WINDOW_COUNTS[120],
        "inference_authorized": False,
        "external_tax_pairwise_regret_eur": 0.0,
    }


def _extract_paths(ledger: ledger_api.V6ModernLedger) -> tuple[dict[str, list[list[float]] | None], dict[str, list[str]]]:
    expected_records = len(ledger_api.POINT_IDS) * runtime.CANONICAL_VARIANT_COUNT
    _require(len(ledger.path_records) == expected_records, "ledger path count differs")
    origin_months = [origin[:7] for origin in ledger_api.ORIGINS]
    expected_months = d2a._month_range(FIRST_RETURN_MONTH, RETURN_COUNT)
    selected = [index for index, month in enumerate(origin_months) if FIRST_RETURN_MONTH <= month <= LAST_RETURN_MONTH]
    _require([origin_months[index] for index in selected] == expected_months, "ledger and owner-economics overlap differs")
    output: dict[str, list[list[float]] | None] = {}
    failures: dict[str, list[str]] = {}
    for point_index, point_id in enumerate(ledger_api.POINT_IDS):
        start = point_index * runtime.CANONICAL_VARIANT_COUNT
        records = ledger.path_records[start:start + runtime.CANONICAL_VARIANT_COUNT]
        incomplete = [
            runtime.CANONICAL_VARIANT_IDS[index]
            for index, path in enumerate(records)
            if path.get("completed_origin_count") != len(ledger_api.ORIGINS)
            or not isinstance(path.get("fund_returns"), list)
            or len(path["fund_returns"]) != len(ledger_api.ORIGINS)
        ]
        if incomplete:
            output[point_id] = None
            failures[point_id] = incomplete
            continue
        parsed = [_ledger_returns(path["fund_returns"]) for path in records]
        output[point_id] = [[path[index] for index in selected] for path in parsed]
    return output, failures


def build_owner_economics(
    ledger: ledger_api.V6ModernLedger,
    hicp_panel: Mapping[str, Any],
    eonia_raw: bytes,
    estr_raw: bytes,
    tax: Mapping[str, Any],
    deployable: Mapping[str, Any],
    signed: Mapping[str, Any],
    acceptance: Mapping[str, Any],
) -> dict[str, Any]:
    """Build D2-V6 only from caller-supplied, already-authorized values."""

    ledger_api.validate_ledger(ledger)
    levels = d2a.validate_hicp_panel(hicp_panel)
    months, cash_returns = d2b.build_monthly_cash_returns(eonia_raw, estr_raw)
    _require(months == d2a._month_range(FIRST_RETURN_MONTH, RETURN_COUNT), "cash comparison period differs")
    context = d2c.validate_context(tax, deployable, signed, acceptance)
    _require(
        context["deployable_fraction"] == DEPLOYABLE_FRACTION
        and context["reserve_fraction"] == RESERVE_FRACTION,
        "reserve fractions differ",
    )
    point_paths, failures = _extract_paths(ledger)
    point_results: list[dict[str, Any]] = []
    for point_id in ledger_api.POINT_IDS:
        paths = point_paths[point_id]
        if paths is None:
            point_results.append({
                "point_id": point_id,
                "status": "UNAVAILABLE_INCOMPLETE_PATHS",
                "incomplete_variant_ids": failures[point_id],
                "survivor_only_result_published": False,
            })
        else:
            point_results.append(_point_result(point_id, paths, levels, cash_returns))

    regret_results: list[dict[str, Any]] = []
    for low, high in ADJACENT_PAIRS:
        low_paths, high_paths = point_paths[low], point_paths[high]
        if low_paths is None or high_paths is None:
            regret_results.append({
                "pair_id": f"{low}__{high}",
                "low_point": low,
                "high_point": high,
                "status": "UNAVAILABLE_INCOMPLETE_PATHS",
                "affected_points": [point for point in (low, high) if point_paths[point] is None],
                "survivor_only_result_published": False,
            })
            continue
        regret_results.append({
            "pair_id": f"{low}__{high}",
            "low_point": low,
            "high_point": high,
            **calculate_adjacent_regret(
                low_paths, high_paths, levels, cash_returns,
                runtime.CANONICAL_VARIANT_IDS, months,
            ),
        })

    return {
        "schema_version": "1.0",
        "artifact": "d2_v6_modern_seven_point_owner_economics",
        "status": "RESEARCH_ONLY",
        "period": {
            "first_return_month": FIRST_RETURN_MONTH,
            "last_return_month": LAST_RETURN_MONTH,
            "return_month_count": RETURN_COUNT,
        },
        "horizons": {
            "full_period": {"months": RETURN_COUNT, "window_count_per_variant": 1},
            "rolling_84m": {"months": 84, "window_count_per_variant": WINDOW_COUNTS[84]},
            "rolling_120m": {"months": 120, "window_count_per_variant": WINDOW_COUNTS[120]},
        },
        "point_order": list(ledger_api.POINT_IDS),
        "adjacent_pair_order": [f"{low}__{high}" for low, high in ADJACENT_PAIRS],
        "point_results": point_results,
        "adjacent_regret_120m": regret_results,
        "owner_tax_context": {
            "provisional_tax_eur": PROVISIONAL_TAX_EUR,
            "tax_payment_source": "outside_mandate",
            "tax_deducted_from_returns": False,
            "pairwise_tax_regret_eur": 0.0,
            "mandate_nav_eur": MANDATE_NAV_EUR,
            "deployable_capital_eur": DEPLOYABLE_CAPITAL_EUR,
            "deployable_fraction": DEPLOYABLE_FRACTION,
            "reserve_fraction": RESERVE_FRACTION,
            "reserve_treatment": "maintained_weight_monthly_research_sensitivity",
        },
        "conventions": {
            "candidate_returns": "net_of_modeled_ledger_trading_costs",
            "inflation_plus_3": "annualized_real_geometric_return_at_least_3_percent",
            "cash_plus_2_5": "additive_annualized_percentage_points_D2B",
            "d4_bill_comparator": "multiplicative_wealth_not_reconciled",
            "reserve_rebalance_cost_included": False,
            "transition_cost_included": False,
            "instrument_specific_tax_included": False,
        },
        "limitations": [
            "nine_overlapping_historical_start_dates_are_descriptive_not_inference",
            "variants_are_structural_sensitivities_not_independent_observations",
            "growth_valuation_and_broader_regime_profiles_unavailable",
            "D3_transition_costs_unavailable",
            "instrument_specific_tax_unavailable",
            "no_ranking_selection_or_frontier_recomputation",
        ],
        "portfolio_authority": "none",
        "selection_authorized": False,
        "allocation_authorized": False,
        "deployment_authorized": False,
        "orders_authorized": False,
        "trades_authorized": False,
    }


__all__ = (
    "ADJACENT_PAIRS",
    "D2V6ModernOwnerEconomicsError",
    "annualized_geometric_return",
    "build_owner_economics",
    "calculate_adjacent_regret",
    "drawdown_magnitude_and_underwater_months",
    "numeric_summary",
)

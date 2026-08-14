"""Deterministic EUR overnight cash-hurdle completion for strategic candidates."""

from __future__ import annotations

import csv
from datetime import date, timedelta
import io
import math
from typing import Any, Mapping, Sequence

from app.fund_policy import canonical_strategic_runtime_v5 as runtime
from app.fund_policy import canonical_strategic_static_optimizer_executor_v2 as ledger_api
from app.fund_policy import strategic_owner_economics_d2a as d2a


EONIA_FIRST_DATE = date(2015, 12, 1)
EONIA_LAST_DATE = date(2019, 9, 30)
ESTR_FIRST_DATE = date(2019, 10, 1)
ESTR_LAST_DATE = date(2026, 8, 3)
ESTR_SPREAD_PERCENTAGE_POINTS = 0.085
CASH_HURDLE_SPREAD = 0.025


class StrategicOwnerEconomicsD2BError(ValueError):
    pass


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise StrategicOwnerEconomicsD2BError(message)


def easter_sunday(year: int) -> date:
    a = year % 19
    b, c = divmod(year, 100)
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    length = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * length) // 451
    month = (h + length - 7 * m + 114) // 31
    day = (h + length - 7 * m + 114) % 31 + 1
    return date(year, month, day)


def target_closures(year: int) -> set[date]:
    easter = easter_sunday(year)
    return {
        date(year, 1, 1), easter - timedelta(days=2), easter + timedelta(days=1),
        date(year, 5, 1), date(year, 12, 25), date(year, 12, 26),
    }


def expected_target_dates(first: date, last: date) -> list[date]:
    _require(first <= last, "TARGET date range differs")
    result = []
    current = first
    while current <= last:
        if current.weekday() < 5 and current not in target_closures(current.year):
            result.append(current)
        current += timedelta(days=1)
    return result


def parse_ecb_csv(raw: bytes, first: date, last: date) -> list[tuple[date, float]]:
    try:
        text = raw.decode("utf-8-sig")
        reader = csv.DictReader(io.StringIO(text))
    except UnicodeDecodeError as exc:
        raise StrategicOwnerEconomicsD2BError("ECB CSV encoding differs") from exc
    _require(reader.fieldnames is not None and {"TIME_PERIOD", "OBS_VALUE"}.issubset(reader.fieldnames), "ECB CSV schema differs")
    parsed: dict[date, float] = {}
    for row in reader:
        try:
            observed = date.fromisoformat(row["TIME_PERIOD"])
            value = float(row["OBS_VALUE"])
        except (TypeError, ValueError) as exc:
            raise StrategicOwnerEconomicsD2BError("ECB observation differs") from exc
        if not first <= observed <= last:
            continue
        _require(observed not in parsed and math.isfinite(value) and -10.0 < value < 20.0, "ECB observation differs")
        parsed[observed] = value
    expected = expected_target_dates(first, last)
    _require(sorted(parsed) == expected, "ECB TARGET date coverage differs")
    return [(observed, parsed[observed]) for observed in expected]


def simple_act360_factor(rate_percentage: float, days: int) -> float:
    _require(math.isfinite(rate_percentage) and type(days) is int and days > 0, "cash accrual input differs")
    factor = 1.0 + (rate_percentage / 100.0) * days / 360.0
    _require(factor > 0 and math.isfinite(factor), "cash accrual factor differs")
    return factor


def build_monthly_cash_returns(eonia_raw: bytes, estr_raw: bytes) -> tuple[list[str], list[float]]:
    eonia = parse_ecb_csv(eonia_raw, EONIA_FIRST_DATE, EONIA_LAST_DATE)
    estr = [(observed, value + ESTR_SPREAD_PERCENTAGE_POINTS) for observed, value in parse_ecb_csv(estr_raw, ESTR_FIRST_DATE, ESTR_LAST_DATE)]
    rates = eonia + estr
    _require(rates[0][0] == EONIA_FIRST_DATE and rates[-1][0] == ESTR_LAST_DATE, "cash coverage differs")
    intervals = [(observed, next_date, rate) for (observed, rate), (next_date, _) in zip(rates[:-1], rates[1:], strict=True)]
    months = d2a._month_range(d2a.FIRST_RETURN_MONTH, d2a.RETURN_COUNT)
    returns = []
    for month in months:
        start = date.fromisoformat(month + "-01")
        next_month = date(start.year + (start.month == 12), 1 if start.month == 12 else start.month + 1, 1)
        factor = 1.0
        covered_days = 0
        for interval_start, interval_end, rate in intervals:
            overlap_start = max(start, interval_start)
            overlap_end = min(next_month, interval_end)
            if overlap_start >= overlap_end:
                continue
            days = (overlap_end - overlap_start).days
            factor *= simple_act360_factor(rate, days)
            covered_days += days
        _require(covered_days == (next_month - start).days, "cash calendar-month coverage differs")
        returns.append(factor - 1.0)
    return months, returns


def _interval(values: Sequence[float]) -> dict[str, float]:
    return {"lower": min(values), "upper": max(values)}


def analyze_candidate(candidate_id: str, variant_ids: Sequence[str], months: Sequence[str], paths: Sequence[Mapping[str, Any]], cash_returns: Sequence[float]) -> dict[str, Any]:
    _require(len(paths) == len(variant_ids) == runtime.CANONICAL_VARIANT_COUNT, "candidate path set differs")
    _require(len(months) == len(cash_returns) == d2a.RETURN_COUNT, "cash comparison period differs")
    cash_full = d2a.annualized_geometric_return(cash_returns)
    full_excess = []
    rolling = []
    for variant_id, path in zip(variant_ids, paths, strict=True):
        _require(path.get("completed_origin_count") == d2a.RETURN_COUNT, "candidate path is incomplete")
        candidate_returns = d2a._ledger_returns(path.get("fund_returns", []))
        _require(len(candidate_returns) == d2a.RETURN_COUNT, "candidate return count differs")
        full_excess.append(d2a.annualized_geometric_return(candidate_returns) - cash_full - CASH_HURDLE_SPREAD)
        for start_index in range(d2a.ROLLING_WINDOW_COUNT):
            end_index = start_index + d2a.ROLLING_MONTHS
            candidate_annual = d2a.annualized_geometric_return(candidate_returns[start_index:end_index])
            cash_annual = d2a.annualized_geometric_return(cash_returns[start_index:end_index])
            rolling.append({
                "variant_id": variant_id, "window_start": months[start_index], "window_end": months[end_index - 1],
                "excess": candidate_annual - cash_annual - CASH_HURDLE_SPREAD,
            })
    worst = min(rolling, key=lambda row: (row["excess"], row["window_start"], row["window_end"], row["variant_id"]))
    return {
        "candidate_id": candidate_id,
        "variant_count": len(paths),
        "full_period_cash_hurdle_excess": _interval(full_excess),
        "full_period_hurdle_cleared_by_every_variant": all(value >= 0.0 for value in full_excess),
        "worst_rolling_84m_cash_hurdle_excess": worst["excess"],
        "worst_rolling_84m_window_start": worst["window_start"],
        "worst_rolling_84m_window_end": worst["window_end"],
        "every_rolling_84m_window_cleared_by_every_variant": all(row["excess"] >= 0.0 for row in rolling),
    }


def build_owner_economics(ledger: ledger_api.StaticOptimizerLedgerV2, eonia_raw: bytes, estr_raw: bytes) -> dict[str, Any]:
    ledger_api.validate_ledger(ledger)
    months, cash_returns = build_monthly_cash_returns(eonia_raw, estr_raw)
    origins = [origin for origin in ledger_api.ORIGINS if d2a.FIRST_RETURN_MONTH <= origin[:7] <= d2a.LAST_MONTH]
    _require([origin[:7] for origin in origins] == months, "ledger and cash overlap differs")
    first_index = list(ledger_api.ORIGINS).index(origins[0])
    last_index = first_index + d2a.RETURN_COUNT
    candidates, ineligible = [], []
    for candidate_index, candidate_id in enumerate(ledger_api.CANDIDATE_IDS):
        path_start = candidate_index * runtime.CANONICAL_VARIANT_COUNT
        source_paths = ledger.path_records[path_start:path_start + runtime.CANONICAL_VARIANT_COUNT]
        if any(path["completed_origin_count"] != len(ledger_api.ORIGINS) for path in source_paths):
            ineligible.append({"candidate_id": candidate_id, "reason": "incomplete_variant_paths"})
            continue
        sliced = [{"completed_origin_count": d2a.RETURN_COUNT, "fund_returns": path["fund_returns"][first_index:last_index]} for path in source_paths]
        candidates.append(analyze_candidate(candidate_id, runtime.CANONICAL_VARIANT_IDS, months, sliced, cash_returns))
    _require(len(candidates) == 9 and len(ineligible) == 1, "eligible candidate universe differs")
    rolling_cash = [d2a.annualized_geometric_return(cash_returns[index:index + d2a.ROLLING_MONTHS]) for index in range(d2a.ROLLING_WINDOW_COUNT)]
    return {
        "schema_version": "1.0", "status": "research_only_d2b_cash_hurdle_completion",
        "period": {"first_return_month": months[0], "last_return_month": months[-1], "month_count": len(months)},
        "cash_reference": "synthetic_EONIA_then_ESTR_plus_8_5bp_ACT360_gross_policy_challenger",
        "cash_full_period_annualized_geometric_return": d2a.annualized_geometric_return(cash_returns),
        "cash_rolling_84m_annualized_geometric_return": _interval(rolling_cash),
        "annualized_additive_spread": CASH_HURDLE_SPREAD,
        "rolling_window_count_per_variant": d2a.ROLLING_WINDOW_COUNT,
        "variant_window_count_per_candidate": runtime.CANONICAL_VARIANT_COUNT * d2a.ROLLING_WINDOW_COUNT,
        "candidate_results": candidates, "ineligible_candidates": ineligible,
        "limitations": [
            "gross_policy_challenger_not_investable_instrument_return",
            "calendar_month_simple_accrual_attribution_is_research_convention",
            "fixed_endpoint_not_current_benchmark_admission",
            "post_outcome_historical_proxy_measurement",
            "no_expected_future_excess_return_or_persistence_claim",
            "no_statistical_significance_claim",
            "no_policy_superiority_or_owner_suitability_claim",
            "no_tax_ranking_selection_or_frontier_recomputation",
        ],
        "portfolio_authority": "none",
    }

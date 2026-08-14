"""Deterministic Netherlands-HICP real-return completion for strategic candidates."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
import math
from typing import Any, Mapping, Sequence

from app.fund_policy import canonical_strategic_runtime_v5 as runtime
from app.fund_policy import canonical_strategic_static_optimizer_executor_v2 as ledger_api


FIRST_LEVEL_MONTH = "2015-11"
FIRST_RETURN_MONTH = "2015-12"
LAST_MONTH = "2026-07"
LEVEL_COUNT = 129
RETURN_COUNT = 128
ROLLING_MONTHS = 84
ROLLING_WINDOW_COUNT = 45
REAL_HURDLE = 0.03
RELEASE_TYPES = ("revised", "first_release")


class StrategicOwnerEconomicsD2AError(ValueError):
    pass


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise StrategicOwnerEconomicsD2AError(message)


def _month_number(month: str) -> int:
    try:
        parsed = date.fromisoformat(month + "-01")
    except (TypeError, ValueError) as exc:
        raise StrategicOwnerEconomicsD2AError("month identity differs") from exc
    return parsed.year * 12 + parsed.month


def _month_range(first: str, count: int) -> list[str]:
    number = _month_number(first)
    result = []
    for offset in range(count):
        current = number + offset
        year, month0 = divmod(current - 1, 12)
        result.append(f"{year:04d}-{month0 + 1:02d}")
    return result


def _finite_float(value: Any, message: str) -> float:
    _require(not isinstance(value, bool) and isinstance(value, (int, float)), message)
    parsed = float(value)
    _require(math.isfinite(parsed), message)
    return parsed


def _ledger_returns(values: Sequence[str]) -> list[float]:
    _require(all(type(value) is str for value in values), "ledger return representation differs")
    parsed = [float(Decimal(value)) for value in values]
    _require(all(math.isfinite(value) and value > -1 for value in parsed), "ledger return value differs")
    return parsed


def validate_hicp_panel(panel: Mapping[str, Any]) -> dict[str, list[float]]:
    _require(
        isinstance(panel, Mapping)
        and panel.get("artifact") == "stage4_netherlands_hicp_panel_export_v1"
        and panel.get("schema_version") == "1.0"
        and panel.get("geography_code") == "NL"
        and panel.get("series_id") == "prc_hicp_midx:NL:CP00"
        and panel.get("first_month") == FIRST_LEVEL_MONTH
        and panel.get("last_month") == LAST_MONTH
        and panel.get("observation_count_per_release") == LEVEL_COUNT
        and panel.get("release_types") == ["first_release", "revised"],
        "HICP panel identity differs",
    )
    authority = panel.get("authority")
    _require(
        isinstance(authority, Mapping)
        and authority.get("real_return_research_input") is True
        and authority.get("candidate_selection_authorized") is False
        and authority.get("allocation_or_deployment_authorized") is False
        and authority.get("orders_or_trades_authorized") is False,
        "HICP authority differs",
    )
    observations = panel.get("observations")
    expected_months = _month_range(FIRST_LEVEL_MONTH, LEVEL_COUNT)
    _require(isinstance(observations, list) and len(observations) == LEVEL_COUNT, "HICP observation count differs")
    levels = {release: [] for release in RELEASE_TYPES}
    for expected_month, row in zip(expected_months, observations, strict=True):
        _require(isinstance(row, Mapping) and row.get("observation_month") == expected_month, "HICP month coverage differs")
        for release in RELEASE_TYPES:
            measurement = row.get(release)
            _require(isinstance(measurement, Mapping), "HICP release treatment differs")
            value = _finite_float(measurement.get("value"), "HICP level differs")
            _require(value > 0, "HICP level differs")
            levels[release].append(value)
    return levels


def annualized_geometric_return(returns: Sequence[float]) -> float:
    _require(bool(returns), "return path is empty")
    _require(all(math.isfinite(value) and value > -1 for value in returns), "return path differs")
    result = math.prod(1.0 + value for value in returns) ** (12.0 / len(returns)) - 1.0
    _require(math.isfinite(result), "annualized return differs")
    return result


def _real_returns(nominal: Sequence[float], levels: Sequence[float]) -> list[float]:
    _require(len(levels) == len(nominal) + 1, "inflation and return alignment differs")
    result = []
    for value, prior_level, level in zip(nominal, levels[:-1], levels[1:], strict=True):
        inflation = level / prior_level - 1.0
        real = (1.0 + value) / (1.0 + inflation) - 1.0
        _require(math.isfinite(real) and real > -1, "real return differs")
        result.append(real)
    return result


def _interval(values: Sequence[float]) -> dict[str, float]:
    _require(bool(values), "interval is empty")
    return {"lower": min(values), "upper": max(values)}


def analyze_candidate(
    candidate_id: str,
    variant_ids: Sequence[str],
    origins: Sequence[str],
    paths: Sequence[Mapping[str, Any]],
    levels: Mapping[str, Sequence[float]],
) -> dict[str, Any]:
    _require(bool(candidate_id) and len(paths) == len(variant_ids) == runtime.CANONICAL_VARIANT_COUNT, "candidate path set differs")
    return_months = [origin[:7] for origin in origins]
    expected_months = _month_range(FIRST_RETURN_MONTH, RETURN_COUNT)
    _require(return_months == expected_months and return_months[-1] == LAST_MONTH, "candidate return period differs")
    for release in RELEASE_TYPES:
        _require(release in levels and len(levels[release]) == LEVEL_COUNT, "HICP release coverage differs")

    full: dict[str, list[float]] = {
        "nominal": [], "revised_real": [], "revised_hurdle": [],
        "first_release_real": [], "first_release_hurdle": [], "release_difference": [],
    }
    rolling: dict[str, list[dict[str, Any]]] = {release: [] for release in RELEASE_TYPES}
    rolling_differences: list[float] = []
    for variant_id, path in zip(variant_ids, paths, strict=True):
        _require(path.get("completed_origin_count") == len(origins), "candidate path is incomplete")
        nominal = _ledger_returns(path.get("fund_returns", []))
        _require(len(nominal) == RETURN_COUNT, "candidate return count differs")
        full["nominal"].append(annualized_geometric_return(nominal))
        real_by_release = {release: _real_returns(nominal, levels[release]) for release in RELEASE_TYPES}
        release_full = {release: annualized_geometric_return(real_by_release[release]) for release in RELEASE_TYPES}
        for release in RELEASE_TYPES:
            full[f"{release}_real"].append(release_full[release])
            full[f"{release}_hurdle"].append(release_full[release] - REAL_HURDLE)
        full["release_difference"].append(release_full["first_release"] - release_full["revised"])
        for start_index in range(ROLLING_WINDOW_COUNT):
            end_index = start_index + ROLLING_MONTHS
            window_values = {}
            for release in RELEASE_TYPES:
                real = annualized_geometric_return(real_by_release[release][start_index:end_index])
                window_values[release] = real
                rolling[release].append({
                    "variant_id": variant_id,
                    "window_start": return_months[start_index],
                    "window_end": return_months[end_index - 1],
                    "real_return": real,
                    "hurdle_excess": real - REAL_HURDLE,
                })
            rolling_differences.append(window_values["first_release"] - window_values["revised"])

    release_results = {}
    for release in RELEASE_TYPES:
        rows = rolling[release]
        worst = min(rows, key=lambda row: (row["hurdle_excess"], row["window_start"], row["window_end"], row["variant_id"]))
        release_results[release] = {
            "full_period_real_return": _interval(full[f"{release}_real"]),
            "full_period_hurdle_excess": _interval(full[f"{release}_hurdle"]),
            "full_period_hurdle_cleared_by_every_variant": all(value >= 0.0 for value in full[f"{release}_hurdle"]),
            "worst_rolling_84m_real_return": worst["real_return"],
            "worst_rolling_84m_hurdle_excess": worst["hurdle_excess"],
            "worst_rolling_84m_window_start": worst["window_start"],
            "worst_rolling_84m_window_end": worst["window_end"],
            "every_rolling_84m_window_cleared_by_every_variant": all(row["hurdle_excess"] >= 0.0 for row in rows),
        }
    return {
        "candidate_id": candidate_id,
        "variant_count": len(paths),
        "full_period_nominal_annualized_geometric_return": _interval(full["nominal"]),
        "release_treatments": release_results,
        "first_release_minus_revised_real_return_sensitivity": {
            "full_period": _interval(full["release_difference"]),
            "rolling_84m": _interval(rolling_differences),
        },
    }


def build_owner_economics(ledger: ledger_api.StaticOptimizerLedgerV2, hicp_panel: Mapping[str, Any]) -> dict[str, Any]:
    ledger_api.validate_ledger(ledger)
    levels = validate_hicp_panel(hicp_panel)
    origins = [origin for origin in ledger_api.ORIGINS if FIRST_RETURN_MONTH <= origin[:7] <= LAST_MONTH]
    _require(len(origins) == RETURN_COUNT, "ledger and HICP overlap differs")
    first_index = list(ledger_api.ORIGINS).index(origins[0])
    last_index = first_index + RETURN_COUNT
    candidates = []
    ineligible = []
    for candidate_index, candidate_id in enumerate(ledger_api.CANDIDATE_IDS):
        path_start = candidate_index * runtime.CANONICAL_VARIANT_COUNT
        source_paths = ledger.path_records[path_start:path_start + runtime.CANONICAL_VARIANT_COUNT]
        if any(path["completed_origin_count"] != len(ledger_api.ORIGINS) for path in source_paths):
            ineligible.append({"candidate_id": candidate_id, "reason": "incomplete_variant_paths"})
            continue
        sliced_paths = [
            {"completed_origin_count": RETURN_COUNT, "fund_returns": path["fund_returns"][first_index:last_index]}
            for path in source_paths
        ]
        candidates.append(analyze_candidate(candidate_id, runtime.CANONICAL_VARIANT_IDS, origins, sliced_paths, levels))
    _require(len(candidates) == 9 and len(ineligible) == 1, "eligible candidate universe differs")
    return {
        "schema_version": "1.0",
        "status": "research_only_d2a_real_return_completion",
        "period": {"first_return_month": FIRST_RETURN_MONTH, "last_return_month": LAST_MONTH, "month_count": RETURN_COUNT},
        "rolling_window_months": ROLLING_MONTHS,
        "rolling_window_count_per_variant": ROLLING_WINDOW_COUNT,
        "variant_window_count_per_candidate": runtime.CANONICAL_VARIANT_COUNT * ROLLING_WINDOW_COUNT,
        "real_hurdle_annualized": REAL_HURDLE,
        "candidate_results": candidates,
        "ineligible_candidates": ineligible,
        "limitations": [
            "historical_proxy_outcomes_not_owner_realized_returns",
            "EUR_FX_sufficiency_unresolved",
            "post_outcome_deterministic_measurement",
            "first_release_and_revised_levels_identical_in_bound_panel",
            "no_expected_return_persistence_or_inflation_hedge_claim",
            "no_cash_hurdle_tax_instrument_or_transition_evidence",
            "no_ranking_selection_or_frontier_recomputation",
        ],
        "portfolio_authority": "none",
    }


__all__ = (
    "StrategicOwnerEconomicsD2AError",
    "analyze_candidate",
    "annualized_geometric_return",
    "build_owner_economics",
    "validate_hicp_panel",
)

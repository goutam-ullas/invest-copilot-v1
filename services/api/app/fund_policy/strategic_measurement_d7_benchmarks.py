"""Pure D7 benchmark construction and decision-regret kernels."""

from __future__ import annotations

import csv
from datetime import date
import hashlib
import math
from pathlib import Path
from statistics import stdev
from typing import Any, Mapping, Sequence


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def load_daily_levels(path: Path) -> list[tuple[str, float]]:
    """Load a strict date/value CSV without interpolation or duplicate dates."""
    _require(path.is_file() and not path.is_symlink(), "D7 source is missing")
    rows: list[tuple[str, float]] = []
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        _require(reader.fieldnames is not None and {"date", "value"} <= set(reader.fieldnames), "D7 source schema differs")
        for raw in reader:
            try:
                day = date.fromisoformat(raw["date"]).isoformat()
                value = float(raw["value"])
            except (TypeError, ValueError) as exc:
                raise ValueError("D7 source value differs") from exc
            _require(math.isfinite(value) and value > 0, "D7 source levels must be finite and positive")
            rows.append((day, value))
    _require(bool(rows), "D7 source is empty")
    dates = [day for day, _ in rows]
    _require(dates == sorted(dates) and len(dates) == len(set(dates)), "D7 source dates differ")
    return rows


def source_manifest(
    path: Path,
    *,
    source_id: str,
    units_interpretation: str,
    return_convention: str,
    rights_label: str,
    sample_size: int = 3,
) -> dict[str, Any]:
    """Bind source bytes and force a reviewer-visible semantic sanity sample."""
    _require(sample_size > 0, "D7 sanity sample size differs")
    rows = load_daily_levels(path)
    values = [value for _, value in rows]
    signs = {
        "negative": sum(value < 0 for value in values),
        "zero": sum(value == 0 for value in values),
        "positive": sum(value > 0 for value in values),
    }
    return {
        "schema_version": "1.0",
        "artifact": "d7_value_bound_source_manifest",
        "source_id": source_id,
        "source_path": str(path),
        "source_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "period": {"first_date": rows[0][0], "last_date": rows[-1][0], "observation_count": len(rows)},
        "semantics": {
            "units_interpretation": units_interpretation,
            "return_convention": return_convention,
            "rights_label": rights_label,
        },
        "content_sanity": {
            "first_observations": [{"date": day, "value": value} for day, value in rows[:sample_size]],
            "last_observations": [{"date": day, "value": value} for day, value in rows[-sample_size:]],
            "minimum": min(values),
            "maximum": max(values),
            "sign_distribution": signs,
            "reviewer_must_countersign_values_and_units": True,
        },
        "authority": {
            "selection": False, "ranking": False, "metric_admission": False,
            "automatic_portfolio_use": False, "allocation": False, "deployment": False,
            "orders": False, "trades": False,
        },
    }


def exact_date_divide(
    numerator: Sequence[tuple[str, float]], denominator: Sequence[tuple[str, float]],
) -> list[tuple[str, float]]:
    """Convert USD levels to EUR using USD-per-EUR only on exact common dates."""
    denominator_by_date = dict(denominator)
    result = [(day, value / denominator_by_date[day]) for day, value in numerator if day in denominator_by_date]
    _require(bool(result), "D7 exact-date conversion has no common dates")
    return result


def month_end_levels(rows: Sequence[tuple[str, float]]) -> list[tuple[str, float]]:
    """Select the last admitted observation in each calendar month."""
    selected: dict[str, tuple[str, float]] = {}
    for day, value in rows:
        month = day[:7]
        selected[month] = (day, value)
    return [selected[month] for month in sorted(selected)]


def common_date_month_end_levels(
    *series: Sequence[tuple[str, float]],
) -> list[tuple[str, list[float]]]:
    """Select the last exact common observation date in each calendar month."""
    _require(bool(series), "D7 exact common-date series are missing")
    mappings = [dict(rows) for rows in series]
    dates = sorted(set.intersection(*(set(mapping) for mapping in mappings)))
    selected: dict[str, tuple[str, list[float]]] = {}
    for day in dates:
        selected[day[:7]] = (day, [mapping[day] for mapping in mappings])
    return [selected[month] for month in sorted(selected)]


def monthly_returns(rows: Sequence[tuple[str, float]]) -> list[tuple[str, float]]:
    levels = month_end_levels(rows)
    _require(len(levels) >= 2, "D7 monthly return history is insufficient")
    return [(day[:7], value / prior - 1.0) for (day, value), (_, prior) in zip(levels[1:], levels)]


def common_month_returns(*series: Sequence[tuple[str, float]]) -> list[tuple[str, list[float]]]:
    _require(bool(series), "D7 common-month series are missing")
    mappings = [dict(rows) for rows in series]
    months = sorted(set.intersection(*(set(mapping) for mapping in mappings)))
    return [(month, [mapping[month] for mapping in mappings]) for month in months]


def balanced_60_40(
    equity_returns: Sequence[tuple[str, float]], bond_returns: Sequence[tuple[str, float]],
) -> list[tuple[str, float]]:
    return [(month, 0.6 * values[0] + 0.4 * values[1]) for month, values in common_month_returns(equity_returns, bond_returns)]


def volatility_matched_context(
    candidate_returns: Sequence[tuple[str, float]],
    sp_returns: Sequence[tuple[str, float]],
    cash_returns: Sequence[tuple[str, float]],
    *,
    lookback: int = 36,
    minimum_history: int = 24,
) -> list[dict[str, float | str | bool]]:
    """Build the frozen unlevered, trailing-volatility S&P context line."""
    common = common_month_returns(candidate_returns, sp_returns, cash_returns)
    _require(lookback >= minimum_history >= 2, "D7 volatility lookback differs")
    output = []
    for index in range(minimum_history, len(common)):
        history = common[max(0, index - lookback):index]
        candidate_vol = stdev(row[1][0] for row in history) * math.sqrt(12)
        sp_vol = stdev(row[1][1] for row in history) * math.sqrt(12)
        _require(sp_vol > 0, "D7 S&P context volatility is zero")
        multiplier = min(1.0, candidate_vol / sp_vol)
        month, values = common[index]
        output.append({
            "month": month,
            "return": multiplier * values[1] + (1.0 - multiplier) * values[2],
            "multiplier": multiplier,
            "cap_bound": multiplier == 1.0,
        })
    return output


def decision_regret(
    *,
    decision_id: str,
    chosen_id: str,
    alternatives: Mapping[str, Sequence[float]],
    start_month: str,
    end_month: str,
) -> dict[str, Any]:
    """Score only the alternatives frozen as admissible at the decision date."""
    _require(chosen_id in alternatives and bool(alternatives), "D7 regret alternative set differs")
    lengths = {len(values) for values in alternatives.values()}
    _require(len(lengths) == 1 and 0 < next(iter(lengths)) <= 12, "D7 regret interval differs")
    cumulative = {
        option_id: math.prod(1.0 + float(value) for value in values) - 1.0
        for option_id, values in alternatives.items()
    }
    _require(all(math.isfinite(value) for value in cumulative.values()), "D7 regret value differs")
    best_id = max(cumulative, key=cumulative.get)
    regret = max(0.0, cumulative[best_id] - cumulative[chosen_id])
    return {
        "schema_version": "1.0",
        "artifact": "d7_decision_date_regret",
        "decision_id": decision_id,
        "chosen_id": chosen_id,
        "admissible_alternative_ids": sorted(alternatives),
        "interval": {"start_month": start_month, "end_month": end_month, "observation_count": next(iter(lengths))},
        "best_realized_id": best_id,
        "regret_percentage_points": regret * 100.0,
        "eur_per_eur_100k_starting_wealth": regret * 100_000.0,
        "interpretation": "REALIZED_OPPORTUNITY_COST_NOT_PROOF_THE_ORIGINAL_DECISION_WAS_UNREASONABLE",
        "authority": {"ranking": False, "allocation": False, "deployment": False, "orders": False, "trades": False},
    }


__all__ = (
    "balanced_60_40", "common_date_month_end_levels", "common_month_returns", "decision_regret", "exact_date_divide",
    "load_daily_levels", "month_end_levels", "monthly_returns", "source_manifest",
    "volatility_matched_context",
)

"""Pure monthly return constructors for Program A's era-available panel."""

from __future__ import annotations

import csv
import io
import math
from datetime import date
from statistics import median
from typing import Iterable, Mapping
from zipfile import ZipFile


def monthly_last(rows: Iterable[Mapping[str, str]], date_key: str, value_key: str) -> dict[str, float]:
    selected: dict[str, tuple[date, float]] = {}
    for row in rows:
        observed = date.fromisoformat(str(row[date_key])[:10])
        value = float(row[value_key])
        if not math.isfinite(value) or value <= 0:
            raise ValueError("monthly level input must be finite and positive")
        month = observed.strftime("%Y-%m")
        if month not in selected or observed > selected[month][0]:
            selected[month] = (observed, value)
    return {month: item[1] for month, item in sorted(selected.items())}


def level_returns(levels: Mapping[str, float]) -> dict[str, float]:
    months = sorted(levels)
    return {month: float(levels[month]) / float(levels[previous]) - 1.0 for previous, month in zip(months, months[1:])}


def equity_eur_returns(
    market_rows: Iterable[Mapping[str, str]], fx_rows: Iterable[Mapping[str, str]]
) -> dict[str, float]:
    by_symbol: dict[str, list[Mapping[str, str]]] = {symbol: [] for symbol in ("SPY", "EFA", "EEM")}
    for row in market_rows:
        by_symbol[str(row["symbol"])].append(row)
    if any(not rows for rows in by_symbol.values()):
        raise ValueError("equity proxy history is incomplete")
    fx = monthly_last(fx_rows, "date", "value")
    levels = {symbol: monthly_last(rows, "date", "close_tr") for symbol, rows in by_symbol.items()}
    eur_returns = {
        symbol: level_returns({month: level / fx[month] for month, level in values.items() if month in fx})
        for symbol, values in levels.items()
    }
    output: dict[str, float] = {}
    months = sorted(set(eur_returns["SPY"]) & set(eur_returns["EFA"]))
    for month in months:
        if month < "2003-05" or month not in eur_returns["EEM"]:
            output[month] = (0.55 / 0.90) * eur_returns["SPY"][month] + (0.35 / 0.90) * eur_returns["EFA"][month]
        else:
            output[month] = 0.55 * eur_returns["SPY"][month] + 0.35 * eur_returns["EFA"][month] + 0.10 * eur_returns["EEM"][month]
    return output


def duration_returns(yields: Mapping[str, float], *, duration: float = 7.0) -> dict[str, float]:
    months = sorted(yields)
    output = {}
    for previous, month in zip(months, months[1:]):
        prior_yield = float(yields[previous]) / 100.0
        current_yield = float(yields[month]) / 100.0
        output[month] = prior_yield / 12.0 - duration * (current_yield - prior_yield)
    return output


def spf_long_term_inflation(zip_path: str) -> dict[str, float]:
    output: dict[str, float] = {}
    with ZipFile(zip_path) as archive:
        for name in sorted(item for item in archive.namelist() if item[:4].isdigit() and item.endswith(".csv")):
            year, quarter = int(name[:4]), int(name[5])
            rows = list(csv.reader(io.StringIO(archive.read(name).decode("utf-8-sig")), delimiter=","))
            observations: dict[int, list[float]] = {}
            for row in rows[2:]:
                if not row or not row[0].strip():
                    break
                try:
                    target, point = int(row[0]), float(row[2])
                except (ValueError, IndexError):
                    continue
                if math.isfinite(point):
                    observations.setdefault(target, []).append(point)
            if not observations:
                raise ValueError(f"SPF inflation block is empty: {name}")
            target = max(observations)
            if target < year + 3:
                continue
            availability_month = quarter * 3 - 1
            output[f"{year:04d}-{availability_month:02d}"] = median(observations[target])
    return output


def carry_forward_quarterly(values: Mapping[str, float], months: Iterable[str]) -> dict[str, float]:
    ordered = sorted(values)
    output = {}
    for month in sorted(months):
        eligible = [key for key in ordered if key <= month]
        if eligible:
            output[month] = float(values[eligible[-1]])
    return output


def linker_model_returns(
    nominal_yields: Mapping[str, float], inflation_expectations: Mapping[str, float],
    hicp_levels: Mapping[str, float], *, duration: float = 7.0,
) -> dict[str, float]:
    months = sorted(set(nominal_yields) & set(hicp_levels))
    expected = carry_forward_quarterly(inflation_expectations, months)
    real_yields = {month: nominal_yields[month] - expected[month] for month in months if month in expected}
    output = {}
    valid = sorted(set(real_yields) & set(hicp_levels))
    for previous, month in zip(valid, valid[1:]):
        real_prior = real_yields[previous] / 100.0
        real_current = real_yields[month] / 100.0
        inflation = hicp_levels[month] / hicp_levels[previous] - 1.0
        output[month] = real_prior / 12.0 + inflation - duration * (real_current - real_prior)
    return output


def eonia_monthly_returns(rows: Iterable[Mapping[str, str]]) -> dict[str, float]:
    observations = sorted((date.fromisoformat(row["TIME_PERIOD"]), float(row["OBS_VALUE"]) / 100.0) for row in rows)
    if not observations:
        raise ValueError("EONIA observations are empty")
    index = 1.0
    month_levels: dict[str, tuple[date, float]] = {}
    for (observed, rate), (next_date, _) in zip(observations, observations[1:]):
        days = (next_date - observed).days
        if days < 1 or days > 5:
            raise ValueError("EONIA business-day gap is invalid")
        index *= 1.0 + rate * days / 360.0
        month = next_date.strftime("%Y-%m")
        month_levels[month] = (next_date, index)
    return level_returns({month: value for month, (_, value) in month_levels.items()})


__all__ = (
    "carry_forward_quarterly", "duration_returns", "eonia_monthly_returns",
    "equity_eur_returns", "level_returns", "linker_model_returns", "monthly_last",
    "spf_long_term_inflation",
)

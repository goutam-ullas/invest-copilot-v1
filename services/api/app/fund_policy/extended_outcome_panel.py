"""Deterministic proxy construction and splicing for extended EUR outcomes."""

from __future__ import annotations

import math
from collections import defaultdict
from datetime import date
from itertools import product
from typing import Any, Iterable, Mapping, Sequence


EQUITY_VARIANTS = (
    ("eq_55_35_10", {"SPY": 0.55, "EFA": 0.35, "EEM": 0.10}),
    ("eq_65_25_10", {"SPY": 0.65, "EFA": 0.25, "EEM": 0.10}),
    ("eq_45_45_10", {"SPY": 0.45, "EFA": 0.45, "EEM": 0.10}),
    ("eq_50_30_20", {"SPY": 0.50, "EFA": 0.30, "EEM": 0.20}),
    ("eq_60_40_00", {"SPY": 0.60, "EFA": 0.40, "EEM": 0.00}),
)
GOLD_VARIANTS = (("gold_base", 0.0), ("gold_minus_50bp", -0.005 / 12), ("gold_plus_50bp", 0.005 / 12))
COUNTRY_WEIGHTS = (
    ("DE_NL_IT_equal", {"DE": 1 / 3, "NL": 1 / 3, "IT": 1 / 3}),
    ("DE_NL_core", {"DE": 0.5, "NL": 0.5, "IT": 0.0}),
    ("DE_NL_IT_stress", {"DE": 0.25, "NL": 0.25, "IT": 0.5}),
)
SERIES_COUNTRY = {
    "IRS.M.DE.L.L40.CI.0000.EUR.N.Z": "DE",
    "IRS.M.IT.L.L40.CI.0000.EUR.N.Z": "IT",
    "IRS.M.NL.L.L40.CI.0000.EUR.N.Z": "NL",
}


def variant_definitions() -> list[dict[str, Any]]:
    result = []
    for (equity_id, equity), (gold_id, gold_adjustment), duration, (country_id, countries) in product(
        EQUITY_VARIANTS, GOLD_VARIANTS, (5, 7, 9), COUNTRY_WEIGHTS
    ):
        result.append({
            "variant_id": f"{equity_id}__{gold_id}__bond_D{duration}_{country_id}",
            "equity_weights": equity,
            "gold_monthly_adjustment": gold_adjustment,
            "bond_duration": duration,
            "bond_country_weights": countries,
        })
    if len(result) != 135 or len({item["variant_id"] for item in result}) != 135:
        raise ValueError("proxy variant grid must contain exactly 135 unique variants")
    return result


def _month(value: date) -> str:
    return value.strftime("%Y-%m")


def _daily(rows: Iterable[Mapping[str, Any]], identity: str, date_field: str, value_field: str) -> dict[str, dict[date, float]]:
    result: defaultdict[str, dict[date, float]] = defaultdict(dict)
    for row in rows:
        key = str(row[identity])
        observed = date.fromisoformat(str(row[date_field])[:10])
        value = float(row[value_field])
        if observed in result[key] or not math.isfinite(value) or value <= 0:
            raise ValueError("daily levels must be unique, finite, and positive")
        result[key][observed] = value
    return dict(result)


def market_proxy_returns(
    rows: Iterable[Mapping[str, Any]], fx_rows: Iterable[Mapping[str, Any]]
) -> tuple[dict[str, dict[str, float]], dict[str, str]]:
    daily = _daily(rows, "symbol", "ts", "close_tr")
    fx = _daily(({"series": "FX", **dict(row)} for row in fx_rows), "series", "date", "value")["FX"]
    required = {"SPY", "EFA", "EEM", "GLD"}
    if set(daily) != required:
        raise ValueError("market proxy identities differ")
    equity_common = set(fx)
    for symbol in ("SPY", "EFA", "EEM"):
        equity_common &= set(daily[symbol])
    gold_common = set(fx) & set(daily["GLD"])

    def monthly_dates(values: set[date]) -> dict[str, date]:
        output: dict[str, date] = {}
        for observed in sorted(values):
            output[_month(observed)] = observed
        return output

    eq_dates = monthly_dates(equity_common)
    gold_dates = monthly_dates(gold_common)
    output: dict[str, dict[str, float]] = {}
    source_dates: dict[str, str] = {}
    eq_months = sorted(eq_dates)
    for previous, current in zip(eq_months, eq_months[1:]):
        prior_date, current_date = eq_dates[previous], eq_dates[current]
        output.setdefault(current, {})
        for symbol in ("SPY", "EFA", "EEM"):
            prior = daily[symbol][prior_date] / fx[prior_date]
            now = daily[symbol][current_date] / fx[current_date]
            output[current][symbol] = now / prior - 1
        source_dates[f"equity:{current}"] = current_date.isoformat()
    gold_months = sorted(gold_dates)
    for previous, current in zip(gold_months, gold_months[1:]):
        prior_date, current_date = gold_dates[previous], gold_dates[current]
        prior = daily["GLD"][prior_date] / fx[prior_date]
        now = daily["GLD"][current_date] / fx[current_date]
        output.setdefault(current, {})["GLD"] = now / prior - 1
        source_dates[f"gold:{current}"] = current_date.isoformat()
    return output, source_dates


def bond_proxy_returns(rows: Iterable[Mapping[str, Any]]) -> tuple[dict[tuple[int, str], dict[str, float]], dict[str, str]]:
    grouped: defaultdict[tuple[str, str], list[Mapping[str, Any]]] = defaultdict(list)
    for row in rows:
        grouped[(str(row["series_id"]), str(row["observation_date"])[:7])].append(row)
    monthly: defaultdict[str, dict[str, float]] = defaultdict(dict)
    source_dates: dict[str, str] = {}
    for (series, month), candidates in grouped.items():
        if series not in SERIES_COUNTRY:
            raise ValueError("unexpected yield series")
        key = lambda row: (str(row["available_at"]), str(row["retrieved_at"]), str(row["revision_id"]))
        winning_key = max(key(row) for row in candidates)
        winners = [row for row in candidates if key(row) == winning_key]
        if len(winners) != 1:
            raise ValueError("yield revision tiebreak did not produce exactly one row")
        selected = winners[0]
        monthly[month][SERIES_COUNTRY[series]] = float(selected["value"]) / 100.0
        source_dates[month] = str(selected["observation_date"])[:10]
    if any(set(values) != {"DE", "NL", "IT"} for values in monthly.values()):
        raise ValueError("every yield month must contain DE, NL, and IT")
    result: dict[tuple[int, str], dict[str, float]] = {}
    months = sorted(monthly)
    for duration in (5, 7, 9):
        for country_id, weights in COUNTRY_WEIGHTS:
            returns: dict[str, float] = {}
            for previous, current in zip(months, months[1:]):
                y_prev = sum(weights[country] * monthly[previous][country] for country in weights)
                y_current = sum(weights[country] * monthly[current][country] for country in weights)
                returns[current] = (y_prev / 12.0) - duration * (y_current - y_prev)
            result[(duration, country_id)] = returns
    return result, source_dates


def monthly_level_returns(rows: Iterable[Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
    latest: dict[str, tuple[date, float]] = {}
    for row in rows:
        observed = date.fromisoformat(str(row["date"])[:10])
        value = float(row["value"])
        if not math.isfinite(value) or value <= 0:
            raise ValueError("exact levels must be finite and positive")
        month = _month(observed)
        if month not in latest or observed > latest[month][0]:
            latest[month] = (observed, value)
    result: dict[str, dict[str, Any]] = {}
    months = sorted(latest)
    for previous, current in zip(months, months[1:]):
        result[current] = {
            "return": latest[current][1] / latest[previous][1] - 1,
            "source_date": latest[current][0].isoformat(),
        }
    return result


def assemble_extended_rows(
    *, variants: Sequence[Mapping[str, Any]], market: Mapping[str, Mapping[str, float]],
    market_dates: Mapping[str, str], bonds: Mapping[tuple[int, str], Mapping[str, float]],
    bond_dates: Mapping[str, str], individual_exact: Mapping[str, Mapping[str, Mapping[str, Any]]],
    exact_panel: Mapping[str, Mapping[str, str]],
) -> list[dict[str, Any]]:
    months = _calendar_months("2007-09", "2026-07")
    output: list[dict[str, Any]] = []
    for variant in variants:
        equity_weights = variant["equity_weights"]
        country_id = next(name for name, weights in COUNTRY_WEIGHTS if weights == variant["bond_country_weights"])
        for month in months:
            row: dict[str, Any] = {"variant_id": variant["variant_id"], "month": month}
            if month >= "2011-06":
                exact = exact_panel.get(month)
                if exact is None:
                    raise ValueError(f"exact panel missing {month}")
                row.update(exact)
                row["source_kind"] = "accepted_exact_panel_v2"
            else:
                for sleeve in ("cash", "broad_commodities", "inflation_linked_bonds"):
                    _set_exact(row, sleeve, individual_exact, month)
                if month <= "2011-05":
                    values = market.get(month) or {}
                    row["return_global_equity"] = sum(equity_weights[symbol] * values[symbol] for symbol in equity_weights)
                    row["source_date_global_equity"] = market_dates[f"equity:{month}"]
                if month <= "2011-04":
                    row["return_gold"] = market[month]["GLD"] + float(variant["gold_monthly_adjustment"])
                    row["source_date_gold"] = market_dates[f"gold:{month}"]
                else:
                    _set_exact(row, "gold", individual_exact, month)
                if month <= "2009-04":
                    key = (int(variant["bond_duration"]), country_id)
                    row["return_nominal_government_bonds"] = bonds[key][month]
                    row["source_date_nominal_government_bonds"] = bond_dates[month]
                else:
                    _set_exact(row, "nominal_government_bonds", individual_exact, month)
                row["source_kind"] = "pre_inception_proxy_splice"
            dates = [date.fromisoformat(str(row[f"source_date_{sleeve}"])) for sleeve in (
                "cash", "broad_commodities", "global_equity", "gold",
                "inflation_linked_bonds", "nominal_government_bonds",
            )]
            row["source_date_min"] = min(dates).isoformat()
            row["source_date_max"] = max(dates).isoformat()
            row["source_date_spread_days"] = (max(dates) - min(dates)).days
            output.append(row)
    return output


def validate_constructed_rows(
    rows: Sequence[Mapping[str, Any]], variants: Sequence[Mapping[str, Any]],
    exact_panel: Mapping[str, Mapping[str, str]], *,
    expected_months: Sequence[str] | None = None,
) -> None:
    months = list(expected_months or _calendar_months("2007-09", "2026-07"))
    expected_variants = {str(variant["variant_id"]) for variant in variants}
    grouped: defaultdict[str, list[Mapping[str, Any]]] = defaultdict(list)
    sleeves = (
        "cash", "broad_commodities", "global_equity", "gold",
        "inflation_linked_bonds", "nominal_government_bonds",
    )
    for row in rows:
        grouped[str(row["variant_id"])].append(row)
        for sleeve in sleeves:
            value = float(row[f"return_{sleeve}"])
            if not math.isfinite(value) or 1.0 + value <= 0:
                raise ValueError("all sleeve returns must be finite with positive gross return")
        month = str(row["month"])
        if month >= "2011-06":
            accepted = exact_panel.get(month)
            if accepted is None:
                raise ValueError("accepted exact panel month is missing")
            for sleeve in sleeves:
                for prefix in ("return", "source_date"):
                    field = f"{prefix}_{sleeve}"
                    if str(row[field]) != str(accepted[field]):
                        raise ValueError("exact-v2 cells changed in the extended panel")
    if set(grouped) != expected_variants:
        raise ValueError("constructed variant identities differ")
    for variant_id, variant_rows in grouped.items():
        observed_months = [str(row["month"]) for row in variant_rows]
        if observed_months != months or len(set(observed_months)) != len(months):
            raise ValueError(f"variant {variant_id} does not contain every month exactly once")


def _set_exact(row: dict[str, Any], sleeve: str, exact: Mapping[str, Mapping[str, Mapping[str, Any]]], month: str) -> None:
    value = exact[sleeve].get(month)
    if value is None:
        raise ValueError(f"exact sleeve {sleeve} missing {month}")
    row[f"return_{sleeve}"] = value["return"]
    row[f"source_date_{sleeve}"] = value["source_date"]


def _calendar_months(first: str, last: str) -> list[str]:
    year, month = map(int, first.split("-"))
    end_year, end_month = map(int, last.split("-"))
    output = []
    while (year, month) <= (end_year, end_month):
        output.append(f"{year:04d}-{month:02d}")
        month += 1
        if month == 13:
            year, month = year + 1, 1
    return output

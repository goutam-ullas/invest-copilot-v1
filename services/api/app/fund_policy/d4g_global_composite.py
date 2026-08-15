"""Netherlands-base global-composite research for the seven frozen D4 proxy points."""

from __future__ import annotations

import hashlib
import math
from typing import Any, Iterable, Mapping

import numpy as np

from app.fund_policy import d4_v6_deep_history as d4
from app.fund_policy.d4g_global_feasibility import ASSET_FIELDS, REQUIRED_FIELDS


PANELS = ("AVAILABILITY_CONDITIONED", "LAGGED_ADVERSE", "CLEAN_LAGGED")
HORIZONS = (7, 10)
METRICS = ("INFLATION_PLUS_3_CLEARANCE", "NLD_BILL_PLUS_2_5_CLEARANCE")


class D4GGlobalCompositeError(ValueError):
    pass


def _finite(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(float(value))


def _positive(value: Any) -> bool:
    return _finite(value) and float(value) > 0


def _load(raw_rows: Iterable[Mapping[str, Any]]) -> tuple[dict[tuple[str, int], dict[str, Any]], list[str], list[int]]:
    lookup = {}
    for raw in raw_rows:
        if tuple(raw) != REQUIRED_FIELDS:
            raise D4GGlobalCompositeError("source fields differ")
        iso, year_value = raw["iso"], raw["year"]
        if not isinstance(iso, str) or not _finite(year_value) or float(year_value) != int(year_value):
            raise D4GGlobalCompositeError("country or year invalid")
        year = int(year_value)
        if (iso, year) in lookup:
            raise D4GGlobalCompositeError("duplicate country-year")
        row = dict(raw)
        row["year"] = year
        for field in ASSET_FIELDS:
            if _finite(row[field]) and float(row[field]) <= -1:
                raise D4GGlobalCompositeError("observed asset return at or below -100 percent")
        if _finite(row["xrusd"]) and not _positive(row["xrusd"]):
            raise D4GGlobalCompositeError("nonpositive exchange rate")
        if _finite(row["cpi"]) and not _positive(row["cpi"]):
            raise D4GGlobalCompositeError("nonpositive CPI")
        lookup[iso, year] = row
    countries = sorted({iso for iso, _ in lookup})
    years = sorted({year for _, year in lookup})
    if "NLD" not in countries or not years:
        raise D4GGlobalCompositeError("Netherlands or years absent")
    return lookup, countries, years


def _base_valid(lookup: Mapping[tuple[str, int], Mapping[str, Any]], iso: str, year: int) -> bool:
    row = lookup.get((iso, year))
    return row is not None and _positive(row["xrusd"]) and all(_finite(row[field]) for field in ASSET_FIELDS)


def _nld_valid(lookup: Mapping[tuple[str, int], Mapping[str, Any]], year: int) -> bool:
    row = lookup.get(("NLD", year))
    return row is not None and _positive(row["xrusd"]) and _positive(row["cpi"]) and _finite(row["bill_rate"])


def _converted_assets(lookup: Mapping[tuple[str, int], Mapping[str, Any]], iso: str, year: int) -> dict[str, float | None]:
    current, prior = lookup.get((iso, year)), lookup.get((iso, year - 1))
    nld_current, nld_prior = lookup.get(("NLD", year)), lookup.get(("NLD", year - 1))
    if current is None or prior is None or nld_current is None or nld_prior is None:
        return {field: None for field in ASSET_FIELDS}
    if not all(_positive(row["xrusd"]) for row in (current, prior, nld_current, nld_prior)):
        return {field: None for field in ASSET_FIELDS}
    cross_factor = (float(nld_current["xrusd"]) / float(current["xrusd"])) / (float(nld_prior["xrusd"]) / float(prior["xrusd"]))
    output = {}
    for field in ASSET_FIELDS:
        if not _finite(current[field]):
            output[field] = None
            continue
        converted = (1 + float(current[field])) * cross_factor - 1
        if not math.isfinite(converted) or converted <= -1:
            raise D4GGlobalCompositeError("converted return invalid")
        output[field] = converted
    return output


def _weights(countries: list[str], *, usa_half: bool = False) -> dict[str, float]:
    if not countries:
        raise D4GGlobalCompositeError("empty country membership")
    if usa_half:
        if "USA" not in countries or len(countries) < 2:
            raise D4GGlobalCompositeError("USA concentration unavailable")
        other = 0.5 / (len(countries) - 1)
        return {iso: 0.5 if iso == "USA" else other for iso in countries}
    return {iso: 1.0 / len(countries) for iso in countries}


def _drawdown_and_recovery(values: Iterable[float]) -> tuple[float, int, int]:
    wealth = peak = 1.0
    deepest = 0.0
    current = longest_including = longest_completed = 0
    for value in values:
        wealth *= 1 + value
        if wealth >= peak:
            if current:
                longest_completed = max(longest_completed, current)
            peak = wealth
            current = 0
        else:
            current += 1
            longest_including = max(longest_including, current)
            deepest = min(deepest, wealth / peak - 1)
    return deepest, longest_completed, longest_including


def _panel_series(
    lookup: Mapping[tuple[str, int], Mapping[str, Any]],
    countries: list[str],
    proxy_weights: Mapping[str, tuple[float, float, float]],
    panel: str,
    span: tuple[int, int],
    *,
    omit: str | None = None,
    usa_half: bool = False,
    balanced: bool = False,
) -> list[dict[str, Any]]:
    if panel not in PANELS:
        raise D4GGlobalCompositeError("panel differs")
    first, last = span
    years = list(range(first, last + 1))
    ready = {
        year: [iso for iso in countries if all(value is not None for value in _converted_assets(lookup, iso, year).values())]
        for year in years
    }
    balanced_set = set.intersection(*(set(ready[year]) for year in years)) if years else set()
    output = []
    started = panel != "LAGGED_ADVERSE"
    for year in years:
        if not _nld_valid(lookup, year) or not _nld_valid(lookup, year - 1):
            raise D4GGlobalCompositeError("Dutch inflation or bill transition unavailable")
        if panel == "AVAILABILITY_CONDITIONED":
            members = ready[year]
        else:
            members = [iso for iso in countries if _base_valid(lookup, iso, year - 1)]
            if panel == "LAGGED_ADVERSE" and not started:
                if len(members) < 8:
                    continue
                started = True
        if balanced:
            members = [iso for iso in members if iso in balanced_set]
        if omit is not None:
            members = [iso for iso in members if iso != omit]
        if len(members) < (2 if usa_half else 1):
            raise D4GGlobalCompositeError("insufficient country membership")
        country_weights = _weights(members, usa_half=usa_half)
        components = {field: 0.0 for field in ASSET_FIELDS}
        adverse_assignments = []
        for iso, country_weight in country_weights.items():
            converted = _converted_assets(lookup, iso, year)
            for field in ASSET_FIELDS:
                value = converted[field]
                if value is None:
                    if panel != "LAGGED_ADVERSE":
                        raise D4GGlobalCompositeError("held country is unobservable")
                    value = -1.0
                    adverse_assignments.append({"iso": iso, "field": field})
                components[field] += country_weight * value
        inflation = float(lookup["NLD", year]["cpi"]) / float(lookup["NLD", year - 1]["cpi"]) - 1
        if inflation <= -1:
            raise D4GGlobalCompositeError("Dutch inflation invalid")
        row = {
            "year": year,
            "members": list(members),
            "country_count": len(members),
            "maximum_country_weight": max(country_weights.values()),
            "herfindahl": sum(value * value for value in country_weights.values()),
            "effective_country_count": 1 / sum(value * value for value in country_weights.values()),
            "nld_inflation": inflation,
            "nld_bill": float(lookup["NLD", year]["bill_rate"]),
            "components": components,
            "adverse_assignments": adverse_assignments,
            "points": {},
        }
        for point, weights_for_point in proxy_weights.items():
            nominal = sum(weights_for_point[index] * components[field] for index, field in enumerate(ASSET_FIELDS))
            if nominal <= -1:
                raise D4GGlobalCompositeError("portfolio return at or below -100 percent")
            row["points"][point] = {"nominal": nominal, "real": (1 + nominal) / (1 + inflation) - 1}
        output.append(row)
    if not output or [row["year"] for row in output] != list(range(output[0]["year"], last + 1)):
        raise D4GGlobalCompositeError("panel is not consecutive through frozen end")
    if panel == "CLEAN_LAGGED" and (output[0]["year"], output[-1]["year"]) != span:
        raise D4GGlobalCompositeError("clean panel span differs")
    return output


def _bootstrap(indicators: dict[str, list[bool]], panel: str, horizon: int, metric: str, replicates: int) -> dict[str, Any]:
    points = tuple(indicators)
    count = len(indicators[points[0]])
    if count == 0 or any(len(indicators[point]) != count for point in points):
        raise D4GGlobalCompositeError("bootstrap indicator lengths differ")
    seed_material = f"20260815|D4G|{panel}|{horizon}|{metric}".encode("ascii")
    seed = int.from_bytes(hashlib.sha256(seed_material).digest()[:8], "big")
    rng = np.random.Generator(np.random.PCG64(seed))
    blocks = math.ceil(count / 10)
    starts = rng.integers(0, count, size=(replicates, blocks))
    offsets = np.arange(10)
    indices = ((starts[:, :, None] + offsets) % count).reshape(replicates, -1)[:, :count]
    matrix = np.asarray([indicators[point] for point in points], dtype=float)
    rates = matrix[:, indices].mean(axis=2)
    return {
        point: {
            "interval": [float(np.quantile(rates[index], 0.025, method="linear")), float(np.quantile(rates[index], 0.975, method="linear"))],
            "replicates": replicates,
            "block_length_windows": 10,
        }
        for index, point in enumerate(points)
    }


def _series_metrics(series: list[dict[str, Any]], panel: str, proxy_weights: Mapping[str, tuple[float, float, float]], replicates: int) -> dict[str, Any]:
    points = tuple(proxy_weights)
    output: dict[str, Any] = {
        "first_year": series[0]["year"],
        "last_year": series[-1]["year"],
        "year_count": len(series),
        "country_count": d4.numeric_summary(row["country_count"] for row in series),
        "maximum_country_weight": d4.numeric_summary(row["maximum_country_weight"] for row in series),
        "herfindahl": d4.numeric_summary(row["herfindahl"] for row in series),
        "effective_country_count": d4.numeric_summary(row["effective_country_count"] for row in series),
        "adverse_assignment_count": sum(len(row["adverse_assignments"]) for row in series),
        "points": {},
        "windows": {},
        "episodes": {},
        "adjacent_regret_10y": {},
    }
    for point in points:
        nominal = [row["points"][point]["nominal"] for row in series]
        real = [row["points"][point]["real"] for row in series]
        nominal_wealth, real_wealth = d4.compound(nominal), d4.compound(real)
        drawdown, completed_underwater, underwater = _drawdown_and_recovery(real)
        output["points"][point] = {
            "annualized_nominal_return": nominal_wealth ** (1 / len(series)) - 1,
            "annualized_real_return": real_wealth ** (1 / len(series)) - 1,
            "annualized_real_volatility": float(np.std(real, ddof=1)) if len(real) > 1 else None,
            "maximum_real_drawdown": drawdown,
            "longest_completed_real_underwater_years": completed_underwater,
            "longest_real_underwater_years_including_censored": underwater,
        }
    for horizon in HORIZONS:
        windows = [series[index:index + horizon] for index in range(len(series) - horizon + 1)]
        window_rows = []
        indicators = {metric: {point: [] for point in points} for metric in METRICS}
        for window in windows:
            nld_bill_wealth = d4.compound(row["nld_bill"] for row in window)
            record = {"start_year": window[0]["year"], "end_year": window[-1]["year"], "points": {}}
            for point in points:
                nominal_wealth = d4.compound(row["points"][point]["nominal"] for row in window)
                real_wealth = d4.compound(row["points"][point]["real"] for row in window)
                values = {
                    "real_wealth": real_wealth,
                    "annualized_real_return": real_wealth ** (1 / horizon) - 1,
                    "INFLATION_PLUS_3_CLEARANCE": real_wealth >= 1.03 ** horizon,
                    "NLD_BILL_PLUS_2_5_CLEARANCE": nominal_wealth >= nld_bill_wealth * 1.025 ** horizon,
                }
                record["points"][point] = values
                for metric in METRICS:
                    indicators[metric][point].append(values[metric])
            window_rows.append(record)
        output["windows"][str(horizon)] = {
            "overlapping_window_count": len(window_rows),
            "independence_claimed": False,
            "points": {
                point: {
                    metric: {
                        "success_count": sum(indicators[metric][point]),
                        "rate": sum(indicators[metric][point]) / len(window_rows),
                    }
                    for metric in METRICS
                }
                for point in points
            },
        }
        for metric in METRICS:
            intervals = _bootstrap(indicators[metric], panel, horizon, metric, replicates)
            for point in points:
                output["windows"][str(horizon)]["points"][point][metric]["bootstrap"] = intervals[point]
        if horizon == 10:
            for low, high in zip(points, points[1:]):
                differences = [100 * (row["points"][high]["real_wealth"] - row["points"][low]["real_wealth"]) for row in window_rows]
                premiums = [(row["points"][low]["real_wealth"] / row["points"][high]["real_wealth"]) ** (1 / 10) - 1 for row in window_rows]
                output["adjacent_regret_10y"][f"{low}__{high}"] = {
                    "window_count": len(differences),
                    "median_wealth_difference_per_100": float(np.median(differences)),
                    "worst_wealth_difference_per_100": min(differences),
                    "higher_risk_underperformance_rate": sum(value < 0 for value in differences) / len(differences),
                    "tie_rate": sum(value == 0 for value in differences) / len(differences),
                    "break_even_annualized_premium": d4.numeric_summary(premiums),
                }
    row_by_year = {row["year"]: row for row in series}
    for episode, episode_years in d4.EPISODES.items():
        if all(year in row_by_year for year in episode_years):
            output["episodes"][episode] = {
                point: d4.compound(row_by_year[year]["points"][point]["real"] for year in episode_years) - 1
                for point in points
            }
        else:
            output["episodes"][episode] = None
    return output


def _summary_without_bootstrap(series: list[dict[str, Any]], proxy_weights: Mapping[str, tuple[float, float, float]]) -> dict[str, Any]:
    points = tuple(proxy_weights)
    result = {
        "first_year": series[0]["year"],
        "last_year": series[-1]["year"],
        "year_count": len(series),
        "maximum_country_weight": d4.numeric_summary(row["maximum_country_weight"] for row in series),
        "herfindahl": d4.numeric_summary(row["herfindahl"] for row in series),
        "effective_country_count": d4.numeric_summary(row["effective_country_count"] for row in series),
        "points": {},
    }
    for point in points:
        real = [row["points"][point]["real"] for row in series]
        wealth = d4.compound(real)
        drawdown, completed_underwater, underwater = _drawdown_and_recovery(real)
        result["points"][point] = {
            "annualized_real_return": wealth ** (1 / len(real)) - 1,
            "maximum_real_drawdown": drawdown,
            "longest_completed_real_underwater_years": completed_underwater,
            "longest_real_underwater_years_including_censored": underwater,
            "inflation_plus_3_rate_7y": sum(d4.compound(row["points"][point]["real"] for row in series[i:i + 7]) >= 1.03 ** 7 for i in range(len(series) - 6)) / (len(series) - 6),
            "inflation_plus_3_rate_10y": sum(d4.compound(row["points"][point]["real"] for row in series[i:i + 10]) >= 1.03 ** 10 for i in range(len(series) - 9)) / (len(series) - 9),
        }
    return result


def construct(
    raw_rows: Iterable[Mapping[str, Any]],
    proxy_weights: Mapping[str, Iterable[float]],
    *,
    availability_span: tuple[int, int] = (1880, 2020),
    clean_span: tuple[int, int] = (1947, 2017),
    bootstrap_replicates: int = 10_000,
) -> dict[str, Any]:
    lookup, countries, _ = _load(raw_rows)
    weights = {point: tuple(float(value) for value in values) for point, values in proxy_weights.items()}
    if (
        tuple(weights) != tuple(d4.POINTS)
        or weights != d4.POINTS
        or any(len(values) != 3 or not math.isclose(sum(values), 1.0, abs_tol=1e-12) for values in weights.values())
    ):
        raise D4GGlobalCompositeError("proxy weights differ")
    availability = _panel_series(lookup, countries, weights, "AVAILABILITY_CONDITIONED", availability_span)
    adverse = _panel_series(lookup, countries, weights, "LAGGED_ADVERSE", availability_span)
    clean = _panel_series(lookup, countries, weights, "CLEAN_LAGGED", clean_span)
    primary_series = {"AVAILABILITY_CONDITIONED": availability, "LAGGED_ADVERSE": adverse, "CLEAN_LAGGED": clean}
    panels = {name: _series_metrics(series, name, weights, bootstrap_replicates) for name, series in primary_series.items()}
    sensitivities = {}
    for name, series_span in (("AVAILABILITY_CONDITIONED", availability_span), ("CLEAN_LAGGED", clean_span)):
        common = set(countries)
        for year in range(series_span[0], series_span[1] + 1):
            common &= {iso for iso in countries if all(value is not None for value in _converted_assets(lookup, iso, year).values())}
        relevant_countries = sorted({iso for row in primary_series[name] for iso in row["members"]})
        sensitivities[name] = {
            "common_country_set": sorted(common),
            "common_country_balanced": _series_metrics(_panel_series(lookup, countries, weights, name, series_span, balanced=True), name, weights, bootstrap_replicates),
            "usa_50pct": _series_metrics(_panel_series(lookup, countries, weights, name, series_span, usa_half=True), name, weights, bootstrap_replicates),
            "leave_one_out": {
                iso: _series_metrics(_panel_series(lookup, countries, weights, name, series_span, omit=iso), name, weights, bootstrap_replicates)
                for iso in relevant_countries
            },
        }
    converted = []
    for (iso, year), _ in sorted(lookup.items()):
        for field, value in _converted_assets(lookup, iso, year).items():
            if value is not None:
                converted.append({"iso": iso, "year": year, "field": field, "value": value})
    adverse_assignments = [
        {"year": row["year"], **assignment}
        for row in adverse
        for assignment in row["adverse_assignments"]
    ]
    converted_by_field = {}
    for field in ASSET_FIELDS:
        records = [row for row in converted if row["field"] == field]
        converted_by_field[field] = {
            "summary": d4.numeric_summary(row["value"] for row in records),
            "negative_count": sum(row["value"] < 0 for row in records),
            "zero_count": sum(row["value"] == 0 for row in records),
            "positive_count": sum(row["value"] > 0 for row in records),
            "first_three": records[:3],
            "last_three": records[-3:],
        }
    all_years = sorted({year for _, year in lookup})
    nld_inflation = [
        {"year": year, "value": float(lookup["NLD", year]["cpi"]) / float(lookup["NLD", year - 1]["cpi"]) - 1}
        for year in all_years[1:]
        if _nld_valid(lookup, year) and _nld_valid(lookup, year - 1)
    ]
    return {
        "schema_version": "1.0",
        "artifact": "d4g_stage1_netherlands_investor_global_composite",
        "status": "RESEARCH_COMPLETE_NO_SELECTION",
        "currency_convention": "NETHERLANDS_BASE_UNHEDGED_XRUSD_ANCHOR_SUPPORTED",
        "proxy_weights": {point: list(values) for point, values in weights.items()},
        "panels": panels,
        "weighting_sensitivities": sensitivities,
        "content_sanity": {
            "converted_return_count": len(converted),
            "converted_by_asset": converted_by_field,
            "nld_inflation": {
                "summary": d4.numeric_summary(row["value"] for row in nld_inflation),
                "negative_count": sum(row["value"] < 0 for row in nld_inflation),
                "zero_count": sum(row["value"] == 0 for row in nld_inflation),
                "positive_count": sum(row["value"] > 0 for row in nld_inflation),
                "first_three": nld_inflation[:3],
                "last_three": nld_inflation[-3:],
            },
            "german_currency_reform_converted_observations": [row for row in converted if row["iso"] == "DEU" and 1922 <= row["year"] <= 1924],
            "adverse_assignment_count": len(adverse_assignments),
            "adverse_assignments": adverse_assignments,
        },
        "limitations": [
            "NON_PIT_DISCOVERY_STRESS_ONLY",
            "XRUSD_ANCHOR_SUPPORTED_NOT_RETAINED_DICTIONARY_PROVEN",
            "AVAILABILITY_CONDITIONED_PANEL_IS_NOT_INVESTABLE",
            "ADVERSE_DISAPPEARANCE_IS_A_STRESS_BOUND_NOT_LIQUIDATION_ESTIMATE",
            "THREE_ASSET_PROXY_OMITS_GOLD_COMMODITIES_AND_INFLATION_LINKED_BONDS",
            "NO_COST_TAX_LIQUIDITY_OR_CURRENT_REGIME_EVIDENCE",
        ],
        "authority": {"selection": False, "candidate_admission": False, "allocation": False, "deployment": False, "orders": False, "trades": False},
    }


__all__ = ("D4GGlobalCompositeError", "construct")

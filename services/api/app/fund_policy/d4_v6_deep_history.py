"""Pure D4-V6 seven-point deep-history research kernel."""

from __future__ import annotations

import csv
import hashlib
import io
import math
from collections import Counter, defaultdict
from typing import Any, Iterable

import numpy as np


POINTS: dict[str, tuple[float, float, float]] = {
    "R04": (2 / 13, 18 / 65, 37 / 65),
    "R06": (3 / 13, 27 / 65, 23 / 65),
    "R08": (23 / 60, 7 / 20, 4 / 15),
    "R10": (119 / 220, 14 / 55, 9 / 44),
    "R12": (27 / 40, 11 / 60, 17 / 120),
    "R14": (31 / 40, 7 / 60, 13 / 120),
    "R16": (13 / 15, 1 / 15, 1 / 15),
}
HORIZONS = (7, 10)
LOSS_LINES = (0.10, 0.20, 0.30, 0.40)
METRIC_IDS = (
    "INFLATION_PLUS_3_CLEARANCE",
    "BILL_RATE_PROXY_PLUS_2_5_CLEARANCE",
    "REAL_DRAWDOWN_LE_10",
    "REAL_DRAWDOWN_LE_20",
    "REAL_DRAWDOWN_LE_30",
    "REAL_DRAWDOWN_LE_40",
)
EPISODES = {
    "BOND_SHOCK_1994": tuple(range(1994, 1995)),
    "DEFLATION_1931": tuple(range(1930, 1933)),
    "GFC_2008_09": tuple(range(2008, 2010)),
    "POSTWAR_INFLATION_1946_48": tuple(range(1946, 1949)),
    "STAGFLATION_1973_74": tuple(range(1973, 1975)),
}
DISCLAIMERS = [
    "NON_PIT_DISCOVERY_STRESS_ONLY",
    "GENERIC_THREE_ASSET_PROXY_NOT_SIX_SLEEVE_HISTORY",
    "ALL_SEVEN_POINTS_RETAINED",
    "NO_SELECTION_ALLOCATION_OR_TRADING_AUTHORITY",
]


def _finite(value: str | float | int | None) -> float | None:
    if value is None or value == "":
        return None
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("nonfinite economic value")
    return number


def load_jst(body: bytes) -> dict[str, dict[int, dict[str, float | None]]]:
    reader = csv.DictReader(io.StringIO(body.decode("ascii")))
    if reader.fieldnames != ["iso", "year", "eq_tr", "bond_tr", "bill_rate", "cpi"]:
        raise ValueError("JST normalized schema differs")
    countries: dict[str, dict[int, dict[str, float | None]]] = defaultdict(dict)
    for raw in reader:
        iso, year = raw["iso"], int(raw["year"])
        if not iso or year in countries[iso]:
            raise ValueError("JST duplicate or empty country-year")
        row = {key: _finite(raw[key]) for key in ("eq_tr", "bond_tr", "bill_rate", "cpi")}
        if row["cpi"] is not None and row["cpi"] <= 0:
            raise ValueError("JST CPI is nonpositive")
        for key in ("eq_tr", "bond_tr", "bill_rate"):
            if row[key] is not None and row[key] <= -1:
                raise ValueError(f"JST {key} is at or below -100 percent")
        countries[iso][year] = row
    if len(countries) != 18 or sum(map(len, countries.values())) != 2718:
        raise ValueError("JST normalized coverage differs")
    return {iso: dict(sorted(rows.items())) for iso, rows in sorted(countries.items())}


def build_panel(countries: dict[str, dict[int, dict[str, float | None]]]) -> dict[str, dict[int, dict[str, float]]]:
    panel: dict[str, dict[int, dict[str, float]]] = {}
    for iso, raw in countries.items():
        rows: dict[int, dict[str, float]] = {}
        for year, current in raw.items():
            prior = raw.get(year - 1)
            required = (current["eq_tr"], current["bond_tr"], current["bill_rate"], current["cpi"])
            if prior is None or prior["cpi"] is None or any(value is None for value in required):
                continue
            inflation = float(current["cpi"]) / float(prior["cpi"]) - 1
            if not math.isfinite(inflation) or inflation <= -1:
                raise ValueError("JST inflation is invalid")
            row = {
                "equity": float(current["eq_tr"]),
                "bond": float(current["bond_tr"]),
                "bill_rate_proxy": float(current["bill_rate"]),
                "inflation": inflation,
            }
            row["equity_real"] = (1 + row["equity"]) / (1 + inflation) - 1
            for point, weights in POINTS.items():
                nominal = sum(weights[index] * row[key] for index, key in enumerate(("equity", "bond", "bill_rate_proxy")))
                row[point] = nominal
                row[f"{point}_real"] = (1 + nominal) / (1 + inflation) - 1
            rows[year] = row
        panel[iso] = rows
    return panel


def compound(values: Iterable[float]) -> float:
    wealth = 1.0
    for value in values:
        if not math.isfinite(value) or value <= -1:
            raise ValueError("invalid return")
        wealth *= 1 + value
    return wealth


def drawdown_and_underwater(values: Iterable[float]) -> tuple[float, int]:
    wealth = peak = 1.0
    deepest = 0.0
    current = longest = 0
    for value in values:
        wealth *= 1 + value
        if wealth >= peak:
            peak = wealth
            current = 0
        else:
            current += 1
            longest = max(longest, current)
            deepest = min(deepest, wealth / peak - 1)
    return deepest, longest


def correlation_states(panel: dict[str, dict[int, dict[str, float]]]) -> dict[str, dict[int, str]]:
    output: dict[str, dict[int, str]] = {}
    for iso, rows in panel.items():
        states: dict[int, str] = {}
        for year in sorted(rows):
            history = list(range(year - 10, year))
            if any(item not in rows for item in history):
                states[year] = "UNCLASSIFIED_MISSING"
                continue
            equity = np.asarray([rows[item]["equity"] for item in history])
            bonds = np.asarray([rows[item]["bond"] for item in history])
            if np.std(equity) == 0 or np.std(bonds) == 0:
                states[year] = "UNCLASSIFIED_ZERO_VARIANCE"
                continue
            states[year] = "POSITIVE_CORRELATION" if float(np.corrcoef(equity, bonds)[0, 1]) > 0 else "NON_POSITIVE_CORRELATION"
        output[iso] = states
    return output


def window_records(panel: dict[str, dict[int, dict[str, float]]], horizon: int) -> list[dict[str, Any]]:
    if horizon not in HORIZONS:
        raise ValueError("unsupported horizon")
    states = correlation_states(panel)
    output: list[dict[str, Any]] = []
    for iso, rows in panel.items():
        years = sorted(rows)
        for index in range(len(years) - horizon + 1):
            window = years[index:index + horizon]
            if window != list(range(window[0], window[0] + horizon)):
                continue
            inflation_wealth = compound(rows[year]["inflation"] for year in window)
            bill_wealth = compound(rows[year]["bill_rate_proxy"] for year in window)
            equity_wealth = compound(rows[year]["equity"] for year in window)
            equity_real_dd, _ = drawdown_and_underwater(rows[year]["equity_real"] for year in window)
            record: dict[str, Any] = {
                "country": iso,
                "start_year": window[0],
                "end_year": window[-1],
                "horizon": horizon,
                "correlation_state": states[iso].get(window[0], "UNCLASSIFIED_MISSING"),
                "annualized_inflation": inflation_wealth ** (1 / horizon) - 1,
                "annualized_equity_return": equity_wealth ** (1 / horizon) - 1,
                "real_equity_maximum_drawdown": equity_real_dd,
                "points": {},
            }
            for point in POINTS:
                nominal_wealth = compound(rows[year][point] for year in window)
                real_values = [rows[year][f"{point}_real"] for year in window]
                real_wealth = compound(real_values)
                drawdown, underwater = drawdown_and_underwater(real_values)
                record["points"][point] = {
                    "nominal_wealth": nominal_wealth,
                    "real_wealth": real_wealth,
                    "annualized_nominal_return": nominal_wealth ** (1 / horizon) - 1,
                    "annualized_real_return": real_wealth ** (1 / horizon) - 1,
                    "real_maximum_drawdown": drawdown,
                    "real_longest_underwater_years": underwater,
                    "INFLATION_PLUS_3_CLEARANCE": nominal_wealth >= inflation_wealth * (1.03 ** horizon),
                    "BILL_RATE_PROXY_PLUS_2_5_CLEARANCE": nominal_wealth >= bill_wealth * (1.025 ** horizon),
                    **{f"REAL_DRAWDOWN_LE_{int(line * 100)}": drawdown <= -line for line in LOSS_LINES},
                }
            output.append(record)
    return output


def numeric_summary(values: Iterable[float]) -> dict[str, float | int | None]:
    array = np.asarray([float(value) for value in values if math.isfinite(float(value))])
    if not len(array):
        return {"count": 0, "minimum": None, "p25": None, "median": None, "p75": None, "maximum": None}
    return {
        "count": int(len(array)),
        "minimum": float(np.min(array)),
        "p25": float(np.quantile(array, 0.25, method="linear")),
        "median": float(np.quantile(array, 0.5, method="linear")),
        "p75": float(np.quantile(array, 0.75, method="linear")),
        "maximum": float(np.max(array)),
    }


def _country_rate_summary(records: list[dict[str, Any]], point: str, metric: str, minimum: int) -> dict[str, Any]:
    by_country: dict[str, list[bool]] = defaultdict(list)
    for record in records:
        by_country[record["country"]].append(bool(record["points"][point][metric]))
    eligible = sorted(country for country, values in by_country.items() if len(values) >= minimum)
    rates = {country: sum(by_country[country]) / len(by_country[country]) for country in eligible}
    all_rates = {country: sum(values) / len(values) for country, values in sorted(by_country.items()) if values}
    selected = [record for record in records if record["country"] in eligible]
    selected_chronological = sorted(selected, key=lambda row: (row["start_year"], row["end_year"], row["country"]))
    all_records = sorted(records, key=lambda row: (row["start_year"], row["end_year"], row["country"]))
    numerator = sum(bool(record["points"][point][metric]) for record in selected)
    return {
        "status": "AVAILABLE" if len(eligible) >= 5 else "INSUFFICIENT_HISTORY",
        "eligible_countries": eligible,
        "window_count": len(selected),
        "success_count": numerator,
        "first_window": None if not selected_chronological else [selected_chronological[0]["country"], selected_chronological[0]["start_year"], selected_chronological[0]["end_year"]],
        "last_window": None if not selected_chronological else [selected_chronological[-1]["country"], selected_chronological[-1]["start_year"], selected_chronological[-1]["end_year"]],
        "equal_country_rate": float(np.mean(list(rates.values()))) if len(eligible) >= 5 else None,
        "pooled_window_rate": numerator / len(selected) if selected else None,
        "country_rates": rates,
        "all_contributors": {
            "countries": sorted(all_rates),
            "window_count": len(all_records),
            "success_count": sum(bool(record["points"][point][metric]) for record in all_records),
            "equal_country_rate": float(np.mean(list(all_rates.values()))) if all_rates else None,
            "pooled_window_rate": sum(bool(record["points"][point][metric]) for record in all_records) / len(all_records) if all_records else None,
            "country_rates": all_rates,
            "first_window": None if not all_records else [all_records[0]["country"], all_records[0]["start_year"], all_records[0]["end_year"]],
            "last_window": None if not all_records else [all_records[-1]["country"], all_records[-1]["start_year"], all_records[-1]["end_year"]],
        },
    }


def _seed(horizon: int, metric: str) -> int:
    token = f"20260815|D4V6|{horizon}Y|{metric}".encode("ascii")
    return int.from_bytes(hashlib.sha256(token).digest()[:8], "big")


def bootstrap_intervals(records: list[dict[str, Any]], horizon: int, metric: str, replicates: int = 10_000) -> dict[str, Any]:
    minimum = 30 if horizon == 7 else 25
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for record in records:
        grouped[record["country"]].append(record)
    countries = sorted(country for country, rows in grouped.items() if len(rows) >= minimum)
    if len(countries) < 5:
        return {point: {"status": "INSUFFICIENT_HISTORY", "finite_replicates": 0, "interval": None} for point in POINTS}
    endings = sorted({record["end_year"] for country in countries for record in grouped[country]})
    low, high = min(endings), max(endings)
    span = high - low + 1
    starts = list(range(low, high - 8))
    if len(starts) < 2:
        raise ValueError("insufficient calendar blocks")
    lookup = np.full((len(countries), span, len(POINTS)), np.nan)
    for country_index, country in enumerate(countries):
        for record in grouped[country]:
            lookup[country_index, record["end_year"] - low] = [float(record["points"][point][metric]) for point in POINTS]
    rng = np.random.Generator(np.random.PCG64(_seed(horizon, metric)))
    country_draws = np.empty((replicates, len(countries)), dtype=np.int64)
    block_draws = np.empty((replicates, math.ceil(span / 10)), dtype=np.int64)
    for replicate in range(replicates):
        country_draws[replicate] = rng.integers(0, len(countries), size=len(countries))
        block_draws[replicate] = rng.integers(0, len(starts), size=block_draws.shape[1])
    collected: list[np.ndarray] = []
    batch_size = 250
    for offset in range(0, replicates, batch_size):
        size = min(batch_size, replicates - offset)
        batch_countries = country_draws[offset:offset + size]
        batch_blocks = block_draws[offset:offset + size]
        # Preserve block draw order, then truncate to the common calendar span.
        year_draws = np.tile(np.arange(10), (size, batch_blocks.shape[1]))
        start_values = np.take(np.asarray(starts), batch_blocks)
        year_draws = (np.repeat(start_values, 10, axis=1) + year_draws)[:, :span] - low
        slot_rates = np.full((size, len(countries), len(POINTS)), np.nan)
        for slot in range(len(countries)):
            values = lookup[batch_countries[:, slot, None], year_draws, :]
            counts = np.sum(np.isfinite(values), axis=1)
            totals = np.nansum(values, axis=1)
            slot_rates[:, slot, :] = np.divide(totals, counts, out=np.full_like(totals, np.nan), where=counts > 0)
        finite_slots = np.sum(np.isfinite(slot_rates[:, :, 0]), axis=1)
        counts = np.sum(np.isfinite(slot_rates), axis=1)
        totals = np.nansum(slot_rates, axis=1)
        means = np.divide(totals, counts, out=np.full_like(totals, np.nan), where=counts > 0)
        means[finite_slots < 5] = np.nan
        collected.append(means)
    matrix = np.concatenate(collected, axis=0)
    output: dict[str, Any] = {}
    for index, point in enumerate(POINTS):
        finite = matrix[np.isfinite(matrix[:, index]), index]
        output[point] = {
            "status": "AVAILABLE" if len(finite) >= 9500 else "INSUFFICIENT_FINITE_REPLICATES",
            "finite_replicates": int(len(finite)),
            "interval": [float(np.quantile(finite, 0.025)), float(np.quantile(finite, 0.975))] if len(finite) >= 9500 else None,
        }
    return output


def base_rates(records: list[dict[str, Any]], horizon: int, bootstrap_replicates: int) -> dict[str, Any]:
    minimum = 30 if horizon == 7 else 25
    output = {point: {} for point in POINTS}
    bootstraps = {metric: bootstrap_intervals(records, horizon, metric, bootstrap_replicates) for metric in METRIC_IDS}
    for point in POINTS:
        for metric in METRIC_IDS:
            output[point][metric] = {
                **_country_rate_summary(records, point, metric, minimum),
                "bootstrap": bootstraps[metric][point],
            }
    return output


def state_summaries(records: list[dict[str, Any]], horizon: int) -> dict[str, Any]:
    output: dict[str, Any] = {}
    for state in ("NON_POSITIVE_CORRELATION", "POSITIVE_CORRELATION"):
        selected = [record for record in records if record["correlation_state"] == state]
        by_country: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for record in selected:
            by_country[record["country"]].append(record)
        eligible = sorted(country for country, rows in by_country.items() if len(rows) >= 10)
        primary = [record for record in selected if record["country"] in eligible]
        state_result: dict[str, Any] = {
            "status": "AVAILABLE" if len(eligible) >= 5 else "INSUFFICIENT_STATE_HISTORY",
            "eligible_countries": eligible,
            "window_count": len(primary),
            "points": {},
        }
        for point in POINTS:
            metrics: dict[str, Any] = {}
            for metric in METRIC_IDS:
                country_rates = {country: sum(bool(row["points"][point][metric]) for row in by_country[country]) / len(by_country[country]) for country in eligible}
                metrics[metric] = {
                    "pooled_rate": sum(bool(row["points"][point][metric]) for row in primary) / len(primary) if primary else None,
                    "equal_country_rate": float(np.mean(list(country_rates.values()))) if len(eligible) >= 5 else None,
                    "country_rates": country_rates,
                }
            for metric in ("real_maximum_drawdown", "real_longest_underwater_years"):
                pooled = numeric_summary(row["points"][point][metric] for row in primary)
                country_stats = {country: numeric_summary(row["points"][point][metric] for row in by_country[country]) for country in eligible}
                metrics[metric] = {
                    "pooled": pooled,
                    "equal_country_mean_of_statistics": {
                        key: float(np.mean([stats[key] for stats in country_stats.values()])) if country_stats else None
                        for key in ("minimum", "p25", "median", "p75", "maximum")
                    },
                    "country_statistics": country_stats,
                }
            state_result["points"][point] = metrics
        output[state] = state_result
    return output


def _contiguous_segments(rows: dict[int, float]) -> list[list[tuple[int, float]]]:
    output: list[list[tuple[int, float]]] = []
    current: list[tuple[int, float]] = []
    for year, value in sorted(rows.items()):
        if current and year != current[-1][0] + 1:
            output.append(current)
            current = []
        current.append((year, value))
    if current:
        output.append(current)
    return output


def full_history_metrics(rows: dict[int, float]) -> dict[str, Any]:
    deepest = 0.0
    completed: list[int] = []
    including: list[int] = []
    terminal = False
    for segment in _contiguous_segments(rows):
        values = [value for _, value in segment]
        dd, _ = drawdown_and_underwater(values)
        deepest = min(deepest, dd)
        wealth = peak = 1.0
        start: int | None = None
        for index, value in enumerate(values):
            wealth *= 1 + value
            if wealth >= peak:
                if start is not None:
                    duration = index - start
                    completed.append(duration)
                    including.append(duration)
                peak, start = wealth, None
            elif start is None:
                start = index
        if start is not None:
            including.append(len(values) - start)
            terminal = True
    return {
        "deepest_real_drawdown": deepest,
        "longest_completed_recovery_years": max(completed, default=0),
        "longest_including_censored_years": max(including, default=0),
        "has_terminal_censoring": terminal,
    }


def full_history(panel: dict[str, dict[int, dict[str, float]]]) -> dict[str, Any]:
    detail: dict[str, Any] = {point: {} for point in POINTS}
    aggregate: dict[str, Any] = {}
    for point in POINTS:
        for country, rows in panel.items():
            values = {year: row[f"{point}_real"] for year, row in rows.items()}
            if values:
                detail[point][country] = full_history_metrics(values)
        eligible = sorted(detail[point])
        unavailable = sorted(set(panel) - set(eligible))
        if unavailable != ["CAN", "IRL"]:
            raise ValueError(f"full-history unavailable countries differ: {point}")
        aggregate[point] = {
            "eligible_countries": eligible,
            "unavailable_countries": unavailable,
        }
        aggregate[point].update({
            metric: numeric_summary(result[metric] for result in detail[point].values())
            for metric in ("deepest_real_drawdown", "longest_completed_recovery_years", "longest_including_censored_years")
        })
    return {"detail": detail, "aggregate": aggregate}


def episode_results(panel: dict[str, dict[int, dict[str, float]]]) -> dict[str, Any]:
    detail: dict[str, Any] = {point: {} for point in POINTS}
    aggregate: dict[str, Any] = {point: {} for point in POINTS}
    for point in POINTS:
        for episode, years in EPISODES.items():
            observations: dict[str, Any] = {}
            for country, rows in panel.items():
                if any(year not in rows for year in years):
                    continue
                nominal = [rows[year][point] for year in years]
                real = [rows[year][f"{point}_real"] for year in years]
                observations[country] = {
                    "cumulative_nominal_return": compound(nominal) - 1,
                    "cumulative_real_return": compound(real) - 1,
                    "nominal_maximum_drawdown": drawdown_and_underwater(nominal)[0],
                    "real_maximum_drawdown": drawdown_and_underwater(real)[0],
                    "recovery": episode_recovery({year: row[point] for year, row in rows.items()}, years),
                }
            detail[point][episode] = observations
            aggregate[point][episode] = {
                "country_count": len(observations),
                **{metric: numeric_summary(row[metric] for row in observations.values()) for metric in (
                    "cumulative_nominal_return", "cumulative_real_return", "nominal_maximum_drawdown", "real_maximum_drawdown"
                )},
                "recovery_status_counts": dict(sorted(Counter(row["recovery"]["status"] for row in observations.values()).items())),
                "excluded_countries": sorted(set(panel) - set(observations)),
            }
    return {"detail": detail, "aggregate": aggregate}


def episode_recovery(rows: dict[int, float], years: tuple[int, ...]) -> dict[str, Any]:
    if years[0] - 1 not in rows or any(year not in rows for year in years):
        return {"status": "INCOMPLETE_EPISODE_OR_PRIOR_YEAR"}
    segment = next((items for items in _contiguous_segments(rows) if years[0] - 1 in {year for year, _ in items}), None)
    if segment is None or any(year not in {item[0] for item in segment} for year in years):
        return {"status": "INCOMPLETE_EPISODE_OR_PRIOR_YEAR"}
    wealth = peak = 1.0
    prior_wealth: float | None = None
    prior_at_peak = False
    future: list[tuple[int, float]] = []
    for year, value in segment:
        wealth *= 1 + value
        peak = max(peak, wealth)
        if year == years[0] - 1:
            prior_wealth = wealth
            prior_at_peak = math.isclose(wealth, peak, rel_tol=1e-12, abs_tol=1e-12)
        elif year >= years[0]:
            future.append((year, wealth))
    if not prior_at_peak or prior_wealth is None:
        return {"status": "PREEXISTING_UNDERWATER"}
    first = next((year for year, value in future if year in set(years) and value < prior_wealth), None)
    if first is None:
        return {"status": "NO_UNDERWATER_EPISODE", "duration_years": 0, "recovery_year": years[0]}
    recovery = next((year for year, value in future if year > first and value >= prior_wealth), None)
    if recovery is None:
        return {"status": "TERMINAL_CENSORED", "duration_years": future[-1][0] - first + 1, "recovery_year": None}
    return {"status": "RECOVERED", "duration_years": recovery - first, "recovery_year": recovery}


def _regret_summary(records: list[dict[str, Any]], low: str, high: str, minimum_country_windows: int) -> dict[str, Any]:
    counts = Counter(record["country"] for record in records)
    eligible = sorted(country for country, count in counts.items() if count >= minimum_country_windows)
    records = [record for record in records if record["country"] in eligible]
    rows = []
    for record in records:
        low_data, high_data = record["points"][low], record["points"][high]
        difference = 100 * (high_data["real_wealth"] - low_data["real_wealth"])
        rows.append({
            "country": record["country"],
            "start_year": record["start_year"],
            "end_year": record["end_year"],
            "wealth_difference_per_100": difference,
            "underperformed": difference < 0,
            "tie": difference == 0,
            "drawdown_difference": high_data["real_maximum_drawdown"] - low_data["real_maximum_drawdown"],
            "underwater_difference_years": high_data["real_longest_underwater_years"] - low_data["real_longest_underwater_years"],
            "break_even_annualized_premium": (low_data["real_wealth"] / high_data["real_wealth"]) ** 0.1 - 1,
            "annualized_inflation": record["annualized_inflation"],
            "annualized_equity_return": record["annualized_equity_return"],
            "real_equity_maximum_drawdown": record["real_equity_maximum_drawdown"],
            "correlation_state": record["correlation_state"],
        })
    by_country: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        by_country[row["country"]].append(row)
    country_stats = {}
    for country, country_rows in sorted(by_country.items()):
        differences = [row["wealth_difference_per_100"] for row in country_rows]
        country_stats[country] = {
            "wealth_difference_per_100": numeric_summary(differences),
            "underperformance_rate": sum(row["underperformed"] for row in country_rows) / len(country_rows),
            "tie_rate": sum(row["tie"] for row in country_rows) / len(country_rows),
            "drawdown_difference": numeric_summary(row["drawdown_difference"] for row in country_rows),
            "underwater_difference_years": numeric_summary(row["underwater_difference_years"] for row in country_rows),
            "break_even_annualized_premium": numeric_summary(row["break_even_annualized_premium"] for row in country_rows),
        }
    underperforming = [row for row in rows if row["underperformed"]]
    underperforming_by_country: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in underperforming:
        underperforming_by_country[row["country"]].append(row)
    profile_country_stats = {
        country: {
            metric: float(np.mean([row[metric] for row in country_rows]))
            for metric in ("annualized_inflation", "annualized_equity_return", "real_equity_maximum_drawdown")
        }
        for country, country_rows in sorted(underperforming_by_country.items())
    }
    return {
        "status": "AVAILABLE" if len(eligible) >= 5 else "INSUFFICIENT_HISTORY",
        "eligible_countries": eligible,
        "window_count": len(rows),
        "wealth_difference_per_100": numeric_summary(row["wealth_difference_per_100"] for row in rows),
        "underperformance_rate": sum(row["underperformed"] for row in rows) / len(rows) if rows else None,
        "tie_rate": sum(row["tie"] for row in rows) / len(rows) if rows else None,
        "drawdown_difference": numeric_summary(row["drawdown_difference"] for row in rows),
        "underwater_difference_years": numeric_summary(row["underwater_difference_years"] for row in rows),
        "break_even_annualized_premium": numeric_summary(row["break_even_annualized_premium"] for row in rows),
        "equal_country_mean": {
            "underperformance_rate": float(np.mean([value["underperformance_rate"] for value in country_stats.values()])) if country_stats else None,
            "tie_rate": float(np.mean([value["tie_rate"] for value in country_stats.values()])) if country_stats else None,
            **{
                metric: {
                    statistic: float(np.mean([value[metric][statistic] for value in country_stats.values()])) if country_stats else None
                    for statistic in ("minimum", "p25", "median", "p75", "maximum")
                }
                for metric in ("wealth_difference_per_100", "drawdown_difference", "underwater_difference_years", "break_even_annualized_premium")
            },
        },
        "country_statistics": country_stats,
        "underperformance_profile": {
            "annualized_inflation": numeric_summary(row["annualized_inflation"] for row in underperforming),
            "annualized_equity_return": numeric_summary(row["annualized_equity_return"] for row in underperforming),
            "real_equity_maximum_drawdown": numeric_summary(row["real_equity_maximum_drawdown"] for row in underperforming),
            "correlation_state_counts": dict(sorted(Counter(row["correlation_state"] for row in underperforming).items())),
            "equal_country_mean": {
                metric: float(np.mean([stats[metric] for stats in profile_country_stats.values()])) if profile_country_stats else None
                for metric in ("annualized_inflation", "annualized_equity_return", "real_equity_maximum_drawdown")
            },
            "country_means": profile_country_stats,
            "growth": "UNAVAILABLE_FROM_JST_INPUT",
            "starting_valuation": "UNAVAILABLE_FROM_JST_INPUT",
        },
        "rows": rows,
    }


def regret(records: list[dict[str, Any]]) -> dict[str, Any]:
    points = list(POINTS)
    output: dict[str, Any] = {}
    for low, high in zip(points, points[1:]):
        pair = f"{low}__{high}"
        output[pair] = {"ALL": _regret_summary(records, low, high, 1)}
        for state in ("NON_POSITIVE_CORRELATION", "POSITIVE_CORRELATION"):
            selected = [record for record in records if record["correlation_state"] == state]
            output[pair][state] = _regret_summary(selected, low, high, 10)
    return output


def content_sanity(countries: dict[str, dict[int, dict[str, float | None]]], panel: dict[str, dict[int, dict[str, float]]]) -> dict[str, Any]:
    output: dict[str, Any] = {}
    raw_specs = (("eq_tr", "decimal total return"), ("bond_tr", "decimal total return"), ("bill_rate", "decimal bill-rate proxy return"), ("cpi", "positive price-index level"))
    for field, units in raw_specs:
        observations = [(iso, year, row[field]) for iso, rows in countries.items() for year, row in rows.items() if row[field] is not None]
        values = [float(item[2]) for item in observations]
        output[field] = {
            "units": units,
            "count": len(values),
            "first_three": observations[:3],
            "last_three": observations[-3:],
            "minimum": min(values), "maximum": max(values),
            "negative_count": sum(value < 0 for value in values),
            "zero_count": sum(value == 0 for value in values),
            "positive_count": sum(value > 0 for value in values),
        }
    for point in POINTS:
        for suffix, units in (("", "decimal nominal generic-proxy return"), ("_real", "decimal real generic-proxy return")):
            field = f"{point}{suffix}"
            observations = [(iso, year, row[field]) for iso, rows in panel.items() for year, row in rows.items()]
            values = [item[2] for item in observations]
            output[field] = {
                "units": units, "count": len(values), "first_three": observations[:3], "last_three": observations[-3:],
                "minimum": min(values), "maximum": max(values),
                "negative_count": sum(value < 0 for value in values), "zero_count": sum(value == 0 for value in values),
                "positive_count": sum(value > 0 for value in values),
            }
    return output


def validate_content_sanity(
    countries: dict[str, dict[int, dict[str, float | None]]],
    panel: dict[str, dict[int, dict[str, float]]],
    sanity: dict[str, Any],
) -> None:
    expected = {
        "eq_tr": (2263, -0.8841469287872314, 2639074816.0, 619, 2, 1642),
        "bond_tr": (2295, -0.3247416019439697, 0.8112969994544983, 375, 0, 1920),
        "bill_rate": (2351, -0.019999999552965164, 0.21273300051689148, 71, 0, 2280),
        "cpi": (2666, 1.1503618935597576e-11, 226.82521497378832, 0, 0, 2666),
    }
    for field, values in expected.items():
        observed = sanity[field]
        keys = ("count", "minimum", "maximum", "negative_count", "zero_count", "positive_count")
        for key, expected_value in zip(keys, values):
            actual = observed[key]
            if actual != expected_value:
                raise ValueError(f"content sanity differs: {field}.{key}")
    for iso, rows in panel.items():
        for year, row in rows.items():
            component_min = min(row["equity"], row["bond"], row["bill_rate_proxy"])
            component_max = max(row["equity"], row["bond"], row["bill_rate_proxy"])
            for point in POINTS:
                nominal = row[point]
                if nominal < component_min - 1e-12 or nominal > component_max + 1e-12:
                    raise ValueError(f"constructed nominal return leaves convex hull: {iso}-{year}-{point}")
                expected_real = (1 + nominal) / (1 + row["inflation"]) - 1
                if not math.isclose(row[f"{point}_real"], expected_real, rel_tol=0, abs_tol=1e-12):
                    raise ValueError(f"constructed real return differs: {iso}-{year}-{point}")
                if sanity[point]["count"] != sanity[f"{point}_real"]["count"]:
                    raise ValueError(f"constructed content count differs: {point}")


def calculate(body: bytes, bootstrap_replicates: int = 10_000) -> tuple[dict[str, Any], dict[str, Any]]:
    countries = load_jst(body)
    panel = build_panel(countries)
    sanity = content_sanity(countries, panel)
    validate_content_sanity(countries, panel, sanity)
    windows = {horizon: window_records(panel, horizon) for horizon in HORIZONS}
    full = full_history(panel)
    episodes = episode_results(panel)
    aggregate = {
        "schema_version": "1.0",
        "artifact": "d4_v6_seven_point_deep_history_aggregate",
        "disclaimers": DISCLAIMERS,
        "proxy_weights": {point: list(weights) for point, weights in POINTS.items()},
        "content_sanity": sanity,
        "coverage": {
            "countries": sorted(panel),
            "source_country_count": len(panel),
            "analytical_countries": sorted(country for country, rows in panel.items() if rows),
            "analytical_country_count": sum(bool(rows) for rows in panel.values()),
            "eligible_country_years": sum(len(rows) for rows in panel.values()),
            "seven_year_windows": len(windows[7]),
            "ten_year_windows": len(windows[10]),
        },
        "base_rates": {str(horizon): base_rates(windows[horizon], horizon, bootstrap_replicates) for horizon in HORIZONS},
        "correlation_state": {str(horizon): state_summaries(windows[horizon], horizon) for horizon in HORIZONS},
        "full_history": full["aggregate"],
        "episodes": episodes["aggregate"],
        "adjacent_regret_10y": {pair: {state: {key: value for key, value in result.items() if key != "rows"} for state, result in states.items()} for pair, states in regret(windows[10]).items()},
        "return_convention": "JST_NOMINAL_TOTAL_AND_JST_DERIVED_REAL_ONLY_BILL_RATE_IS_DECIMAL_PROXY",
    }
    private = {
        **aggregate,
        "window_records": {str(horizon): windows[horizon] for horizon in HORIZONS},
        "full_history_detail": full["detail"],
        "episode_detail": episodes["detail"],
        "adjacent_regret_10y_detail": regret(windows[10]),
    }
    return private, aggregate

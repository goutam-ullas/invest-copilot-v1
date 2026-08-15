"""Value-blind feasibility checks for a JST Netherlands-investor global panel."""

from __future__ import annotations

from collections import defaultdict
import math
from typing import Any, Iterable, Mapping


REQUIRED_FIELDS = ("iso", "country", "year", "xrusd", "cpi", "eq_tr", "bond_tr", "bill_rate")
ASSET_FIELDS = ("eq_tr", "bond_tr", "bill_rate")
ANCHORS = {("USA", 1970): 1.0, ("JPN", 1970): 380.0, ("GBR", 1970): 0.4177632954913997, ("NLD", 1970): 3.596999999}
THRESHOLDS = (5, 8, 10, 12, 14, 16)


class D4GFeasibilityError(ValueError):
    pass


def _finite(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(float(value))


def _valid_positive(value: Any) -> bool:
    return _finite(value) and float(value) > 0


def _valid_assets(row: Mapping[str, Any]) -> bool:
    return all(_finite(row[field]) for field in ASSET_FIELDS)


def _longest_run(years: Iterable[int]) -> dict[str, Any]:
    ordered = sorted(set(years))
    best: list[int] = []
    current: list[int] = []
    for year in ordered:
        if not current or year == current[-1] + 1:
            current.append(year)
        else:
            if len(current) > len(best):
                best = current
            current = [year]
    if len(current) > len(best):
        best = current
    return {"first_year": best[0] if best else None, "last_year": best[-1] if best else None, "year_count": len(best)}


def _field_summary(rows: list[dict[str, Any]], field: str) -> dict[str, Any]:
    observed = [(row["iso"], row["year"], float(row[field])) for row in rows if _finite(row[field])]
    values = [value for _, _, value in observed]
    return {
        "count": len(values),
        "missing_count": len(rows) - len(values),
        "minimum": min(values) if values else None,
        "maximum": max(values) if values else None,
        "negative_count": sum(value < 0 for value in values),
        "zero_count": sum(value == 0 for value in values),
        "positive_count": sum(value > 0 for value in values),
        "first_three": observed[:3],
        "last_three": observed[-3:],
    }


def assess(raw_rows: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    rows: list[dict[str, Any]] = []
    seen: set[tuple[str, int]] = set()
    for raw in raw_rows:
        if tuple(raw.keys()) != REQUIRED_FIELDS:
            raise D4GFeasibilityError("source fields differ")
        iso = raw["iso"]
        year_value = raw["year"]
        if not isinstance(iso, str) or not iso or not _finite(year_value) or float(year_value) != int(year_value):
            raise D4GFeasibilityError("country or year invalid")
        year = int(year_value)
        key = (iso, year)
        if key in seen:
            raise D4GFeasibilityError("duplicate country-year")
        seen.add(key)
        row = {field: raw[field] for field in REQUIRED_FIELDS}
        row["year"] = year
        if _finite(row["xrusd"]) and not _valid_positive(row["xrusd"]):
            raise D4GFeasibilityError("nonpositive exchange rate")
        if _finite(row["cpi"]) and not _valid_positive(row["cpi"]):
            raise D4GFeasibilityError("nonpositive CPI")
        rows.append(row)
    rows.sort(key=lambda row: (row["iso"], row["year"]))
    if not rows:
        raise D4GFeasibilityError("source empty")

    lookup = {(row["iso"], row["year"]): row for row in rows}
    countries = sorted({row["iso"] for row in rows})
    years = sorted({row["year"] for row in rows})
    if "NLD" not in countries:
        raise D4GFeasibilityError("Netherlands numeraire absent")

    anchor_values = {}
    anchors_pass = True
    for key, expected in ANCHORS.items():
        row = lookup.get(key)
        actual = None if row is None or not _finite(row["xrusd"]) else float(row["xrusd"])
        passed = actual is not None and actual == expected
        anchors_pass &= passed
        anchor_values[f"{key[0]}_{key[1]}"] = {"actual": actual, "expected": expected, "exact_match": passed}

    nld = {year: lookup[("NLD", year)] for year in years if ("NLD", year) in lookup}

    def base_valid(iso: str, year: int) -> bool:
        row = lookup.get((iso, year))
        return row is not None and _valid_positive(row["xrusd"]) and _valid_assets(row)

    def nld_valid(year: int) -> bool:
        row = nld.get(year)
        return row is not None and _valid_positive(row["xrusd"]) and _valid_positive(row["cpi"])

    def construction_ready(iso: str, year: int) -> bool:
        return base_valid(iso, year) and (iso, year - 1) in lookup and _valid_positive(lookup[(iso, year - 1)]["xrusd"]) and nld_valid(year) and nld_valid(year - 1)

    ready_by_year: dict[int, list[str]] = {}
    selected_by_year: dict[int, list[str]] = {}
    missing_events: list[dict[str, Any]] = []
    for year in years[1:]:
        ready_by_year[year] = [iso for iso in countries if construction_ready(iso, year)]
        selected = [iso for iso in countries if base_valid(iso, year - 1)]
        selected_by_year[year] = selected
        for iso in selected:
            missing_fields = []
            current = lookup.get((iso, year))
            if current is None:
                missing_fields.append("row")
            else:
                if not _valid_positive(current["xrusd"]):
                    missing_fields.append("xrusd")
                missing_fields.extend(field for field in ASSET_FIELDS if not _finite(current[field]))
            if not nld_valid(year):
                missing_fields.append("NLD_xrusd_or_cpi")
            if not nld_valid(year - 1):
                missing_fields.append("NLD_prior_xrusd_or_cpi")
            if missing_fields:
                missing_events.append({"iso": iso, "year": year, "missing_fields": sorted(set(missing_fields))})

    country_coverage = {}
    for iso in countries:
        country_rows = [row for row in rows if row["iso"] == iso]
        source_years = [row["year"] for row in country_rows]
        ready_years = [year for year in years[1:] if iso in ready_by_year[year]]
        internal_gaps = []
        if ready_years:
            internal_gaps = [year for year in range(min(ready_years), max(ready_years) + 1) if year not in ready_years]
        country_coverage[iso] = {
            "first_source_year": min(source_years),
            "last_source_year": max(source_years),
            "valid_xrusd_years": sum(_valid_positive(row["xrusd"]) for row in country_rows),
            "complete_asset_years": sum(_valid_assets(row) for row in country_rows),
            "construction_ready_years": len(ready_years),
            "first_construction_ready_year": ready_years[0] if ready_years else None,
            "last_construction_ready_year": ready_years[-1] if ready_years else None,
            "internal_construction_gap_years": internal_gaps,
        }

    counts = {year: len(isos) for year, isos in ready_by_year.items()}
    threshold_coverage = {}
    for threshold in THRESHOLDS:
        qualifying = [year for year, count in counts.items() if count >= threshold]
        threshold_coverage[str(threshold)] = {
            "qualifying_year_count": len(qualifying),
            "first_year": qualifying[0] if qualifying else None,
            "last_year": qualifying[-1] if qualifying else None,
            "longest_consecutive_run": _longest_run(qualifying),
        }

    event_years = {event["year"] for event in missing_events}
    clean_years = [year for year in years[1:] if len(selected_by_year[year]) >= 8 and year not in event_years]
    clean_segment = _longest_run(clean_years)
    nld_transition_years = [year for year in years[1:] if nld_valid(year) and nld_valid(year - 1)]
    nld_continuous = len(nld_transition_years) == years[-1] - years[0]
    availability_run = threshold_coverage["8"]["longest_consecutive_run"]["year_count"]

    if not anchors_pass or not nld_continuous or availability_run < 100 or clean_segment["year_count"] < 50:
        conclusion = "NOT_FEASIBLE"
    elif missing_events:
        conclusion = "FEASIBLE_WITH_BOUNDED_PERIOD_AND_ATTRITION_SENSITIVITY"
    else:
        conclusion = "FEASIBLE"

    return {
        "schema_version": "1.0",
        "artifact": "d4g_stage0_global_composite_feasibility",
        "status": conclusion,
        "source_coverage": {"row_count": len(rows), "country_count": len(countries), "countries": countries, "first_year": years[0], "last_year": years[-1]},
        "exchange_rate_semantics": {
            "candidate_interpretation": "local_currency_units_per_US_dollar",
            "evidence_grade": "ANCHOR_SUPPORTED_NOT_RETAINED_DICTIONARY_PROVEN",
            "anchors_pass": anchors_pass,
            "anchors": anchor_values,
            "nld_numeraire_transition_count": len(nld_transition_years),
            "nld_numeraire_continuous": nld_continuous,
        },
        "content_sanity": {field: _field_summary(rows, field) for field in ("xrusd", "cpi", *ASSET_FIELDS)},
        "country_coverage": country_coverage,
        "cross_section": {
            "construction_ready_count_by_year": counts,
            "minimum": min(counts.values()),
            "maximum": max(counts.values()),
            "threshold_coverage": threshold_coverage,
        },
        "lagged_investability": {
            "selected_then_missing_event_count": len(missing_events),
            "selected_then_missing_events": missing_events,
            "longest_clean_minimum_8_country_segment": clean_segment,
            "full_history_investor_simulation_available_without_missing_return_rule": not missing_events,
        },
        "successor_requirements": [
            "keep availability-conditioned and lagged-investable panels separate",
            "bind external xrusd dictionary or preserve anchor-supported semantic limitation",
            "freeze missing-market adverse sensitivities before outcome construction",
            "do not describe contemporaneous availability as investable membership",
        ],
        "authority": {"outcome_construction": False, "selection": False, "allocation": False, "deployment": False, "orders": False, "trades": False},
    }


__all__ = ("ANCHORS", "D4GFeasibilityError", "REQUIRED_FIELDS", "assess")

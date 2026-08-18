"""Pure label-free PIT macro feature construction for transition research."""

from __future__ import annotations

import calendar
import hashlib
import json
import math
from datetime import date, timedelta
from typing import Any, Iterable, Mapping


SERIES = ("INDPRO", "CPIAUCSL", "DGS10", "T10YIE")
ADMITTED_FEATURES = (
    "growth_12m", "growth_acceleration", "inflation_12m",
    "inflation_acceleration",
)
DIAGNOSTICS = ("real_yield",)
FEATURES = ADMITTED_FEATURES + DIAGNOSTICS


def canonical_hash(payload: Any) -> str:
    encoded = json.dumps(payload, allow_nan=False, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("ascii")).hexdigest()


def fifth_weekday_after_month(month: str) -> date:
    year, number = (int(part) for part in month.split("-"))
    day = date(year, number, calendar.monthrange(year, number)[1]) + timedelta(days=1)
    seen = 0
    while True:
        if day.weekday() < 5:
            seen += 1
            if seen == 5:
                return day
        day += timedelta(days=1)


def parse_intervals(rows: Iterable[Mapping[str, Any]], series_id: str) -> list[tuple[date, date, date, float | None]]:
    if series_id not in SERIES:
        raise ValueError("unexpected series")
    parsed = []
    for row in rows:
        if set(row) != {"observation_date", "realtime_start", "realtime_end", "value"}:
            raise ValueError("unexpected ALFRED interval fields")
        observed = date.fromisoformat(str(row["observation_date"]))
        start = date.fromisoformat(str(row["realtime_start"]))
        end = date.fromisoformat(str(row["realtime_end"]))
        if end < start:
            raise ValueError("invalid publication interval")
        raw = row["value"]
        value = None if raw == "." else float(raw)
        if value is not None and not math.isfinite(value):
            raise ValueError("non-finite economic value")
        parsed.append((observed, start, end, value))
    return parsed


def values_known_at(intervals: Iterable[tuple[date, date, date, float | None]], cutoff: date) -> dict[date, float]:
    selected: dict[date, float] = {}
    seen: set[date] = set()
    for observed, start, end, value in intervals:
        if observed > cutoff or not (start < cutoff <= end):
            continue
        if observed in seen:
            raise ValueError("ambiguous ALFRED interval at cutoff")
        seen.add(observed)
        if value is not None:
            selected[observed] = value
    return selected


def _monthly(values: Mapping[date, float]) -> dict[tuple[int, int], tuple[date, float]]:
    result: dict[tuple[int, int], tuple[date, float]] = {}
    for observed, value in values.items():
        key = (observed.year, observed.month)
        if key not in result or observed > result[key][0]:
            result[key] = (observed, value)
    return result


def _shift(key: tuple[int, int], months: int) -> tuple[int, int]:
    absolute = key[0] * 12 + key[1] - 1 + months
    return absolute // 12, absolute % 12 + 1


def _month_distance(origin_month: str, key: tuple[int, int]) -> int:
    year, month = (int(part) for part in origin_month.split("-"))
    return year * 12 + month - (key[0] * 12 + key[1])


def _latest_complete(monthly: Mapping[tuple[int, int], tuple[date, float]], offsets: tuple[int, ...]) -> tuple[tuple[int, int], list[float]] | None:
    for key in sorted(monthly, reverse=True):
        keys = tuple(_shift(key, offset) for offset in offsets)
        if all(item in monthly for item in keys):
            values = [monthly[item][1] for item in keys]
            if all(value > 0 for value in values):
                return key, values
    return None


def construct_macro_features(
    intervals_by_series: Mapping[str, Iterable[tuple[date, date, date, float | None]]],
    *, origin_month: str,
) -> dict[str, Any]:
    if set(intervals_by_series) != set(SERIES):
        raise ValueError("macro source set differs from freeze")
    cutoff = fifth_weekday_after_month(origin_month)
    known = {series: values_known_at(intervals_by_series[series], cutoff) for series in SERIES}
    origin_key = tuple(int(part) for part in origin_month.split("-"))
    growth = {key: value for key, value in _monthly(known["INDPRO"]).items() if key <= origin_key}
    inflation = {key: value for key, value in _monthly(known["CPIAUCSL"]).items() if key <= origin_key}
    growth_base = _latest_complete(growth, (0, -12))
    growth_accel = _latest_complete(growth, (0, -3, -6))
    inflation_base = _latest_complete(inflation, (0, -12))
    inflation_accel = _latest_complete(inflation, (0, -12, -6, -18))
    output: dict[str, float | None] = {feature: None for feature in FEATURES}
    source_months: dict[str, str | None] = {feature: None for feature in FEATURES}

    def fresh(item: tuple[tuple[int, int], list[float]] | None) -> bool:
        return item is not None and 0 <= _month_distance(origin_month, item[0]) <= 3

    if fresh(growth_base):
        key, values = growth_base  # type: ignore[misc]
        output["growth_12m"] = math.log(values[0] / values[1])
        source_months["growth_12m"] = f"{key[0]:04d}-{key[1]:02d}"
    if fresh(growth_accel):
        key, values = growth_accel  # type: ignore[misc]
        output["growth_acceleration"] = math.log(values[0] / values[1]) - math.log(values[1] / values[2])
        source_months["growth_acceleration"] = f"{key[0]:04d}-{key[1]:02d}"
    if fresh(inflation_base):
        key, values = inflation_base  # type: ignore[misc]
        output["inflation_12m"] = values[0] / values[1] - 1.0
        source_months["inflation_12m"] = f"{key[0]:04d}-{key[1]:02d}"
    if fresh(inflation_accel):
        key, values = inflation_accel  # type: ignore[misc]
        output["inflation_acceleration"] = (values[0] / values[1] - 1.0) - (values[2] / values[3] - 1.0)
        source_months["inflation_acceleration"] = f"{key[0]:04d}-{key[1]:02d}"

    common = sorted(set(known["DGS10"]) & set(known["T10YIE"]), reverse=True)
    if common and 0 <= (cutoff - common[0]).days <= 10:
        observed = common[0]
        output["real_yield"] = (known["DGS10"][observed] - known["T10YIE"][observed]) / 100.0
        source_months["real_yield"] = observed.isoformat()
    return {
        "origin_month": origin_month,
        "information_cutoff": f"{cutoff.isoformat()}T21:00:00Z",
        "features": output,
        "source_periods": source_months,
        "complete": all(output[name] is not None for name in ADMITTED_FEATURES),
        "real_yield_diagnostic_available": output["real_yield"] is not None,
    }


def validate_label_free_panel(payload: Mapping[str, Any]) -> None:
    forbidden = {"label", "outcome", "state", "transition", "forecast", "probability", "portfolio_return"}
    def inspect(value: Any) -> None:
        if isinstance(value, Mapping):
            if forbidden & set(value):
                raise ValueError("prohibited result field")
            for child in value.values():
                inspect(child)
        elif isinstance(value, list):
            for child in value:
                inspect(child)
    inspect(payload.get("rows", []))
    authority = payload.get("authority")
    exact = {"labels", "outcomes", "model_fit", "selection", "allocation", "deployment", "orders", "trades"}
    if not isinstance(authority, Mapping) or set(authority) != exact or any(value is not False for value in authority.values()):
        raise ValueError("authority must remain closed")

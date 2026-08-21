"""Pure coverage and content-sanity helpers for Program A UK raw sources."""

from __future__ import annotations

from datetime import date
from math import isfinite
import math
from typing import Iterable


def month_index(value: date) -> int:
    return value.year * 12 + value.month - 1


def parse_ons_month(value: str) -> date:
    parts = value.strip().upper().split()
    if len(parts) != 2 or len(parts[0]) != 4:
        raise ValueError(f"not an ONS monthly period: {value!r}")
    months = {
        "JAN": 1,
        "FEB": 2,
        "MAR": 3,
        "APR": 4,
        "MAY": 5,
        "JUN": 6,
        "JUL": 7,
        "AUG": 8,
        "SEP": 9,
        "OCT": 10,
        "NOV": 11,
        "DEC": 12,
    }
    try:
        return date(int(parts[0]), months[parts[1]], 1)
    except (KeyError, ValueError) as exc:
        raise ValueError(f"not an ONS monthly period: {value!r}") from exc


def nonoverlapping_quarter_origins(
    dates: Iterable[date], *, warmup_quarters: int = 0
) -> list[date]:
    if warmup_quarters < 0:
        raise ValueError("warmup_quarters must be non-negative")
    unique = sorted(set(dates))
    if not unique:
        return []
    available = {month_index(value): value for value in unique}
    first = min(available)
    last = max(available)
    origins = [
        available[index]
        for index in range(first, last - 2, 3)
        if index in available and index + 3 in available
    ]
    return origins[warmup_quarters:]


def numeric_sanity(
    observations: Iterable[tuple[date, float]], *, unit: str
) -> dict[str, object]:
    rows = sorted((when, float(value)) for when, value in observations)
    if not rows:
        raise ValueError("content-sanity series is empty")
    if any(not isfinite(value) for _, value in rows):
        raise ValueError("content-sanity series contains non-finite values")
    values = [value for _, value in rows]

    def render(row: tuple[date, float]) -> list[object]:
        return [row[0].isoformat(), row[1]]

    return {
        "observations": len(rows),
        "first": [render(row) for row in rows[:3]],
        "last": [render(row) for row in rows[-3:]],
        "minimum": min(values),
        "maximum": max(values),
        "negative": sum(value < 0 for value in values),
        "zero": sum(value == 0 for value in values),
        "positive": sum(value > 0 for value in values),
        "unit": unit,
    }


def return_sanity(
    observations: Iterable[tuple[date, float]], *, unit: str
) -> dict[str, object]:
    rows = sorted((when, float(value)) for when, value in observations)
    if not rows or any(not isfinite(value) or value <= -1.0 for _, value in rows):
        raise ValueError("return-sanity series is empty or contains invalid returns")
    ordered = sorted(rows, key=lambda row: row[1])

    def render(row: tuple[date, float]) -> list[object]:
        return [row[0].isoformat(), row[1]]

    def percentile(probability: float) -> float:
        index = min(len(ordered) - 1, max(0, math.ceil(probability * len(ordered)) - 1))
        return ordered[index][1]

    return {
        "observations": len(rows),
        "first": [render(row) for row in rows[:3]],
        "last": [render(row) for row in rows[-3:]],
        "minimum": render(ordered[0]),
        "maximum": render(ordered[-1]),
        "p01": percentile(0.01),
        "p99": percentile(0.99),
        "negative": sum(value < 0 for _, value in rows),
        "zero": sum(value == 0 for _, value in rows),
        "positive": sum(value > 0 for _, value in rows),
        "unit": unit,
    }


def validate_header_cells(
    cells: dict[tuple[int, int], object], expected: dict[tuple[int, int], str]
) -> None:
    for location, label in expected.items():
        if str(cells.get(location)) != label:
            raise ValueError(f"unexpected source header at {location}: {cells.get(location)!r}")


def reconstruct_total_return_index(
    observations: Iterable[tuple[date, float, float]], *, base: float = 100.0
) -> list[tuple[date, float]]:
    rows = sorted((when, float(price), float(adjustment)) for when, price, adjustment in observations)
    if len(rows) < 2 or not isfinite(base) or base <= 0:
        raise ValueError("return-index reconstruction is undersized or has invalid base")
    output = [(rows[0][0], float(base))]
    previous_date, previous_price, previous_adjustment = rows[0]
    for when, price, adjustment in rows[1:]:
        if month_index(when) != month_index(previous_date) + 1:
            raise ValueError("return-index reconstruction requires consecutive months")
        if min(previous_price, price) <= 0 or not all(
            isfinite(value) for value in (previous_price, price, adjustment)
        ):
            raise ValueError("return-index reconstruction contains invalid values")
        income = (
            adjustment - previous_adjustment
            if when.year == previous_date.year
            else adjustment
        )
        ex_dividend_price = previous_price - income
        if ex_dividend_price <= 0:
            raise ValueError("return-index reconstruction produced invalid ex-dividend price")
        gross_return = price / ex_dividend_price
        if gross_return <= 0 or not isfinite(gross_return):
            raise ValueError("return-index reconstruction produced invalid gross return")
        output.append((when, output[-1][1] * gross_return))
        previous_date, previous_price, previous_adjustment = when, price, adjustment
    return output


def splice_published_index(
    reconstructed: dict[int, float], published: dict[int, float]
) -> dict[int, float]:
    common = sorted(set(reconstructed) & set(published))
    if not common:
        raise ValueError("published index has no overlap with reconstruction")
    first = common[0]
    scale = reconstructed[first] / published[first]
    output = dict(reconstructed)
    for key, value in published.items():
        if key >= first:
            if value <= 0 or not isfinite(value):
                raise ValueError("published index contains invalid values")
            output[key] = value * scale
    return output


__all__ = (
    "month_index",
    "nonoverlapping_quarter_origins",
    "numeric_sanity",
    "parse_ons_month",
    "reconstruct_total_return_index",
    "return_sanity",
    "splice_published_index",
    "validate_header_cells",
)

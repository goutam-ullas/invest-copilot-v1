"""Pure ALFRED interval reconstruction helpers for F8.3."""

from __future__ import annotations

from calendar import monthrange
from datetime import date
import math
from typing import Iterable, Mapping


def add_months(value: date, months: int) -> date:
    index = value.year * 12 + value.month - 1 + months
    year, month_index = divmod(index, 12)
    month = month_index + 1
    return date(year, month, min(value.day, monthrange(year, month)[1]))


def value_as_of(
    rows_by_observation: Mapping[date, list[Mapping[str, object]]],
    observation_date: date,
    cutoff: date,
) -> float | None:
    """Select the unique ALFRED vintage interval containing the cutoff."""
    matches = []
    for row in rows_by_observation.get(observation_date, []):
        start = date.fromisoformat(str(row["realtime_start"]))
        end = date.fromisoformat(str(row["realtime_end"]))
        if start <= cutoff <= end:
            try:
                value = float(row["value"])
            except (TypeError, ValueError):
                continue
            if math.isfinite(value):
                matches.append(value)
    if len(matches) > 1:
        raise ValueError("multiple ALFRED intervals contain cutoff")
    return matches[0] if matches else None


def latest_growth_as_of(
    rows_by_observation: Mapping[date, list[Mapping[str, object]]],
    cutoff: date,
    *,
    lag_months: int = 12,
) -> tuple[date, float] | None:
    """Return the latest available exact-lag growth rate at a cutoff."""
    for observation_date in sorted(rows_by_observation, reverse=True):
        if observation_date > cutoff:
            continue
        current = value_as_of(rows_by_observation, observation_date, cutoff)
        prior = value_as_of(
            rows_by_observation, add_months(observation_date, -lag_months), cutoff
        )
        if current is None or prior is None or prior <= 0:
            continue
        return observation_date, current / prior - 1
    return None


def inflation_acceleration_as_of(
    rows_by_observation: Mapping[date, list[Mapping[str, object]]],
    cutoff: date,
) -> tuple[date, float, float] | None:
    """Return latest 12-month inflation and its change from twelve months earlier."""
    for observation_date in sorted(rows_by_observation, reverse=True):
        if observation_date > cutoff:
            continue
        current = value_as_of(rows_by_observation, observation_date, cutoff)
        lag_12 = value_as_of(rows_by_observation, add_months(observation_date, -12), cutoff)
        lag_24 = value_as_of(rows_by_observation, add_months(observation_date, -24), cutoff)
        if current is None or lag_12 is None or lag_24 is None or lag_12 <= 0 or lag_24 <= 0:
            continue
        inflation = current / lag_12 - 1
        prior_inflation = lag_12 / lag_24 - 1
        return observation_date, inflation, inflation - prior_inflation
    return None


def index_vintages(rows: Iterable[Mapping[str, object]]) -> dict[date, list[Mapping[str, object]]]:
    indexed: dict[date, list[Mapping[str, object]]] = {}
    for row in rows:
        observation_date = date.fromisoformat(str(row["observation_date"]))
        indexed.setdefault(observation_date, []).append(row)
    return indexed


__all__ = (
    "add_months", "index_vintages", "inflation_acceleration_as_of",
    "latest_growth_as_of", "value_as_of",
)

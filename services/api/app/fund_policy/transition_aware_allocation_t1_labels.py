"""Pure T1 state-label and persistent-transition census logic."""

from __future__ import annotations

import calendar
import math
from collections import Counter
from datetime import date
from typing import Any, Iterable, Mapping

from app.fund_policy.transition_aware_allocation_t1_macro import values_known_at


STATE_ORDER = (
    "growth_rising__inflation_falling",
    "growth_rising__inflation_rising",
    "growth_falling__inflation_rising",
    "growth_falling__inflation_falling",
)


def shift_month(month: str, offset: int) -> str:
    year, number = (int(part) for part in month.split("-"))
    absolute = year * 12 + number - 1 + offset
    return f"{absolute // 12:04d}-{absolute % 12 + 1:02d}"


def month_end(month: str, offset: int = 0) -> date:
    shifted = shift_month(month, offset)
    year, number = (int(part) for part in shifted.split("-"))
    return date(year, number, calendar.monthrange(year, number)[1])


def _monthly(values: Mapping[date, float]) -> dict[str, float]:
    result: dict[str, tuple[date, float]] = {}
    for observed, value in values.items():
        key = observed.strftime("%Y-%m")
        if key not in result or observed > result[key][0]:
            result[key] = (observed, value)
    return {key: item[1] for key, item in result.items()}


def resolve_state(
    indpro_intervals: Iterable[tuple[date, date, date, float | None]],
    cpi_intervals: Iterable[tuple[date, date, date, float | None]],
    *,
    state_month: str,
) -> dict[str, Any]:
    cutoff = month_end(state_month, 3)
    growth = _monthly(values_known_at(indpro_intervals, cutoff))
    inflation = _monthly(values_known_at(cpi_intervals, cutoff))
    growth_months = [state_month, shift_month(state_month, -6)]
    inflation_months = [state_month, shift_month(state_month, -12), shift_month(state_month, -6), shift_month(state_month, -18)]
    if not all(month in growth for month in growth_months):
        return {"resolved": False, "reason": "missing_growth_label_input", "state_month": state_month, "cutoff": cutoff.isoformat()}
    if not all(month in inflation for month in inflation_months):
        return {"resolved": False, "reason": "missing_inflation_label_input", "state_month": state_month, "cutoff": cutoff.isoformat()}
    g0, g6 = (growth[month] for month in growth_months)
    c0, c12, c6, c18 = (inflation[month] for month in inflation_months)
    if min(g0, g6, c0, c12, c6, c18) <= 0:
        return {"resolved": False, "reason": "nonpositive_label_input", "state_month": state_month, "cutoff": cutoff.isoformat()}
    growth_measure = 2.0 * math.log(g0 / g6)
    inflation_measure = (c0 / c12 - 1.0) - (c6 / c18 - 1.0)
    growth_rising = growth_measure > 0.0
    inflation_rising = inflation_measure > 0.0
    if growth_rising and not inflation_rising:
        state = STATE_ORDER[0]
    elif growth_rising and inflation_rising:
        state = STATE_ORDER[1]
    elif not growth_rising and inflation_rising:
        state = STATE_ORDER[2]
    else:
        state = STATE_ORDER[3]
    return {
        "resolved": True, "reason": None, "state_month": state_month,
        "cutoff": cutoff.isoformat(), "state": state,
        "growth_measure": growth_measure, "inflation_measure": inflation_measure,
    }


def resolve_states_for_snapshot(
    indpro_intervals: Iterable[tuple[date, date, date, float | None]],
    cpi_intervals: Iterable[tuple[date, date, date, float | None]],
    *, state_months: Iterable[str], snapshot: date,
) -> list[dict[str, Any]]:
    rows = []
    for state_month in state_months:
        cutoff = month_end(state_month, 3)
        if cutoff > snapshot:
            rows.append({
                "resolved": False, "reason": "state_resolution_cutoff_not_elapsed",
                "state_month": state_month, "cutoff": cutoff.isoformat(),
            })
        else:
            rows.append(resolve_state(indpro_intervals, cpi_intervals, state_month=state_month))
    return rows


def classify_origin(origin_month: str, labels: Mapping[str, str]) -> dict[str, Any]:
    required = [shift_month(origin_month, offset) for offset in range(9)]
    missing = [month for month in required if month not in labels]
    if missing:
        return {"resolved": False, "reason": "missing_state_labels", "missing_months": missing, "origin_month": origin_month}
    origin_state = labels[origin_month]
    for start in range(1, 7):
        months = [shift_month(origin_month, start + offset) for offset in range(3)]
        candidate = labels[months[0]]
        if candidate != origin_state and all(labels[month] == candidate for month in months):
            return {
                "resolved": True, "origin_month": origin_month,
                "origin_state": origin_state, "transition": True,
                "transition_start_offset": start, "successor_state": candidate,
            }
    return {
        "resolved": True, "origin_month": origin_month,
        "origin_state": origin_state, "transition": False,
        "transition_start_offset": None, "successor_state": None,
    }


def aggregate_census(origins: Iterable[Mapping[str, Any]], *, current_state_resolved_count: int) -> dict[str, Any]:
    rows = list(origins)
    resolved = [row for row in rows if row["resolved"]]
    transitions = [row for row in resolved if row["transition"]]
    origin_counts = Counter(row["origin_state"] for row in resolved)
    transition_origin_counts = Counter(row["origin_state"] for row in transitions)
    destination_counts = Counter(row["successor_state"] for row in transitions)
    return {
        "candidate_origin_count": len(rows),
        "current_state_resolved_origin_count": current_state_resolved_count,
        "transition_resolved_origin_count": len(resolved),
        "transition_unresolved_origin_count": len(rows) - len(resolved),
        "transition_count": len(transitions),
        "no_transition_count": len(resolved) - len(transitions),
        "resolved_origins_by_state": {state: origin_counts[state] for state in STATE_ORDER},
        "transitions_by_origin_state": {state: transition_origin_counts[state] for state in STATE_ORDER},
        "transitions_by_destination_state": {state: destination_counts[state] for state in STATE_ORDER},
        "gates": {
            "minimum_120_resolved_current_state_origins": current_state_resolved_count >= 120,
            "minimum_60_successor_rows": len(transitions) >= 60,
            "minimum_8_successors_from_each_origin_state": all(transition_origin_counts[state] >= 8 for state in STATE_ORDER),
            "minimum_8_successors_to_each_destination_state": all(destination_counts[state] >= 8 for state in STATE_ORDER),
        },
    }

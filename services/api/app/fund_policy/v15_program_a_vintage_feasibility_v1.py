"""Pure feasibility checks for the frozen V15 Program A historical origins."""

from __future__ import annotations

from datetime import date
from math import comb
from typing import Mapping, Sequence


def joint_exact_history_start(first_dates: Mapping[str, str]) -> date:
    if not first_dates:
        raise ValueError("at least one sleeve history is required")
    parsed = [date.fromisoformat(value) for value in first_dates.values()]
    return max(parsed)


def origin_outcome_eligibility(
    origins: Sequence[int], first_dates: Mapping[str, str]
) -> list[dict[str, object]]:
    if len(set(origins)) != len(origins) or any(year < 1900 for year in origins):
        raise ValueError("origins must be unique plausible years")
    joint_start = joint_exact_history_start(first_dates)
    return [
        {
            "origin": year,
            "origin_date": f"{year}-01-01",
            "joint_exact_history_start": joint_start.isoformat(),
            "exact_successor_outcomes_available_at_origin": date(year, 1, 1) >= joint_start,
        }
        for year in origins
    ]


def two_sided_sign_test_minimum_p(independent_origins: int) -> float:
    if independent_origins < 1:
        raise ValueError("independent origin count must be positive")
    return min(1.0, 2.0 * comb(independent_origins, 0) / (2**independent_origins))


def assess_frozen_gate(
    origins: Sequence[int], first_dates: Mapping[str, str], *, alpha: float = 0.05
) -> dict[str, object]:
    if not 0 < alpha < 1:
        raise ValueError("alpha must be between zero and one")
    eligibility = origin_outcome_eligibility(origins, first_dates)
    unavailable = [row["origin"] for row in eligibility if not row["exact_successor_outcomes_available_at_origin"]]
    minimum_p = two_sided_sign_test_minimum_p(len(origins))
    return {
        "origins": eligibility,
        "joint_exact_history_start": joint_exact_history_start(first_dates).isoformat(),
        "origins_without_exact_successor_outcomes": unavailable,
        "all_frozen_origins_exactly_scoreable": not unavailable,
        "independent_origin_upper_bound": len(origins),
        "two_sided_sign_test_minimum_attainable_p": minimum_p,
        "nonparametric_five_percent_rejection_attainable": minimum_p <= alpha,
        "frozen_full_gate_feasible": not unavailable,
    }


__all__ = (
    "assess_frozen_gate",
    "joint_exact_history_start",
    "origin_outcome_eligibility",
    "two_sided_sign_test_minimum_p",
)

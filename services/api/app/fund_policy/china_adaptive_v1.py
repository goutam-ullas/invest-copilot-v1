"""Value-blind allocation kernel for the bounded China adaptive test."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
import math
from typing import Any, Iterable, Mapping, Sequence


DOSES = (0.0, 0.025, 0.05)
RISK_STATES = ("NORMAL", "ADVERSE", "SEVERE")


@dataclass(frozen=True)
class ValuationObservation:
    observation_date: date
    available_at: date
    earnings_yield: float


def _date(value: Any, label: str) -> date:
    if isinstance(value, date):
        return value
    if not isinstance(value, str):
        raise ValueError(f"{label} must be an ISO date")
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"{label} must be an ISO date") from exc


def _finite(value: Any, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{label} must be numeric")
    result = float(value)
    if not math.isfinite(result):
        raise ValueError(f"{label} must be finite")
    return result


def parse_valuation_observations(rows: Iterable[Mapping[str, Any]]) -> tuple[ValuationObservation, ...]:
    observations = []
    seen = set()
    prior_observation_date = None
    for row in rows:
        observation_date = _date(row.get("observation_date"), "observation_date")
        available_at = _date(row.get("available_at"), "available_at")
        earnings_yield = _finite(row.get("earnings_yield"), "earnings_yield")
        if not 0 < earnings_yield < 1:
            raise ValueError("earnings_yield must be a positive decimal below one")
        if available_at < observation_date:
            raise ValueError("available_at precedes observation_date")
        if observation_date in seen:
            raise ValueError("duplicate observation_date")
        if prior_observation_date is not None and observation_date <= prior_observation_date:
            raise ValueError("valuation observations must be strictly ordered")
        seen.add(observation_date)
        prior_observation_date = observation_date
        observations.append(ValuationObservation(observation_date, available_at, earnings_yield))
    if not observations:
        raise ValueError("valuation observations are empty")
    return tuple(observations)


def allocation_at(
    decision_date: str | date,
    observations: Sequence[ValuationObservation],
    risk_state: str,
    *,
    minimum_prior_observations: int = 60,
) -> dict[str, Any]:
    """Return a frozen China dose using information available at decision time."""
    decision = _date(decision_date, "decision_date")
    if risk_state not in RISK_STATES:
        raise ValueError("risk_state is invalid")
    if minimum_prior_observations < 12:
        raise ValueError("minimum_prior_observations must be at least 12")
    known = [item for item in observations if item.available_at <= decision]
    if not known:
        return {"decision_date": decision.isoformat(), "dose": None, "status": "INSUFFICIENT_HISTORY"}
    current = known[-1]
    prior = [item.earnings_yield for item in known[:-1]]
    if len(prior) < minimum_prior_observations:
        return {
            "decision_date": decision.isoformat(),
            "dose": None,
            "status": "INSUFFICIENT_HISTORY",
            "known_prior_observations": len(prior),
        }
    percentile = sum(value <= current.earnings_yield for value in prior) / len(prior)
    if percentile <= 1 / 3:
        dose = 0.0
    elif percentile <= 2 / 3:
        dose = 0.025
    else:
        dose = 0.05
    if risk_state == "ADVERSE":
        dose = min(dose, 0.025)
    elif risk_state == "SEVERE":
        dose = 0.0
    return {
        "decision_date": decision.isoformat(),
        "valuation_observation_date": current.observation_date.isoformat(),
        "valuation_available_at": current.available_at.isoformat(),
        "earnings_yield": current.earnings_yield,
        "expanding_percentile_vs_prior": percentile,
        "risk_state": risk_state,
        "dose": dose,
        "status": "ELIGIBLE_RESEARCH_DECISION",
    }


def quarterly_decisions(
    decision_dates: Sequence[str],
    observations: Sequence[ValuationObservation],
    risk_states: Mapping[str, str],
    *,
    minimum_prior_observations: int = 60,
) -> list[dict[str, Any]]:
    parsed = [_date(value, "decision_date") for value in decision_dates]
    if parsed != sorted(set(parsed)):
        raise ValueError("decision dates must be unique and strictly ordered")
    for earlier, later in zip(parsed, parsed[1:]):
        month_gap = (later.year - earlier.year) * 12 + later.month - earlier.month
        if month_gap != 3:
            raise ValueError("decision dates must be quarterly")
    return [
        allocation_at(
            decision,
            observations,
            risk_states.get(decision.isoformat(), ""),
            minimum_prior_observations=minimum_prior_observations,
        )
        for decision in parsed
    ]

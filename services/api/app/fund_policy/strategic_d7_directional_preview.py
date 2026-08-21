"""Pure calculations for a non-admitted D7 directional preview."""

from __future__ import annotations

from copy import deepcopy
import math
from statistics import median
from typing import Any, Mapping, Sequence

from app.fund_policy.execution_evidence_schedule import RetainedObservation
from app.fund_policy.strategic_d3_execution import _analyze_validated_observation


TIMING_ONLY_BLOCKERS = {
    "outside_preregistered_sampling_tolerance",
    "quote_outside_preregistered_sampling_tolerance",
    "depth_outside_preregistered_sampling_tolerance",
}


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def summary(values: Sequence[float]) -> dict[str, float]:
    """Return a compact finite min/median/max summary."""
    _require(bool(values), "preview summary requires observations")
    clean = sorted(float(value) for value in values)
    _require(all(math.isfinite(value) for value in clean), "preview values must be finite")
    return {"minimum": clean[0], "median": median(clean), "maximum": clean[-1]}


def return_summary(observations: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Describe a contiguous monthly gross-return series without implying admission."""
    _require(bool(observations), "gross return series is empty")
    months = [row.get("month") for row in observations]
    returns = [float(row.get("return")) for row in observations]
    _require(
        all(isinstance(month, str) and len(month) == 7 for month in months)
        and all(math.isfinite(value) and value > -1 for value in returns),
        "gross return series differs",
    )
    wealth = 1.0
    peak = 1.0
    maximum_drawdown = 0.0
    for value in returns:
        wealth *= 1 + value
        peak = max(peak, wealth)
        maximum_drawdown = min(maximum_drawdown, wealth / peak - 1)
    mean = sum(returns) / len(returns)
    variance = sum((value - mean) ** 2 for value in returns) / max(1, len(returns) - 1)
    years = len(returns) / 12
    return {
        "start_month": months[0],
        "end_month": months[-1],
        "monthly_observations": len(returns),
        "approximate_non_overlapping_years": len(returns) // 12,
        "gross_cumulative_return": wealth - 1,
        "gross_annualized_return": wealth ** (1 / years) - 1,
        "gross_annualized_volatility": math.sqrt(variance * 12),
        "gross_maximum_drawdown": maximum_drawdown,
    }


def analysis_payload(record: RetainedObservation) -> Mapping[str, Any]:
    """Honor a retained timing substitution without relaxing substantive D3 checks."""
    _require(record.status == "eligible" and record.payload is not None, "D3 record is not eligible")
    if record.eligibility_basis == "preregistered_window":
        return record.payload
    _require(
        record.eligibility_basis == "owner_authorized_same_day_timing_substitution"
        and bool(record.authorization_reference),
        "D3 substitution lacks exact owner authorization",
    )
    payload = deepcopy(record.payload)
    methodology = payload.get("methodology_state") or {}
    blockers = methodology.get("blockers")
    _require(
        isinstance(blockers, list) and bool(blockers)
        and set(blockers).issubset(TIMING_ONLY_BLOCKERS),
        "D3 substitution includes a substantive blocker",
    )
    methodology["blockers"] = []
    methodology["development_observation"] = True
    payload["methodology_state"] = methodology
    return payload


def buy_cost_samples(
    records: Sequence[RetainedObservation],
    *,
    target_notional_eur: float,
    commission_rate_bps: float,
    commission_minimum_eur: float,
) -> dict[str, Any]:
    """Measure observable buy-side entry costs at one target notional."""
    _require(math.isfinite(target_notional_eur) and target_notional_eur > 0, "target notional differs")
    rows = []
    for record in records:
        measurements = _analyze_validated_observation(
            analysis_payload(record), target_notionals_eur=(target_notional_eur,),
        )
        rows.extend(row for row in measurements if row["side"] == "buy")
    _require(bool(rows), "no eligible D3 buy observations")
    commission_eur = max(
        commission_minimum_eur, target_notional_eur * commission_rate_bps / 10_000,
    )
    commission_bps = commission_eur / target_notional_eur * 10_000
    total_cost_bps = [float(row["total_visible_slippage_bps"]) + commission_bps for row in rows]
    return {
        "target_notional_eur": target_notional_eur,
        "observation_count": len(rows),
        "preregistered_observations": sum(record.eligibility_basis == "preregistered_window" for record in records),
        "owner_authorized_timing_substitutions": sum(record.eligibility_basis != "preregistered_window" for record in records),
        "visible_capacity_fraction": summary([float(row["visible_capacity_fraction"]) for row in rows]),
        "visible_slippage_bps": summary([float(row["total_visible_slippage_bps"]) for row in rows]),
        "commission_bps": commission_bps,
        "estimated_one_time_entry_cost_bps": summary(total_cost_bps),
        "estimated_one_time_entry_cost_eur": summary([
            target_notional_eur * value / 10_000 for value in total_cost_bps
        ]),
        "full_visible_fill_in_every_observation": all(
            float(row["visible_capacity_fraction"]) >= 1 - 1e-12 for row in rows
        ),
    }


def combine_sleeve_costs(
    sleeve_costs: Mapping[str, Mapping[str, Any] | None],
    weights: Mapping[str, float],
) -> dict[str, Any]:
    """Combine sleeve cost ranges without imputing unavailable sleeves."""
    available_weight = sum(
        float(weight) for sleeve, weight in weights.items()
        if weight > 0 and sleeve_costs.get(sleeve) is not None
    )
    missing = sorted(
        sleeve for sleeve, weight in weights.items()
        if weight > 0 and sleeve_costs.get(sleeve) is None
    )
    range_bps = {}
    for bound in ("minimum", "median", "maximum"):
        range_bps[bound] = sum(
            float(weight) * float(sleeve_costs[sleeve]["estimated_one_time_entry_cost_bps"][bound])
            for sleeve, weight in weights.items()
            if weight > 0 and sleeve_costs.get(sleeve) is not None
        )
    return {
        "measured_weight": available_weight,
        "missing_sleeves": missing,
        "known_sleeve_cost_contribution_bps": range_bps,
        "complete_portfolio_cost_available": not missing,
    }


__all__ = (
    "TIMING_ONLY_BLOCKERS", "analysis_payload", "buy_cost_samples",
    "combine_sleeve_costs", "return_summary", "summary",
)

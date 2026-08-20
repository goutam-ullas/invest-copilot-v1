"""Freeze D3 provisional/full cohorts and report daily eligible counts."""

from __future__ import annotations

from datetime import date
import hashlib
import json
import math
from statistics import median
from typing import Any, Mapping, Sequence

from app.fund_policy.execution_evidence_schedule import (
    ExecutionEvidenceSchedule,
    RetainedObservation,
    SAMPLE_FRACTIONS,
    retained_observations,
)
from app.fund_policy.strategic_d3_execution import (
    _analyze_validated_observation,
    commission_eur,
    planned_notionals,
)


STAGES = {
    "provisional": {"minimum_sessions": 5, "minimum_calendar_days": 7},
    "full": {"minimum_sessions": 20, "minimum_calendar_days": 30},
}
AUTHORITY = {
    "instrument_admission": False,
    "selection": False,
    "allocation": False,
    "deployment": False,
    "orders": False,
    "trades": False,
}
TRANSITION_CONTRACT_SHA256 = "7b7c11779c689e50b3e41450dab5cc1d0f8924ca8b79e3b4c432d3ddd0a18c0d"
QUOTE_AGE_REVIEW_SECONDS = 300.0


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def _slot_cohort(records: Sequence[RetainedObservation], slot_id: str, stage: str) -> dict[str, Any]:
    threshold = STAGES[stage]
    eligible = [row for row in records if row.status == "eligible" and row.slot_id == slot_id]
    invalid = [row for row in records if row.status == "invalid" and row.slot_id == slot_id]
    miss_reasons: dict[str, int] = {}
    for row in invalid:
        reasons = row.reasons or ("unspecified_invalid_observation",)
        for reason in reasons:
            miss_reasons[reason] = miss_reasons.get(reason, 0) + 1
    by_date: dict[str, set[str]] = {}
    for row in eligible:
        _require(row.session_date is not None and row.sample_label is not None, "eligible record identity differs")
        by_date.setdefault(row.session_date, set()).add(row.sample_label)
    complete_dates = sorted(day for day, labels in by_date.items() if labels == set(SAMPLE_FRACTIONS))
    daily_counts = [
        {"session_date": day, "eligible_observations": len(by_date[day]), "complete_session": day in complete_dates}
        for day in sorted(by_date)
    ]
    quote_ages = []
    for row in eligible:
        quote = (row.payload or {}).get("simultaneous_quote", {})
        try:
            age = float(quote.get("quote_age_seconds"))
        except (TypeError, ValueError):
            continue
        if math.isfinite(age) and age >= 0:
            quote_ages.append(age)
    sufficiency_date = None
    cohort_dates: list[str] = []
    for index, day in enumerate(complete_dates):
        span = (date.fromisoformat(day) - date.fromisoformat(complete_dates[0])).days + 1
        if index + 1 >= threshold["minimum_sessions"] and span >= threshold["minimum_calendar_days"]:
            sufficiency_date = day
            cohort_dates = complete_dates[: index + 1] if stage == "provisional" else complete_dates
            break
    return {
        "slot_id": slot_id,
        "eligible_observations": len(eligible),
        "invalid_observations": len(invalid),
        "miss_reason_counts": dict(sorted(miss_reasons.items())),
        "complete_sessions": len(complete_dates),
        "daily_eligible_counts": daily_counts,
        "quote_age_diagnostic": {
            "semantics": "LAST_STATE_CHANGE_AGE_NOT_TRANSPORT_OR_BOOK_FRESHNESS",
            "eligibility_effect": "NONE_DIAGNOSTIC_ONLY",
            "review_threshold_seconds": QUOTE_AGE_REVIEW_SECONDS,
            "observations_with_age": len(quote_ages),
            "observations_over_review_threshold": sum(
                age > QUOTE_AGE_REVIEW_SECONDS for age in quote_ages
            ),
            "median_seconds": median(quote_ages) if quote_ages else None,
            "maximum_seconds": max(quote_ages) if quote_ages else None,
        },
        "stage": stage,
        "minimum_sessions": threshold["minimum_sessions"],
        "minimum_calendar_days": threshold["minimum_calendar_days"],
        "sufficiency_satisfied": sufficiency_date is not None,
        "sufficiency_date": sufficiency_date,
        "frozen_cohort_dates": cohort_dates,
    }


def staged_status(config: ExecutionEvidenceSchedule, *, stage: str) -> dict[str, Any]:
    _require(stage in STAGES, "D3 stage differs")
    records = retained_observations(config)
    slots = [_slot_cohort(records, entry.slot_id, stage) for entry in config.roster if entry.enabled]
    return {
        "schema_version": "1.0",
        "artifact": "d3_staged_execution_evidence_status",
        "owner_profile_id": config.owner_profile_id,
        "stage": stage,
        "slots": slots,
        "all_enabled_slots_satisfied": bool(slots) and all(row["sufficiency_satisfied"] for row in slots),
        "authority": dict(AUTHORITY),
    }


def _summary(values: Sequence[float]) -> dict[str, float]:
    _require(bool(values) and all(math.isfinite(value) for value in values), "D3 summary values differ")
    ordered = sorted(values)
    return {"minimum": ordered[0], "median": median(ordered), "maximum": ordered[-1]}


def build_staged_package(
    config: ExecutionEvidenceSchedule,
    transition_contract_bytes: bytes,
    *,
    stage: str,
) -> dict[str, Any]:
    _require(hashlib.sha256(transition_contract_bytes).hexdigest() == TRANSITION_CONTRACT_SHA256, "D3 transition contract hash differs")
    try:
        transition = json.loads(transition_contract_bytes)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("D3 transition contract is invalid") from exc
    _require(isinstance(transition, Mapping), "D3 transition contract differs")
    status = staged_status(config, stage=stage)
    _require(status["all_enabled_slots_satisfied"], f"D3 {stage} gate is not satisfied")
    _require(
        transition.get("artifact") == "strategic_d3_execution_capacity_contract"
        and transition.get("owner_profile_id") == config.owner_profile_id,
        "D3 transition identity differs",
    )
    controls = transition.get("controls", {})
    _require(not any(value for key, value in controls.items() if key != "research_only"), "D3 transition authority differs")
    _require(controls.get("research_only") is True, "D3 transition research boundary differs")
    scenarios = transition.get("execution_scenarios", {})
    eligible_scenarios = [item for item in scenarios.items() if item[1].get("capacity_cost_eligible") is True]
    _require(len(eligible_scenarios) == 1, "D3 cost scenario differs")
    scenario_id, commission = eligible_scenarios[0]
    _require(
        commission.get("book_venue_scope") == "PRIMARY"
        and commission.get("order_route") == "DIRECT_PRIMARY"
        and commission.get("pricing_plan") == "FIXED",
        "D3 cost scenario semantics differ",
    )
    notionals = planned_notionals(
        float(transition["signed_deployable_capital_eur"]),
        transition["maximum_research_weights"],
        transition["capacity_fractions"],
        transition.get("additive_notionals_eur"),
    )
    records = retained_observations(config)
    status_by_slot = {row["slot_id"]: row for row in status["slots"]}
    package_slots = []
    for entry in config.roster:
        if not entry.enabled:
            continue
        slot_status = status_by_slot[entry.slot_id]
        cohort_dates = set(slot_status["frozen_cohort_dates"])
        cohort = [
            row for row in records
            if row.status == "eligible" and row.slot_id == entry.slot_id and row.session_date in cohort_dates
        ]
        sleeve = next(item["sleeve"] for item in config.registry["instruments"] if item["instrument_id"] == entry.instrument_id)
        targets = notionals[sleeve]
        visible_capacities = []
        measurements: dict[tuple[float, str], list[dict[str, Any]]] = {}
        observation_bindings = []
        for row in cohort:
            _require(row.payload is not None and row.observation_sha256 is not None, "D3 eligible payload differs")
            by_side = {"bid": 0.0, "ask": 0.0}
            for level in row.payload["depth"]:
                by_side[level["side"]] += float(level["price"]) * float(level["size"])
            visible_capacities.extend(by_side.values())
            for measurement in _analyze_validated_observation(row.payload, target_notionals_eur=targets):
                measurements.setdefault((float(measurement["target_notional_eur"]), str(measurement["side"])), []).append(measurement)
            observation_bindings.append({
                "session_date": row.session_date,
                "sample_label": row.sample_label,
                "observation_sha256": row.observation_sha256,
            })
        _require(len(cohort) == len(cohort_dates) * len(SAMPLE_FRACTIONS), "D3 cohort completeness differs")
        minimum_visible = min(visible_capacities)
        maximum_notional = max(targets)
        diagnostics = []
        for (target, side), rows in sorted(measurements.items()):
            diagnostics.append({
                "target_notional_eur": target,
                "side": side,
                "observation_count": len(rows),
                "visible_capacity_fraction": _summary([float(row["visible_capacity_fraction"]) for row in rows]),
                "visible_filled_notional_at_mid_eur": _summary([float(row["visible_filled_notional_at_mid_eur"]) for row in rows]),
                "unfilled_notional_at_mid_eur": _summary([float(row["unfilled_notional_at_mid_eur"]) for row in rows]),
                "levels_used": _summary([float(row["levels_used"]) for row in rows]),
                "half_spread_bps": _summary([float(row["half_spread_bps"]) for row in rows]),
                "book_impact_bps": _summary([float(row["book_impact_bps"]) for row in rows]),
                "total_visible_slippage_bps": _summary([float(row["total_visible_slippage_bps"]) for row in rows]),
                "commission_eur": commission_eur(
                    target,
                    rate_bps=float(commission["rate_bps"]),
                    minimum_eur=float(commission["minimum_eur"]),
                    maximum_eur=commission.get("maximum_eur"),
                ),
            })
        package_slots.append({
            **slot_status,
            "instrument_id": entry.instrument_id,
            "symbol": entry.symbol,
            "venue_scope": entry.venue_scope,
            "exchange": entry.exchange,
            "sleeve": sleeve,
            "observation_bindings": sorted(observation_bindings, key=lambda row: (row["session_date"], row["sample_label"])),
            "minimum_observed_two_sided_capacity_eur": minimum_visible,
            "research_child_notional_diagnostic_ceiling_eur": min(minimum_visible, 0.25 * maximum_notional),
            "target_diagnostics": diagnostics,
        })
    return {
        **status,
        "artifact": "d3_staged_execution_evidence_package",
        "status": "RESEARCH_COMPLETE_REQUIRES_INDEPENDENT_REVIEW",
        "cost_scenario_id": scenario_id,
        "slots": package_slots,
        "interpretation": "VISIBLE_PRIMARY_BOOK_ONLY_NO_HIDDEN_LIQUIDITY_OR_EXECUTION_AUTHORITY",
    }


__all__ = (
    "AUTHORITY", "QUOTE_AGE_REVIEW_SECONDS", "STAGES",
    "TRANSITION_CONTRACT_SHA256", "build_staged_package", "staged_status",
)

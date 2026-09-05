"""Evidence-fitness rules for the managed-futures parallel fast path."""

from __future__ import annotations

from collections.abc import Mapping, Sequence


def live_history_fitness(row_count: int, calendar_days: int) -> str:
    if row_count < 0 or calendar_days < 0:
        raise ValueError("history counts cannot be negative")
    if row_count >= 756 and calendar_days >= 1095:
        return "MULTIYEAR_LIVE_HISTORY"
    if row_count >= 252 and calendar_days >= 365:
        return "PRELIMINARY_ONE_YEAR_LIVE_HISTORY"
    if row_count >= 60 and calendar_days >= 90:
        return "SHORT_LIVE_HISTORY"
    if row_count:
        return "INSUFFICIENT_LIVE_HISTORY"
    return "NO_LIVE_HISTORY"


def fast_path_disposition(
    *,
    prior_mechanism_gate_passed: bool,
    products: Sequence[Mapping[str, object]],
    independent_mechanism_sources: int,
) -> dict[str, object]:
    if independent_mechanism_sources < 0:
        raise ValueError("source count cannot be negative")
    eligible_histories = sum(
        item.get("history_fitness") in {"MULTIYEAR_LIVE_HISTORY", "PRELIMINARY_ONE_YEAR_LIVE_HISTORY"}
        for item in products
    )
    return {
        "strategy_mechanism_status": (
            "SUPPORTED_BY_PRIOR_GATE" if prior_mechanism_gate_passed
            else "PRIOR_STRICT_GATE_NEGATIVE_REQUIRES_INDEPENDENT_FALSIFICATION"
        ),
        "product_history_status": "AT_LEAST_ONE_PRELIMINARY" if eligible_histories else "ALL_PRODUCTS_HISTORY_SHORT",
        "parallel_mechanism_review_available": independent_mechanism_sources >= 2,
        "return_ranking_allowed": False,
        "selection_allowed": False,
        "recommended_action": (
            "RUN_ONE_BOUNDED_INDEPENDENT_MECHANISM_FALSIFICATION_AND_CONTINUE_PARALLEL_VEHICLE_DILIGENCE"
            if not prior_mechanism_gate_passed and independent_mechanism_sources >= 2
            else "CONTINUE_VEHICLE_DILIGENCE_WITHOUT_STRATEGY_ADMISSION"
        ),
    }

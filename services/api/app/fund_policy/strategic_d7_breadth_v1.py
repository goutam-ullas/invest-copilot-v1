"""D7 research-preview schema for effective return-stream breadth."""

from __future__ import annotations

from typing import Any


def _metric(source: dict[str, Any]) -> dict[str, Any]:
    return {
        "observations": int(source["observations"]),
        "nominal_streams": int(source["nominal_streams"]),
        "eigenvalue_effective_rank": float(source["eigenvalue_effective_rank"]),
        "equal_risk_effective_count": (
            None
            if source["equal_risk_effective_count"] is None
            else float(source["equal_risk_effective_count"])
        ),
        "first_principal_component_variance_share": float(
            source["first_principal_component_variance_share"]
        ),
        "average_off_diagonal_correlation": float(
            source["average_off_diagonal_correlation"]
        ),
    }


def _candidate(candidate_id: str, source: dict[str, Any]) -> dict[str, Any]:
    downside = source["downside"]
    return {
        "candidate_id": candidate_id,
        "counting_status": source["counting_status"],
        "source_grade": source["source_grade"],
        "ordinary_observations": int(source["after"]["observations"]),
        "ordinary_incremental_effective_rank": float(
            source["delta_eigenvalue_effective_rank"]
        ),
        "downside_observations": int(downside["after"]["observations"]),
        "downside_incremental_effective_rank": float(
            downside["delta_eigenvalue_effective_rank"]
        ),
        "correlation_to_frontier_points": {
            key: float(value)
            for key, value in source["correlation_to_frontier_points"].items()
        },
        "automatic_portfolio_use": False,
    }


def build_breadth_preview(db1: dict[str, Any]) -> dict[str, Any]:
    """Build a closed, research-only D7 breadth section from DB1."""
    if db1.get("status") != "COMPLETE_RESEARCH_ONLY_EFFECTIVE_BREADTH_EXPLORATION":
        raise ValueError("DB1 result is not a completed research exploration")
    authority = db1.get("authority", {})
    if any(authority.get(key) is not False for key in ("selection", "allocation", "deployment", "orders", "trades")):
        raise ValueError("DB1 authority is not closed")

    base = db1["base_five_risky_streams"]
    candidates = db1["managed_futures_candidates"]
    qv = db1["qv_active_residual"]
    return {
        "schema_version": "1.0",
        "status": "D7_BREADTH_RESEARCH_PREVIEW_NOT_METRIC_ADMISSION",
        "base": {
            "ordinary": _metric(base["ordinary"]),
            "equity_downside_20pct": _metric(base["equity_downside_20pct"]),
            "rolling_36_month_effective_rank": {
                key: float(value) if key not in {"rolling_windows", "window_observations"} else int(value)
                for key, value in base["rolling_36_month"].items()
            },
        },
        "candidate_extensions": [
            _candidate("aqr_tsmom_research_index", candidates["aqr_tsmom"]),
            _candidate("recovered_direct_trend_proxy", candidates["recovered_direct_trend"]),
            _candidate("qv_200_active_residual", qv),
        ],
        "unavailable": {
            "admitted_candidate_contribution": "no independent-return candidate is admitted",
            "live_policy_breadth": "no policy has been selected or implemented",
            "after_cost_candidate_breadth": "exact funded-product and QV implementation costs are incomplete",
        },
        "interpretation_limits": list(db1["limitations"]),
        "authority": {
            "metric_admission": False,
            "ranking": False,
            "selection": False,
            "allocation": False,
            "deployment": False,
            "orders": False,
            "trades": False,
        },
    }


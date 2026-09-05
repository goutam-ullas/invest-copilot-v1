from copy import deepcopy

import pytest

from app.fund_policy.strategic_d7_breadth_v1 import build_breadth_preview


def metric(n=5, observations=100, rank=3.2):
    return {
        "observations": observations,
        "nominal_streams": n,
        "eigenvalue_effective_rank": rank,
        "equal_risk_effective_count": 2.5,
        "first_principal_component_variance_share": 0.4,
        "average_off_diagonal_correlation": 0.2,
    }


def candidate(status="PROVISIONAL"):
    return {
        "after": metric(n=6),
        "delta_eigenvalue_effective_rank": 0.8,
        "downside": {
            "after": metric(n=6, observations=20),
            "delta_eigenvalue_effective_rank": 0.6,
        },
        "correlation_to_frontier_points": {"R10": -0.1, "R12": -0.1, "R14": -0.1},
        "counting_status": status,
        "source_grade": "RESEARCH",
    }


def payload():
    return {
        "status": "COMPLETE_RESEARCH_ONLY_EFFECTIVE_BREADTH_EXPLORATION",
        "authority": {key: False for key in ("selection", "allocation", "deployment", "orders", "trades")},
        "base_five_risky_streams": {
            "ordinary": metric(),
            "equity_downside_20pct": metric(observations=20),
            "rolling_36_month": {"rolling_windows": 65, "window_observations": 36, "minimum": 2.7, "median": 3.0, "maximum": 3.5},
        },
        "managed_futures_candidates": {
            "aqr_tsmom": candidate(),
            "recovered_direct_trend": candidate("NOT_COUNTABLE"),
        },
        "qv_active_residual": candidate(),
        "limitations": ["short sample"],
    }


def test_builds_closed_research_preview():
    result = build_breadth_preview(payload())
    assert result["base"]["ordinary"]["eigenvalue_effective_rank"] == 3.2
    assert result["candidate_extensions"][0]["ordinary_incremental_effective_rank"] == 0.8
    assert all(value is False for value in result["authority"].values())


def test_rejects_open_authority():
    source = payload()
    source["authority"]["allocation"] = True
    with pytest.raises(ValueError, match="authority"):
        build_breadth_preview(source)


def test_rejects_incomplete_source():
    source = deepcopy(payload())
    source["status"] = "INCOMPLETE"
    with pytest.raises(ValueError, match="completed"):
        build_breadth_preview(source)


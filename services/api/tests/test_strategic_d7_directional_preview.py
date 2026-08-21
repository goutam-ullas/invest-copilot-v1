from __future__ import annotations

from dataclasses import replace

import pytest

from app.fund_policy.execution_evidence_schedule import RetainedObservation
from app.fund_policy.strategic_d7_directional_preview import (
    analysis_payload,
    combine_sleeve_costs,
    return_summary,
)


def record(payload, *, basis="preregistered_window", authorization=None):
    return RetainedObservation(
        path=None, status="eligible", slot_id="x", session_date="2026-08-20",
        sample_label="session_25", observation_sha256="a" * 64, reasons=(),
        payload=payload, eligibility_basis=basis, authorization_reference=authorization,
    )


def test_return_summary_compounds_and_reports_drawdown():
    result = return_summary([
        {"month": "2026-01", "return": 0.1},
        {"month": "2026-02", "return": -0.2},
        {"month": "2026-03", "return": 0.1},
    ])
    assert result["monthly_observations"] == 3
    assert result["gross_cumulative_return"] == pytest.approx(-0.032)
    assert result["gross_maximum_drawdown"] == pytest.approx(-0.2)


def test_authorized_timing_substitution_clears_only_timing_blockers():
    payload = {"methodology_state": {
        "blockers": ["outside_preregistered_sampling_tolerance"],
        "development_observation": False,
    }}
    retained = record(
        payload, basis="owner_authorized_same_day_timing_substitution",
        authorization="docs/fund/authorization.json",
    )
    result = analysis_payload(retained)
    assert result["methodology_state"]["blockers"] == []
    assert result["methodology_state"]["development_observation"] is True
    assert payload["methodology_state"]["blockers"] != []


def test_substitution_rejects_missing_authority_and_substantive_blocker():
    payload = {"methodology_state": {"blockers": ["missing_bid"]}}
    retained = record(payload, basis="owner_authorized_same_day_timing_substitution")
    with pytest.raises(ValueError, match="authorization"):
        analysis_payload(retained)
    with pytest.raises(ValueError, match="substantive"):
        analysis_payload(replace(retained, authorization_reference="accepted.json"))


def test_combined_cost_does_not_impute_missing_sleeve():
    cost = {"estimated_one_time_entry_cost_bps": {"minimum": 10.0, "median": 12.0, "maximum": 15.0}}
    result = combine_sleeve_costs({"equity": cost, "commodity": None}, {"equity": 0.8, "commodity": 0.2})
    assert result["measured_weight"] == pytest.approx(0.8)
    assert result["missing_sleeves"] == ["commodity"]
    assert result["known_sleeve_cost_contribution_bps"]["median"] == pytest.approx(9.6)
    assert result["complete_portfolio_cost_available"] is False

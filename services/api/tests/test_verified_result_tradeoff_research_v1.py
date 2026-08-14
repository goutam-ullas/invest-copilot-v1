from __future__ import annotations

import hashlib
import json

import pytest

from app.fund_policy import verified_result_tradeoff_research_v1 as research


def _result_raw() -> bytes:
    candidates = []
    for index, candidate_id in enumerate(research.STATIC_ANCHORS):
        diagnostics = {
            "nominal_geometric_return": 0.04 + index * 0.01,
            "annualized_volatility": 0.05 + index * 0.02,
            "maximum_drawdown": -(0.08 + index * 0.02),
            "expected_shortfall_5pct": 0.03 + index * 0.01,
            "recovery_months": 12 + index,
            "annualized_turnover": 0.03,
            "annualized_trade_cost": 0.0001,
            "annualized_tax_drag": 0.003,
            "failure_probability": None,
        }
        candidates.append({"candidate": candidate_id, "eligible": True, "nominal_diagnostics": diagnostics})
    for index, static_id in enumerate(research.STATIC_ANCHORS):
        optimizer_id = static_id.replace("static_", "optimizer_", 1)
        if index < 2:
            diagnostics = dict(candidates[index]["nominal_diagnostics"])
            diagnostics.update(
                nominal_geometric_return=diagnostics["nominal_geometric_return"] + 0.002,
                annualized_volatility=diagnostics["annualized_volatility"] + 0.015,
                maximum_drawdown=diagnostics["maximum_drawdown"] - 0.02,
                expected_shortfall_5pct=diagnostics["expected_shortfall_5pct"] + 0.01,
                recovery_months=diagnostics["recovery_months"] + 2,
                annualized_turnover=0.20,
                annualized_trade_cost=0.0003,
                annualized_tax_drag=0.0028,
            )
            candidates.append({"candidate": optimizer_id, "eligible": True, "nominal_diagnostics": diagnostics})
        else:
            candidates.append(
                {
                    "candidate": optimizer_id,
                    "eligible": False,
                    "failure_reason": "optimizer_origin_infeasible",
                    "failure_event": {"origin": "2020-01-31", "feasible_candidates": 0},
                    "nominal_diagnostics": None,
                }
            )
    return (json.dumps(
        {
            "dataset_id": "fixture",
            "winner": None,
            "candidates": candidates,
            "nominal_uncertainty": {
                "status": "unavailable_incomplete_candidate_set",
                "partial_intervals_returned": False,
            },
        },
        separators=(",", ":"),
        sort_keys=True,
    ) + "\n").encode()


def _build(monkeypatch):
    raw = _result_raw()
    monkeypatch.setattr(research, "EXPECTED_RESULT_SHA256", hashlib.sha256(raw).hexdigest())
    return research.build_research(raw, validate_governance=False)


def test_builds_non_selecting_multi_risk_comparison(monkeypatch):
    output = _build(monkeypatch)
    assert output["candidate_counts"] == {"total": 10, "eligible": 7, "ineligible": 3}
    assert len(output["static_risk_ladder"]) == 5
    assert len(output["eligible_optimizer_pair_comparisons"]) == 2
    assert output["interpretation"]["ranking_or_winner_produced"] is False
    assert output["authority"]["deployment_recommendation_or_allocation_authorized"] is False
    assert output["authority"]["capital_orders_or_trades_authorized"] is False


def test_ratio_math_and_optimizer_delta_are_explicit(monkeypatch):
    output = _build(monkeypatch)
    first = output["static_risk_ladder"][0]["diagnostics"]
    assert first["nominal_return_to_volatility"] == pytest.approx(0.8)
    second = output["static_risk_ladder"][1]["increment_from_previous_static"]
    assert second["incremental_nominal_return_per_incremental_volatility"] == pytest.approx(0.5)
    comparison = output["eligible_optimizer_pair_comparisons"][0]
    assert comparison["optimizer_minus_static"]["nominal_geometric_return"] == pytest.approx(0.002)
    assert comparison["optimizer_minus_static"]["annualized_volatility"] == pytest.approx(0.015)
    assert comparison["formal_dominance_claim"] is False


def test_result_hash_mismatch_fails_before_parsing(monkeypatch):
    monkeypatch.setattr(research, "EXPECTED_RESULT_SHA256", "0" * 64)
    with pytest.raises(research.VerifiedResultResearchError, match="identity differs"):
        research.build_research(b"not json", validate_governance=False)


def test_candidate_set_or_static_eligibility_change_fails(monkeypatch):
    raw = _result_raw()
    value = json.loads(raw)
    value["candidates"][0]["eligible"] = False
    changed = (json.dumps(value, separators=(",", ":"), sort_keys=True) + "\n").encode()
    monkeypatch.setattr(research, "EXPECTED_RESULT_SHA256", hashlib.sha256(changed).hexdigest())
    with pytest.raises(research.VerifiedResultResearchError, match="static anchor is ineligible"):
        research.build_research(changed, validate_governance=False)


def test_receipt_discloses_hash_and_counts_not_candidate_values(monkeypatch):
    output = _build(monkeypatch)
    raw = research._canonical(output)
    receipt = research.build_receipt(raw)
    assert receipt["private_research_sha256"] == hashlib.sha256(raw).hexdigest()
    assert "static_risk_ladder" not in receipt
    assert "eligible_optimizer_pair_comparisons" not in receipt

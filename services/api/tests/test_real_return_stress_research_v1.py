from __future__ import annotations

import hashlib
import json

import pytest

from app.fund_policy import real_return_stress_research_v1 as research


def _raw(value):
    return (json.dumps(value, separators=(",", ":"), sort_keys=True) + "\n").encode()


def _fixtures(monkeypatch):
    observations = []
    year, month = 2015, 11
    for index in range(129):
        key = f"{year:04d}-{month:02d}"
        observations.append(
            {
                "observation_month": key,
                "first_release": {"value": 100 + index * 0.2},
                "revised": {"value": 100 + index * 0.21},
            }
        )
        month += 1
        if month == 13:
            year += 1
            month = 1
    origins = [observation["observation_month"] + "-28" for observation in observations[7:]]
    candidates = []
    for candidate_id in research.STATIC_ANCHORS:
        candidates.append(
            {
                "candidate": candidate_id,
                "eligible": True,
                "canonical_ledger": [
                    {"origin": origin, "net_return": 0.006} for origin in origins
                ],
            }
        )
    for index, static_id in enumerate(research.STATIC_ANCHORS):
        candidate_id = static_id.replace("static_", "optimizer_", 1)
        candidates.append(
            {
                "candidate": candidate_id,
                "eligible": index < 2,
                "canonical_ledger": (
                    [{"origin": origin, "net_return": 0.0065} for origin in origins]
                    if index < 2 else []
                ),
                "failure_reason": None if index < 2 else "optimizer_origin_infeasible",
            }
        )
    result = {"winner": None, "candidates": candidates, "nominal_uncertainty": {"status": "unavailable_incomplete_candidate_set"}}
    hicp = {"observations": observations}
    scenario = {
        sleeve: -0.1 if sleeve == "global_public_equity" else 0.0
        for sleeve in research.SLEEVES
    }
    stress = {"stress_contract": {"scenarios": {name: scenario for name in ("global_equity_crash", "inflation_rate_shock", "stagflation", "liquidity_crisis")}}}
    raws = (_raw(result), _raw(hicp), _raw(stress))
    monkeypatch.setattr(research, "EXPECTED_RESULT_SHA256", hashlib.sha256(raws[0]).hexdigest())
    monkeypatch.setattr(research, "EXPECTED_HICP_SHA256", hashlib.sha256(raws[1]).hexdigest())
    monkeypatch.setattr(research, "EXPECTED_STRESS_SHA256", hashlib.sha256(raws[2]).hexdigest())
    return raws


def test_builds_real_return_stress_and_uncertainty_without_selection(monkeypatch):
    output = research.build_research(*_fixtures(monkeypatch), bootstrap_replications=100)
    assert len(output["candidates"]) == 10
    assert sum(candidate["eligible"] for candidate in output["candidates"]) == 7
    assert output["candidates"][0]["real_return_metrics"]["primary_revised_hicp"]["months"] == 122
    assert output["candidates"][0]["named_stress"]["status"] == "available_fixed_linear_prior_shocks"
    assert output["candidates"][5]["named_stress"]["status"] == "unavailable_full_optimizer_sleeve_weight_path_not_retained"
    assert len(output["eligible_set_uncertainty_sensitivity"]["blocks"]) == 3
    assert output["authority"]["ranking_or_winner_selection_authorized"] is False


def test_real_return_formula_and_static_stress_are_correct(monkeypatch):
    output = research.build_research(*_fixtures(monkeypatch), bootstrap_replications=50)
    candidate = output["candidates"][0]
    assert candidate["real_return_metrics"]["primary_revised_hicp"]["annualized_geometric_return"] < (1.006**12 - 1)
    assert candidate["named_stress"]["scenario_returns"]["global_equity_crash"] == pytest.approx(-0.025)


def test_bound_input_mutation_fails(monkeypatch):
    raws = _fixtures(monkeypatch)
    with pytest.raises(research.RealReturnStressResearchError, match="verified result identity differs"):
        research.build_research(raws[0] + b" ", raws[1], raws[2], bootstrap_replications=10)


def test_receipt_omits_candidate_values(monkeypatch):
    output = research.build_research(*_fixtures(monkeypatch), bootstrap_replications=20)
    raw = research.canonical_bytes(output)
    receipt = research.build_receipt(raw)
    assert receipt["candidate_counts"]["eligible"] == 7
    assert "candidates" not in receipt

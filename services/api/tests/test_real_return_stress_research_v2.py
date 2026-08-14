from __future__ import annotations

import hashlib
import json

import pytest

from app.fund_policy import real_return_stress_research_v1 as v1
from app.fund_policy import real_return_stress_research_v2 as v2
from tests.test_real_return_stress_research_v1 import _fixtures


def _v2_fixtures(monkeypatch):
    result_raw, hicp_raw, stress_raw = _fixtures(monkeypatch)
    result = json.loads(result_raw)
    for candidate in result["candidates"]:
        if candidate["eligible"] and candidate["candidate"].startswith("optimizer_"):
            for entry in candidate["canonical_ledger"]:
                entry["target_units"] = [9, 4, 2, 2, 1, 2]
    result_raw = (json.dumps(result, separators=(",", ":"), sort_keys=True) + "\n").encode()
    monkeypatch.setattr(v1, "EXPECTED_RESULT_SHA256", hashlib.sha256(result_raw).hexdigest())
    return result_raw, hicp_raw, stress_raw


def test_v2_controls_all_displayed_intervals_jointly(monkeypatch):
    output = v2.build_research(*_v2_fixtures(monkeypatch), bootstrap_replications=100)
    uncertainty = output["eligible_set_uncertainty_sensitivity"]
    assert uncertainty["estimands_per_block_length"] == 34
    assert uncertainty["joint_estimand_count"] == 102
    assert uncertainty["tail_probability_per_bound"] == pytest.approx(0.05 / 204)


def test_v2_uses_exact_optimizer_target_path_for_stress(monkeypatch):
    output = v2.build_research(*_v2_fixtures(monkeypatch), bootstrap_replications=30)
    optimizer = output["candidates"][5]
    assert optimizer["named_stress"]["status"] == "available_exact_optimizer_target_weight_path_fixed_linear_prior_shocks"
    assert optimizer["named_stress"]["scenario_summaries"]["global_equity_crash"]["latest_target_return"] == pytest.approx(-0.045)
    assert optimizer["named_stress"]["future_target_forecast"] is False


def test_invalid_optimizer_units_fail(monkeypatch):
    result_raw, hicp_raw, stress_raw = _v2_fixtures(monkeypatch)
    result = json.loads(result_raw)
    result["candidates"][5]["canonical_ledger"][0]["target_units"] = [1, 2]
    changed = (json.dumps(result, separators=(",", ":"), sort_keys=True) + "\n").encode()
    monkeypatch.setattr(v1, "EXPECTED_RESULT_SHA256", hashlib.sha256(changed).hexdigest())
    with pytest.raises(v1.RealReturnStressResearchError, match="target units are unavailable"):
        v2.build_research(changed, hicp_raw, stress_raw, bootstrap_replications=10)

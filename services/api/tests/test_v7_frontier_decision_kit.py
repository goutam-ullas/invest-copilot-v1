from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.fund_policy import v7_frontier_decision_kit as v7
from scripts import build_v6_frontier_decision_kit as v6_builder
from scripts import build_v7_frontier_decision_kit as publisher


ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture(scope="module")
def result():
    base, _ = v6_builder._build()
    d4g = json.loads((ROOT / "docs/fund/d4g-stage1-global-composite-result-2026-08-15.json").read_text())
    return v7.compose(base, d4g)


def test_all_points_and_panels_remain_visible(result):
    assert [row["point_id"] for row in result["points"]] == ["R04", "R06", "R08", "R10", "R12", "R14", "R16"]
    for row in result["points"]:
        assert set(row["global_history"]["panels"]) == {"AVAILABILITY_CONDITIONED", "LAGGED_ADVERSE", "CLEAN_LAGGED"}
        assert row["selection_status"] == "DEFERRED"

    clean = result["points"][0]["global_history"]["panels"]["CLEAN_LAGGED"]
    assert clean["window_sample_structure"]["7"] == {
        "overlapping_window_count": 65,
        "maximum_nonoverlapping_complete_windows": 10,
        "independence_claimed": False,
    }


def test_representative_global_values_are_exact(result):
    r04 = result["points"][0]["global_history"]["panels"]["CLEAN_LAGGED"]
    assert r04["full_period"]["maximum_real_drawdown"] == pytest.approx(-0.5591141205494936)
    assert r04["rolling_10y"]["INFLATION_PLUS_3_CLEARANCE"]["rate"] == pytest.approx(0.3548387096774194)
    r12 = result["points"][4]["global_history"]["panels"]["AVAILABILITY_CONDITIONED"]
    assert r12["full_period"]["annualized_real_return"] == pytest.approx(0.0470086731360666)


def test_sensitivity_envelopes_and_regret_are_preserved(result):
    envelope = result["points"][3]["global_history"]["weighting_sensitivity_envelopes"]["CLEAN_LAGGED"]
    assert envelope["annualized_real_return"][0] < envelope["annualized_real_return"][1]
    for panel in result["global_adjacent_regret_10y"].values():
        assert len(panel) == 6
        assert all(row["higher_risk_underperformance_rate"] > 0 for row in panel.values())


def test_no_selection_or_authority(result):
    assert result["status"] == "PROVISIONAL_PENDING_D3_D5_TAX_AND_OWNER_DECISION"
    assert set(result["authority"].values()) == {False}


def test_publication_is_deterministic_and_discloses_panels(tmp_path, monkeypatch):
    json_path, memo_path = tmp_path / "v7.json", tmp_path / "v7.md"
    monkeypatch.setattr(publisher, "OUTPUT_JSON", json_path)
    monkeypatch.setattr(publisher, "OUTPUT_MEMO", memo_path)
    publisher.main()
    first = json_path.read_bytes(), memo_path.read_bytes()
    publisher.main()
    assert (json_path.read_bytes(), memo_path.read_bytes()) == first
    memo = first[1].decode("ascii")
    assert "## Netherlands-Investor Global Century Comparator" in memo
    assert "AVAILABILITY_CONDITIONED" in memo and "CLEAN_LAGGED" in memo
    assert "Overlapping 7y / max non-overlap" in memo
    assert "### Weighting Sensitivity Envelopes" in memo
    assert "no risk point is selected" in memo

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.fund_policy import v6_frontier_decision_kit as kit
from scripts import build_v6_frontier_decision_kit as publisher


ROOT = Path(__file__).resolve().parents[3]


def _load(name: str):
    return json.loads((ROOT / "docs/fund" / name).read_text())


@pytest.fixture(scope="module")
def result():
    return kit.compose(
        _load("v6-modern-seven-point-v2-d1-public-result-2026-08-15.json"),
        _load("v6-modern-seven-point-v2-d2-public-result-2026-08-15.json"),
        _load("d4-v6-seven-point-deep-history-v3-public-aggregate-2026-08-15.json"),
        _load("strategic-instrument-transition-d3b-readiness-2026-08-14.json"),
        _load("strategic-instrument-transition-d3c-readiness-2026-08-14.json"),
    )


def test_all_points_and_pairs_remain_visible(result):
    assert [row["point_id"] for row in result["points"]] == list(kit.POINT_IDS)
    assert [row["pair_id"] for row in result["adjacent_regret"]] == list(kit.PAIR_IDS)
    assert all(row["selection_status"] == "DEFERRED" for row in result["points"])
    expected = {
        "R04": (2 / 13, 12 / 65, 6 / 65, 4 / 65, 2 / 65, 31 / 65),
        "R06": (3 / 13, 18 / 65, 9 / 65, 6 / 65, 3 / 65, 14 / 65),
        "R08": (23 / 60, 7 / 30, 7 / 60, 1 / 10, 1 / 20, 7 / 60),
        "R10": (119 / 220, 39 / 220, 17 / 220, 17 / 220, 1 / 20, 17 / 220),
        "R12": (27 / 40, 17 / 120, 1 / 24, 1 / 20, 1 / 24, 1 / 20),
        "R14": (31 / 40, 13 / 120, 1 / 120, 1 / 20, 1 / 120, 1 / 20),
        "R16": (13 / 15, 1 / 15, 0, 1 / 30, 0, 1 / 30),
    }
    for row in result["points"]:
        assert row["exact_six_sleeve_weights"] == pytest.approx(expected[row["point_id"]])


def test_modern_and_deep_estimators_remain_separate(result):
    r10 = result["points"][3]
    assert r10["modern"]["annualized_volatility"]["median"] == pytest.approx(0.07905324939498586)
    assert r10["deep_history"]["base_rates"]["10"]["INFLATION_PLUS_3_CLEARANCE"]["equal_country_rate"] == pytest.approx(0.6275541740319082)
    assert r10["transition_and_instrument"]["status"] == "UNAVAILABLE_PENDING_D3"


def test_recent_and_deep_regret_conflict_is_preserved(result):
    first = result["adjacent_regret"][0]
    assert first["modern_nine_start_dates"]["higher_risk_underperformance_rate"] == 0
    assert first["deep_history_1930_windows"]["higher_risk_underperformance_rate"] == pytest.approx(0.17927461139896372)
    assert first["deep_history_1930_windows"]["worst_wealth_difference_per_100"] < 0
    assert len(result["adjacent_regret"]) == 6
    assert all(row["modern_nine_start_dates"]["higher_risk_underperformance_rate"] == 0 for row in result["adjacent_regret"])
    assert all(row["deep_history_1930_windows"]["higher_risk_underperformance_rate"] > 0 for row in result["adjacent_regret"])


def test_loss_biography_is_numeric_and_caveated(result):
    text = result["points"][0]["loss_biography"]
    assert "2012-2026 modern proxy" in text
    assert "generic century proxies" in text
    assert "cumulative real return over the episode" in text
    assert "1973-74" in text and "2008-09" in text
    assert "46.5 years" in text
    assert result["points"][0]["deep_history"]["full_history"]["deepest_real_drawdown"]["minimum"] < -0.95


def test_d3_unavailability_is_derived_and_dated(result):
    d3 = result["points"][0]["transition_and_instrument"]
    assert d3["eligible_observations"] == 0
    assert d3["slots_satisfying_gate"] == 0
    assert d3["enabled_slots"] == 6
    assert d3["evidence_as_of"] == {"d3b": "2026-08-14", "d3c": "2026-08-14"}


def test_sample_strength_and_proxy_collapse_are_explicit(result):
    modern = result["sample_structure"]["modern"]
    assert modern["shared_market_history_count"] == 1
    assert modern["point_specific_portfolio_path_count"] == 7
    assert modern["historical_identifier_count_per_point"] == 135
    assert modern["distinct_path_count_per_point"] == 1
    assert modern["rolling_7y_starts"] == 45
    assert modern["rolling_10y_starts"] == 9
    assert modern["maximum_non_overlapping_complete_7y_windows"] == 1
    assert modern["maximum_non_overlapping_complete_10y_windows"] == 1
    assert modern["independence_claimed"] is False
    deep = result["sample_structure"]["deep_history"]
    assert deep["analytical_country_clusters"] == 16
    assert deep["rolling_7y_country_windows"] == 2008
    assert deep["rolling_10y_country_windows"] == 1930
    assert deep["overlapping_windows_are_independent"] is False
    assert "gold, broad commodities, and cash map to bills" in result["evidence_boundaries"]["deep_proxy_collapse"]
    assert result["points"][0]["composition"]["exact_fraction_weights"] == ["2/13", "12/65", "6/65", "4/65", "2/65", "31/65"]


def test_no_investment_authority(result):
    assert result["authority"] == {"selection": False, "allocation": False, "deployment": False, "orders": False, "trades": False}
    assert result["status"] == "PROVISIONAL_PENDING_D3_D5_AND_OWNER_DECISION"


def test_unavailable_point_fails_closed():
    d1 = _load("v6-modern-seven-point-v2-d1-public-result-2026-08-15.json")
    d1["point_results"][0]["status"] = "UNAVAILABLE"
    with pytest.raises(kit.V6FrontierDecisionKitError, match="R04 D1 unavailable"):
        kit.compose(
            d1,
            _load("v6-modern-seven-point-v2-d2-public-result-2026-08-15.json"),
            _load("d4-v6-seven-point-deep-history-v3-public-aggregate-2026-08-15.json"),
            _load("strategic-instrument-transition-d3b-readiness-2026-08-14.json"),
            _load("strategic-instrument-transition-d3c-readiness-2026-08-14.json"),
        )


def test_completed_d3_requires_successor():
    d3b = _load("strategic-instrument-transition-d3b-readiness-2026-08-14.json")
    d3c = _load("strategic-instrument-transition-d3c-readiness-2026-08-14.json")
    d3b["slots_satisfying_gate"] = d3b["enabled_slots"]
    d3b["controls"]["instrument_admission_granted"] = True
    d3c["gates"]["owner_specific_transition_calculation"] = "completed"
    with pytest.raises(kit.V6FrontierDecisionKitError, match="successor kit"):
        kit.compose(
            _load("v6-modern-seven-point-v2-d1-public-result-2026-08-15.json"),
            _load("v6-modern-seven-point-v2-d2-public-result-2026-08-15.json"),
            _load("d4-v6-seven-point-deep-history-v3-public-aggregate-2026-08-15.json"),
            d3b,
            d3c,
        )


def test_publisher_hash_enforcement(monkeypatch):
    filename, _ = publisher.INPUTS["d1_modern"]
    monkeypatch.setitem(publisher.INPUTS, "d1_modern", (filename, "0" * 64))
    with pytest.raises(ValueError, match="D1_modern SHA-256 differs".replace("D1", "d1")):
        publisher._read_bound("d1_modern")


def test_publisher_rejects_weight_mutation(monkeypatch):
    changed = dict(kit.modern.POINT_WEIGHTS)
    changed["R04"] = (0.0,) * 6
    monkeypatch.setattr(kit.modern, "POINT_WEIGHTS", changed)
    with pytest.raises(ValueError, match="authenticated rational declaration"):
        publisher._validate_declared_weights()


def test_publication_is_byte_deterministic(tmp_path, monkeypatch):
    json_path = tmp_path / "kit.json"
    memo_path = tmp_path / "kit.md"
    monkeypatch.setattr(publisher, "OUTPUT_JSON", json_path)
    monkeypatch.setattr(publisher, "OUTPUT_MEMO", memo_path)
    publisher.main()
    first = (json_path.read_bytes(), memo_path.read_bytes())
    memo = first[1].decode("ascii")
    assert "## Exact Six-Sleeve Composition" in memo
    assert "95% clustered interval" in memo
    assert "## Modern Conditional Envelopes" in memo
    assert "at most one non-overlapping complete window" in memo
    assert "provisional knee region" in memo
    publisher.main()
    assert (json_path.read_bytes(), memo_path.read_bytes()) == first

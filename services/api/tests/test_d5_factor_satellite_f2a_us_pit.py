from __future__ import annotations

import importlib.util
import pathlib

import pytest

from app.fund_policy import d5_factor_satellite_f2a_us_pit as f2a
from app.fund_policy import d5_factor_satellite_f2a_us_pit_data as data


RUNNER_PATH = pathlib.Path(__file__).resolve().parents[1] / "scripts/run_d5_factor_satellite_f2a_us_pit_v1.py"


def _runner():
    spec = importlib.util.spec_from_file_location("f2a_runner_test", RUNNER_PATH)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


def _raw_rows(n=60):
    return [{
        "ticker": f"T{i:03d}",
        "value_components": {"a": i, "b": i * 2},
        "quality_components": {"c": i * 3, "d": i * 4},
        "momentum": n - i,
    } for i in range(n)]


def test_literal_qv_and_common_universe():
    scored = f2a.score_common_universe(_raw_rows())
    assert len(scored) == 60
    assert scored[0]["qv_score"] < scored[-1]["qv_score"]
    assert scored[0]["momentum_score"] > scored[-1]["momentum_score"]


def test_qv_requires_two_value_and_two_quality_components():
    rows = _raw_rows()
    rows[0]["quality_components"] = {"c": 1.0}
    assert "T000" not in {row["ticker"] for row in f2a.score_common_universe(rows)}


def test_ineligible_rows_do_not_change_eligible_scores():
    rows = _raw_rows()
    baseline = f2a.score_common_universe(rows)
    rows.append({
        "ticker": "OUTLIER", "value_components": {"a": 1e12, "b": 1e12},
        "quality_components": {"c": 1e12, "d": 1e12}, "momentum": None,
    })
    assert f2a.score_common_universe(rows) == baseline


def test_weights_are_long_only_and_ties_use_ticker_not_outcome():
    rows = [{"ticker": f"T{i:03d}", "qv_score": 1.0, "momentum_score": i} for i in range(36)]
    result = f2a.construct_weights(rows, "qv_long_only")
    assert result is not None
    assert set(result["candidate_weights"]) == {f"T{i:03d}" for i in range(24, 36)}
    assert sum(result["candidate_weights"].values()) == pytest.approx(1)
    assert all(weight >= 0 for weight in result["candidate_weights"].values())


def test_both_factors_receive_identical_comparator():
    scored = f2a.score_common_universe(_raw_rows())
    qv = f2a.construct_weights(scored, "qv_long_only")
    mom = f2a.construct_weights(scored, "global_momentum")
    assert qv and mom and qv["benchmark_weights"] == mom["benchmark_weights"]


def test_missing_outcome_censors_frozen_anchor_without_changing_membership():
    scored = f2a.score_common_universe(_raw_rows())
    portfolio = f2a.construct_weights(scored, "qv_long_only")
    outcomes = {row["ticker"]: 0.01 for row in scored}
    outcomes.pop("T000")
    assert portfolio and f2a.attach_outcomes(portfolio, outcomes) is None


def test_next_session_nonfills_are_removed_without_using_returns():
    scored = f2a.score_common_universe(_raw_rows())
    portfolio = f2a.construct_weights(scored, "qv_long_only")
    outcomes = {row["ticker"]: 0.01 for row in scored}
    fills = set(outcomes) - {"T000", "T001"}
    result = f2a.attach_outcomes(portfolio, outcomes, fills)
    assert result is not None
    assert "T000" not in result["benchmark_weights"]
    assert sum(result["benchmark_weights"].values()) == pytest.approx(1)


def test_excessive_next_session_nonfills_censor_anchor():
    scored = f2a.score_common_universe(_raw_rows())
    portfolio = f2a.construct_weights(scored, "qv_long_only")
    outcomes = {row["ticker"]: 0.01 for row in scored}
    assert f2a.attach_outcomes(portfolio, outcomes, set(list(outcomes)[:10])) is None


def test_falsification_requires_both_halves_and_two_x_cost_positive():
    positive = f2a.summarize_series([0.01] * 24, [0.001] * 24, factor_class="qv_long_only")
    assert positive["falsification_passed"] is True
    failed = f2a.summarize_series([0.01] * 12 + [-0.01] * 12, [0.0] * 24, factor_class="qv_long_only")
    assert failed["falsification_passed"] is False


def test_cost_differential_can_credit_cheaper_candidate():
    result = f2a.summarize_series([0.0] * 24, [-0.001] * 24, factor_class="qv_long_only")
    assert result["annualized_active_return"] > 0


def test_value_denominator_uses_raw_nominal_close():
    filing = {"sharesbas": 10.0, "netdebt": 0.0, "ebitda": 20.0, "fcf": 10.0, "revenue": 50.0}
    values = data.value_components(filing, 5.0)
    assert values == {"ebitda_ev": 0.4, "fcf_mc": 0.2, "sales_yield": 1.0}


def test_data_adapter_declares_only_three_allowed_tables():
    assert data.ALLOWED_TABLES == {"sharadar_sep", "sharadar_sf1", "sharadar_tickers"}
    source = pathlib.Path(data.__file__).read_text(encoding="utf-8")
    for forbidden in ("factor_pod_series", "merger_arb_deals", "screen_results", "portfolio_positions"):
        assert forbidden not in source


def test_maturity_requires_next_session_plus_forward_window():
    runner = _runner()
    assert runner._monthly_anchors("2026-06", __import__("datetime").date(2026, 8, 8)) == [
        "2026-06-02", "2026-07-02"
    ]


def test_atomic_claim_is_single_winner(tmp_path, monkeypatch):
    runner = _runner()
    monkeypatch.setattr(runner, "PRIVATE_ROOT", tmp_path / "private")
    monkeypatch.setattr(runner, "CLAIM", tmp_path / "private/.execution-claimed")
    runner._claim_execution()
    with pytest.raises(FileExistsError):
        runner._claim_execution()


def test_dose_grid_is_complete_and_scales_by_equity_sleeve():
    rows = f2a.dose_diagnostics([0.01, -0.005] * 12)
    assert len(rows) == 70
    largest = next(row for row in rows if row["point_id"] == "R16" and row["dose_bps_of_equity"] == 5000)
    assert largest["satellite_nav_weight"] == pytest.approx(13 / 30)


@pytest.mark.parametrize("field", ["qv", "momentum", "unknown"])
def test_undeclared_factor_classes_fail(field):
    with pytest.raises(ValueError, match="unsupported"):
        f2a.construct_weights([], field)

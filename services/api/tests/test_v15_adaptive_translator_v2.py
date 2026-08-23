import numpy as np
import pytest

from app.fund_policy.v15_adaptive_translator_v2 import (
    SLEEVES, anchor_weights, band_trigger, central_returns, choose_transfer, drift, execute_rebalance,
    outcome_column, payout_proxy, shrunk_covariance, trade_cost,
)


def test_payout_proxy_uses_total_over_price_growth():
    rows = {}
    for index in range(13):
        month = f"2002-{index + 1:02d}" if index < 12 else "2003-01"
        rows[month] = {"SPY": (100.0, 100.0 * (1.02 ** (index / 12))), "EFA": (100.0, 100.0 * (1.02 ** (index / 12)))}
    assert payout_proxy(rows)["2003-01"] == pytest.approx(0.02)


def test_expected_return_map_reconciles_linker_and_nominal_carry():
    result = central_returns(payout=.02, payout_median=.018, inflation=.02, nominal_yield=.03, cash_rate=.02)
    assert result[1] == result[2] == pytest.approx(.0291)
    assert result[0] > result[5]


def test_candidate_is_matched_risk_and_long_only():
    history = np.tile(np.asarray((.01, .002, .002, .003, .004, .001)), (12, 1))
    history += np.arange(12)[:, None] * np.asarray((.001, -.0001, .0001, .0002, -.0002, 0))
    covariance = shrunk_covariance(history)
    result = choose_transfer((.4, .2, .1, .1, .1, .1), (.10, .01, .01, .01, .01, .01), covariance)
    assert result["status"] == "TRANSFER"
    assert min(result["target"]) >= 0


def test_band_and_drift_recurrence():
    anchor = np.asarray((.5, .5, 0, 0, 0, 0))
    moved = drift(anchor, (.1, 0, 0, 0, 0, 0))
    assert moved[0] > .5
    assert band_trigger(moved, anchor, "2002-01")
    assert not band_trigger(anchor, anchor, "2002-02")


def test_rebalance_charges_current_trade_cost_exactly_once():
    pretrade = np.asarray((.45, .25, .10, .05, .05, .10))
    target = np.asarray((.40, .30, .10, .05, .05, .10))
    returns = np.asarray((.02, .01, 0, 0, 0, 0))

    net_return, next_weights, turnover, cost = execute_rebalance(pretrade, target, returns)

    assert turnover == pytest.approx(.05)
    assert cost == pytest.approx(trade_cost(pretrade, target))
    assert net_return == pytest.approx(float(target @ returns) - cost)
    assert next_weights.sum() == pytest.approx(1.0)


def test_outcome_column_adapts_the_nominal_bond_schema_name():
    assert outcome_column("global_equity") == "return_global_equity"
    assert outcome_column("nominal_bonds") == "return_nominal_government_bonds"


def test_anchor_weights_preserves_canonical_frontier_names():
    weights = anchor_weights(SLEEVES, (.4, .2, .1, .1, .1, .1))
    assert weights.tolist() == pytest.approx([.4, .2, .1, .1, .1, .1])

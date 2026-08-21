import math

import numpy as np

from app.fund_policy.adaptive_policy_challenger_v1 import (
    candidate_signal, crps, normalize_shadow, one_way_turnover,
    path_cagr, summarize_active,
)


def test_shadow_normalization_and_turnover():
    weights = normalize_shadow({
        "global_equity": .4, "nominal_bonds": .2,
        "inflation_linked_bonds": .1, "cash": .1,
    })
    assert np.allclose(weights, [.5, .375, .125])
    assert math.isclose(one_way_turnover(np.array([.5, .5, 0]), np.array([.6, .3, .1])), .2)


def test_path_cagr_charges_transition_cost_once():
    paths = np.array([[[.1, 0, 0], [.1, 0, 0]]])
    result = path_cagr(paths, np.array([1., 0., 0.]), cost=.01)
    assert np.allclose(result, [(.99 * 1.1 * 1.1) ** .5 - 1])


def test_signal_requires_both_mean_and_uncertainty_margin():
    assert candidate_signal(np.array([.005, .015, .01]))
    assert not candidate_signal(np.array([-.10, .12, .01]))


def test_crps_rewards_sharper_correct_distribution():
    assert crps([-.01, 0, .01], 0) < crps([-.10, 0, .10], 0)


def test_summary_excludes_abstentions_from_calibration():
    rows = [
        {"acted": False, "actual_regret": 0, "crps": 0, "covered_90": True},
        {"acted": True, "actual_regret": .02, "crps": .01, "covered_90": True},
    ]
    summary = summarize_active(rows)
    assert summary["action_count"] == 1
    assert summary["mean_regret"] == .02

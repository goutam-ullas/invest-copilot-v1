import math

import pytest

from app.fund_policy.forward_regime_foundation_v1 import CORE_STATES
from app.fund_policy.regime_probability_v1 import (
    analogue_successor_forecast,
    classify_core_state,
    dirichlet_marginal_intervals,
    jeffreys_climatology,
    joint_probabilities,
    multiclass_brier_loss,
    multiclass_log_loss,
    persistence_forecast,
    transition_matrix,
    walk_forward_null_forecasts,
)


def _scores(growth, gap, trend, persistent=0):
    return {
        "short_growth_score": growth,
        "inflation_gap_score": gap,
        "inflation_trend_score": trend,
        "persistent_growth_score": persistent,
    }


@pytest.mark.parametrize(("scores", "expected"), [
    (_scores(-.5, .5, 0), "stagflation"),
    (_scores(-.5, .49, .5), "stagflation"),
    (_scores(-.5, 0, 1), "deflationary_contraction"),
    (_scores(0, 0, 0, -.5), "prolonged_low_real_growth"),
    (_scores(.5, .5, 0), "inflationary_growth"),
    (_scores(.5, 0, .5), "inflationary_growth"),
    (_scores(.5, .49, .49), "productivity_disinflationary_growth"),
    (_scores(.49, .49, .49), "ordinary_normalization"),
])
def test_exact_core_state_boundaries(scores, expected):
    assert classify_core_state(scores) == expected


def test_classifier_rejects_missing_or_nonfinite_scores():
    scores = _scores(0, 0, 0)
    scores.pop("inflation_trend_score")
    with pytest.raises(ValueError, match="score set"):
        classify_core_state(scores)
    with pytest.raises(ValueError, match="finite"):
        classify_core_state(_scores(math.nan, 0, 0))


def test_jeffreys_climatology_is_positive_and_normalized():
    probabilities = jeffreys_climatology(
        ["ordinary_normalization"] * 3, CORE_STATES
    )
    assert sum(probabilities.values()) == pytest.approx(1)
    assert all(value > 0 for value in probabilities.values())
    assert probabilities["ordinary_normalization"] > probabilities["stagflation"]


def test_transition_persistence_uses_only_latest_row():
    labels = [
        "ordinary_normalization", "ordinary_normalization", "stagflation",
        "stagflation", "ordinary_normalization",
    ]
    matrix = transition_matrix(labels, CORE_STATES)
    forecast = persistence_forecast("stagflation", matrix)
    assert sum(forecast.values()) == pytest.approx(1)
    assert forecast["ordinary_normalization"] > forecast["inflationary_growth"]


def test_scores_reward_probability_on_realized_state():
    good = {state: .02 for state in CORE_STATES}
    good["ordinary_normalization"] = .9
    bad = dict(good)
    bad["ordinary_normalization"], bad["stagflation"] = .02, .9
    assert multiclass_log_loss(good, "ordinary_normalization") < multiclass_log_loss(
        bad, "ordinary_normalization"
    )
    assert multiclass_brier_loss(good, "ordinary_normalization") < multiclass_brier_loss(
        bad, "ordinary_normalization"
    )


def test_joint_probability_fails_closed_without_measured_overlays():
    core = jeffreys_climatology([], CORE_STATES)
    with pytest.raises(ValueError, match="unavailable"):
        joint_probabilities(core, None, None)


def test_joint_probability_is_exactly_24_states_when_complete():
    core = jeffreys_climatology([], CORE_STATES)
    joint = joint_probabilities(
        core,
        {"normal": .8, "stressed": .2},
        {"conventional": .75, "fiscal_dominance": .25},
    )
    assert len(joint) == 24
    assert sum(joint.values()) == pytest.approx(1)


def test_walk_forward_nulls_are_issued_from_prior_labels_only():
    labels = list(CORE_STATES) * 11
    rows = walk_forward_null_forecasts(
        labels, CORE_STATES, minimum_training_transitions=60
    )
    assert len(rows) == 5
    assert rows[0]["target_index"] == 61
    assert rows[0]["outcome"] == CORE_STATES[1]
    assert rows[0]["latest_training_state"] == CORE_STATES[0]
    assert rows[0]["selected_best_null"] == "climatology"
    for row in rows:
        for probabilities in row["forecasts"].values():
            assert sum(probabilities.values()) == pytest.approx(1.0)


def test_walk_forward_nulls_reject_insufficient_history():
    with pytest.raises(ValueError, match="insufficient"):
        walk_forward_null_forecasts(
            list(CORE_STATES), CORE_STATES, minimum_training_transitions=60
        )


def test_analogue_forecast_uses_nearest_prior_successors():
    zeros = _scores(0, 0, 0, 0)
    far = _scores(4, 4, 4, 4)
    forecast = analogue_successor_forecast(
        [zeros, zeros, far, far],
        ["stagflation", "stagflation", "ordinary_normalization", "ordinary_normalization"],
        zeros,
        CORE_STATES,
        neighbor_count=2,
    )
    assert forecast["stagflation"] > forecast["ordinary_normalization"]
    assert sum(forecast.values()) == pytest.approx(1)


def test_analogue_forecast_rejects_misaligned_inputs():
    with pytest.raises(ValueError, match="differ"):
        analogue_successor_forecast(
            [_scores(0, 0, 0)], [], _scores(0, 0, 0), CORE_STATES
        )


def test_dirichlet_intervals_are_deterministic_and_ordered():
    counts = {state: index for index, state in enumerate(CORE_STATES)}
    first = dirichlet_marginal_intervals(counts, CORE_STATES, draws=500, seed=7)
    second = dirichlet_marginal_intervals(counts, CORE_STATES, draws=500, seed=7)
    assert first == second
    assert all(0 < item["lower_90"] < item["upper_90"] < 1 for item in first.values())

import math

import pytest

from app.fund_policy.pit_v3_execution import (
    LOSS_ORDER,
    build_outer_fold_plan,
    cluster_loss_differentials,
    evaluate_evidence_gate,
    exact_one_sided_sign_test,
    fit_training_statistics,
    holm_bonferroni,
    reconstruct_as_known,
    standardized_six_sleeve_loss,
)


def _months(start_year, start_month, count):
    start = start_year * 12 + start_month - 1
    return [f"{index // 12:04d}-{index % 12 + 1:02d}" for index in range(start, start + count)]


def _ordered_row(offset=0.0):
    return {name: float(index) + offset for index, name in enumerate(LOSS_ORDER, start=1)}


def test_known_by_reconstruction_uses_only_revisions_available_at_cutoff():
    rows = [
        {"series_id": "growth", "observation_period": "2020-01", "available_at": "2020-02-01T00:00:00Z", "revision_id": "v1", "value": 1.0},
        {"series_id": "growth", "observation_period": "2020-01", "available_at": "2020-04-01T00:00:00Z", "revision_id": "v2", "value": 9.0},
        {"series_id": "growth", "observation_period": "2020-02", "available_at": "2020-03-01T00:00:00Z", "revision_id": "v1", "value": 2.0},
    ]
    assert reconstruct_as_known(rows, cutoff="2020-03-15T00:00:00Z") == [
        {"series_id": "growth", "observation_period": "2020-01", "available_at": "2020-02-01T00:00:00Z", "revision_id": "v1", "value": 1.0},
        {"series_id": "growth", "observation_period": "2020-02", "available_at": "2020-03-01T00:00:00Z", "revision_id": "v1", "value": 2.0},
    ]


def test_known_by_reconstruction_rejects_ambiguous_latest_release():
    rows = [
        {"series_id": "x", "observation_period": "2020-01", "available_at": "2020-02-01T00:00:00Z", "revision_id": "a", "value": 1.0},
        {"series_id": "x", "observation_period": "2020-01", "available_at": "2020-02-01T00:00:00Z", "revision_id": "b", "value": 2.0},
    ]
    with pytest.raises(ValueError, match="ambiguous"):
        reconstruct_as_known(rows, cutoff="2020-03-01T00:00:00Z")


def test_fold_plan_purges_unmatured_training_labels_and_isolates_holdout():
    months = _months(2000, 1, 216)
    episodes = [
        {"episode_id": "mature", "scenario_id": "goldilocks", "start_period": "2008-01", "end_period": "2008-02", "outcome_end_period": "2009-01", "label_available_period": "2009-02"},
        {"episode_id": "unmatured", "scenario_id": "reflation", "start_period": "2009-12", "end_period": "2009-12", "outcome_end_period": "2010-12", "label_available_period": "2011-01"},
        {"episode_id": "test", "scenario_id": "stagflation", "start_period": "2010-02", "end_period": "2010-03", "outcome_end_period": "2011-02", "label_available_period": "2011-03"},
        {"episode_id": "holdout", "scenario_id": "recession_disinflation", "start_period": "2016-02", "end_period": "2016-03", "outcome_end_period": "2017-02", "label_available_period": "2017-03"},
    ]
    result = build_outer_fold_plan(months, episodes)
    first = result["folds"][0]
    assert first["training_cutoff_period"] == "2009-12"
    assert first["training_episode_ids"] == ["mature"]
    assert first["test_episode_ids"] == ["test"]
    assert result["final_holdout"] == {"start_period": "2016-01", "end_period": "2017-12", "complete_episode_ids": ["holdout"], "incomplete_episode_ids": [], "opened": False}
    assert result["controls"]["outcome_values_accessed"] is False


def test_fold_plan_rejects_boundary_crossing_test_episode():
    months = _months(2000, 1, 168)
    episode = {"episode_id": "cross", "scenario_id": "goldilocks", "start_period": "2011-12", "end_period": "2012-02", "outcome_end_period": "2012-12", "label_available_period": "2013-01"}
    result = build_outer_fold_plan(months, [episode])
    assert all("cross" not in fold["test_episode_ids"] for fold in result["folds"])


def test_fold_plan_keeps_outcomes_out_of_holdout_and_marks_unmatured_holdout_episodes():
    months = _months(2000, 1, 192)
    episodes = [
        {"episode_id": "development_overlap", "scenario_id": "goldilocks", "start_period": "2013-12", "end_period": "2013-12", "outcome_end_period": "2014-12", "label_available_period": "2015-01"},
        {"episode_id": "complete_holdout", "scenario_id": "reflation", "start_period": "2014-02", "end_period": "2014-02", "outcome_end_period": "2015-02", "label_available_period": "2015-03"},
        {"episode_id": "incomplete_holdout", "scenario_id": "stagflation", "start_period": "2015-10", "end_period": "2015-10", "outcome_end_period": "2016-10", "label_available_period": "2016-11"},
    ]
    result = build_outer_fold_plan(months, episodes)
    assert all("development_overlap" not in fold["test_episode_ids"] for fold in result["folds"])
    assert result["final_holdout"]["complete_episode_ids"] == ["complete_holdout"]
    assert result["final_holdout"]["incomplete_episode_ids"] == ["incomplete_holdout"]


def test_training_statistics_and_six_sleeve_loss_golden_case():
    stats = fit_training_statistics([_ordered_row(0), _ordered_row(2)])
    assert tuple(stats) == LOSS_ORDER
    assert all(math.isclose(item["sample_scale_ddof_1"], math.sqrt(2)) for item in stats.values())
    prediction = {name: stats[name]["mean"] for name in LOSS_ORDER}
    assert standardized_six_sleeve_loss(_ordered_row(1), prediction, stats) == 0.0
    assert math.isclose(standardized_six_sleeve_loss(_ordered_row(3), prediction, stats), 2.0)


def test_training_statistics_rejects_reordered_or_zero_scale_rows():
    reordered = dict(reversed(list(_ordered_row().items())))
    with pytest.raises(ValueError, match="ordered loss vector"):
        fit_training_statistics([reordered, reordered])
    with pytest.raises(ValueError, match="zero or non-finite"):
        fit_training_statistics([_ordered_row(), _ordered_row()])


def test_episode_clustering_uses_transitive_overlap_and_12_month_spacing():
    rows = [
        {"episode_id": "a", "start_period": "2000-01", "outcome_end_period": "2001-01", "loss_differential": 1.0},
        {"episode_id": "b", "start_period": "2000-12", "outcome_end_period": "2001-12", "loss_differential": 3.0},
        {"episode_id": "c", "start_period": "2001-11", "outcome_end_period": "2002-11", "loss_differential": 5.0},
        {"episode_id": "d", "start_period": "2004-01", "outcome_end_period": "2005-01", "loss_differential": -2.0},
    ]
    assert cluster_loss_differentials(rows) == [
        {"cluster_number": 1, "episode_ids": ["a", "b", "c"], "mean_loss_differential": 3.0},
        {"cluster_number": 2, "episode_ids": ["d"], "mean_loss_differential": -2.0},
    ]


def test_episode_clustering_treats_exactly_12_month_spacing_as_nonoverlapping():
    rows = [
        {"episode_id": "a", "start_period": "2000-01", "outcome_end_period": "2001-01", "loss_differential": 1.0},
        {"episode_id": "b", "start_period": "2001-01", "outcome_end_period": "2002-01", "loss_differential": 2.0},
    ]
    assert cluster_loss_differentials(rows) == [
        {"cluster_number": 1, "episode_ids": ["a"], "mean_loss_differential": 1.0},
        {"cluster_number": 2, "episode_ids": ["b"], "mean_loss_differential": 2.0},
    ]


def test_exact_sign_test_golden_values_and_degenerate_abstention():
    assert exact_one_sided_sign_test([1, 1, 1, 1, 1])["raw_p_value"] == 0.03125
    tied = exact_one_sided_sign_test([1, 1, 1, 1, 0, 0])
    assert tied["effective_non_tied_clusters"] == 4
    assert tied["raw_p_value"] == 1.0
    assert tied["abstain"] is True


def test_holm_golden_order_ties_and_stop_rule():
    result = holm_bonferroni({
        "training_mean|goldilocks|12": 0.01,
        "training_mean|reflation|12": 0.02,
        "training_mean|stagflation|12": 0.02,
        "training_mean|recession_disinflation|12": 0.20,
    })
    assert [row["hypothesis_id"] for row in result] == [
        "training_mean|goldilocks|12", "training_mean|reflation|12",
        "training_mean|stagflation|12", "training_mean|recession_disinflation|12",
    ]
    assert [row["reject"] for row in result] == [True, False, False, False]


def test_evidence_gate_is_review_only_and_abstains_on_any_shortfall():
    passed = evaluate_evidence_gate(outer_fold_count=3, training_episode_count=8, oos_episode_count=5, final_holdout_episode_count=2, effective_oos_cluster_count=5, aggregate_effective_oos_cluster_count=20)
    assert passed == {"passed": True, "failures": [], "disposition": "eligible_for_statistical_review_only", "admission_authorized": False, "allocation_authorized": False}
    failed = evaluate_evidence_gate(outer_fold_count=2, training_episode_count=8, oos_episode_count=5, final_holdout_episode_count=2, effective_oos_cluster_count=4, aggregate_effective_oos_cluster_count=19)
    assert failed["passed"] is False
    assert failed["disposition"] == "abstain"
    assert failed["failures"] == ["outer_fold_count", "effective_oos_cluster_count", "aggregate_effective_oos_cluster_count"]

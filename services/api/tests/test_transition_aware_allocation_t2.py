import json
import math

import numpy as np
import pytest

from app.fund_policy.transition_aware_allocation_t2 import (
    T2Error, _binary_objective_gradient_hessian,
    _multinomial_objective_gradient_hessian, achieved_power, bootstrap_summary,
    brier, climatology, conditional_climatology, fit_binary, fit_multinomial,
    half_year_units, mask_successor,
    predict,
)
from scripts import run_transition_t2_v1 as script
from app.fund_policy.transition_aware_allocation_t1_labels import STATE_ORDER, month_end, shift_month
from app.fund_policy.transition_aware_allocation_t2_runner import (
    _claim_summary, run_probability_falsification, select_distinct_successor_episodes,
)


def test_binary_fit_is_deterministic_and_separates_signal():
    x = [[-2.0], [-1.0], [-0.5], [0.5], [1.0], [2.0]]
    y = [0, 0, 0, 1, 1, 1]
    first = fit_binary(x, y)
    second = fit_binary(x, y)
    assert np.array_equal(first.coefficients, second.coefficients)
    assert predict(first, [-1.5])[1] < predict(first, [1.5])[1]
    assert 0.02 <= predict(first, [-1.5])[1] <= 0.98


def test_multinomial_reference_fit_and_probabilities():
    x = [[float(index), float(index % 2)] for index in range(20)]
    y = [index % 4 for index in range(20)]
    model = fit_multinomial(x, y, 4)
    probabilities = predict(model, [3.0, 1.0])
    assert probabilities.sum() == pytest.approx(1.0)
    assert all(value >= 0.02 / (4 * 0.98) for value in probabilities)


def test_zero_variance_feature_is_safe():
    model = fit_binary([[1.0], [1.0], [1.0], [1.0]], [0, 1, 0, 1])
    assert predict(model, [1.0]).tolist() == pytest.approx([0.5, 0.5])


def test_climatology_uses_jeffreys_half_counts():
    assert climatology([0, 0, 1], 2).tolist() == pytest.approx([0.625, 0.375])
    floored = climatology([0] * 1000, 4)
    assert floored.min() > 0.0
    assert floored.sum() == pytest.approx(1.0)


def test_successor_mask_excludes_origin_and_renormalizes():
    result = mask_successor([0.1, 0.2, 0.3, 0.4], 2)
    assert result[2] == 0.0
    assert result.sum() == pytest.approx(1.0)


def test_successor_null_uses_four_class_clip_before_mask():
    matching = [1] * 100 + [2]
    required = mask_successor(climatology(matching, 4), 0)
    wrong_order = conditional_climatology(matching, classes=4, excluded=0)
    assert required.sum() == pytest.approx(1.0)
    assert not np.allclose(required, wrong_order)


def test_binary_brier_uses_event_probability_once():
    assert brier([0.3, 0.7], 1) == pytest.approx(0.09)
    assert brier([0.3, 0.7], 0) == pytest.approx(0.49)


def test_half_year_blocks_require_three_scores():
    rows = [
        {"origin_month": "2020-01", "paired_skill": 1.0},
        {"origin_month": "2020-02", "paired_skill": 2.0},
        {"origin_month": "2020-03", "paired_skill": 3.0},
        {"origin_month": "2020-07", "paired_skill": 4.0},
    ]
    units, missing = half_year_units(rows, ["2020-01", "2020-02", "2020-03", "2020-07", "2021-01"])
    assert units == [2.0]
    assert missing == [
        {"block": "2020-H2", "scored_origins": 1},
        {"block": "2021-H1", "scored_origins": 0},
    ]


def test_all_abstention_period_reports_zero_score_blocks():
    summary = _claim_summary([], "current_state", ["2020-01", "2020-07"])
    assert summary["missing_half_year_blocks"] == [
        {"block": "2020-H1", "scored_origins": 0},
        {"block": "2020-H2", "scored_origins": 0},
    ]


def test_successor_episode_selection_keeps_latest_issue_before_start():
    base = {
        "origin_state_index": 0, "successor_state": "growth_rising__inflation_rising",
        "episode_start_month": "2020-06", "paired_skill": 0.1,
    }
    selected = select_distinct_successor_episodes([
        {**base, "origin_month": "2020-03"},
        {**base, "origin_month": "2020-05", "paired_skill": 0.2},
    ])
    assert len(selected) == 1
    assert selected[0]["selected_issue_month"] == "2020-05"
    assert selected[0]["paired_skill"] == 0.2


def test_bootstrap_is_deterministic_and_power_zero_variance_undefined():
    first = bootstrap_summary([0.1, 0.2, 0.3], observed_mean=0.2)
    second = bootstrap_summary([0.1, 0.2, 0.3], observed_mean=0.2)
    assert first == second
    assert achieved_power(10, 0.0, 0.1) == "UNDEFINED"
    assert 0.0 <= achieved_power(10, 0.2, 0.1) <= 1.0


def test_invalid_training_rows_fail_closed():
    with pytest.raises(T2Error):
        fit_binary([[1.0]], [2])
    with pytest.raises(T2Error):
        fit_multinomial([], [], 4)


@pytest.mark.parametrize("kind", ["binary", "multinomial"])
def test_analytic_gradient_matches_finite_difference(kind):
    design = np.array([[1.0, -1.0, 0.5], [1.0, 0.0, -0.5], [1.0, 1.0, 1.5]])
    epsilon = 1e-6
    if kind == "binary":
        theta = np.array([0.1, -0.2, 0.3])
        labels = np.array([0.0, 1.0, 1.0])
        objective = lambda value: _binary_objective_gradient_hessian(value, design, labels)
    else:
        theta = np.linspace(-0.2, 0.3, 9)
        labels = np.array([0, 1, 3])
        objective = lambda value: _multinomial_objective_gradient_hessian(value, design, labels, 4)
    analytic = objective(theta)[1]
    numeric = np.zeros_like(theta)
    for index in range(len(theta)):
        plus, minus = theta.copy(), theta.copy()
        plus[index] += epsilon
        minus[index] -= epsilon
        numeric[index] = (objective(plus)[0] - objective(minus)[0]) / (2 * epsilon)
    assert analytic == pytest.approx(numeric, abs=1e-7)


def test_one_shot_script_refuses_existing_output(tmp_path, monkeypatch):
    output = tmp_path / "result.json"
    output.write_text("existing", encoding="ascii")
    monkeypatch.setattr(script, "OUTPUT", output)
    monkeypatch.setattr(script, "PUBLIC_RECEIPT", tmp_path / "receipt.json")
    monkeypatch.setattr(script, "PUBLIC_PENDING", tmp_path / "pending.json")
    (tmp_path / "receipt.json").write_text("existing", encoding="ascii")
    with pytest.raises(ValueError, match="one-shot"):
        script.main()


def test_publication_only_recovery_uses_pending_receipt(tmp_path, monkeypatch):
    output = tmp_path / "result.json"
    pending = tmp_path / "pending.json"
    public_path = tmp_path / "public.json"
    result = {
        "summaries": {"current_state": {"status": "SCORED"}}, "abstentions": {},
        "portfolio_family": {"status": "ABSTAIN"},
        "external_validity_diagnostics": {"selection_or_rescue_authority": False},
        "historical_disposition": "INSUFFICIENT_POWER_CONTINUE_ZERO_WEIGHT_PROSPECTIVE_LEDGER",
        "score_rows": {"private": []},
    }
    authority = {
        "historical_probability_scoring": True, "portfolio_outcomes": False,
        "selection": False, "allocation": False, "deployment": False,
        "orders": False, "trades": False, "automatic_portfolio_use": False,
    }
    private = {
        "schema_version": "1.0", "artifact": "transition_aware_t2_probability_falsification_v1",
        "owner_profile_id": "pilot_project_owner_personal_fund", "input_hashes": {},
        "result": result, "authority": authority,
    }
    private["result_sha256"] = script.canonical_hash(private)
    output.write_text(json.dumps(private), encoding="ascii")
    public = script.build_public_receipt(private)
    pending.write_text(json.dumps(public), encoding="ascii")
    monkeypatch.setattr(script, "OUTPUT", output)
    monkeypatch.setattr(script, "PUBLIC_PENDING", pending)
    monkeypatch.setattr(script, "PUBLIC_RECEIPT", public_path)
    script.recover_publication_only()
    assert public_path.is_file()
    assert not pending.exists()


@pytest.mark.parametrize("field", [
    "summaries", "historical_disposition", "authority", "owner_profile_id", "private_result_sha256",
])
def test_publication_recovery_rejects_pending_mutations(tmp_path, monkeypatch, field):
    output = tmp_path / "result.json"
    pending = tmp_path / "pending.json"
    public_path = tmp_path / "public.json"
    authority = {
        "historical_probability_scoring": True, "portfolio_outcomes": False,
        "selection": False, "allocation": False, "deployment": False,
        "orders": False, "trades": False, "automatic_portfolio_use": False,
    }
    private = {
        "schema_version": "1.0", "artifact": "transition_aware_t2_probability_falsification_v1",
        "owner_profile_id": "pilot_project_owner_personal_fund", "input_hashes": {},
        "result": {
            "summaries": {}, "abstentions": {}, "portfolio_family": {"status": "ABSTAIN"},
            "external_validity_diagnostics": {}, "historical_disposition": "X", "score_rows": {},
        },
        "authority": authority,
    }
    private["result_sha256"] = script.canonical_hash(private)
    output.write_text(json.dumps(private), encoding="ascii")
    public = script.build_public_receipt(private)
    public[field] = "MUTATED"
    unsigned = {key: value for key, value in public.items() if key != "receipt_sha256"}
    public["receipt_sha256"] = script.canonical_hash(unsigned)
    pending.write_text(json.dumps(public), encoding="ascii")
    monkeypatch.setattr(script, "OUTPUT", output)
    monkeypatch.setattr(script, "PUBLIC_PENDING", pending)
    monkeypatch.setattr(script, "PUBLIC_RECEIPT", public_path)
    with pytest.raises(ValueError, match="differs"):
        script.recover_publication_only()


def test_authority_requires_exact_reviewed_implementation_set(tmp_path, monkeypatch):
    monkeypatch.setattr(script, "ROOT", tmp_path)
    review = tmp_path / "review.json"
    review.write_text("clean", encoding="ascii")
    implementation_hashes = {}
    for relative in script.IMPLEMENTATION_PATHS:
        path = tmp_path / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(relative, encoding="ascii")
        implementation_hashes[relative] = script.file_hash(path)
    authority = {
        "schema_version": "1.0", "artifact": "transition_aware_t2_execution_authority_v1",
        "owner_profile_id": "pilot_project_owner_personal_fund",
        "decision": "APPROVED_ONE_PROBABILITY_ONLY_HISTORICAL_RUN",
        "implementation_hashes": implementation_hashes,
        "independent_review": {
            "path": "review.json", "sha256": script.file_hash(review), "verdict": "CLEAN",
            "severity_counts": {"P0": 0, "P1": 0, "P2": 0, "P3": 0},
        },
        "authority": {
            "implementation": True, "synthetic_testing": True,
            "one_historical_probability_run": True, "portfolio_outcomes": False,
            "allocation": False, "deployment": False, "orders": False, "trades": False,
        },
    }
    script.validate_authority(authority)
    authority["implementation_hashes"].pop(next(iter(implementation_hashes)))
    with pytest.raises(ValueError, match="implementation set"):
        script.validate_authority(authority)


def test_full_synthetic_falsification_reaches_all_claims_and_abstains_portfolio():
    panel_rows, label_rows, origin_rows = [], [], []
    for index in range(170):
        month = shift_month("2000-01", index)
        state_index = index % 4
        state = STATE_ORDER[state_index]
        successor = STATE_ORDER[(state_index + 1) % 4]
        panel_rows.append({
            "month": month, "complete": True,
            "information_cutoff": f"{month_end(month, 1).isoformat()}T21:00:00Z",
            "growth_12m": math.sin(index / 7),
            "growth_acceleration": math.cos(index / 9),
            "inflation_12m": index / 1000,
            "inflation_acceleration": math.sin(index / 11),
            "global_equity_momentum": math.cos(index / 13),
            "gold_relative_momentum": math.sin(index / 17),
            "commodity_momentum": math.cos(index / 19),
        })
        label_rows.append({
            "state_month": month, "resolved": True, "state": state,
            "cutoff": month_end(month, 3).isoformat(),
        })
        origin_rows.append({
            "origin_month": month, "resolved": True, "origin_state": state,
            "transition": True, "transition_start_offset": 1,
            "successor_state": successor,
        })
    result = run_probability_falsification(
        {"rows": panel_rows}, {"label_rows": label_rows, "origin_rows": origin_rows},
    )
    assert all(result["summaries"][claim]["status"] == "SCORED" for claim in result["summaries"])
    assert result["portfolio_family"] == {"status": "ABSTAIN", "reason": "D3_D7_COST_PACKAGE_UNAVAILABLE"}
    assert result["external_validity_diagnostics"]["selection_or_rescue_authority"] is False
    successor_rows = result["score_rows"]["successor_state_given_transition"]
    assert successor_rows
    assert all(row["episode_id"] and row["selected_issue_month"] < row["episode_start_month"] for row in successor_rows)

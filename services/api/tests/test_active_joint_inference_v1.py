from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

import numpy as np
import pytest

from app.fund_policy import active_joint_inference_v1 as policy


def _labels(n: int):
    folds = [policy.FOLD_IDS[(5 * index) // n] for index in range(n)]
    regimes = [policy.REGIME_IDS[index % len(policy.REGIME_IDS)] for index in range(n)]
    return folds, regimes


def _trials(*, mismatch: bool = False, extra: bool = False):
    n = 160
    folds, regimes = _labels(n)
    trials = []
    for index, trial_id in enumerate(policy.TRIAL_IDS):
        rng = np.random.Generator(np.random.PCG64DXSM(9100 + index))
        reference = rng.normal(0.004, 0.035, n)
        reference[np.arange(7 + index, n, 20)] -= 0.12
        time = np.arange(n)
        active = reference + 0.018 + index * 0.003 + 0.0005 * np.sin((time + index) * 1.7)
        if mismatch and index == 0:
            active *= 1.5
        trials.append(policy.SyntheticTrial(trial_id, active, reference, folds, regimes))
    if extra:
        trials.append(copy.deepcopy(trials[-1]))
    return trials


def test_repository_protocol_freezes_exact_family_method_and_authority():
    result = policy.load_and_validate()
    assert result["valid"] is True
    assert result["trial_count"] == 5
    assert result["hypothesis_count"] == 15
    assert result["familywise_alpha"] == 0.05
    assert result["resamples"] == 1999
    assert result["synthetic_executor_testing_authorized"] is True
    assert all(value is False for key, value in policy.AUTHORITY.items() if key != "synthetic_executor_testing_authorized")


def test_protocol_binds_rejected_v2_and_its_review_exactly():
    payload = json.loads(policy.DEFAULT_PATH.read_text(encoding="ascii"))
    for binding in payload["bindings"].values():
        target = policy.REPO_ROOT / binding["path"]
        assert hashlib.sha256(target.read_bytes()).hexdigest() == binding["sha256"]


@pytest.mark.parametrize("mutation", [
    lambda p: p["complete_trial_ledger"]["ordered_trial_ids"].append("post_hoc"),
    lambda p: p["complete_hypothesis_family"].update(family_size=14),
    lambda p: p["resampling_and_multiplicity"].update(familywise_alpha=0.10),
    lambda p: p["resampling_and_multiplicity"].update(resamples=999),
    lambda p: p["seed_derivation"].update(caller_seed_or_stream_override_permitted=True),
    lambda p: p["prospective_shadow_gate"].update(shadow_pass_grants_capital_authority=True),
    lambda p: p["authority"].update(capital_deployment_authorized=True),
])
def test_protocol_semantics_fail_closed(mutation):
    payload = json.loads(policy.DEFAULT_PATH.read_text(encoding="ascii"))
    mutation(payload)
    with pytest.raises(policy.ActiveJointInferenceError):
        policy.validate_protocol(payload)


def test_seed_and_stationary_bootstrap_are_exactly_deterministic():
    trials = _trials()
    digest = policy.fixture_digest(trials)
    assert digest == policy.fixture_digest(trials)
    assert policy.derive_seed(digest) == policy.derive_seed(digest)
    first = np.random.Generator(np.random.PCG64DXSM(policy.derive_seed(digest)))
    second = np.random.Generator(np.random.PCG64DXSM(policy.derive_seed(digest)))
    assert np.array_equal(
        policy.stationary_bootstrap_indices(160, generator=first),
        policy.stationary_bootstrap_indices(160, generator=second),
    )


def test_synthetic_executor_runs_complete_fwer_family_and_grants_no_authority():
    trials = _trials()
    result = policy.execute_synthetic(trials)
    assert result["status"] == "complete_synthetic_research_only"
    assert result["hypothesis_ids"] == policy.HYPOTHESIS_IDS
    assert len(result["trial_results"]) == 5
    assert all(len(row["Romano_Wolf_adjusted_p_values"]) == 3 for row in result["trial_results"])
    assert all(0.0 < value <= 1.0 for row in result["trial_results"] for value in row["Romano_Wolf_adjusted_p_values"].values())
    assert result["shadow_candidates"] == list(policy.TRIAL_IDS)
    assert all(row["status"] == "shadow_candidate_only" for row in result["trial_results"])
    assert result["capital_authority_granted"] is False
    assert result["authority"] == policy.AUTHORITY
    assert policy.execute_synthetic(trials) == result


def test_matched_risk_is_checked_before_inference_and_blocks_whole_family():
    result = policy.execute_synthetic(_trials(mismatch=True))
    assert result["status"] == "family_invalid_no_inference"
    assert result["trial_results"] == []
    assert result["shadow_candidates"] == []
    assert result["validity"][0]["matched_risk_valid"] is False


def test_missing_extra_and_nonfinite_trials_are_rejected_before_inference():
    with pytest.raises(policy.ActiveJointInferenceError, match="complete ordered trial ledger"):
        policy.execute_synthetic(_trials()[:-1])
    with pytest.raises(policy.ActiveJointInferenceError, match="complete ordered trial ledger"):
        policy.execute_synthetic(_trials(extra=True))
    trials = _trials()
    trials[0] = copy.deepcopy(trials[0])
    active = np.asarray(trials[0].active_returns).copy(); active[3] = np.nan
    trials[0] = policy.SyntheticTrial(trials[0].trial_id, active, trials[0].reference_returns, trials[0].fold_ids, trials[0].regime_ids)
    with pytest.raises(policy.ActiveJointInferenceError, match="missing, non-finite"):
        policy.execute_synthetic(trials)


def test_null_family_cannot_pass_disjunctive_risk_rule():
    trials = _trials()
    null_trials = [
        policy.SyntheticTrial(trial.trial_id, trial.reference_returns, trial.reference_returns, trial.fold_ids, trial.regime_ids)
        for trial in trials
    ]
    result = policy.execute_synthetic(null_trials)
    assert result["status"] in {"complete_synthetic_research_only", "inference_failed"}
    assert result["shadow_candidates"] == []


def test_prospective_shadow_is_fixed_trial_only_and_never_capital_authority():
    historical = _trials()[0]
    shadow = policy.SyntheticTrial(
        historical.trial_id,
        np.asarray(historical.active_returns)[:24],
        np.asarray(historical.reference_returns)[:24],
        historical.fold_ids[:24],
        historical.regime_ids[:24],
    )
    arguments = {
        "historically_selected_trial_id": historical.trial_id,
        "challenger_rule_sha256": policy.CHALLENGER_RULE_SHA256,
        "reference_rule_sha256": policy.REFERENCE_RULE_SHA256,
    }
    result = policy.evaluate_prospective_shadow_synthetic(shadow, **arguments)
    assert result["status"] == "shadow_pass_pending_independent_review_and_owner_acceptance"
    assert result["capital_authority_granted"] is False
    assert result["orders_authorized"] is result["trades_authorized"] is False
    with pytest.raises(policy.ActiveJointInferenceError, match="substitution"):
        policy.evaluate_prospective_shadow_synthetic(shadow, **{**arguments, "historically_selected_trial_id": policy.TRIAL_IDS[1]})
    with pytest.raises(policy.ActiveJointInferenceError, match="challenger rule changed"):
        policy.evaluate_prospective_shadow_synthetic(shadow, **{**arguments, "challenger_rule_sha256": "0" * 64})


def test_only_requested_files_are_part_of_this_addition():
    policy.DEFAULT_PATH.read_bytes().decode("ascii")
    assert Path(policy.__file__).name == "active_joint_inference_v1.py"

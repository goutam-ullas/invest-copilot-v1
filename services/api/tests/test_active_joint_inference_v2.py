from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import json

import pytest

from app.fund_policy import active_joint_inference_v2 as policy
from app.fund_policy import active_overlay_executor_v2 as executor
from app.fund_policy import active_return_lineage_v1 as lineage


def _month_ends(count: int) -> list[date]:
    values = []
    year, month = 2014, 1
    for _ in range(count):
        next_year, next_month = (year + 1, 1) if month == 12 else (year, month + 1)
        values.append(date(next_year, next_month, 1) - timedelta(days=1))
        year, month = next_year, next_month
    return values


@pytest.fixture(scope="module")
def sealed_family():
    months = _month_ends(132)
    observations = []
    for index, month_end in enumerate(months):
        wave = 0.013 if index % 2 == 0 else -0.010
        returns = {
            "global_public_equity": wave + 0.003,
            "eur_high_quality_nominal_bonds": -wave * 0.35 + 0.001,
            "global_inflation_linked_bonds_eur_hedged": wave * 0.45,
            "gold": -wave * 0.70,
            "broad_commodities": wave * 0.90,
            "eur_cash_and_short_sovereigns": 0.0005,
        }
        completed = datetime(month_end.year, month_end.month, month_end.day, 20, tzinfo=timezone.utc)
        observations.append(executor.MonthlyInput(month_end, completed, completed + timedelta(hours=1), returns))
    adjustments = [
        lineage.AdjustmentInput(
            month_end,
            0.20,
            0.001,
            lineage.FOLD_IDS[min(4, (5 * index) // 120)],
            lineage.REGIME_IDS[index % 4],
        )
        for index, month_end in enumerate(months[12:])
    ]
    return lineage.build_sealed_family(observations, adjustments)


def test_protocol_binds_adapter_and_preserves_joint_rules_without_authority():
    assert policy.load_and_validate() == {
        "valid": True,
        "trial_count": 5,
        "hypothesis_count": 15,
        "resamples": 1999,
        "real_outcome_access_authorized": False,
        "capital_authority": False,
    }
    payload = json.loads(policy.DEFAULT_PATH.read_text(encoding="ascii"))
    assert payload["preserved_joint_rules"]["Romano_Wolf_method"] == "stepdown_maxT_one_sided"
    assert payload["preserved_joint_rules"]["minimum_deflated_Sharpe_probability"] == 0.95
    assert payload["preserved_joint_rules"]["maximum_PBO"] == 0.25
    assert all(value is False for key, value in policy.AUTHORITY.items() if key != "synthetic_sealed_inference_authorized")


def test_only_complete_adapter_sealed_family_reaches_preserved_kernel(monkeypatch, sealed_family):
    captured = {}

    def fake_execute(trials):
        captured["trials"] = trials
        return {"status": "family_invalid_no_inference", "capital_authority_granted": False}

    monkeypatch.setattr(policy.kernel, "execute_synthetic", fake_execute)
    result = policy.execute_sealed_family(sealed_family)
    assert tuple(trial.trial_id for trial in captured["trials"]) == policy.TRIAL_IDS
    assert all(len(trial.active_returns) == 120 for trial in captured["trials"])
    assert all(trial.return_semantics == policy.kernel.RETURN_SEMANTICS for trial in captured["trials"])
    assert result["sealed_trial_lineage_sha256"] == tuple(item.lineage_sha256 for item in sealed_family)
    assert result["active_rule_sha256"] == lineage.ACTIVE_RULE_SHA256
    assert result["reference_rule_sha256"] == lineage.REFERENCE_RULE_SHA256
    assert result["authority"] == policy.AUTHORITY
    assert result["capital_authority_granted"] is False


@pytest.mark.parametrize(
    "invalid",
    [
        [],
        [object()] * 5,
        [[0.01] * 120] * 5,
        {"trial_id": policy.TRIAL_IDS[0], "active_returns": [0.01] * 120},
    ],
)
def test_arbitrary_arrays_ids_hashes_and_non_adapter_artifacts_are_rejected(invalid):
    with pytest.raises(policy.ActiveJointInferenceV2Error):
        policy.execute_sealed_family(invalid)


def test_missing_extra_reordered_and_substituted_trial_ids_are_rejected(sealed_family):
    with pytest.raises(policy.ActiveJointInferenceV2Error, match="complete exact five-trial family"):
        policy.execute_sealed_family(sealed_family[:-1])
    with pytest.raises(policy.ActiveJointInferenceV2Error, match="complete exact five-trial family"):
        policy.execute_sealed_family((*sealed_family, sealed_family[-1]))
    with pytest.raises(policy.ActiveJointInferenceV2Error, match="trial IDs"):
        policy.execute_sealed_family(tuple(reversed(sealed_family)))
    original = sealed_family[0].trial_id
    object.__setattr__(sealed_family[0], "trial_id", policy.TRIAL_IDS[1])
    try:
        with pytest.raises(policy.ActiveJointInferenceV2Error, match="trial IDs"):
            policy.execute_sealed_family(sealed_family)
    finally:
        object.__setattr__(sealed_family[0], "trial_id", original)


def test_hash_and_authority_escalation_are_rejected_before_kernel(monkeypatch, sealed_family):
    monkeypatch.setattr(policy.kernel, "execute_synthetic", lambda _trials: pytest.fail("kernel reached"))
    original_digest = sealed_family[0].lineage_sha256
    object.__setattr__(sealed_family[0], "lineage_sha256", "0" * 64)
    try:
        with pytest.raises(policy.ActiveJointInferenceV2Error, match="trial lineage seal"):
            policy.execute_sealed_family(sealed_family)
    finally:
        object.__setattr__(sealed_family[0], "lineage_sha256", original_digest)
    original_authority = sealed_family[0].authority
    escalated = tuple((key, True if key == "capital_authority" else value) for key, value in original_authority)
    object.__setattr__(sealed_family[0], "authority", escalated)
    try:
        with pytest.raises(policy.ActiveJointInferenceV2Error, match="authority"):
            policy.execute_sealed_family(sealed_family)
    finally:
        object.__setattr__(sealed_family[0], "authority", original_authority)


def test_family_digest_is_deterministic_and_bound_to_all_five_lineage_seals(sealed_family):
    assert policy.sealed_family_digest(sealed_family) == policy.sealed_family_digest(tuple(sealed_family))
    assert len(policy.sealed_family_digest(sealed_family)) == 64

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import inspect
import json

import pytest

from app.fund_policy import active_evidence_consumption_v2 as evidence
from app.fund_policy import active_joint_inference_v3 as policy
from app.fund_policy import active_overlay_executor_v2 as executor
from app.fund_policy import active_return_lineage_v1 as lineage


def _diagnostic_family():
    months = []
    year, month = 2014, 1
    for _ in range(132):
        next_year, next_month = (year + 1, 1) if month == 12 else (year, month + 1)
        months.append(date(next_year, next_month, 1) - timedelta(days=1))
        year, month = next_year, next_month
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
            month_end, 0.20, 0.001,
            lineage.FOLD_IDS[min(4, (5 * index) // 120)],
            lineage.REGIME_IDS[index % 4],
        )
        for index, month_end in enumerate(months[12:])
    ]
    return evidence.build_synthetic_diagnostics(lineage.build_sealed_family(observations, adjustments))


@pytest.fixture(scope="module")
def diagnostic_family():
    return _diagnostic_family()


def test_protocol_keeps_real_joint_uncallable_and_capital_closed():
    assert policy.load_and_validate() == {
        "valid": True,
        "synthetic_diagnostics_only": True,
        "real_joint_inference_callable": False,
        "real_outcome_access_authorized": False,
        "real_prior_access_authorized": False,
        "capital_authority": False,
    }
    assert all(value is False for key, value in policy.AUTHORITY.items() if key != "synthetic_diagnostic_execution_authorized")


def test_synthetic_execution_relabels_legacy_candidate_output(monkeypatch, diagnostic_family):
    monkeypatch.setattr(
        policy.legacy_joint,
        "execute_sealed_family",
        lambda _artifacts: {
            "status": "complete_synthetic_research_only",
            "familywise_alpha": 0.05,
            "resamples": 1999,
            "hypothesis_ids": ("h1",),
            "validity": [{"trial_id": policy.TRIAL_IDS[0], "valid": True}],
            "trial_results": [
                {"trial_id": policy.TRIAL_IDS[0], "status": "shadow_candidate_only", "FWER_gate_passed": True, "capital_authority_granted": False}
            ],
            "shadow_candidates": [policy.TRIAL_IDS[0]],
        },
    )
    result = policy.execute_synthetic_diagnostics(diagnostic_family)
    assert result["status"] == "synthetic_diagnostic_complete_no_admission_authority"
    assert result["evidence_class"] == "synthetic_diagnostic_only"
    assert result["admission_evidence_eligible"] is False
    assert result["capital_authority_granted"] is False
    assert "shadow_candidates" not in result
    assert result["trial_diagnostics"][0]["synthetic_diagnostic_signal"] is True
    assert result["trial_diagnostics"][0]["admission_evidence_eligible"] is False
    assert "status" not in result["trial_diagnostics"][0]


@pytest.mark.parametrize("value", [[], [[0.01] * 120] * 5, {"manifest": "caller"}, object()])
def test_arbitrary_arrays_reviews_and_manifests_are_rejected(value):
    with pytest.raises(policy.ActiveJointInferenceV3Error):
        policy.execute_synthetic_diagnostics(value)


def test_real_joint_has_no_caller_arguments_and_remains_uncallable():
    assert tuple(inspect.signature(policy.execute_real_joint_inference).parameters) == ()
    with pytest.raises(policy.ActiveJointInferenceV3Error, match="real joint inference unavailable"):
        policy.execute_real_joint_inference()


def test_protocol_does_not_accept_caller_authored_future_hashes():
    payload = json.loads(policy.DEFAULT_PATH.read_text(encoding="ascii"))
    payload["future_real_joint_gate"]["trusted_sha256"]["execution_manifest"] = "0" * 64
    with pytest.raises(policy.ActiveJointInferenceV3Error):
        policy.validate_protocol(payload)

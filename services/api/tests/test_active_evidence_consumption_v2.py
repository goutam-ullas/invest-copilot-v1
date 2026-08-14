from __future__ import annotations

import copy
from datetime import date, datetime, timedelta, timezone
import inspect
import json

import pytest

from app.fund_policy import active_evidence_consumption_v2 as policy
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
def legacy_family():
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
            month_end, 0.20, 0.001,
            lineage.FOLD_IDS[min(4, (5 * index) // 120)],
            lineage.REGIME_IDS[index % 4],
        )
        for index, month_end in enumerate(months[12:])
    ]
    return lineage.build_sealed_family(observations, adjustments)


def test_protocol_freezes_closed_future_gate_and_no_authority():
    assert policy.load_and_validate() == {
        "valid": True,
        "synthetic_diagnostics_only": True,
        "real_evidence_gate_open": False,
        "real_outcome_access_authorized": False,
        "real_prior_access_authorized": False,
        "capital_authority": False,
    }
    assert all(value is False for value in policy.NO_AUTHORITY.values())
    assert all(value is None for value in policy.TRUSTED_FUTURE_SHA256.values())
    assert policy.real_evidence_gate_status()["present_unread_paths"] == ()


def test_current_adapter_output_is_irrevocably_synthetic(legacy_family):
    diagnostic = policy.build_synthetic_diagnostics(legacy_family)
    assert diagnostic.evidence_class == "synthetic_diagnostic_only"
    assert diagnostic.admission_evidence_eligible is False
    assert diagnostic.real_evidence is False
    assert dict(diagnostic.authority) == policy.NO_AUTHORITY
    assert policy.validate_synthetic_diagnostics(diagnostic) == tuple(legacy_family)


def test_self_consistently_resealed_caller_return_still_has_no_evidence_authority(legacy_family):
    artifact = legacy_family[0]
    row = artifact.rows[0]
    originals = (row.active_return, row.row_lineage_sha256, artifact.lineage_sha256)
    try:
        object.__setattr__(row, "active_return", row.active_return + 0.25)
        object.__setattr__(
            row,
            "row_lineage_sha256",
            lineage._sha({key: value for key, value in row.__dict__.items() if key != "row_lineage_sha256"}),
        )
        object.__setattr__(artifact, "lineage_sha256", lineage._sha(lineage._lineage_payload(artifact)))
        lineage.validate_sealed_trial(artifact)
        diagnostic = policy.build_synthetic_diagnostics(legacy_family)
        assert diagnostic.admission_evidence_eligible is False
        assert diagnostic.real_evidence is False
        assert policy.real_evidence_gate_status()["real_evidence_consumption_authorized"] is False
    finally:
        object.__setattr__(row, "active_return", originals[0])
        object.__setattr__(row, "row_lineage_sha256", originals[1])
        object.__setattr__(artifact, "lineage_sha256", originals[2])


@pytest.mark.parametrize("value", [[], [[0.01] * 120] * 5, [object()] * 5, {"review": "clean"}])
def test_arbitrary_arrays_and_caller_objects_are_rejected(value):
    with pytest.raises(policy.ActiveEvidenceConsumptionV2Error):
        policy.build_synthetic_diagnostics(value)


def test_real_gate_has_no_caller_arguments_and_rejects_self_authored_files(tmp_path):
    assert tuple(inspect.signature(policy.consume_real_evidence).parameters) == ()
    with pytest.raises(policy.ActiveEvidenceConsumptionV2Error, match="caller-authored"):
        policy.consume_real_evidence()
    for relative in policy.FUTURE_REAL_EVIDENCE_PATHS.values():
        target = tmp_path / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text('{"self_authored":true}', encoding="ascii")
    status = policy.real_evidence_gate_status(repo_root=tmp_path)
    assert set(status["present_unread_paths"]) == set(policy.FUTURE_REAL_EVIDENCE_PATHS)
    assert status["real_outcome_or_prior_content_read"] is False
    assert all(f"untrusted_file_at_configured_path:{key}" in status["blockers"] for key in policy.FUTURE_REAL_EVIDENCE_PATHS)


def test_protocol_rejects_hash_or_authority_relaxation():
    payload = json.loads(policy.DEFAULT_PATH.read_text(encoding="ascii"))
    for mutate in (
        lambda item: item["future_real_evidence_gate"]["trusted_sha256"].update(independent_review="0" * 64),
        lambda item: item["future_real_evidence_gate"].update(caller_authored_review_or_manifest_accepted=True),
        lambda item: item["current_synthetic_boundary"].update(self_hashes_can_establish_real_admission_evidence=True),
        lambda item: item["authority"].update(real_outcome_access_authorized=True),
    ):
        changed = copy.deepcopy(payload)
        mutate(changed)
        with pytest.raises(policy.ActiveEvidenceConsumptionV2Error):
            policy.validate_protocol(changed)

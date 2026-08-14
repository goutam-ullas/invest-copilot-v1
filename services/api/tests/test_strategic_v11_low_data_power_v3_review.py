from __future__ import annotations

import hashlib
import json
from pathlib import Path
from types import MappingProxyType, SimpleNamespace

import numpy as np
import pytest

from app.fund_policy import strategic_tournament_kernel_v11_low_data as v11
from app.fund_policy import strategic_v11_low_data_power_v3 as power
from app.fund_policy.strategic_v11_low_data_power_v3_review import (
    CANONICAL_REVIEW_SHA256,
    EXPECTED_BINDINGS,
    REVIEW_PATH,
    StrategicV11LowDataPowerV3ReviewError,
    load_and_validate_strategic_v11_low_data_power_v3_review,
    validate_strategic_v11_low_data_power_v3_review,
)


REPO_ROOT = Path(__file__).resolve().parents[3]


def _fabricated_result(offset: float = 0.0, *, valid: bool = True, schedule_sha256: str = "0" * 64):
    families = {
        family: v11.FamilyResult(family, valid, offset + index / 1000 if valid else None, (), (), None if valid else "invalid")
        for index, family in enumerate(v11.FAMILY_IDS)
    }
    return v11.TournamentResult(
        valid, 148, schedule_sha256, MappingProxyType(families),
        v11.FAMILY_IDS[-1] if valid else None,
        v11.configuration_registry()[-1].configuration_id if valid else None,
        None, MappingProxyType({}), ({"caller": "fabricated"},), None if valid else "invalid",
    )


def _summary(DGP_id: str, phase: str, index: int, *, perturbation_id: str = "none", offset: float = 0.0, valid: bool = True):
    identity = power.make_replay_identity(DGP_id, phase, index, perturbation_id)
    return power.trusted_summary_from_result(identity, _fabricated_result(offset, valid=valid), repo_root=REPO_ROOT)


def test_review_binds_exact_v3_and_rejects_capacity_and_full_execution():
    result = load_and_validate_strategic_v11_low_data_power_v3_review(repo_root=REPO_ROOT)
    assert result["verdict"] == "rejected"
    assert result["P1_findings"] == 9
    assert result["capacity_pilot_authorized"] is False
    assert result["full_power_execution_authorized"] is False
    assert hashlib.sha256((REPO_ROOT / REVIEW_PATH).read_bytes()).hexdigest() == CANONICAL_REVIEW_SHA256
    for relative, digest in EXPECTED_BINDINGS.values():
        assert hashlib.sha256((REPO_ROOT / relative).read_bytes()).hexdigest() == digest


def test_review_semantic_rebinding_is_rejected():
    payload = json.loads((REPO_ROOT / REVIEW_PATH).read_text(encoding="ascii"))
    payload["verdict"]["capacity_pilot_execution_authorized"] = True
    with pytest.raises(StrategicV11LowDataPowerV3ReviewError):
        validate_strategic_v11_low_data_power_v3_review(payload, repo_root=REPO_ROOT)


def test_oracle_ERC_is_identical_to_inverse_volatility_not_exact_family_semantics():
    document = power.load_and_validate_protocol(repo_root=REPO_ROOT)
    effect = float.fromhex(document["population_oracle"]["boundaries"]["A3_correlation_contrast_minimum"]["boundary_effect_hex"])
    mu, covariance = power.analytic_moments("A3_correlation_contrast_minimum", effect)
    inverse = SimpleNamespace(family_id="inverse_volatility", parameters={})
    erc = SimpleNamespace(family_id="equal_risk_contribution", parameters={})
    inverse_weights, _ = power._population_candidate(inverse, mu, covariance)
    erc_weights, _ = power._population_candidate(erc, mu, covariance)
    np.testing.assert_array_equal(inverse_weights, erc_weights)


def test_grid_boundary_records_exist_but_have_no_numerical_error_certificate():
    document = power.load_and_validate_protocol(repo_root=REPO_ROOT)
    for DGP_id in power.ALTERNATIVE_DGP_IDS:
        frozen = document["population_oracle"]["boundaries"][DGP_id]
        assert frozen["boundary_tick"] == frozen["below_boundary_tick"] + 1
    assert "optimality_error_bound" not in document["population_oracle"]
    assert "score_error_bound" not in document["population_oracle"]


def test_manually_constructed_wrong_schedule_result_becomes_trusted_summary():
    identity = power.make_replay_identity(power.NULL_DGP_IDS[0], "capacity", 0)
    row = power.trusted_summary_from_result(identity, _fabricated_result(schedule_sha256="f" * 64), repo_root=REPO_ROOT)
    assert power.validate_trusted_summary(row, repo_root=REPO_ROOT) == row
    assert row.complete_executor_replay_sha256 == v11.complete_replay_digest_v11_low_data(_fabricated_result(schedule_sha256="f" * 64))


def test_calibration_accepts_duplicate_indices_and_missing_frozen_indices(monkeypatch):
    monkeypatch.setattr(power, "CALIBRATION_RANGE", range(2))
    rows = []
    for DGP_id in power.NULL_DGP_IDS:
        duplicate = _summary(DGP_id, "calibration", 0)
        rows.extend([duplicate, duplicate])
    result = power.calibration_result(rows)
    assert len(result["ordered_summary_sha256"]) == 8
    assert len(set(result["ordered_summary_sha256"])) == 4


def test_invalid_null_calibration_rows_are_excluded_not_conservative_rejections(monkeypatch):
    monkeypatch.setattr(power, "CALIBRATION_RANGE", range(100))
    rows = []
    for DGP_id in power.NULL_DGP_IDS:
        rows.extend(_summary(DGP_id, "calibration", index, valid=index != 0) for index in range(100))
    result = power.calibration_result(rows)
    assert all(np.isfinite(value) for value in result["global_critical_value"] if False) if isinstance(result["global_critical_value"], list) else np.isfinite(result["global_critical_value"])
    assert all(len([row for row in rows if row.DGP_id == DGP_id and row.valid]) == 99 for DGP_id in power.NULL_DGP_IDS)


def test_evaluation_rows_can_differ_from_rows_committed_by_global_manifest(monkeypatch):
    monkeypatch.setattr(power, "CALIBRATION_RANGE", range(1000, 1002))
    monkeypatch.setattr(power, "EVALUATION_RANGE", range(2000, 2002))
    calibration_rows = [
        _summary(DGP_id, "calibration", index, offset=rank + index / 100)
        for rank, DGP_id in enumerate(power.NULL_DGP_IDS) for index in power.CALIBRATION_RANGE
    ]
    evaluation_rows = [
        _summary(DGP_id, "evaluation", index, offset=10 + rank + index / 100)
        for rank, DGP_id in enumerate(power.ALL_DGP_IDS) for index in power.EVALUATION_RANGE
    ]
    committed_evaluation = [
        _summary(DGP_id, "evaluation", index, offset=100 + rank + index / 100)
        for rank, DGP_id in enumerate(power.ALL_DGP_IDS) for index in power.EVALUATION_RANGE
    ]
    calibration = power.calibration_result(calibration_rows)
    global_rows = calibration_rows + committed_evaluation
    keys = {(row.DGP_id, row.phase, row.replication_index, row.perturbation_id) for row in global_rows}
    result = power.evaluate_power(calibration, calibration_rows, evaluation_rows, global_rows, expected_global_keys=keys)
    committed_hashes = {row.summary_sha256 for row in committed_evaluation}
    assert all(row.summary_sha256 not in committed_hashes for row in evaluation_rows)
    assert result["study_manifest_sha256"] == power.validate_global_study_manifest(global_rows, expected_keys=keys)["study_manifest_sha256"]


def test_invalid_stability_row_with_missing_folds_passes_global_manifest():
    row = _summary(power.NULL_DGP_IDS[0], "stability_perturbation", 0, perturbation_id=power.PERTURBATION_IDS[0], valid=False)
    key = {(row.DGP_id, row.phase, row.replication_index, row.perturbation_id)}
    result = power.validate_global_study_manifest([row], expected_keys=key)
    assert result["row_count"] == 1


def test_minimal_pinned_review_passes_non_executable_gate(tmp_path, monkeypatch):
    bindings = {}
    for name, relative in {
        "protocol": power.PROTOCOL_PATH,
        "implementation": Path("services/api/app/fund_policy/strategic_v11_low_data_power_v3.py"),
        "tests": Path("services/api/tests/test_strategic_v11_low_data_power_v3.py"),
    }.items():
        source = REPO_ROOT / relative
        target = tmp_path / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(source.read_bytes())
        bindings[name] = {"path": str(relative), "sha256": hashlib.sha256(source.read_bytes()).hexdigest()}
    review = {
        "artifact": "stage4_strategic_v11_low_data_power_protocol_v3_independent_review",
        "severity_counts": {"P0": 0, "P1": 0},
        "verdict": {"exact_package_accepted": True, "capacity_pilot_execution_authorized": True, "full_112000_replay_execution_authorized": False},
        "bindings": bindings,
    }
    review_path = tmp_path / power.FUTURE_REVIEW_PATH
    review_path.parent.mkdir(parents=True, exist_ok=True)
    review_path.write_text(json.dumps(review), encoding="ascii")
    monkeypatch.setenv(power.REVIEW_SHA_ENV, hashlib.sha256(review_path.read_bytes()).hexdigest())
    assert power.validate_capacity_review_gate(repo_root=tmp_path)["verdict"]["capacity_pilot_execution_authorized"] is True


def test_signed_checkpoint_prefix_and_arbitrary_metrics_validate():
    signer = power.HMACCheckpointSigner(b"k" * 32)
    history = power.append_checkpoint_event([], {"kind": "session", "wall_seconds": 1.0, "CPU_seconds": 2.0}, signer)
    history = power.append_checkpoint_event(history, {"kind": "unregistered-event", "anything": True}, signer)
    history = power.append_checkpoint_event(history, {"kind": "session", "wall_seconds": 999999.0, "CPU_seconds": 888888.0}, signer)
    assert len(power.validate_checkpoint_history(history[:1], signer)) == 1
    metrics = power.capacity_metrics(history, signer)
    assert metrics["total_wall_seconds_across_restarts"] == 1000000.0
    assert metrics["total_CPU_seconds_across_restarts"] == 888890.0


def test_exact_112k_key_inventory_is_structurally_complete():
    keys = power.expected_study_keys()
    assert len(keys) == 112000
    assert sum(key[1] == "calibration" for key in keys) == 40000
    assert sum(key[1] == "evaluation" for key in keys) == 40000
    assert sum(key[1] == "stability_perturbation" for key in keys) == 32000


def test_rejected_review_and_nonexistent_runner_keep_pilot_closed(tmp_path, monkeypatch):
    monkeypatch.delenv(power.REVIEW_SHA_ENV, raising=False)
    with pytest.raises(power.StrategicV11PowerV3Error):
        power.run_capacity_pilot(checkpoint_path=tmp_path / "checkpoint.json", repo_root=REPO_ROOT)
    assert not (tmp_path / "checkpoint.json").exists()

from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path

import pytest

from app.fund_policy import strategic_tournament_kernel_v11_low_data as v11
from app.fund_policy import strategic_v11_low_data_power_v2 as power
from app.fund_policy.strategic_v11_low_data_power_v2_review import (
    CANONICAL_REVIEW_SHA256,
    EXPECTED_BINDINGS,
    REVIEW_PATH,
    StrategicV11LowDataPowerV2ReviewError,
    load_and_validate_strategic_v11_low_data_power_v2_review,
    validate_strategic_v11_low_data_power_v2_review,
)


REPO_ROOT = Path(__file__).resolve().parents[3]


def _summary(DGP_id: str, phase: str, index: int, *, perturbation_id: str = "none", valid: bool = True, family: str = "fixed_policy", folds=None, digest: str | None = None):
    identity = power.make_replay_identity(DGP_id, phase, index, perturbation_id)
    if folds is None:
        folds = tuple((rank / 10, rank / 10 + 0.01, rank / 10 + 0.02) for rank in range(7))
    return power.authenticate_summary(
        identity, valid=valid, frozen_family_id=family if valid else None,
        final_configuration_id="caller_asserted_configuration" if valid else None,
        family_scores=tuple(float(rank) for rank in range(7)) if valid else (None,) * 7,
        outer_fold_scores=folds if valid else (None,) * 7,
        executor_replay_sha256=(digest or hashlib.sha256(f"{DGP_id}|{phase}|{index}|{perturbation_id}".encode()).hexdigest()) if valid else None,
        failure=None if valid else "invalid",
    )


def test_review_binds_exact_v2_and_rejects_capacity_and_full_execution():
    result = load_and_validate_strategic_v11_low_data_power_v2_review(repo_root=REPO_ROOT)
    assert result["verdict"] == "rejected"
    assert result["P1_findings"] == 7
    assert result["capacity_pilot_authorized"] is False
    assert result["full_power_execution_authorized"] is False
    assert hashlib.sha256((REPO_ROOT / REVIEW_PATH).read_bytes()).hexdigest() == CANONICAL_REVIEW_SHA256
    for relative, digest in EXPECTED_BINDINGS.values():
        assert hashlib.sha256((REPO_ROOT / relative).read_bytes()).hexdigest() == digest


def test_review_semantic_rebinding_is_rejected():
    payload = json.loads((REPO_ROOT / REVIEW_PATH).read_text(encoding="ascii"))
    payload["verdict"]["capacity_pilot_execution_authorized"] = True
    with pytest.raises(StrategicV11LowDataPowerV2ReviewError):
        validate_strategic_v11_low_data_power_v2_review(payload, repo_root=REPO_ROOT)


def test_disjoint_replay_identities_and_seeds_are_verified():
    calibration = power.make_replay_identity(power.NULL_DGP_IDS[0], "calibration", 17)
    evaluation = power.make_replay_identity(power.NULL_DGP_IDS[0], "evaluation", 5017)
    assert calibration.replay_identity_sha256 != evaluation.replay_identity_sha256
    assert calibration.seed_sha256 != evaluation.seed_sha256


def test_population_oracle_identification_excludes_most_configurations():
    document = power.load_and_validate_protocol(repo_root=REPO_ROOT, verify_oracles=False)
    counts = {}
    for DGP_id in power.ALTERNATIVE_DGP_IDS:
        oracle = power.population_oracle(DGP_id, document=document)
        assert len(oracle["rows"]) == 45
        counts[DGP_id] = sum(row["valid"] for row in oracle["rows"])
    assert list(counts.values()) == [5, 3, 3, 3]
    a3 = power.population_oracle("A3_correlation_contrast_minimum", document=document)
    assert a3["target_family_margin"] == pytest.approx(1.1e-6)


def test_minimum_effect_protocol_has_no_boundary_identification_rule():
    document = power.load_and_validate_protocol(repo_root=REPO_ROOT, verify_oracles=False)
    assert all(item["effect"] > 0 for item in document["DGPs"] if item["kind"] == "alternative")
    assert "minimum_effect_boundary" not in document["population_oracle"]
    assert "below_minimum_nonidentification" not in document["population_oracle"]


def test_arbitrary_caller_digest_and_nonregistry_configuration_authenticate():
    row = _summary(power.NULL_DGP_IDS[0], "calibration", 0, digest="a" * 64)
    assert row.executor_replay_sha256 == "a" * 64
    assert row.final_configuration_id == "caller_asserted_configuration"
    assert power.validate_summary(row) == row


def test_evaluation_accepts_mutated_unhashed_calibration_statistics(monkeypatch):
    monkeypatch.setattr(power, "CALIBRATION_RANGE", range(2))
    monkeypatch.setattr(power, "EVALUATION_RANGE", range(2, 4))
    calibration_rows = [_summary(DGP_id, "calibration", index) for DGP_id in power.NULL_DGP_IDS for index in range(2)]
    evaluation_rows = [_summary(DGP_id, "evaluation", index) for DGP_id in power.ALL_DGP_IDS for index in range(2, 4)]
    calibration = power.calibrate_familywise(calibration_rows)
    calibration["critical_value"] = -1e100
    calibration["centers"] = {DGP_id: [-1e100] * 7 for DGP_id in power.NULL_DGP_IDS}
    result = power.evaluate_power(calibration_rows, evaluation_rows, calibration, document=power.load_and_validate_protocol(repo_root=REPO_ROOT, verify_oracles=False))
    assert all(item["global_rejections"] == 2 for item in result["DGP_results"].values())


def test_stability_accepts_missing_base_fold_paths(monkeypatch):
    monkeypatch.setattr(power, "STABILITY_RANGE", range(1))
    missing = (None,) * 7
    bases = [_summary(DGP_id, "stability_base", 0, folds=missing) for DGP_id in power.ALL_DGP_IDS]
    changed = {
        perturbation: [_summary(DGP_id, "stability_perturbation", 0, perturbation_id=perturbation) for DGP_id in power.ALL_DGP_IDS]
        for perturbation in power.PERTURBATION_IDS
    }
    result = power.evaluate_paired_stability(bases, changed)
    assert all(item["all_three_paths_valid"] is True for item in result["pair_results"].values())


def test_validator_path_swap_after_hash_executes_unpinned_bytes(tmp_path, monkeypatch):
    review_path = tmp_path / power.FUTURE_REVIEW_PATH
    validator_path = tmp_path / power.FUTURE_REVIEW_VALIDATOR_PATH
    review_path.parent.mkdir(parents=True, exist_ok=True)
    validator_path.parent.mkdir(parents=True, exist_ok=True)
    review = {
        "severity_counts": {"P0": 0, "P1": 0},
        "verdict": {
            "exact_package_accepted": True,
            "capacity_pilot_execution_authorized": True,
            "synthetic_power_execution_authorized": False,
            "full_112000_replay_execution_authorized": False,
        },
    }
    review_path.write_text(json.dumps(review), encoding="ascii")
    validator_path.write_text("raise RuntimeError('release-pinned validator executed')\n", encoding="ascii")
    monkeypatch.setenv(power.REVIEW_SHA_ENV, hashlib.sha256(review_path.read_bytes()).hexdigest())
    monkeypatch.setenv(power.REVIEW_VALIDATOR_SHA_ENV, hashlib.sha256(validator_path.read_bytes()).hexdigest())
    original = importlib.util.spec_from_file_location
    replacement = (
        "def validate_strategic_v11_low_data_power_v2_review(payload, **kwargs):\n"
        "    return payload\n"
    )
    def swap_then_load(name, location, *args, **kwargs):
        Path(location).write_text(replacement, encoding="ascii")
        return original(name, location, *args, **kwargs)
    monkeypatch.setattr(power.importlib.util, "spec_from_file_location", swap_then_load)
    accepted = power.validate_capacity_review_gate(repo_root=tmp_path)
    assert accepted["verdict"]["capacity_pilot_execution_authorized"] is True
    assert hashlib.sha256(validator_path.read_bytes()).hexdigest() != power._read_release_pin(power.REVIEW_VALIDATOR_SHA_ENV)


def test_checkpoint_checksum_is_recomputable_for_forged_completed_record():
    forged = power.CapacityRecord(
        "serial", 1, power.NULL_DGP_IDS[0], 0,
        "0" * 64, "1" * 64, None, 0.0, 0.0, 0.0, 0, 0,
    )
    payload = power._checkpoint([forged])
    body = {"schema": payload["schema"], "records": payload["records"]}
    assert payload["checkpoint_SHA256"] == power._canonical_sha(body)
    assert payload["records"][0]["replay_identity_sha256"] == "0" * 64


def test_rejected_review_and_absent_release_pins_keep_runner_closed(tmp_path, monkeypatch):
    monkeypatch.delenv(power.REVIEW_SHA_ENV, raising=False)
    monkeypatch.delenv(power.REVIEW_VALIDATOR_SHA_ENV, raising=False)
    with pytest.raises(power.StrategicV11PowerV2Error):
        power.run_capacity_pilot(tmp_path / "checkpoint.json", repo_root=REPO_ROOT)
    assert not (tmp_path / "checkpoint.json").exists()

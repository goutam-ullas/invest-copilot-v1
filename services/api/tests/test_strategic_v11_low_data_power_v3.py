from __future__ import annotations

import dataclasses
import hashlib
import json
from pathlib import Path
from types import MappingProxyType

import pytest

from app.fund_policy import strategic_tournament_kernel_v11_low_data as v11
import app.fund_policy.strategic_v11_low_data_power_v3 as power


REPO_ROOT = Path(__file__).resolve().parents[3]
PREDECESSOR_HASHES = {
    "docs/fund/stage4-strategic-v11-low-data-power-protocol-v2-2026-08-08.json": "523189d219a09f57025cb52269993c2cc35a612b8bdea03d3a97f3aeea75ffb3",
    "services/api/app/fund_policy/strategic_v11_low_data_power_v2.py": "a921084f3d41cb265d59dfb7dbe9b5c330012e1a9476dd1e6eff77ffc978e95b",
    "services/api/tests/test_strategic_v11_low_data_power_v2.py": "2477c3dac8ff9e59721a933349427fa2174fb0caafa40b4058498cab855b904f",
    "docs/fund/stage4-strategic-v11-low-data-power-protocol-v2-independent-review-2026-08-08.json": "34673f81d0f17f3a7bf27f09649b6861c24c21efa66ce551a4fa5bfdea16e655",
    "services/api/app/fund_policy/strategic_v11_low_data_power_v2_review.py": "60313deed772deb533efdbd1a4dc0c8923b65285e9f55fb6968e833dff6bf6b5",
    "services/api/tests/test_strategic_v11_low_data_power_v2_review.py": "942cab26e6dde9d593362e522755d24338336a99b973733b35420208262c68cb",
}


def _result(identity_digest: str, *, offset: float = 0.0):
    families = {
        family: v11.FamilyResult(family, True, offset + index / 1000, (), (), None)
        for index, family in enumerate(v11.FAMILY_IDS)
    }
    return v11.TournamentResult(
        True, 148, v11.EXPECTED_SCHEDULE_SHA256, MappingProxyType(families),
        v11.FAMILY_IDS[-1], v11.configuration_registry()[-1].configuration_id,
        None, MappingProxyType({}), ({"identity": identity_digest},), None,
    )


def _summary(DGP_id: str, phase: str, index: int, *, offset: float = 0.0):
    identity = power.make_replay_identity(DGP_id, phase, index)
    return power.trusted_summary_from_result(identity, _result(identity.replay_identity_sha256, offset=offset))


def test_v3_binds_exact_v2_review_preserves_predecessors_and_keeps_112k_closed():
    document = power.load_and_validate_protocol(repo_root=REPO_ROOT)
    assert hashlib.sha256((REPO_ROOT / power.PROTOCOL_PATH).read_bytes()).hexdigest() == power.CANONICAL_PROTOCOL_SHA256
    assert document["bindings"]["rejected_v2_independent_review"]["sha256"] == power.V2_REVIEW_SHA256
    assert document["inventory"]["total_full_executor_replays"] == 112_000
    assert power.MANDATORY_BASE_REPLAYS + power.ADDITIONAL_STABILITY_REPLAYS == 112_000
    assert not any(document["gates"].values())
    assert not any(document["authority"].values())
    for relative, expected in PREDECESSOR_HASHES.items():
        assert hashlib.sha256((REPO_ROOT / relative).read_bytes()).hexdigest() == expected


def test_trusted_executor_is_recomputed_from_exact_accepted_package_and_all_45_configs():
    manifest = power.trusted_executor_manifest(repo_root=REPO_ROOT)
    assert manifest["configuration_registry_sha256"] == power.EXPECTED_CONFIG_REGISTRY_SHA256
    assert manifest["runtime_semantics_sha256"] == power.EXPECTED_RUNTIME_SEMANTICS_SHA256
    assert len(manifest["configuration_registry"]) == 45
    assert len({row["configuration_id"] for row in manifest["configuration_registry"]}) == 45


def test_summary_can_only_be_derived_from_complete_typed_result_and_recomputed_digest():
    identity = power.make_replay_identity(power.NULL_DGP_IDS[0], "capacity", 0)
    result = _result(identity.replay_identity_sha256)
    row = power.trusted_summary_from_result(identity, result)
    assert row.complete_executor_replay_sha256 == v11.complete_replay_digest_v11_low_data(result)
    assert power.validate_trusted_summary(row) == row
    with pytest.raises(power.StrategicV11PowerV3Error, match="TournamentResult"):
        power.trusted_summary_from_result(identity, {"executor_replay_sha256": "0" * 64})
    with pytest.raises(power.StrategicV11PowerV3Error):
        power.validate_trusted_summary(dataclasses.replace(row, frozen_family_id="caller-family"))


@pytest.mark.parametrize("DGP_id", power.ALTERNATIVE_DGP_IDS)
def test_frozen_boundary_uses_all_45_valid_configs_and_has_below_counterexample(DGP_id):
    document = power.load_and_validate_protocol(repo_root=REPO_ROOT)
    frozen = document["population_oracle"]["boundaries"][DGP_id]
    boundary = power.population_oracle(DGP_id, float.fromhex(frozen["boundary_effect_hex"]))
    below = power.population_oracle(DGP_id, float.fromhex(frozen["below_boundary_effect_hex"]))
    assert len(boundary["rows"]) == len(below["rows"]) == 45
    assert all(row["valid"] for row in boundary["rows"] + below["rows"])
    assert boundary["identified"] is True
    assert below["identified"] is False
    assert boundary["oracle_sha256"] == frozen["boundary_oracle_sha256"]
    assert below["oracle_sha256"] == frozen["below_boundary_oracle_sha256"]


def test_effect_solver_is_exact_discrete_bisection_plus_exhaustive_monotonicity(monkeypatch):
    spec = power.EFFECT_SPECS[power.ALTERNATIVE_DGP_IDS[0]]
    monkeypatch.setitem(spec, "ticks", 8)
    monkeypatch.setitem(spec, "upper", 8.0)
    def fake_oracle(DGP_id, effect):
        identified = effect >= 3
        rows = [{"valid": True}] * 45
        body = {"DGP_id": DGP_id, "effect": effect, "identified": identified}
        return {**body, "rows": rows, "oracle_sha256": hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()}
    monkeypatch.setattr(power, "population_oracle", fake_oracle)
    result = power.solve_effect_boundary(power.ALTERNATIVE_DGP_IDS[0])
    assert result["boundary_tick"] == 3
    assert result["below_boundary_tick"] == 2
    assert result["boundary_identified"] and not result["below_boundary_identified"]


def test_nonmonotone_effect_grid_is_rejected(monkeypatch):
    spec = power.EFFECT_SPECS[power.ALTERNATIVE_DGP_IDS[0]]
    monkeypatch.setitem(spec, "ticks", 4)
    monkeypatch.setitem(spec, "upper", 4.0)
    def fake_oracle(DGP_id, effect):
        identified = effect in {1.0, 3.0, 4.0}
        return {"DGP_id": DGP_id, "identified": identified, "rows": [{"valid": True}] * 45, "oracle_sha256": str(int(effect)).zfill(64)}
    monkeypatch.setattr(power, "population_oracle", fake_oracle)
    with pytest.raises(power.StrategicV11PowerV3Error, match="not monotone"):
        power.solve_effect_boundary(power.ALTERNATIVE_DGP_IDS[0])


def test_calibration_hash_binds_every_statistic_and_critical_value(monkeypatch):
    monkeypatch.setattr(power, "CALIBRATION_RANGE", range(2))
    rows = [_summary(DGP_id, "calibration", index, offset=index / 100) for DGP_id in power.NULL_DGP_IDS for index in range(2)]
    calibration = power.calibration_result(rows)
    assert power.validate_calibration(calibration, rows) == calibration
    changed = json.loads(json.dumps(calibration))
    changed["global_critical_value"] += 1
    with pytest.raises(power.StrategicV11PowerV3Error, match="statistics"):
        power.validate_calibration(changed, rows)


def test_evaluation_reauthenticates_calibration_statistics_and_global_manifest(monkeypatch):
    monkeypatch.setattr(power, "CALIBRATION_RANGE", range(1000, 1002))
    monkeypatch.setattr(power, "EVALUATION_RANGE", range(2000, 2002))
    calibration_rows = [_summary(DGP_id, "calibration", index, offset=index / 100) for DGP_id in power.NULL_DGP_IDS for index in power.CALIBRATION_RANGE]
    evaluation_rows = [_summary(DGP_id, "evaluation", index, offset=index / 100) for DGP_id in power.ALL_DGP_IDS for index in power.EVALUATION_RANGE]
    calibration = power.calibration_result(calibration_rows)
    global_rows = calibration_rows + evaluation_rows
    keys = {(row.DGP_id, row.phase, row.replication_index, row.perturbation_id) for row in global_rows}
    result = power.evaluate_power(calibration, calibration_rows, evaluation_rows, global_rows, expected_global_keys=keys)
    assert result["calibration_sha256"] == calibration["calibration_sha256"]
    changed = json.loads(json.dumps(calibration)); changed["centers"][power.NULL_DGP_IDS[0]][0] += 1
    with pytest.raises(power.StrategicV11PowerV3Error, match="statistics"):
        power.evaluate_power(changed, calibration_rows, evaluation_rows, global_rows, expected_global_keys=keys)


def test_global_manifest_enforces_phase_provenance_uniqueness_and_base_fold_completeness():
    rows = [_summary(DGP_id, "capacity", index, offset=index / 100) for DGP_id in (power.NULL_DGP_IDS[0], power.ALTERNATIVE_DGP_IDS[-1]) for index in range(2)]
    keys = {(row.DGP_id, row.phase, row.replication_index, row.perturbation_id) for row in rows}
    result = power.validate_global_study_manifest(rows, expected_keys=keys)
    assert result["row_count"] == 4
    with pytest.raises(power.StrategicV11PowerV3Error, match="reused"):
        power.validate_global_study_manifest(rows[:-1] + [rows[0]], expected_keys=keys)


def test_default_global_inventory_is_exact_112k_and_cross_phase_complete():
    keys = power.expected_study_keys()
    assert len(keys) == 112_000
    assert sum(key[1] == "calibration" for key in keys) == 40_000
    assert sum(key[1] == "evaluation" for key in keys) == 40_000
    assert sum(key[1] == "stability_base" for key in keys) == 0
    assert sum(key[1] == "stability_perturbation" for key in keys) == 32_000


def test_checkpoint_chain_requires_injected_key_and_accounts_for_all_restarts():
    signer = power.HMACCheckpointSigner(b"x" * 32)
    history = power.append_checkpoint_event([], {"kind": "session", "wall_seconds": 2.0, "CPU_seconds": 1.0}, signer)
    identity = power.make_replay_identity(power.NULL_DGP_IDS[0], "capacity", 0)
    record = power.CapacityRecord("process", 2, identity.DGP_id, 0, identity.replay_identity_sha256, "a" * 64, None, 1.5, 0.8, 0.2, 1234, 50_000_000, 0)
    history = power.append_checkpoint_event(history, {"kind": "record", "record": dataclasses.asdict(record)}, signer)
    history = power.append_checkpoint_event(history, {"kind": "session", "wall_seconds": 3.0, "CPU_seconds": 2.0}, signer)
    metrics = power.capacity_metrics(history, signer)
    assert metrics["restart_count"] == 1
    assert metrics["total_wall_seconds_across_restarts"] == 5.0
    assert metrics["total_CPU_seconds_across_restarts"] == 3.0
    assert metrics["worker_peak_RSS_bytes_by_pid"] == {"1234": 50_000_000}
    assert metrics["worker_process_exit_status_by_pid"] == {"1234": 0}
    changed = json.loads(json.dumps(history)); changed[0]["event"]["wall_seconds"] = 200
    with pytest.raises(power.StrategicV11PowerV3Error):
        power.validate_checkpoint_history(changed, signer)
    with pytest.raises(power.StrategicV11PowerV3Error):
        power.validate_checkpoint_history(history, power.HMACCheckpointSigner(b"y" * 32))


def test_review_gate_is_non_executable_and_rejects_fabricated_or_unpinned_review(tmp_path, monkeypatch):
    monkeypatch.delenv(power.REVIEW_SHA_ENV, raising=False)
    with pytest.raises(power.StrategicV11PowerV3Error, match="pin absent"):
        power.validate_capacity_review_gate(repo_root=tmp_path)
    review = tmp_path / power.FUTURE_REVIEW_PATH
    review.parent.mkdir(parents=True)
    review.write_text(json.dumps({"artifact":"stage4_strategic_v11_low_data_power_protocol_v3_independent_review","severity_counts":{"P0":0,"P1":0},"verdict":{"exact_package_accepted":True,"capacity_pilot_execution_authorized":True,"full_112000_replay_execution_authorized":False},"bindings":{}}), encoding="ascii")
    monkeypatch.setenv(power.REVIEW_SHA_ENV, hashlib.sha256(review.read_bytes()).hexdigest())
    with pytest.raises(power.StrategicV11PowerV3Error, match="binding inventory"):
        power.validate_capacity_review_gate(repo_root=tmp_path)


def test_capacity_pilot_remains_closed_and_is_not_run(tmp_path, monkeypatch):
    monkeypatch.delenv(power.REVIEW_SHA_ENV, raising=False)
    with pytest.raises(power.StrategicV11PowerV3Error):
        power.run_capacity_pilot(tmp_path / "checkpoint.json", repo_root=REPO_ROOT)
    assert not (tmp_path / "checkpoint.json").exists()

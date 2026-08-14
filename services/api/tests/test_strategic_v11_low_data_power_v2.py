from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

import numpy as np
import pytest

from app.fund_policy import strategic_tournament_kernel_v11_low_data as v11
import app.fund_policy.strategic_v11_low_data_power_v2 as power


REPO_ROOT = Path(__file__).resolve().parents[3]
V1_HASHES = {
    "docs/fund/stage4-strategic-v11-low-data-power-protocol-v1-2026-08-08.json": "432e47db8a0e7d3b70344e8df8b391e0e8b12a7a4a1b734c6b7b6a94108d8c02",
    "docs/fund/stage4-strategic-v11-low-data-power-protocol-v1-independent-review-2026-08-08.json": "b670fdf45cea09968bc81f1f363584c982f36a916d50d579320be6cb598e2500",
    "services/api/app/fund_policy/strategic_v11_low_data_power_v1.py": "0b9f08e84d1dd022f52ad413a6b73b2e2b55f3c0b23fa70315fcdcb970043888",
    "services/api/app/fund_policy/strategic_v11_low_data_power_v1_review.py": "9b1dfb8486bd84843f0208b7aa83c9c98a1e007dc7e0d30ece399c7c1090ad91",
    "services/api/tests/test_strategic_v11_low_data_power_v1.py": "004b3e93c41b024a415298c15e0899bb2bf0c8fde9307642d6f3d0104368126c",
    "services/api/tests/test_strategic_v11_low_data_power_v1_review.py": "bf94e07785d3ff83bec3ff5de28a4b22bb7c5b6441fb962d831e144c3dc5e8e7",
}


def _scores(offset: float = 0.0):
    return tuple(offset + index / 1000 for index in range(7))


def _folds(winner: int = 6, extreme: bool = False):
    rows = []
    for family in range(7):
        base = 1.0 if family == winner else family / 20
        rows.append((base + (10 if extreme and family == winner else 0), base, base))
    return tuple(rows)


def _summary(DGP_id: str, phase: str, index: int, *, perturbation_id: str = "none", valid: bool = True, family: str | None = None, configuration: str | None = None, digest_suffix: str = ""):
    identity = power.make_replay_identity(DGP_id, phase, index, perturbation_id)
    selected = family or v11.FAMILY_IDS[-1]
    configuration = configuration or "ellipsoidal_robust_mean_variance__fixture"
    digest = hashlib.sha256(f"{identity.replay_identity_sha256}|{digest_suffix}".encode()).hexdigest() if valid else None
    return power.authenticate_summary(
        identity, valid=valid, frozen_family_id=selected if valid else None,
        final_configuration_id=configuration if valid else None,
        family_scores=_scores(index / 1_000_000) if valid else (None,) * 7,
        outer_fold_scores=_folds() if valid else (None,) * 7,
        executor_replay_sha256=digest, failure=None if valid else "invalid",
    )


def test_v2_binds_exact_rejected_review_and_preserves_every_v1_byte():
    document = power.load_and_validate_protocol(repo_root=REPO_ROOT)
    assert hashlib.sha256((REPO_ROOT / power.PROTOCOL_PATH).read_bytes()).hexdigest() == power.CANONICAL_PROTOCOL_SHA256
    assert document["bindings"]["rejected_v1_independent_review"]["sha256"] == power.V1_REVIEW_SHA256
    for relative, digest in V1_HASHES.items():
        assert hashlib.sha256((REPO_ROOT / relative).read_bytes()).hexdigest() == digest


def test_80k_plus_32k_remains_a_closed_later_gate():
    document = power.load_and_validate_protocol(repo_root=REPO_ROOT)
    assert power.MANDATORY_BASE_REPLAYS == 80_000
    assert power.ADDITIONAL_STABILITY_REPLAYS == 32_000
    assert document["inventory"]["total_later_gate_full_executor_replays"] == 112_000
    assert not any(document["gates"].values())
    assert not any(document["authority"].values())


def test_calibration_and_evaluation_have_disjoint_identity_and_seed_namespaces():
    calibration = power.make_replay_identity(power.NULL_DGP_IDS[0], "calibration", 17)
    evaluation = power.make_replay_identity(power.NULL_DGP_IDS[0], "evaluation", 5017)
    assert calibration.replay_identity_sha256 != evaluation.replay_identity_sha256
    assert calibration.seed_sha256 != evaluation.seed_sha256
    with pytest.raises(power.StrategicV11PowerV2Error):
        power.make_replay_identity(power.NULL_DGP_IDS[0], "calibration", 5017)
    with pytest.raises(power.StrategicV11PowerV2Error):
        power.make_replay_identity(power.NULL_DGP_IDS[0], "evaluation", 17)


def test_summary_authenticates_every_provenance_field_and_executor_digest():
    row = _summary(power.NULL_DGP_IDS[0], "calibration", 0)
    assert power.validate_summary(row) == row
    for field, value in (
        ("DGP_id", power.NULL_DGP_IDS[1]), ("phase", "evaluation"),
        ("replication_index", 1), ("perturbation_id", "circular_block_3"),
        ("executor_replay_sha256", "0" * 64), ("summary_sha256", "0" * 64),
    ):
        changed = copy.copy(row)
        object.__setattr__(changed, field, value)
        with pytest.raises(power.StrategicV11PowerV2Error):
            power.validate_summary(changed)


def test_exact_inventory_rejects_duplicates_mislabels_and_independent_validity_failure(monkeypatch):
    monkeypatch.setattr(power, "CALIBRATION_RANGE", range(3))
    rows = [_summary(dgp_id, "calibration", index) for dgp_id in power.NULL_DGP_IDS for index in range(3)]
    fractions = power.validate_inventory(rows, phase="calibration", DGP_ids=power.NULL_DGP_IDS, indices=range(3))
    assert fractions == {dgp_id: 1.0 for dgp_id in power.NULL_DGP_IDS}
    duplicated = rows[:-1] + [rows[0]]
    with pytest.raises(power.StrategicV11PowerV2Error):
        power.validate_inventory(duplicated, phase="calibration", DGP_ids=power.NULL_DGP_IDS, indices=range(3))
    rows[0] = _summary(power.NULL_DGP_IDS[0], "calibration", 0, valid=False)
    with pytest.raises(power.StrategicV11PowerV2Error, match="validity floor"):
        power.validate_inventory(rows, phase="calibration", DGP_ids=power.NULL_DGP_IDS, indices=range(3))


def test_disjoint_inventory_rejects_reused_executor_digest(monkeypatch):
    monkeypatch.setattr(power, "CALIBRATION_RANGE", range(1))
    monkeypatch.setattr(power, "EVALUATION_RANGE", range(1, 2))
    calibration = [_summary(dgp_id, "calibration", 0) for dgp_id in power.NULL_DGP_IDS]
    evaluation = [_summary(dgp_id, "evaluation", 1) for dgp_id in power.ALL_DGP_IDS]
    power.assert_disjoint_inventories(calibration, evaluation)
    reused = evaluation[0]
    body = power.authenticate_summary(
        power.make_replay_identity(reused.DGP_id, "evaluation", 1), valid=True,
        frozen_family_id=reused.frozen_family_id,
        final_configuration_id=reused.final_configuration_id,
        family_scores=reused.family_scores, outer_fold_scores=reused.outer_fold_scores,
        executor_replay_sha256=calibration[0].executor_replay_sha256, failure=None,
    )
    evaluation[0] = body
    with pytest.raises(power.StrategicV11PowerV2Error, match="overlap"):
        power.assert_disjoint_inventories(calibration, evaluation)


def test_calibration_applies_validity_before_statistics_and_power_requires_oracle_family(monkeypatch):
    monkeypatch.setattr(power, "CALIBRATION_RANGE", range(20))
    monkeypatch.setattr(power, "EVALUATION_RANGE", range(20, 40))
    calibration_rows = [_summary(dgp_id, "calibration", index) for dgp_id in power.NULL_DGP_IDS for index in range(20)]
    calibration = power.calibrate_familywise(calibration_rows)
    evaluation_rows = []
    document = power.load_and_validate_protocol(repo_root=REPO_ROOT, verify_oracles=False)
    registry = power.dgp_registry(document=document)
    for dgp_id in power.ALL_DGP_IDS:
        family = registry[dgp_id]["target_family"] if dgp_id in power.ALTERNATIVE_DGP_IDS else v11.FAMILY_IDS[-1]
        evaluation_rows.extend(_summary(dgp_id, "evaluation", index, family=family) for index in range(20, 40))
    result = power.evaluate_power(calibration_rows, evaluation_rows, calibration, document=document)
    assert all(item["oracle_target_family"] == registry[dgp_id]["target_family"] for dgp_id, item in result["DGP_results"].items() if dgp_id in power.ALTERNATIVE_DGP_IDS)
    wrong = evaluation_rows.index(next(row for row in evaluation_rows if row.DGP_id == power.ALTERNATIVE_DGP_IDS[0]))
    original = evaluation_rows[wrong]
    evaluation_rows[wrong] = power.authenticate_summary(power.make_replay_identity(original.DGP_id, "evaluation", original.replication_index), valid=True, frozen_family_id="fixed_policy", final_configuration_id="wrong", family_scores=tuple(score + 100 for score in original.family_scores), outer_fold_scores=original.outer_fold_scores, executor_replay_sha256=hashlib.sha256(b"wrong-target").hexdigest(), failure=None)
    changed = power.evaluate_power(calibration_rows, evaluation_rows, calibration, document=document)
    assert changed["DGP_results"][power.ALTERNATIVE_DGP_IDS[0]]["target_family_successes"] <= result["DGP_results"][power.ALTERNATIVE_DGP_IDS[0]]["target_family_successes"]


@pytest.mark.parametrize("perturbation_id", power.PERTURBATION_IDS)
def test_stability_perturbation_is_deterministic_and_bound_to_exact_pair(perturbation_id):
    identity = power.make_replay_identity(power.NULL_DGP_IDS[0], "stability_base", 7)
    matrix = np.arange(148 * 6, dtype=np.float64).reshape(148, 6)
    first_identity, first = power.deterministic_perturbation(matrix, identity, perturbation_id)
    second_identity, second = power.deterministic_perturbation(matrix, identity, perturbation_id)
    assert first_identity == second_identity
    assert first_identity.replication_index == identity.replication_index
    assert first_identity.DGP_id == identity.DGP_id
    np.testing.assert_array_equal(first, second)


@pytest.mark.parametrize("DGP_id", power.ALTERNATIVE_DGP_IDS)
def test_population_oracle_identifies_target_family_at_minimum_effect_against_all_45(DGP_id):
    document = power.load_and_validate_protocol(repo_root=REPO_ROOT, verify_oracles=False)
    result = power.population_oracle(DGP_id, document=document)
    spec = power.dgp_registry(document=document)[DGP_id]
    assert len(result["rows"]) == 45
    assert {row["configuration_id"] for row in result["rows"]} == {
        configuration.configuration_id for configuration in v11.configuration_registry()
    }
    assert result["winner_family"] == spec["target_family"]
    assert result["winner_family"] != result["matched_null_winner_family"]
    assert result["target_family_margin"] >= spec["oracle_minimum_margin"]
    assert result["identified"] is True
    assert result["oracle_sha256"] == power.EXPECTED_ORACLE_DIGESTS[DGP_id]


def test_each_alternative_changes_only_its_frozen_matched_null_mechanism():
    document = power.load_and_validate_protocol(repo_root=REPO_ROOT, verify_oracles=False)
    registry = power.dgp_registry(document=document)
    for DGP_id in power.ALTERNATIVE_DGP_IDS:
        spec = registry[DGP_id]
        assert spec["effect"] > 0
        assert registry[spec["matched_null"]]["effect"] == 0
        null_mu, null_cov = power.analytic_moments(spec["matched_null"], document=document)
        alternative_mu, alternative_cov = power.analytic_moments(DGP_id, document=document)
        if DGP_id == "A1_mean_tilt_minimum":
            assert not np.array_equal(null_mu, alternative_mu)
            np.testing.assert_allclose(null_cov, alternative_cov)
        else:
            np.testing.assert_allclose(null_mu, alternative_mu, atol=0.01)
            assert not np.array_equal(null_cov, alternative_cov)


def test_paired_stability_measures_exact_base_agreement_not_global_mode(monkeypatch):
    monkeypatch.setattr(power, "STABILITY_RANGE", range(2))
    base = [_summary(dgp_id, "stability_base", index, family=v11.FAMILY_IDS[0], configuration="base") for dgp_id in power.ALL_DGP_IDS for index in range(2)]
    changed = {
        perturbation: [_summary(dgp_id, "stability_perturbation", index, perturbation_id=perturbation, family=v11.FAMILY_IDS[-1], configuration="changed") for dgp_id in power.ALL_DGP_IDS for index in range(2)]
        for perturbation in power.PERTURBATION_IDS
    }
    result = power.evaluate_paired_stability(base, changed)
    assert all(item["paired_family_agreement"] == 0 for item in result["pair_results"].values())
    assert result["joint_gate_passed"] is False


def test_fold_influence_detects_single_fold_dominance():
    identity = power.make_replay_identity(power.NULL_DGP_IDS[0], "stability_base", 0)
    balanced = power.authenticate_summary(identity, valid=True, frozen_family_id=v11.FAMILY_IDS[-1], final_configuration_id="cfg", family_scores=_scores(), outer_fold_scores=_folds(), executor_replay_sha256="1" * 64, failure=None)
    extreme = power.authenticate_summary(identity, valid=True, frozen_family_id=v11.FAMILY_IDS[-1], final_configuration_id="cfg", family_scores=_scores(), outer_fold_scores=_folds(extreme=True), executor_replay_sha256="2" * 64, failure=None)
    assert power.fold_influence(extreme) > power.fold_influence(balanced)
    assert power.fold_influence(extreme) > 0.34


def test_capacity_validator_bytes_are_authenticated_before_import(tmp_path, monkeypatch):
    review = tmp_path / power.FUTURE_REVIEW_PATH
    validator = tmp_path / power.FUTURE_REVIEW_VALIDATOR_PATH
    review.parent.mkdir(parents=True, exist_ok=True)
    validator.parent.mkdir(parents=True, exist_ok=True)
    review.write_text("{}", encoding="ascii")
    side_effect = tmp_path / "IMPORTED"
    validator.write_text(f"from pathlib import Path\nPath({str(side_effect)!r}).write_text('bad')\n", encoding="ascii")
    monkeypatch.setenv(power.REVIEW_SHA_ENV, hashlib.sha256(review.read_bytes()).hexdigest())
    monkeypatch.setenv(power.REVIEW_VALIDATOR_SHA_ENV, "0" * 64)
    with pytest.raises(power.StrategicV11PowerV2Error, match="before import"):
        power.validate_capacity_review_gate(repo_root=tmp_path)
    assert not side_effect.exists()


def test_authenticated_strict_validator_rejects_fabricated_review(tmp_path, monkeypatch):
    review = tmp_path / power.FUTURE_REVIEW_PATH
    validator = tmp_path / power.FUTURE_REVIEW_VALIDATOR_PATH
    review.parent.mkdir(parents=True, exist_ok=True)
    validator.parent.mkdir(parents=True, exist_ok=True)
    review.write_text(json.dumps({"verdict": {"exact_package_accepted": True}}), encoding="ascii")
    validator.write_text(
        "def validate_strategic_v11_low_data_power_v2_review(payload, **kwargs):\n"
        "    raise ValueError('strict semantics rejected fabricated review')\n",
        encoding="ascii",
    )
    monkeypatch.setenv(power.REVIEW_SHA_ENV, hashlib.sha256(review.read_bytes()).hexdigest())
    monkeypatch.setenv(power.REVIEW_VALIDATOR_SHA_ENV, hashlib.sha256(validator.read_bytes()).hexdigest())
    with pytest.raises(ValueError, match="fabricated"):
        power.validate_capacity_review_gate(repo_root=tmp_path)


def test_capacity_protocol_freezes_CPU_wall_RSS_checkpoint_restart_and_equivalence_without_running():
    document = power.load_and_validate_protocol(repo_root=REPO_ROOT)
    measurements = set(document["capacity"]["measurements"])
    assert {
        "backend_end_to_end_wall_seconds", "backend_process_CPU_user_seconds",
        "backend_process_CPU_system_seconds", "parent_peak_RSS_bytes",
        "aggregate_worker_reported_peak_RSS_bytes", "maximum_worker_peak_RSS_bytes",
        "worker_exit_codes", "checkpoint_SHA256", "restart_skipped_exact_replay_identities",
        "serial_parallel_digest_equivalence",
    } <= measurements
    assert document["capacity"]["pilot_not_run"] is True
    assert document["capacity"]["capacity_or_power_conclusion"] is False
    assert document["capacity"]["extrapolation_authorized"] is False


def test_capacity_runner_stays_closed_without_release_pins(tmp_path, monkeypatch):
    monkeypatch.delenv(power.REVIEW_SHA_ENV, raising=False)
    monkeypatch.delenv(power.REVIEW_VALIDATOR_SHA_ENV, raising=False)
    with pytest.raises(power.StrategicV11PowerV2Error):
        power.run_capacity_pilot(tmp_path / "checkpoint.json", repo_root=REPO_ROOT)
    assert not (tmp_path / "checkpoint.json").exists()

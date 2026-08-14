from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from app.fund_policy import strategic_tournament_kernel_v11_low_data as v11
from app.fund_policy import strategic_v11_low_data_power_v1 as power
from app.fund_policy.strategic_v11_low_data_power_v1_review import (
    CANONICAL_REVIEW_SHA256,
    EXPECTED_BINDINGS,
    REVIEW_PATH,
    StrategicV11LowDataPowerReviewError,
    load_and_validate_strategic_v11_low_data_power_review,
    validate_strategic_v11_low_data_power_review,
)


REPO_ROOT = Path(__file__).resolve().parents[3]


def _summary(
    dgp_id: str, index: int, *, family: str = "fixed_policy",
    configuration: str = "fixed_policy:diversified_growth",
    scores: tuple[float, ...] = tuple(float(value) for value in range(7)),
    fold_scores: tuple[tuple[float, ...], ...] | None = None,
    valid: bool = True,
) -> power.ReplaySummary:
    if fold_scores is None:
        fold_scores = tuple((float(rank), float(rank) + 0.1, float(rank) + 0.2) for rank in range(7))
    return power.ReplaySummary(
        dgp_id, index, valid, family if valid else None, configuration if valid else None,
        scores if valid else (None,) * 7, fold_scores if valid else (None,) * 7,
        hashlib.sha256(f"{dgp_id}:{index}".encode()).hexdigest() if valid else None,
        None if valid else "invalid",
    )


def test_review_binds_exact_package_and_rejects_all_execution_authority():
    result = load_and_validate_strategic_v11_low_data_power_review(repo_root=REPO_ROOT)
    assert result == {
        "valid": True, "verdict": "rejected", "P0_findings": 0,
        "P1_findings": 7, "P2_findings": 1,
        "capacity_pilot_authorized": False,
        "full_power_execution_authorized": False,
        "empirical_authority": False, "trades_authorized": False,
    }
    assert hashlib.sha256((REPO_ROOT / REVIEW_PATH).read_bytes()).hexdigest() == CANONICAL_REVIEW_SHA256
    for relative, digest in EXPECTED_BINDINGS.values():
        assert hashlib.sha256((REPO_ROOT / relative).read_bytes()).hexdigest() == digest


def test_review_semantic_rebinding_is_rejected():
    payload = json.loads((REPO_ROOT / REVIEW_PATH).read_text(encoding="ascii"))
    payload["verdict"]["capacity_pilot_execution_authorized"] = True
    with pytest.raises(StrategicV11LowDataPowerReviewError):
        validate_strategic_v11_low_data_power_review(payload, repo_root=REPO_ROOT)


def test_calibration_accepts_duplicate_and_mislabeled_records():
    one = _summary("wrong-DGP", 7)
    calibration = {dgp_id: (one,) * power.CALIBRATION_REPLICATIONS for dgp_id in power.NULL_DGP_IDS}
    frozen = power.familywise_calibration(calibration)
    assert set(frozen["centers"]) == set(power.NULL_DGP_IDS)


def test_evaluation_accepts_the_same_records_used_for_calibration():
    reused = tuple(_summary(power.NULL_DGP_IDS[0], index) for index in range(power.EVALUATION_REPLICATIONS))
    calibration = {dgp_id: reused for dgp_id in power.NULL_DGP_IDS}
    frozen = power.familywise_calibration(calibration)
    evaluation = {dgp_id: reused for dgp_id in power.EXPECTED_DGP_IDS}
    result = power.evaluate_inference(evaluation, frozen, repo_root=REPO_ROOT)
    assert set(result["DGP_results"]) == set(power.EXPECTED_DGP_IDS)


def test_stability_global_mode_can_report_one_with_zero_paired_family_agreement():
    changed_family = v11.FAMILY_IDS[-1]
    winning_folds = tuple((0.0, 0.0, 0.0) if family == changed_family else (-1.0, -1.0, -1.0) for family in v11.FAMILY_IDS)
    bases = tuple(_summary("wrong-base-DGP", 50_000 + index, family=v11.FAMILY_IDS[0]) for index in range(power.STABILITY_BASES_PER_DGP))
    changed = tuple(
        _summary("wrong-perturbed-DGP", 90_000 + index, family=changed_family, configuration="other", fold_scores=winning_folds)
        for index in range(power.STABILITY_BASES_PER_DGP)
    )
    base = {dgp_id: bases for dgp_id in power.EXPECTED_DGP_IDS}
    perturbed = {dgp_id: {perturbation: changed for perturbation in power.PERTURBATION_IDS} for dgp_id in power.EXPECTED_DGP_IDS}
    result = power.evaluate_stability(base, perturbed)
    assert all(item["frozen_family_selection_frequency"] == 1.0 for item in result["DGP_results"].values())
    assert all(base_item.frozen_family_id != changed_item.frozen_family_id for base_item, changed_item in zip(bases, changed, strict=True))


def test_single_fold_contribution_threshold_accepts_extreme_one_fold_dominance():
    record = _summary("DGP", 0, fold_scores=((100.0, 0.0, 0.0),) * 7)
    assert power.single_fold_contribution_fraction(record) == pytest.approx(0.5)


def test_calibration_has_no_minimum_valid_fraction_gate():
    records = tuple(
        _summary(power.NULL_DGP_IDS[0], index, valid=index >= 100)
        for index in range(power.CALIBRATION_REPLICATIONS)
    )
    frozen = power.familywise_calibration({dgp_id: records for dgp_id in power.NULL_DGP_IDS})
    assert frozen["critical_value"] != float("-inf")
    assert "valid_fraction" not in frozen


def test_future_review_gate_accepts_a_fabricated_unhashed_review(tmp_path):
    review = {
        "artifact": "stage4_strategic_v11_low_data_power_protocol_v1_independent_review",
        "verdict": {
            "exact_package_accepted": True,
            "capacity_pilot_execution_authorized": True,
            "synthetic_power_execution_authorized": False,
        },
        "severity_counts": {"P0": 0, "P1": 0},
        "bindings": {},
    }
    for key, relative in {
        "protocol": power.PROTOCOL_PATH,
        "implementation": Path("services/api/app/fund_policy/strategic_v11_low_data_power_v1.py"),
        "tests": Path("services/api/tests/test_strategic_v11_low_data_power_v1.py"),
    }.items():
        source = REPO_ROOT / relative
        target = tmp_path / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(source.read_bytes())
        review["bindings"][key] = {"path": str(relative), "sha256": hashlib.sha256(source.read_bytes()).hexdigest()}
    review_path = tmp_path / power.FUTURE_REVIEW_PATH
    review_path.parent.mkdir(parents=True, exist_ok=True)
    review_path.write_text(json.dumps(review), encoding="ascii")
    assert power._validate_future_review_authorization(tmp_path)["verdict"]["capacity_pilot_execution_authorized"] is True


def test_capacity_and_full_simulations_remain_closed():
    payload = json.loads((REPO_ROOT / REVIEW_PATH).read_text(encoding="ascii"))
    assert payload["verdict"]["capacity_pilot_execution_authorized"] is False
    assert payload["verdict"]["full_112000_replay_execution_authorized"] is False
    assert payload["review_boundary"]["capacity_pilot_run"] is False
    assert payload["review_boundary"]["full_or_partial_power_simulations_run"] is False


def test_rejected_review_does_not_unlock_capacity_runner(tmp_path):
    with pytest.raises(power.StrategicV11PowerProtocolError, match="exact package not accepted"):
        power.run_capacity_pilot(tmp_path / "checkpoint.json", repo_root=REPO_ROOT)
    assert not (tmp_path / "checkpoint.json").exists()

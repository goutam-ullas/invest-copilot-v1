from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from app.fund_policy import strategic_tournament_kernel_v11_low_data as v11
from app.fund_policy.strategic_v11_low_data_power_v1 import (
    ACCEPTED_V11_REVIEW_SHA256,
    ADDITIONAL_STABILITY_REPLAYS,
    ALTERNATIVE_DGP_IDS,
    CANONICAL_PROTOCOL_SHA256,
    CALIBRATION_REPLICATIONS,
    EVALUATION_REPLICATIONS,
    EXPECTED_DGP_IDS,
    FUTURE_REVIEW_PATH,
    MANDATORY_BASE_REPLAYS,
    NULL_DGP_IDS,
    PERTURBATION_IDS,
    PROTOCOL_PATH,
    REPLICATIONS_PER_DGP,
    ReplaySummary,
    StrategicV11PowerProtocolError,
    capacity_pilot_plan,
    clopper_pearson_one_sided,
    derive_seed,
    familywise_calibration,
    generate_dgp_matrix,
    leave_one_fold_out_same_family,
    load_and_validate_protocol,
    perturb_matrix,
    rank_direction_consistent,
    replication_rejects,
    run_capacity_pilot,
    single_fold_contribution_fraction,
    strict_json_loads,
    summarize_result,
)


REPO_ROOT = Path(__file__).resolve().parents[3]


def _summary(
    dgp_id: str,
    index: int,
    scores: tuple[float | None, ...],
    *,
    valid: bool = True,
    family: str | None = "fixed_policy",
    configuration: str | None = "fixed_policy:diversified_growth",
    fold_scores: tuple[tuple[float, ...] | None, ...] | None = None,
) -> ReplaySummary:
    if fold_scores is None:
        fold_scores = tuple((float(rank), float(rank) + 0.1, float(rank) + 0.2) for rank in range(7))
    return ReplaySummary(
        dgp_id, index, valid, family, configuration, scores, fold_scores,
        hashlib.sha256(f"{dgp_id}:{index}".encode()).hexdigest() if valid else None,
        None if valid else "invalid",
    )


def test_exact_protocol_binds_accepted_v11_and_keeps_all_authority_closed():
    document = load_and_validate_protocol(repo_root=REPO_ROOT)
    assert hashlib.sha256((REPO_ROOT / PROTOCOL_PATH).read_bytes()).hexdigest() == CANONICAL_PROTOCOL_SHA256
    binding = document["binding"]["accepted_v11_independent_review"]
    assert binding["sha256"] == ACCEPTED_V11_REVIEW_SHA256
    assert hashlib.sha256((REPO_ROOT / binding["path"]).read_bytes()).hexdigest() == ACCEPTED_V11_REVIEW_SHA256
    assert document["gates"]["synthetic_execution_authorized"] is False
    assert not any(document["authority"].values())


def test_protocol_freezes_eight_DGPs_and_does_not_reduce_80000_gate():
    document = load_and_validate_protocol(repo_root=REPO_ROOT)
    assert tuple(item["id"] for item in document["DGPs"]) == EXPECTED_DGP_IDS
    assert NULL_DGP_IDS == EXPECTED_DGP_IDS[:4]
    assert ALTERNATIVE_DGP_IDS == EXPECTED_DGP_IDS[4:]
    assert REPLICATIONS_PER_DGP == 10_000
    assert CALIBRATION_REPLICATIONS == 5_000
    assert EVALUATION_REPLICATIONS == 5_000
    assert MANDATORY_BASE_REPLAYS == 80_000
    assert ADDITIONAL_STABILITY_REPLAYS == 32_000
    assert document["design"]["stability_replays_are_additional"] is True
    assert document["design"]["full_v11_executor_inside_every_base_and_stability_replay"] is True
    assert document["design"]["transaction_cost_rate_one_way"] == 0.003


def test_strict_json_rejects_duplicate_and_nonfinite_numbers():
    with pytest.raises(StrategicV11PowerProtocolError, match="duplicate"):
        strict_json_loads(b'{"a":1,"a":2}')
    with pytest.raises(StrategicV11PowerProtocolError, match="nonfinite"):
        strict_json_loads(b'{"a":NaN}')
    with pytest.raises(StrategicV11PowerProtocolError, match="nonfinite"):
        strict_json_loads(b'{"a":1e999}')


def test_semantic_mutations_are_rejected(tmp_path):
    document = json.loads((REPO_ROOT / PROTOCOL_PATH).read_text(encoding="ascii"))
    mutations = (
        lambda item: item["design"].update(replications_per_DGP=9999),
        lambda item: item["design"].update(mandatory_base_full_executor_replays=79999),
        lambda item: item["design"].update(stability_replays_are_additional=False),
        lambda item: item["design"].update(transaction_cost_rate_one_way=0),
        lambda item: item["DGPs"].pop(),
        lambda item: item["inference"].update(minimum_valid_replication_fraction=0.9),
        lambda item: item["stability"].update(additional_full_executor_replays=0),
        lambda item: item["gates"].update(synthetic_execution_authorized=True),
        lambda item: item["authority"].update(synthetic_power_execution=True),
    )
    for index, mutate in enumerate(mutations):
        changed = copy.deepcopy(document)
        mutate(changed)
        root = tmp_path / str(index)
        target = root / PROTOCOL_PATH
        target.parent.mkdir(parents=True)
        target.write_text(json.dumps(changed), encoding="ascii")
        review_target = root / document["binding"]["accepted_v11_independent_review"]["path"]
        review_target.parent.mkdir(parents=True, exist_ok=True)
        review_target.write_bytes((REPO_ROOT / document["binding"]["accepted_v11_independent_review"]["path"]).read_bytes())
        with pytest.raises(StrategicV11PowerProtocolError):
            load_and_validate_protocol(repo_root=root)


def test_SHA256_seed_namespaces_are_deterministic_and_separate():
    first = derive_seed("base", EXPECTED_DGP_IDS[0], 17)
    assert first == derive_seed("base", EXPECTED_DGP_IDS[0], 17)
    assert first != derive_seed("base", EXPECTED_DGP_IDS[0], 18)
    assert first != derive_seed("capacity", EXPECTED_DGP_IDS[0], 17)
    assert first.bit_length() <= 128
    with pytest.raises(StrategicV11PowerProtocolError):
        derive_seed("unregistered", EXPECTED_DGP_IDS[0], 17)


@pytest.mark.parametrize("dgp_id", EXPECTED_DGP_IDS)
def test_each_frozen_DGP_is_finite_reproducible_and_six_sleeve(dgp_id):
    first = generate_dgp_matrix(dgp_id, 3, repo_root=REPO_ROOT)
    second = generate_dgp_matrix(dgp_id, 3, repo_root=REPO_ROOT)
    different = generate_dgp_matrix(dgp_id, 4, repo_root=REPO_ROOT)
    assert first.shape == (148, 6)
    assert first.dtype == np.float64
    assert np.isfinite(first).all()
    np.testing.assert_array_equal(first, second)
    assert not np.array_equal(first, different)


@pytest.mark.parametrize("perturbation_id", PERTURBATION_IDS)
def test_perturbations_are_exact_length_reproducible_resamples(perturbation_id):
    matrix = np.arange(148 * 6, dtype=np.float64).reshape(148, 6)
    first = perturb_matrix(matrix, NULL_DGP_IDS[0], 9, perturbation_id)
    second = perturb_matrix(matrix, NULL_DGP_IDS[0], 9, perturbation_id)
    assert first.shape == matrix.shape
    np.testing.assert_array_equal(first, second)
    assert all(any(np.array_equal(row, source) for source in matrix) for row in first)


def test_familywise_critical_value_uses_worst_null_and_invalid_size_is_rejection():
    calibration = {}
    for dgp_rank, dgp_id in enumerate(NULL_DGP_IDS):
        calibration[dgp_id] = tuple(
            _summary(dgp_id, index, tuple(float(dgp_rank + family + index / 10_000) for family in range(7)))
            for index in range(CALIBRATION_REPLICATIONS)
        )
    frozen = familywise_calibration(calibration)
    assert frozen["critical_value"] == max(frozen["per_null_critical_values"].values())
    invalid_null = _summary(NULL_DGP_IDS[0], 5001, (None,) * 7, valid=False, family=None, configuration=None)
    invalid_alt = _summary(ALTERNATIVE_DGP_IDS[0], 5001, (None,) * 7, valid=False, family=None, configuration=None)
    assert replication_rejects(invalid_null, NULL_DGP_IDS[0], frozen) is True
    assert replication_rejects(invalid_alt, NULL_DGP_IDS[0], frozen) is False


def test_calibration_requires_exact_5000_by_four_nulls():
    records = tuple(_summary(NULL_DGP_IDS[0], index, tuple(float(rank) for rank in range(7))) for index in range(10))
    with pytest.raises(StrategicV11PowerProtocolError, match="four null"):
        familywise_calibration({NULL_DGP_IDS[0]: records})
    with pytest.raises(StrategicV11PowerProtocolError, match="5,000"):
        familywise_calibration({dgp_id: records for dgp_id in NULL_DGP_IDS})


def test_exact_one_sided_clopper_pearson_bounds_are_ordered():
    upper = clopper_pearson_one_sided(250, 5000, side="upper")
    lower = clopper_pearson_one_sided(4000, 5000, side="lower")
    assert 0.05 < upper < 0.06
    assert 0.78 < lower < 0.80


def test_all_stability_estimands_are_executable_and_fail_closed():
    winner = v11.FAMILY_IDS[-1]
    base = _summary(NULL_DGP_IDS[0], 0, tuple(float(rank) for rank in range(7)), family=winner)
    same = _summary(NULL_DGP_IDS[0], 0, tuple(float(rank) + 0.01 for rank in range(7)), family=winner)
    reversed_record = _summary(NULL_DGP_IDS[0], 0, tuple(float(6 - rank) for rank in range(7)), family=winner)
    assert rank_direction_consistent(base, same) is True
    assert rank_direction_consistent(base, reversed_record) is False
    assert 0.0 <= single_fold_contribution_fraction(base) <= 1.0
    assert leave_one_fold_out_same_family(base) is True
    invalid = _summary(NULL_DGP_IDS[0], 1, (None,) * 7, valid=False, family=None, configuration=None, fold_scores=(None,) * 7)
    assert rank_direction_consistent(base, invalid) is False
    assert single_fold_contribution_fraction(invalid) == 1.0
    assert leave_one_fold_out_same_family(invalid) is False


def test_result_summary_uses_all_families_three_outer_paths_and_complete_digest(monkeypatch):
    paths = {}
    family_results = {}
    for family_rank, family in enumerate(v11.FAMILY_IDS):
        ids = tuple(f"{family}:{fold}" for fold in range(3))
        for fold, path_id in enumerate(ids):
            paths[path_id] = SimpleNamespace(net_returns=(0.001 * (family_rank + fold + 1),) * 12)
        family_results[family] = SimpleNamespace(valid=True, score=0.01 + family_rank, outer_path_ids=ids)
    result = SimpleNamespace(
        valid=True, frozen_family_id=v11.FAMILY_IDS[0], final_configuration_id="cfg",
        family_results=family_results, paths=paths, failure_reason=None,
    )
    monkeypatch.setattr(v11, "complete_replay_digest_v11_low_data", lambda value: "a" * 64)
    summary = summarize_result(NULL_DGP_IDS[0], 0, result)
    assert len(summary.family_scores) == 7
    assert all(scores is not None and len(scores) == 3 for scores in summary.outer_fold_scores)
    assert summary.replay_sha256 == "a" * 64


def test_capacity_pilot_is_small_noninferential_and_locked_before_review(tmp_path):
    plan = capacity_pilot_plan(repo_root=REPO_ROOT)
    assert plan["replications_per_DGP"] == 2
    assert plan["full_replays_per_backend"] == 4
    assert plan["power_or_capacity_conclusion_authorized"] is False
    assert plan["extrapolation_to_80000_or_112000_replays_authorized"] is False
    assert not (REPO_ROOT / FUTURE_REVIEW_PATH).exists()
    with pytest.raises(StrategicV11PowerProtocolError, match="has not authorized"):
        run_capacity_pilot(tmp_path / "checkpoint.json", repo_root=REPO_ROOT)


def test_module_exposes_no_power_study_or_empirical_runner():
    import app.fund_policy.strategic_v11_low_data_power_v1 as module

    for name in (
        "run_power_study", "run_calibration", "run_stability_study", "load_outcomes",
        "admit", "allocate", "order", "trade",
    ):
        assert not hasattr(module, name)

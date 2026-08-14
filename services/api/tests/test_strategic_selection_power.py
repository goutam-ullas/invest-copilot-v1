from __future__ import annotations

import ast
import copy
import hashlib
import json
from pathlib import Path

import numpy as np
import pytest

from app.fund_policy.strategic_selection_power import (
    CANONICAL_FILE_SHA256,
    DGP_IDS,
    FRAMEWORK_PATH,
    ORDERED_SLEEVES,
    NestedFold,
    StrategicSelectionPowerError,
    annualized_ce_excess,
    candidate_return_cube,
    ce_null_recenter,
    family_performance_differentials,
    generate_synthetic_sleeve_returns,
    load_framework,
    monthly_certainty_equivalent,
    nested_selected_paths,
    selection_adjusted_bootstrap,
    simulation_bookkeeping,
    stationary_bootstrap_indices,
    validate_bound_files,
    validate_framework_semantics,
    wilson_interval,
)


REPO_ROOT = Path(__file__).resolve().parents[3]
MODULE_PATH = REPO_ROOT / "services/api/app/fund_policy/strategic_selection_power.py"


def _document() -> dict:
    return json.loads((REPO_ROOT / FRAMEWORK_PATH).read_text(encoding="ascii"))


def _folds() -> tuple[NestedFold, ...]:
    return (
        NestedFold(inner_validation_intervals=((0, 6), (6, 12)), outer_validation_interval=(12, 18)),
        NestedFold(inner_validation_intervals=((0, 6), (6, 12)), outer_validation_interval=(18, 24)),
    )


def _weights() -> np.ndarray:
    equal = np.repeat(1.0 / 6.0, 6)
    return np.array(
        [
            [equal, equal],
            [[0.15, 0.10, 0.30, 0.15, 0.15, 0.15], [0.10, 0.10, 0.40, 0.10, 0.10, 0.20]],
            [[0.10, 0.25, 0.20, 0.15, 0.15, 0.15], [0.05, 0.30, 0.15, 0.20, 0.15, 0.15]],
        ],
        dtype=float,
    )


def test_canonical_artifact_and_exact_bindings_validate():
    path = REPO_ROOT / FRAMEWORK_PATH
    assert hashlib.sha256(path.read_bytes()).hexdigest() == CANONICAL_FILE_SHA256
    assert load_framework(repo_root=REPO_ROOT) == _document()
    validate_bound_files(_document(), repo_root=REPO_ROOT)


def test_stable_tournament_v4_package_is_bound_but_calibration_remains_closed():
    document = _document()
    assert document["tournament_v4_binding"] == {
        "present_at_framework_freeze": True,
        "contract_path": "docs/fund/stage4-strategic-allocation-tournament-prereg-v4-2026-08-08.json",
        "contract_sha256": "30a96d91d0c72642bf72366f45067ee444dd677ce5a04fbf50615567e939d56f",
        "validator_sha256": "9039df0a102feada5e3d34ec8a42fd43528d36c57f7b90ab3833a1a379cdfcae",
        "tests_sha256": "7c6f5e01ad29d7af648c8687de1adb1e84a6d597282faff19dd757d510dad4e3",
        "stability_check": "two_consecutive_hash_checks_and_test_runs_matched_41_tests_passed",
        "binding_permitted_after_stable_final_bytes_only": True,
        "v4_independent_review_passed": False,
        "framework_implements_complete_v4_family_path_procedure": False,
        "framework_execution_or_calibration_authorized": False,
    }
    assert document["authority"]["synthetic_primitive_execution_authorized"] is True
    assert all(
        value is False
        for key, value in document["authority"].items()
        if key != "synthetic_primitive_execution_authorized"
    )


def test_all_six_sleeve_DGP_families_are_finite_reproducible_and_distinct():
    assert len(ORDERED_SLEEVES) == 6
    digests = set()
    for dgp_id in DGP_IDS:
        first = generate_synthetic_sleeve_returns(dgp_id, n_months=48, seed=17)
        second = generate_synthetic_sleeve_returns(dgp_id, n_months=48, seed=17)
        assert first.shape == (48, 6)
        assert np.isfinite(first).all()
        np.testing.assert_array_equal(first, second)
        digests.add(hashlib.sha256(first.tobytes()).hexdigest())
    assert len(digests) == len(DGP_IDS)


def test_DGP_seed_and_alternative_margin_change_only_synthetic_output():
    base = generate_synthetic_sleeve_returns("alternative_persistent_risk_premium", seed=4)
    seed_changed = generate_synthetic_sleeve_returns("alternative_persistent_risk_premium", seed=5)
    margin_changed = generate_synthetic_sleeve_returns(
        "alternative_persistent_risk_premium", seed=4, annual_ce_margin=0.015
    )
    assert not np.array_equal(base, seed_changed)
    assert not np.array_equal(base, margin_changed)
    with pytest.raises(StrategicSelectionPowerError):
        generate_synthetic_sleeve_returns("not_a_DGP")


def test_candidate_cube_requires_six_sleeves_long_only_and_fully_invested():
    returns = generate_synthetic_sleeve_returns("null_iid_gaussian", n_months=24, seed=1)
    cube = candidate_return_cube(returns, _weights())
    assert cube.shape == (3, 2, 24)
    invalid = _weights()
    invalid[1, 0, 0] = -0.01
    with pytest.raises(StrategicSelectionPowerError, match="long only"):
        candidate_return_cube(returns, invalid)
    invalid = _weights()
    invalid[1, 0] *= 0.5
    with pytest.raises(StrategicSelectionPowerError, match="sum to one"):
        candidate_return_cube(returns, invalid)


def test_inner_selection_is_invariant_to_outer_and_future_mutation():
    returns = generate_synthetic_sleeve_returns("null_cross_correlation", n_months=36, seed=9)
    cube = candidate_return_cube(returns, _weights())
    selections, _ = nested_selected_paths(cube, _folds())
    mutated = cube.copy()
    mutated[:, :, 12:] += np.arange(mutated.shape[0])[:, None, None] * 100.0
    mutated_selections, _ = nested_selected_paths(mutated, _folds())
    np.testing.assert_array_equal(selections, mutated_selections)


def test_inner_interval_that_reaches_outer_data_fails_closed():
    returns = generate_synthetic_sleeve_returns("null_iid_gaussian", n_months=24, seed=8)
    cube = candidate_return_cube(returns, _weights())
    leaking = (NestedFold(inner_validation_intervals=((0, 13),), outer_validation_interval=(12, 18)),)
    with pytest.raises(StrategicSelectionPowerError, match="leaks"):
        nested_selected_paths(cube, leaking)


def test_family_differentials_are_synchronized_and_benchmark_is_zero():
    returns = generate_synthetic_sleeve_returns("null_var1_autocorrelation", n_months=24, seed=3)
    cube = candidate_return_cube(returns, _weights())
    selections, differentials = family_performance_differentials(cube, _folds())
    assert selections.shape == (2, 3)
    assert differentials.shape == (3, 12)
    np.testing.assert_array_equal(differentials[0], np.zeros(12))


def test_CE_null_recenter_equalizes_every_configuration_without_changing_residuals():
    returns = generate_synthetic_sleeve_returns("null_stochastic_volatility", n_months=48, seed=19)
    cube = candidate_return_cube(returns, _weights())
    recentered = ce_null_recenter(cube)
    benchmark_ce = monthly_certainty_equivalent(recentered[0, 0])
    for family in range(recentered.shape[0]):
        for config in range(recentered.shape[1]):
            assert monthly_certainty_equivalent(recentered[family, config]) == pytest.approx(
                benchmark_ce, abs=1e-12
            )
            original_centered = cube[family, config] - cube[family, config].mean()
            recentered_centered = recentered[family, config] - recentered[family, config].mean()
            np.testing.assert_allclose(original_centered, recentered_centered, atol=1e-15, rtol=0.0)


def test_stationary_bootstrap_is_circular_reproducible_and_bounded():
    first = stationary_bootstrap_indices(50, expected_block_length=12, seed=71)
    second = stationary_bootstrap_indices(50, expected_block_length=12, seed=71)
    np.testing.assert_array_equal(first, second)
    assert first.min() >= 0 and first.max() < 50
    assert first.shape == (50,)
    assert np.any(first[1:] == (first[:-1] + 1) % 50)


@pytest.mark.parametrize("method", ["White_Reality_Check", "Hansen_SPA"])
def test_selection_adjusted_bootstrap_is_reproducible_and_reselects(method):
    returns = generate_synthetic_sleeve_returns("null_student_t_fat_tail", n_months=24, seed=12)
    cube = candidate_return_cube(returns, _weights())
    first = selection_adjusted_bootstrap(
        cube,
        _folds(),
        method=method,
        replications=25,
        expected_block_length=6,
        seed=33,
    )
    second = selection_adjusted_bootstrap(
        cube,
        _folds(),
        method=method,
        replications=25,
        expected_block_length=6,
        seed=33,
    )
    assert first["nested_selection_repeated_per_resample"] is True
    assert 1.0 / 26.0 <= first["p_value"] <= 1.0
    np.testing.assert_array_equal(first["bootstrap_statistics"], second["bootstrap_statistics"])


def test_bootstrap_rejects_unknown_method_and_invalid_replication_count():
    cube = candidate_return_cube(
        generate_synthetic_sleeve_returns("null_iid_gaussian", n_months=24, seed=2),
        _weights(),
    )
    with pytest.raises(StrategicSelectionPowerError, match="unknown"):
        selection_adjusted_bootstrap(
            cube, _folds(), method="unreviewed", replications=2, expected_block_length=6, seed=1
        )
    with pytest.raises(StrategicSelectionPowerError, match="replications"):
        selection_adjusted_bootstrap(
            cube, _folds(), method="White_Reality_Check", replications=0, expected_block_length=6, seed=1
        )


def test_size_and_power_bookkeeping_uses_Wilson_bounds_and_Monte_Carlo_error():
    size = simulation_bookkeeping(rejections=500, replications=10000, gate="size")
    power = simulation_bookkeeping(rejections=8500, replications=10000, gate="power")
    assert size["candidate_gate_passed"] is True
    assert size["Wilson_95_interval"][1] <= 0.07
    assert power["candidate_gate_passed"] is True
    assert power["Wilson_95_interval"][0] >= 0.80
    assert size["Monte_Carlo_standard_error"] <= 0.005
    assert power["Monte_Carlo_standard_error"] <= 0.005
    assert wilson_interval(0, 100)[0] == 0.0


def test_failed_replication_rate_and_weak_power_fail_closed():
    failed = simulation_bookkeeping(
        rejections=8500, replications=10000, failed_replications=11, gate="power"
    )
    weak = simulation_bookkeeping(rejections=7900, replications=10000, gate="power")
    oversized = simulation_bookkeeping(rejections=800, replications=10000, gate="size")
    assert failed["candidate_gate_passed"] is False
    assert weak["candidate_gate_passed"] is False
    assert oversized["candidate_gate_passed"] is False


def test_positive_annualized_CE_excess_is_measured_without_selecting_a_margin():
    benchmark = np.zeros(24)
    candidate = np.full(24, 0.001)
    assert annualized_ce_excess(candidate, benchmark) == pytest.approx(0.012)
    assert _document()["economic_margin_candidates"]["margin_selected"] is False


@pytest.mark.parametrize(
    "mutator",
    [
        lambda d: d.update({"status": "accepted"}),
        lambda d: d["tournament_v4_binding"].update({"framework_execution_or_calibration_authorized": True}),
        lambda d: d["results_blind_boundary"].update({"real_outcomes_accessed": True}),
        lambda d: d["synthetic_universe"]["ordered_sleeves"].reverse(),
        lambda d: d["DGP_families"][0].update({"null": False}),
        lambda d: d["nested_selection_kernel"].update({"future_outer_or_holdout_rows_may_select_inner_configuration": True}),
        lambda d: d["nested_selection_kernel"].update({"selection_must_be_repeated_inside_every_simulation_and_every_bootstrap_resample": False}),
        lambda d: d["selection_adjustment_candidates"].update({"framework_complete_v4_replay_implemented": True}),
        lambda d: d["selection_adjustment_candidates"]["bootstrap"].update({"synchronized_time_indices": False}),
        lambda d: d["simulation_design_candidates"].update({"early_stopping_permitted": True}),
        lambda d: d["simulation_design_candidates"].update({"calibration_complete": True}),
        lambda d: d["economic_margin_candidates"].update({"margin_selected": True}),
        lambda d: d["leakage_and_access_controls"].update({"real_data_adapter_present": True}),
        lambda d: d["completion_gates"].update({"power_gate_passed": True}),
        lambda d: d["authority"].update({"real_data_or_outcome_access_authorized": True}),
    ],
)
def test_authority_and_method_mutations_fail_even_after_canonical_rebind(mutator):
    document = copy.deepcopy(_document())
    mutator(document)
    with pytest.raises(StrategicSelectionPowerError):
        validate_framework_semantics(document)


def test_binding_role_or_hash_mutation_fails_closed():
    document = copy.deepcopy(_document())
    document["bindings"]["rejected_tournament_v3"]["role"] = "accepted_method"
    with pytest.raises(StrategicSelectionPowerError, match="binding rejected_tournament_v3 changed"):
        validate_bound_files(document, repo_root=REPO_ROOT)


def test_module_has_no_database_provider_broker_or_real_data_imports():
    tree = ast.parse(MODULE_PATH.read_text(encoding="ascii"))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)
    forbidden_fragments = ("sqlalchemy", "database", "integrations", "ibkr", "fred", "provider")
    assert not any(fragment in name for name in imported for fragment in forbidden_fragments)


def test_module_exposes_no_empirical_calibration_selection_allocation_or_trade_surface():
    import app.fund_policy.strategic_selection_power as module

    forbidden = (
        "load_outcomes",
        "query_database",
        "fetch_provider_data",
        "run_empirical_calibration",
        "select_empirical_winner",
        "allocate",
        "generate_orders",
        "trade",
    )
    assert all(not hasattr(module, name) for name in forbidden)

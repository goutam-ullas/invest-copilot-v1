from __future__ import annotations

import dataclasses

import numpy as np
import pytest

from app.fund_policy.strategic_tournament_kernel import (
    FAMILY_IDS,
    FIXED_POLICIES,
    INITIAL_HOLDINGS,
    KernelError,
    assert_dependencies,
    certainty_equivalent,
    configuration_registry,
    estimate_target,
    execute_path,
    execute_tournament_synthetic,
    project_target,
)
from app.fund_policy.strategic_tournament_v5 import generated_schedules, load_canonical_preregistration


def _synthetic() -> np.ndarray:
    generator = np.random.Generator(np.random.PCG64DXSM(20260808))
    common = generator.normal(0.002, 0.008, size=(182, 1))
    noise = generator.normal(0.0, 0.01, size=(182, 6))
    return common + noise + np.asarray((0.001, 0.0002, 0.003, 0.001, 0.0008, 0.001))


def test_dependency_and_exact_45_configuration_registry():
    assert_dependencies()
    registry = configuration_registry()
    assert len(registry) == len({item.configuration_id for item in registry}) == 45
    assert [sum(item.family_id == family for item in registry) for family in FAMILY_IDS] == [2, 2, 4, 4, 1, 16, 16]


def test_fixed_policies_are_frozen_and_inputs_are_immutable():
    assert np.allclose(FIXED_POLICIES["diversified_growth"], [0.1, 0.05, 0.4, 0.1, 0.15, 0.2])
    config = configuration_registry()[0]
    rows = _synthetic()[:60].copy()
    before = rows.copy()
    first = estimate_target(config, rows, INITIAL_HOLDINGS)
    second = estimate_target(config, rows, INITIAL_HOLDINGS)
    assert np.array_equal(rows, before)
    assert np.array_equal(first, second)


def test_projection_enforces_frozen_path_constraints():
    projected = project_target([0, 0, 1, 0, 0, 0], INITIAL_HOLDINGS)
    assert projected.sum() == pytest.approx(1.0, abs=2e-9)
    assert 0.5 * np.abs(projected - INITIAL_HOLDINGS).sum() <= 0.25 + 2e-9
    assert np.max(np.abs(projected - INITIAL_HOLDINGS)) <= 0.15 + 2e-9
    assert projected[0] + projected[3] <= 0.30 + 2e-9
    assert projected @ projected <= 0.35 + 2e-9


def test_path_uses_only_prior_rows_and_charges_first_transition():
    rows = _synthetic()
    config = configuration_registry()[0]
    result = execute_path(rows, config, [76, 88], estimation_stop=74)
    assert result.valid
    assert len(result.net_returns) == 12
    assert result.ledger[0]["information_return_interval"] == [0, 74]
    assert result.ledger[0]["rebalance"] is True
    assert result.ledger[0]["cost"] > 0
    assert [entry["month_index"] for entry in result.ledger if entry["rebalance"]] == [76, 79, 82, 85]


def test_future_mutation_cannot_change_first_target_or_first_return():
    rows = _synthetic()
    changed = rows.copy()
    changed[77:] = -0.5
    config = configuration_registry()[0]
    baseline = execute_path(rows, config, [76, 88], estimation_stop=74)
    attacked = execute_path(changed, config, [76, 88], estimation_stop=74)
    assert baseline.targets[0] == attacked.targets[0]
    assert baseline.net_returns[0] == attacked.net_returns[0]


def test_kernel_results_are_frozen_dataclasses_and_ce_is_fold_local():
    result = execute_path(_synthetic(), configuration_registry()[0], [76, 88], estimation_stop=74)
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.valid = False
    assert certainty_equivalent(result.net_returns) == pytest.approx(np.mean(result.net_returns) - 3 * np.var(result.net_returns, ddof=1))


def test_executor_rejects_noncanonical_synthetic_shape():
    document = load_canonical_preregistration()
    outer, final = generated_schedules(document)
    with pytest.raises(KernelError, match="exactly 182"):
        execute_tournament_synthetic(np.zeros((181, 6)), outer, final)


def test_real_data_handles_and_trading_surfaces_do_not_exist():
    import app.fund_policy.strategic_tournament_kernel as module

    for name in ("load_database", "load_provider", "load_outcomes", "generate_registry", "select_winner", "allocate", "order", "trade"):
        assert not hasattr(module, name)

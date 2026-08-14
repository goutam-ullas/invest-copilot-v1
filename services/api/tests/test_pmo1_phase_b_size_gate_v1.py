from __future__ import annotations

import numpy as np

from app.fund_policy import pmo1_phase_b_size_gate_v1 as gate


def test_counter_normal_and_panel_generation_are_deterministic():
    assert gate._normal("0.3", 1, 0, -240) == gate._normal("0.3", 1, 0, -240)
    first = gate.generate_null_panels("0.0", 2)
    second = gate.generate_null_panels("0.0", 2)
    assert first.shape == (2, 12, 24)
    assert np.array_equal(first, second)


def test_bootstrap_count_matrix_has_exact_24_draws():
    matrix = gate.bootstrap_count_matrix("T1_core_stagger_25", "N0", 19)
    assert matrix.shape == (19, 24)
    assert np.all(matrix.sum(axis=1) == 24.0)


def test_small_size_gate_replay_is_deterministic():
    first = gate.evaluate_rho("0.0", panels=8, resamples=49)
    second = gate.evaluate_rho("0.0", panels=8, resamples=49)
    assert first == second
    assert first["panels"] == 8
    assert first["resamples"] == 49
    assert 0.0 <= first["empirical_fwer"] <= 1.0

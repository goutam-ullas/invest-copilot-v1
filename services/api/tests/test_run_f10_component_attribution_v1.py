import importlib.util
from pathlib import Path

import numpy as np


PATH = Path(__file__).parents[1] / "scripts/run_f10_component_attribution_v1.py"
SPEC = importlib.util.spec_from_file_location("f10", PATH)
F10 = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(F10)


def test_shared_indexes_are_deterministic_and_bounded():
    a = F10.residual_indexes(20, 7)
    b = F10.residual_indexes(20, 7)
    assert np.array_equal(a, b)
    assert a.shape == (1000, 10)
    assert a.min() >= 0 and a.max() < 20


def test_crps_rewards_nearby_distribution():
    assert F10.crps(np.array([.09, .10, .11]), .10) < F10.crps(np.array([-.11, -.10, -.09]), .10)


def test_geometric_constant_return():
    assert abs(F10.geometric(np.repeat(.05, 10)) - .05) < 1e-12

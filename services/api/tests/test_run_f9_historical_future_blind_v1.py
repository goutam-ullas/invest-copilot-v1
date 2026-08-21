import importlib.util
from pathlib import Path

import numpy as np


PATH = Path(__file__).parents[1] / "scripts/run_f9_historical_future_blind_v1.py"
SPEC = importlib.util.spec_from_file_location("f9", PATH)
F9 = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(F9)


def test_geometric_round_trip():
    assert abs(F9.geometric(np.array([0.1] * 10)) - 0.1) < 1e-12


def test_crps_is_nonnegative_and_improves_near_observation():
    near = F9.crps(np.array([0.09, 0.10, 0.11]), 0.10)
    far = F9.crps(np.array([-0.11, -0.10, -0.09]), 0.10)
    assert near >= 0
    assert near < far


def test_cagr_shape():
    values = np.full((4, 10), 0.05)
    assert np.allclose(F9.cagr(values), 0.05)

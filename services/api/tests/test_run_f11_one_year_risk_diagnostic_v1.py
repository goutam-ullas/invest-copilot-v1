import importlib.util
from pathlib import Path

import numpy as np


PATH = Path(__file__).parents[1] / "scripts/run_f11_one_year_risk_diagnostic_v1.py"
SPEC = importlib.util.spec_from_file_location("f11_diag", PATH)
F11 = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(F11)


def test_real_return_identity():
    assert F11.real_return(.071, .02) == (1.071 / 1.02 - 1)


def test_one_year_cagr_is_compounded_return():
    assert F11.cagr(np.repeat(.01, 12)) == np.prod(np.repeat(1.01, 12)) - 1


def test_crps_rewards_near_distribution():
    assert F11.crps(np.array([.01, .02, .03]), .02) < F11.crps(np.array([.20, .21, .22]), .02)

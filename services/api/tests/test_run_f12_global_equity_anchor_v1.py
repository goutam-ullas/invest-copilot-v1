import importlib.util
from pathlib import Path

import numpy as np


PATH = Path(__file__).parents[1] / "scripts/run_f12_global_equity_anchor_v1.py"
SPEC = importlib.util.spec_from_file_location("f12", PATH)
F12 = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(F12)


def test_geometric_constant_return():
    assert abs(F12.geometric(np.repeat(.04, 10)) - .04) < 1e-12


def test_frozen_era_boundaries():
    assert F12.era(1935) == "pre_1945"
    assert F12.era(1945) == "postwar_repression"
    assert F12.era(1980) == "disinflation"
    assert F12.era(2005) == "modern_short"


def test_candidate_set_is_exact():
    assert F12.CANDIDATES == ("trailing_10y", "prior_20y", "expanding_history", "shrinkage_50", "income_growth", "real_bond_plus_erp", "equal_ensemble")

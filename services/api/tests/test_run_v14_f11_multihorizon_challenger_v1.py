from __future__ import annotations

import importlib.util
from pathlib import Path

import numpy as np


PATH = Path(__file__).parents[1] / "scripts/run_v14_f11_multihorizon_challenger_v1.py"
SPEC = importlib.util.spec_from_file_location("v14_f11_multihorizon", PATH)
V14 = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(V14)


def test_annualized_real_return_identity_for_multiple_horizons():
    nominal_two_year = 1.05 ** 2 - 1
    inflation_two_year = 1.02 ** 2 - 1
    assert np.isclose(
        V14.annualized_real_return(nominal_two_year, inflation_two_year, 24),
        1.05 / 1.02 - 1,
    )


def test_crps_rewards_distribution_near_outcome():
    assert V14.crps(np.array([.01, .02, .03]), .02) < V14.crps(
        np.array([.20, .21, .22]), .02
    )


def test_conservative_nonoverlap_count_uses_forecast_horizon():
    origins = list(range(49, 170, 3))
    assert V14.conservative_nonoverlap_count(origins, 12) == 11
    assert V14.conservative_nonoverlap_count(origins, 24) == 6
    assert V14.conservative_nonoverlap_count(origins, 36) == 4


def test_score_coverage_flags_are_bounded():
    result = V14.score(np.linspace(-.1, .1, 1001), 0.0)
    assert result["covered_50"] == 1.0
    assert result["covered_90"] == 1.0

"""Tests for the GARCH(1,1) + Merton jump engine (Phase 7.55-C1)."""
from __future__ import annotations

import math
import random
import pytest

from app.engines.garch import (
    fit_garch11,
    fit_jump_params,
    fit_garch_jump_params,
    garch_simulate_step,
    _garch_log_likelihood,
)


def _gaussian_returns(n: int, mu: float, sigma: float, seed: int = 0) -> list[float]:
    rng = random.Random(seed)
    return [rng.gauss(mu, sigma) for _ in range(n)]


def _garch_synth(
    n: int, omega: float, alpha: float, beta: float, seed: int = 0
) -> list[float]:
    """Generate a synthetic GARCH(1,1) Gaussian return series so the
    fitter has something to recover."""
    rng = random.Random(seed)
    sigma2 = omega / max(1e-9, 1.0 - alpha - beta)  # unconditional
    returns: list[float] = []
    last_r = 0.0
    for _ in range(n):
        r = math.sqrt(max(sigma2, 1e-12)) * rng.gauss(0, 1)
        returns.append(r)
        sigma2 = omega + alpha * (last_r * last_r) + beta * sigma2
        last_r = r
    return returns


# ---------------------------------------------------------------------------
# fit_garch11
# ---------------------------------------------------------------------------


def test_garch_short_history_falls_back_to_constant():
    out = fit_garch11([0.01, -0.02, 0.005])
    # Below 60 obs → constant variance, alpha and beta = 0.
    assert out["alpha"] == 0.0
    assert out["beta"] == 0.0
    assert out["omega"] > 0


def test_garch_fits_persistence_on_synthetic_series():
    # Synthetic GARCH(1,1) with high persistence (α+β = 0.95).
    rets = _garch_synth(800, omega=0.00002, alpha=0.08, beta=0.87, seed=1)
    fit = fit_garch11(rets)
    # Recovered persistence should be close to the true 0.95.
    persist = fit["alpha"] + fit["beta"]
    assert 0.85 <= persist <= 0.99
    assert fit["alpha"] > 0
    assert fit["beta"] > 0


def test_garch_log_likelihood_strictly_finite_with_valid_params():
    rets = _gaussian_returns(200, 0.0, 0.01, seed=2)
    ll = _garch_log_likelihood(rets, omega=1e-6, alpha=0.05, beta=0.9, sigma2_init=1e-4)
    assert math.isfinite(ll)


def test_garch_log_likelihood_minus_inf_on_invalid_variance():
    # Negative omega + zero α/β causes σ² to go non-positive → -inf.
    rets = _gaussian_returns(200, 0.0, 0.01, seed=3)
    ll = _garch_log_likelihood(rets, omega=-1.0, alpha=0.0, beta=0.0, sigma2_init=-1.0)
    assert ll == float("-inf")


def test_garch_simulate_step_increases_variance_after_shock():
    params = {"omega": 1e-6, "alpha": 0.10, "beta": 0.80}
    sigma2_t = 1e-4
    big_return = 0.05  # 5% one-day move
    sigma2_next = garch_simulate_step(big_return, sigma2_t, params)
    # Big shock → next variance should be larger than current.
    assert sigma2_next > sigma2_t


# ---------------------------------------------------------------------------
# fit_jump_params
# ---------------------------------------------------------------------------


def test_jump_short_history_returns_zero_lambda():
    out = fit_jump_params([0.01, 0.02, 0.0])
    assert out["lambda_per_day"] == 0.0
    assert out["jump_mean"] == 0.0
    assert out["jump_std"] == 0.0


def test_jump_calibrates_when_tail_days_present():
    """A series with normal noise + a few large outliers should produce
    a non-zero lambda."""
    rng = random.Random(42)
    rets = [rng.gauss(0, 0.01) for _ in range(200)]
    # Inject 5 obvious tails.
    for idx in [10, 50, 100, 150, 199]:
        rets[idx] = -0.08
    out = fit_jump_params(rets, threshold_sigma=3.0)
    assert out["lambda_per_day"] > 0.0
    assert out["lambda_per_day"] <= 0.05  # 5/200 = 0.025
    # Jump mean should be negative (we injected negative tails).
    assert out["jump_mean"] < 0.0


# ---------------------------------------------------------------------------
# fit_garch_jump_params bundle
# ---------------------------------------------------------------------------


def test_fit_garch_jump_params_bundle_keys():
    rets = _gaussian_returns(120, 0.0, 0.01, seed=5)
    out = fit_garch_jump_params(rets)
    for k in ("omega", "alpha", "beta", "lambda_per_day", "jump_mean", "jump_std"):
        assert k in out

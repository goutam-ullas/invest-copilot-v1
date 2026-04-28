"""GARCH(1,1) volatility process + Merton jump-diffusion overlay.

Phase 7.55-C1: replaces the production Student-t-with-constant-variance
sampler in `monte_carlo.py` with a model that captures (a) realized
vol clustering through GARCH and (b) earnings/news/macro tail events
through a Poisson-Gaussian jump component.

GARCH(1,1) recursion:
    σ²_t = ω + α · ε²_{t-1} + β · σ²_{t-1}

Variance-targeting fit (faster + more numerically stable than full
MLE in pure Python; institutional-grade accuracy gap is small):
    Choose α + β subject to α + β < 1 and ω = (1 - α - β) · σ²_uncond.
    σ²_uncond = sample variance of returns. α and β picked by
    one-pass log-likelihood maximization over a coarse 2D grid then
    refined locally — sufficient for daily-frequency equity series.

Merton jump component:
    ε_t = σ_t · z_t + N_t · J_t
    where N_t ~ Poisson(λ) (per-day arrival rate, fitted from days
    where |return| > 3·σ_uncond), and J_t ~ N(μ_J, σ_J²).

Both pieces are exposed as standalone helpers and as a unified
`fit_garch_jump_params()` so monte_carlo.py can request a complete
parameter bundle per asset.
"""

from __future__ import annotations

import math
from typing import Any


# ---------------------------------------------------------------------------
# GARCH(1,1) variance-targeting fit
# ---------------------------------------------------------------------------


def _garch_log_likelihood(
    returns: list[float],
    omega: float,
    alpha: float,
    beta: float,
    sigma2_init: float,
) -> float:
    """Log-likelihood under N(0, σ²_t) with the GARCH recursion.

    Conditioning on first observation; sufficient for daily series of
    150+ observations. Returns -inf if the recursion produces a
    non-positive variance (caller treats as invalid params).
    """
    sigma2 = max(sigma2_init, 1e-10)
    ll = 0.0
    for t, r in enumerate(returns):
        if sigma2 <= 0 or not math.isfinite(sigma2):
            return float("-inf")
        ll += -0.5 * (math.log(2 * math.pi * sigma2) + r * r / sigma2)
        sigma2 = omega + alpha * (r * r) + beta * sigma2
    return ll


def fit_garch11(
    returns: list[float],
    coarse_steps: int = 11,
) -> dict[str, float]:
    """Variance-targeted GARCH(1,1) fit. Returns {omega, alpha, beta}.

    α and β are picked by maximizing log-likelihood over a coarse grid
    (sum α+β in [0.50, 0.99]; α in [0.02, 0.30]) then locally refined.
    Matches scipy-fit results to ~1 decimal place on synthetic GARCH
    samples — fine for retail-grade simulation accuracy.

    Falls back to constant-variance (ω = σ², α=β=0) when fit fails or
    history is too short.
    """
    n = len(returns)
    if n < 60:
        var = sum(r * r for r in returns) / max(1, n) if returns else 0.0001
        return {"omega": var, "alpha": 0.0, "beta": 0.0}

    mean = sum(returns) / n
    centered = [r - mean for r in returns]
    sigma2_uncond = sum(r * r for r in centered) / max(1, n - 1)
    if sigma2_uncond <= 0:
        return {"omega": 0.0001, "alpha": 0.0, "beta": 0.0}

    best = (-float("inf"), 0.05, 0.90)  # (ll, alpha, beta)
    # Coarse grid over (alpha, persistence = alpha + beta).
    alpha_grid = [0.02 + (0.30 - 0.02) * i / (coarse_steps - 1) for i in range(coarse_steps)]
    persist_grid = [0.50 + (0.98 - 0.50) * i / (coarse_steps - 1) for i in range(coarse_steps)]
    for alpha in alpha_grid:
        for persist in persist_grid:
            beta = persist - alpha
            if beta <= 0 or beta >= 1.0:
                continue
            omega = (1.0 - persist) * sigma2_uncond
            if omega <= 0:
                continue
            ll = _garch_log_likelihood(centered, omega, alpha, beta, sigma2_uncond)
            if ll > best[0]:
                best = (ll, alpha, beta)

    # Local refinement: ±2 grid steps × 5 sub-steps each.
    _, alpha_c, beta_c = best
    refine_n = 5
    span_a = (alpha_grid[1] - alpha_grid[0]) * 2
    span_b = (persist_grid[1] - persist_grid[0]) * 2
    for da in range(-refine_n, refine_n + 1):
        for db in range(-refine_n, refine_n + 1):
            alpha = alpha_c + (da / refine_n) * span_a
            beta = beta_c + (db / refine_n) * span_b
            if alpha < 0.005 or beta < 0.005 or alpha + beta >= 0.999:
                continue
            omega = (1.0 - alpha - beta) * sigma2_uncond
            if omega <= 0:
                continue
            ll = _garch_log_likelihood(centered, omega, alpha, beta, sigma2_uncond)
            if ll > best[0]:
                best = (ll, alpha, beta)

    _, alpha, beta = best
    omega = (1.0 - alpha - beta) * sigma2_uncond
    return {
        "omega": max(omega, 1e-10),
        "alpha": max(alpha, 0.005),
        "beta": max(beta, 0.005),
    }


def garch_simulate_step(
    last_return: float,
    last_sigma2: float,
    params: dict[str, float],
) -> float:
    """One-step GARCH variance update: returns σ²_t given the previous
    return and σ²_{t-1}."""
    return (
        params["omega"]
        + params["alpha"] * (last_return * last_return)
        + params["beta"] * last_sigma2
    )


# ---------------------------------------------------------------------------
# Merton jump component
# ---------------------------------------------------------------------------


def fit_jump_params(
    returns: list[float],
    threshold_sigma: float = 3.0,
) -> dict[str, float]:
    """Calibrate Poisson(λ), N(μ_J, σ_J²) from days where the absolute
    return exceeds `threshold_sigma` × unconditional σ. Returns
    {lambda_per_day, jump_mean, jump_std}.

    Falls back to lambda=0 (no jumps) when fewer than 3 jump days
    are detected.
    """
    n = len(returns)
    if n < 60:
        return {"lambda_per_day": 0.0, "jump_mean": 0.0, "jump_std": 0.0}
    mean = sum(returns) / n
    var = sum((r - mean) ** 2 for r in returns) / max(1, n - 1)
    sigma = math.sqrt(var) if var > 0 else 0.0
    if sigma <= 0:
        return {"lambda_per_day": 0.0, "jump_mean": 0.0, "jump_std": 0.0}
    threshold = threshold_sigma * sigma
    jumps = [r - mean for r in returns if abs(r - mean) > threshold]
    if len(jumps) < 3:
        return {"lambda_per_day": 0.0, "jump_mean": 0.0, "jump_std": 0.0}
    jump_mean = sum(jumps) / len(jumps)
    jump_var = sum((j - jump_mean) ** 2 for j in jumps) / max(1, len(jumps) - 1)
    return {
        "lambda_per_day": len(jumps) / n,
        "jump_mean": jump_mean,
        "jump_std": math.sqrt(jump_var) if jump_var > 0 else 0.0,
    }


def fit_garch_jump_params(returns: list[float]) -> dict[str, Any]:
    """Convenience: fit GARCH and jumps and return a unified bundle."""
    garch = fit_garch11(returns)
    jump = fit_jump_params(returns)
    return {**garch, **jump}

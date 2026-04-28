"""t-copula sampler for joint tail dependence.

Phase 7.55-C2: replaces the post-Cholesky Gaussian/Student-t joint
sampling step in `monte_carlo.py`. The Cholesky-of-correlation +
i.i.d. Student-t innovations setup gives correct *marginals* but
treats joint tails as too independent — in 2008-style crashes,
realized cross-asset correlation surges to ~0.95+ while a Cholesky
on the normal-regime correlation matrix predicts more like 0.5-0.7.

The t-copula captures this: drawing a multivariate-t with df
matched to the actual tail clustering and using the t CDF to
transform to uniforms preserves the dependence structure across
the entire distribution, including the tails.

This module exposes a single function `tcopula_sample()` that takes
the Cholesky factor + df and returns a list of standard-normal-scale
shocks with the desired tail dependence — drop-in replacement for
the per-day shock generation in monte_carlo.py.
"""

from __future__ import annotations

import math
import random
from typing import Sequence


def _student_t_cdf(x: float, df: int) -> float:
    """Standard Student-t CDF using the regularized incomplete beta
    function. Pure Python, no scipy.

    F(x) = 1 - 0.5 · I(t / (t + x²); df/2, 1/2)   for x ≥ 0
    where I is the regularized incomplete beta function.
    """
    if df <= 0:
        return 0.5
    if x == 0:
        return 0.5
    # Reflect for negatives.
    if x < 0:
        return 1.0 - _student_t_cdf(-x, df)
    a = df / 2.0
    b = 0.5
    z = df / (df + x * x)
    # Regularized incomplete beta I_z(a, b).
    incbeta = _regularized_incomplete_beta(z, a, b)
    return 1.0 - 0.5 * incbeta


def _regularized_incomplete_beta(x: float, a: float, b: float) -> float:
    """Continued-fraction approximation of the regularized incomplete
    beta function. Adequate for our domain (a = df/2 with df ∈ [3, 30],
    b = 0.5)."""
    if x <= 0:
        return 0.0
    if x >= 1:
        return 1.0
    # Use the symmetry I_x(a, b) = 1 - I_{1-x}(b, a) when more efficient.
    if x > (a + 1) / (a + b + 2):
        return 1.0 - _regularized_incomplete_beta(1.0 - x, b, a)
    lbeta = (
        math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b)
        + a * math.log(x) + b * math.log(1.0 - x)
    )
    front = math.exp(lbeta) / a
    # Lentz's algorithm for the continued fraction.
    c = 1.0
    d = 1.0 - (a + b) * x / (a + 1.0)
    if abs(d) < 1e-30:
        d = 1e-30
    d = 1.0 / d
    h = d
    for m in range(1, 200):
        m2 = 2 * m
        # Even step.
        aa = m * (b - m) * x / ((a + m2 - 1) * (a + m2))
        d = 1.0 + aa * d
        if abs(d) < 1e-30:
            d = 1e-30
        c = 1.0 + aa / c
        if abs(c) < 1e-30:
            c = 1e-30
        d = 1.0 / d
        h *= d * c
        # Odd step.
        aa = -(a + m) * (a + b + m) * x / ((a + m2) * (a + m2 + 1))
        d = 1.0 + aa * d
        if abs(d) < 1e-30:
            d = 1e-30
        c = 1.0 + aa / c
        if abs(c) < 1e-30:
            c = 1e-30
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < 1e-10:
            break
    return front * h


def _normal_inv_cdf(u: float) -> float:
    """Inverse of the standard normal CDF (Beasley-Springer-Moro).
    Maps a uniform u ∈ (0, 1) to a standard normal variate. Pure
    Python so we don't pull scipy."""
    a = [
        -3.969683028665376e+01,  2.209460984245205e+02,
        -2.759285104469687e+02,  1.383577518672690e+02,
        -3.066479806614716e+01,  2.506628277459239e+00,
    ]
    b = [
        -5.447609879822406e+01,  1.615858368580409e+02,
        -1.556989798598866e+02,  6.680131188771972e+01,
        -1.328068155288572e+01,
    ]
    c = [
        -7.784894002430293e-03, -3.223964580411365e-01,
        -2.400758277161838e+00, -2.549732539343734e+00,
         4.374664141464968e+00,  2.938163982698783e+00,
    ]
    d = [
         7.784695709041462e-03,  3.224671290700398e-01,
         2.445134137142996e+00,  3.754408661907416e+00,
    ]
    plow = 0.02425
    phigh = 1.0 - plow
    if u < plow:
        q = math.sqrt(-2.0 * math.log(u))
        return (((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / \
               ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1.0)
    if u <= phigh:
        q = u - 0.5
        r = q * q
        return (((((a[0] * r + a[1]) * r + a[2]) * r + a[3]) * r + a[4]) * r + a[5]) * q / \
               (((((b[0] * r + b[1]) * r + b[2]) * r + b[3]) * r + b[4]) * r + 1.0)
    q = math.sqrt(-2.0 * math.log(1.0 - u))
    return -(((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / \
            ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1.0)


def tcopula_sample(
    chol: list[list[float]],
    df: int,
    rng: random.Random | None = None,
) -> list[float]:
    """Draw one sample from a t-copula with correlation structure given
    by the Cholesky factor `chol` and Student-t df.

    Returns a list of standard-normal-scale shocks. Use these in place
    of the per-day Cholesky-applied innovations in monte_carlo.py.

    Procedure:
    1. Draw a multivariate-t z = chi · L · ε where ε ~ N(0, I) and
       chi = sqrt(df / V), V ~ chi²(df).
    2. Transform each component via the Student-t CDF to uniforms u_i.
    3. Apply normal inv-CDF to get standard-normal-scale outputs.
       The dependence structure follows the t-copula; marginals are
       standard normal so downstream μ + σ scaling stays unchanged.
    """
    rng = rng or random
    n = len(chol)
    # Multivariate-t: chi · (L ε)
    chi2 = sum(rng.gauss(0, 1) ** 2 for _ in range(df))
    chi_scale = math.sqrt(df / chi2) if chi2 > 0 else 1.0
    eps = [rng.gauss(0, 1) for _ in range(n)]
    z = [0.0] * n
    for i in range(n):
        s = 0.0
        for j in range(i + 1):
            s += chol[i][j] * eps[j]
        z[i] = chi_scale * s
    # Map each z_i to uniform via Student-t CDF, then to standard normal.
    out = [0.0] * n
    for i in range(n):
        u = _student_t_cdf(z[i], df)
        # Clamp to avoid inf at tails.
        u = min(max(u, 1e-9), 1.0 - 1e-9)
        out[i] = _normal_inv_cdf(u)
    return out

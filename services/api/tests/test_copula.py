"""Tests for the t-copula sampler (Phase 7.55-C2)."""
from __future__ import annotations

import math
import random
import pytest

from app.engines.copula import (
    _student_t_cdf,
    _normal_inv_cdf,
    _regularized_incomplete_beta,
    tcopula_sample,
)


# ---------------------------------------------------------------------------
# Pure helpers
# ---------------------------------------------------------------------------


def test_student_t_cdf_at_zero_is_half():
    for df in (3, 5, 10, 30):
        assert _student_t_cdf(0.0, df) == pytest.approx(0.5, abs=1e-3)


def test_student_t_cdf_symmetric():
    for df in (3, 5, 10):
        for x in (0.5, 1.0, 2.0):
            assert _student_t_cdf(x, df) + _student_t_cdf(-x, df) == pytest.approx(1.0, abs=1e-3)


def test_student_t_cdf_monotonic():
    df = 5
    cdfs = [_student_t_cdf(x, df) for x in (-3, -1, 0, 1, 3)]
    for i in range(1, len(cdfs)):
        assert cdfs[i] >= cdfs[i - 1]


def test_regularized_incomplete_beta_endpoints():
    assert _regularized_incomplete_beta(0.0, 2.0, 2.0) == 0.0
    assert _regularized_incomplete_beta(1.0, 2.0, 2.0) == 1.0


def test_normal_inv_cdf_inverse_of_known_quantiles():
    # Standard normal known quantiles.
    assert _normal_inv_cdf(0.5) == pytest.approx(0.0, abs=1e-3)
    assert _normal_inv_cdf(0.975) == pytest.approx(1.96, abs=0.01)
    assert _normal_inv_cdf(0.025) == pytest.approx(-1.96, abs=0.01)


# ---------------------------------------------------------------------------
# tcopula_sample
# ---------------------------------------------------------------------------


def test_tcopula_sample_shape_matches_chol_size():
    chol = [
        [1.0, 0.0],
        [0.7, math.sqrt(1 - 0.7 * 0.7)],
    ]
    rng = random.Random(7)
    out = tcopula_sample(chol, df=5, rng=rng)
    assert len(out) == 2
    for v in out:
        assert math.isfinite(v)


def test_tcopula_sample_marginals_are_approximately_standard_normal():
    """Generate many samples; per-component mean ≈ 0, std ≈ 1."""
    chol = [
        [1.0, 0.0, 0.0],
        [0.5, math.sqrt(1 - 0.25), 0.0],
        [0.3, 0.2, math.sqrt(1 - 0.09 - 0.04)],
    ]
    rng = random.Random(123)
    n = 2000
    samples = [tcopula_sample(chol, df=5, rng=rng) for _ in range(n)]
    for col in range(3):
        vals = [s[col] for s in samples]
        mean = sum(vals) / n
        var = sum((v - mean) ** 2 for v in vals) / max(1, n - 1)
        std = math.sqrt(var)
        # Marginals should look standard normal up to noise.
        assert abs(mean) < 0.15, f"col {col} mean={mean}"
        assert 0.85 < std < 1.15, f"col {col} std={std}"


def test_tcopula_sample_correlation_matches_input():
    """For a 2-asset system with input correlation 0.7, the sampled
    pairs should show realized Pearson correlation in roughly the
    same band (not exact — t-copula maintains rank dependence rather
    than linear)."""
    chol = [
        [1.0, 0.0],
        [0.7, math.sqrt(1 - 0.49)],
    ]
    rng = random.Random(99)
    n = 3000
    xs = []
    ys = []
    for _ in range(n):
        s = tcopula_sample(chol, df=5, rng=rng)
        xs.append(s[0]); ys.append(s[1])
    mx = sum(xs) / n
    my = sum(ys) / n
    cov = sum((xs[i] - mx) * (ys[i] - my) for i in range(n)) / max(1, n - 1)
    sx = math.sqrt(sum((x - mx) ** 2 for x in xs) / max(1, n - 1))
    sy = math.sqrt(sum((y - my) ** 2 for y in ys) / max(1, n - 1))
    rho = cov / (sx * sy) if sx > 0 and sy > 0 else 0.0
    # Expect around 0.65-0.75 for input ρ=0.7 with df=5.
    assert 0.55 < rho < 0.85, f"realized rho = {rho}"

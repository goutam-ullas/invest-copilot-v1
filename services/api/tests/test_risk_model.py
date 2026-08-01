# tests/test_risk_model.py
"""Guards for the PIT factor risk model.

Every test here is built on a SYNTHETIC panel with a KNOWN covariance structure, so a failure means
the estimator is wrong rather than the market being unusual. The properties guarded are the ones
whose violation would be silent and expensive:

  * the N x N covariance is never formed (it is why this is tractable at 3,000 names);
  * portfolio variance recovers the truth on data generated from a known factor structure;
  * idiosyncratic variance is FLOORED — an under-estimated idio var is exactly how a mean-variance
    optimiser concentrates into whatever happened to be calm in the estimation window;
  * the transfer coefficient behaves, since raising it is the entire point of the module.
"""
from __future__ import annotations

import numpy as np
import pytest

from app.evals.risk_model import RiskModel, TRADING_DAYS

pytestmark = pytest.mark.unit


def _model(n=50, k=3, seed=7):
    """A model with a known structure: K factors, unit-ish loadings, known idio var."""
    rng = np.random.default_rng(seed)
    syms = [f"S{i:03d}" for i in range(n)]
    B = rng.normal(0, 1, size=(n, k))
    F = np.diag(rng.uniform(0.5, 1.5, size=k) * 1e-4)      # daily factor variances
    d = rng.uniform(0.8, 1.2, size=n) * 4e-4               # daily idio variances
    return RiskModel(syms, B, F, d, [f"f{i}" for i in range(k)], n_obs=500)


def test_variance_matches_the_explicit_covariance():
    """The factored form must equal B F B' + D computed explicitly.

    This is the correctness anchor: the whole module trades an N x N matrix for an O(NK) identity,
    and if that identity is wrong every risk number downstream is wrong in a way nothing else here
    would notice.
    """
    m = _model()
    w = {s: (1.0 / len(m.symbols)) * (1 if i % 2 == 0 else -1) for i, s in enumerate(m.symbols)}
    wv = np.array([w[s] for s in m.symbols])
    explicit = float(wv @ (m.B @ m.F @ m.B.T + np.diag(m.d)) @ wv) * TRADING_DAYS
    assert m.variance(w) == pytest.approx(explicit, rel=1e-10)


def test_never_materialises_an_n_by_n_matrix():
    """Guards the design property that makes this usable at 3,000 names.

    A 3,000-name sample covariance is 9M floats AND is rank-deficient on ~250 observations — the
    'PIT covariance-inversion blow-up' combined_book cited as its reason for having no risk model.
    If someone 'simplifies' variance() to form the full matrix, the model silently stops scaling.
    """
    import inspect
    from app.evals import risk_model as rm
    src = inspect.getsource(rm.RiskModel.variance) + inspect.getsource(rm.RiskModel.marginal_risk)
    assert "np.diag(self.d)" not in src, "variance path materialises the dense covariance"
    assert "self.B @ self.F @ self.B.T" not in src, "variance path forms the N x N product"


def _simulate(n, T, k=3, seed=11, ivol=0.015):
    """Draw a panel from Sigma = B F B' + D and return (R, B, fvol, ivol)."""
    rng = np.random.default_rng(seed)
    B = rng.normal(0, 1, size=(n, k))
    fvol = np.array([0.010, 0.006, 0.004])[:k]
    f = rng.normal(0, 1, size=(T, k)) * fvol
    R = f @ B.T + rng.normal(0, ivol, size=(T, n))
    return R, B, fvol, ivol


def _true_var(w, B, fvol, ivol):
    n = len(w)
    return float(w @ (B @ np.diag(fvol ** 2) @ B.T + np.eye(n) * ivol ** 2) @ w)


def test_estimator_recovers_a_known_factor_structure():
    """Simulate from Sigma = B F B' + D, fit with the REAL estimator, recover the portfolio vol.

    Shaped like PRODUCTION — N (~3,000 names) > T (504 days) — because the estimator branches on
    which side is smaller, and the first version of this test used N=60, T=600. That is the narrow
    branch, which the live panel never takes: the guard was passing judgement on code that does not
    run. `test_estimator_handles_a_narrow_panel` covers the other orientation explicitly.

    Calls `risk_model.fit`, the function the production path uses. An earlier version reimplemented
    the maths inline, which meant it could pass while the estimator was broken.
    """
    from app.evals.risk_model import fit

    n, T, k = 400, 250, 3
    R, B, fvol, ivol = _simulate(n, T, k)
    w = np.full(n, 1.0 / n)

    syms = [f"S{i}" for i in range(n)]
    m = fit(R, syms, None, n_stat=k)
    est_var = m.variance({s: w[i] for i, s in enumerate(syms)}) / TRADING_DAYS

    assert est_var == pytest.approx(_true_var(w, B, fvol, ivol), rel=0.25), (
        f"estimated {est_var:.3e} vs true {_true_var(w, B, fvol, ivol):.3e} — not recovered"
    )
    assert m.n_obs == T and len(m.symbols) == n


def test_estimator_handles_a_narrow_panel():
    """The other branch: fewer names than days. Correctness must not depend on the orientation.

    The T x T Gram trick is only valid when T < N; on a narrow panel its trailing eigenvectors are
    null-space noise. The estimator picks the smaller side rather than assuming the production shape.
    """
    from app.evals.risk_model import fit

    n, T, k = 60, 600, 3
    R, B, fvol, ivol = _simulate(n, T, k)
    w = np.full(n, 1.0 / n)

    syms = [f"S{i}" for i in range(n)]
    m = fit(R, syms, None, n_stat=k)
    est_var = m.variance({s: w[i] for i, s in enumerate(syms)}) / TRADING_DAYS
    assert est_var == pytest.approx(_true_var(w, B, fvol, ivol), rel=0.25), (
        f"narrow panel: estimated {est_var:.3e} vs true {_true_var(w, B, fvol, ivol):.3e}"
    )


def test_named_factor_returns_are_decontaminated():
    """The cross-sectional factor return is f + M eps, so cov(f_hat) is biased UP by M D M'.

    Charged at full weight to any portfolio aligned with a loading — on top of the diagonal idio the
    same portfolio already pays — so an equal-weight book is double-charged. It is ~0.1% of market
    variance at N=3,000 but d/8 for a sector holding 8 names, which is where a concentrated book
    actually sits. Guarded on a deliberately small cross-section, where the bias is large enough to
    measure: without the correction the equal-weight variance came in ~54% high.
    """
    from app.evals.risk_model import fit

    n, T, k = 60, 600, 3
    R, B, fvol, ivol = _simulate(n, T, k)
    w = np.full(n, 1.0 / n)
    truth = _true_var(w, B, fvol, ivol)

    syms = [f"S{i}" for i in range(n)]
    m = fit(R, syms, None, n_stat=k)
    est = m.variance({s: w[i] for i, s in enumerate(syms)}) / TRADING_DAYS

    # The uncorrected estimator overstates by roughly ivol^2 / n; the corrected one must land well
    # inside that. Stated as a bound on the bias, not a two-sided band, because the failure that
    # matters is the over-charge coming back.
    assert est - truth < (ivol ** 2 / n) * 0.5, (
        f"named-block de-contamination not applied: est {est:.3e} vs true {truth:.3e}, "
        f"uncorrected bias would be ~{ivol ** 2 / n:.3e}"
    )

def test_psd_clip_fires_on_a_thin_sector():
    """The de-contamination can push F NEGATIVE, and the clip that catches it must be exercised.

    A sector holding 2 names in the cross-section picks up a contamination of d/2 on its own column
    while having little genuine factor variance to subtract it from, so the corrected variance goes
    below zero. Unclipped, that is a direction the optimiser reads as RISK-FREE and levers into —
    the single most dangerous failure mode of a factor risk model.

    This guard exists because the version of it embedded in the de-contamination test asserted PSD
    on a panel where the clip never fired: F was PSD on its own, so the assertion passed whether or
    not the clip worked. Deleting the clip left it green. This one puts the estimator somewhere the
    clip is actually load-bearing (it reports 3 of 10 eigenvalues negative before clipping).
    """
    from app.evals.risk_model import fit

    n, T, k = 200, 250, 3
    R, _, _, _ = _simulate(n, T, k, seed=3, ivol=0.02)
    syms = [f"S{i}" for i in range(n)]
    sectors = {s: ("TINY" if i < 2 else f"SEC{i % 5}") for i, s in enumerate(syms)}

    m = fit(R, syms, sectors, n_stat=k)
    assert np.linalg.eigvalsh((m.F + m.F.T) / 2).min() >= -1e-15, "factor covariance is not PSD"

    # And the consequence that matters: the 2-name sector portfolio must not price as riskless.
    w = {s: (0.5 if sectors[s] == "TINY" else 0.0) for s in syms}
    assert m.vol(w) > 0.05, f"thin-sector portfolio priced at {m.vol(w):.4f} vol — near-riskless"


def test_idio_variance_is_floored():
    """An unfloored idio variance is how an optimiser concentrates into in-sample calm.

    A name that happened to be quiet over the estimation window gets a near-zero idio variance, the
    optimiser reads that as 'riskless alpha', and the book piles into it. The floor is the cheapest
    protection against that and must not be removable by accident.
    """
    from app.evals import risk_model as rm
    assert rm.MIN_IDIO_VOL_ANN > 0, "idio floor disabled — optimiser can concentrate into calm names"
    import inspect
    src = inspect.getsource(rm.fit)
    assert "np.maximum(d, floor)" in src, "idio variance is not floored in fit()"


def test_pit_window_is_strictly_before_the_anchor():
    """`< :a`, never `<= :a`. A risk model that sees the anchor day is a risk model with lookahead,
    and it would flatter exactly the positions being taken that day."""
    import inspect
    from app.evals import risk_model as rm
    src = inspect.getsource(rm._returns_panel)
    assert "date < :a" in src, "risk panel includes the anchor date — lookahead"
    assert "date <= :a" not in src


def test_transfer_coefficient_behaves():
    """TC is the number the module exists to raise, so its own arithmetic is guarded.

    Perfect transfer = 1; sign-flipped = -1; a tercile-style sort that discards magnitude and zeroes
    the middle must score BELOW proportional weighting on the same alpha — that gap is the
    opportunity this whole workstream is chasing.
    """
    alpha = {f"S{i}": float(i - 10) for i in range(21)}
    assert RiskModel.transfer_coefficient(alpha, dict(alpha)) == pytest.approx(1.0)
    assert RiskModel.transfer_coefficient(alpha, {k: -v for k, v in alpha.items()}) == pytest.approx(-1.0)

    ranked = sorted(alpha, key=lambda k: alpha[k])
    n3 = len(ranked) // 3
    tercile = {k: 0.0 for k in ranked}
    for k in ranked[-n3:]:
        tercile[k] = 1.0
    for k in ranked[:n3]:
        tercile[k] = -1.0
    tc_tercile = RiskModel.transfer_coefficient(alpha, tercile)
    tc_prop = RiskModel.transfer_coefficient(alpha, dict(alpha))
    assert tc_tercile < tc_prop, "tercile sort should transfer LESS alpha than proportional weighting"
    assert 0.7 < tc_tercile < 0.95, f"tercile TC {tc_tercile:.3f} outside the expected band"

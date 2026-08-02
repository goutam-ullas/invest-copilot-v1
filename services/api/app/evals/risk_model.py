# app/evals/risk_model.py
"""PIT factor risk model — the missing component the whole construction layer needs.

WHY THIS EXISTS. There is no covariance estimate anywhere in this stack. `book_construction` maps a
score to weights by winsorising, applying a liquidity tilt, and water-filling into caps; `qv_pod`
builds its net series from a raw TERCILE SORT. A tercile sort gives a name at z=+3.0 and a name at
z=+0.9 the SAME weight and gives the middle third ZERO, so most of the information in a continuous
score is discarded before a single position is taken. `combined_book:410` explicitly declined
covariance-aware allocation to avoid "PIT covariance-inversion blow-ups" — a real hazard, and the
reason to build the model properly rather than to skip it.

The quantity that matters is the TRANSFER COEFFICIENT: `IR = IC x sqrt(BR) x TC`, the correlation
between the alpha you forecast and the positions you actually hold. Equal-weight tercile spreads
typically run TC ~0.45-0.60; mean-variance against a risk model runs ~0.80-0.90. That is a
1.4-1.8x multiplier on the one edge that survived remediation (the long-only active book: FF5+MOM
alpha +1.55%/yr, t 2.87), with no new signal and no new data.

WHY A FACTOR MODEL AND NOT SHRINKAGE. The panel is ~3,000 names against ~250 trading days of
history. The sample covariance of a 3,000-name universe estimated on 250 observations has rank 250 —
it is singular, and inverting it is precisely the blow-up `combined_book` was avoiding. A factor
structure fixes both the conditioning and the size:

    Sigma = B F B' + D          B: N x K loadings, F: K x K factor cov, D: diagonal idio variance

**The N x N matrix is never formed.** The optimiser only ever needs w'Sigma w, and under this
structure that is `(B'w)' F (B'w) + sum(d_i w_i^2)` — O(NK), not O(N^2). A 3,000-name universe costs
~3,000 x 20 floats instead of 9,000,000.

FACTORS (K ~ 13-25): an equal-weight market factor, sector dummies, and a few statistical (PCA)
factors on the residuals to catch structure the sectors miss. Statistical factors are deliberately
LAST — they are unnamed by construction, so anything they explain is structure we cannot attribute,
and a model that leans on them is a model that has stopped being interpretable.

PIT: returns strictly BEFORE the anchor. numpy only — scipy/sklearn are not installed and the Fly
image stays slim.

    from .risk_model import estimate
    rm = estimate(conn, anchor="2024-01-02", symbols=[...])
    rm.vol(weights)                # annualised portfolio vol
    rm.transfer_coefficient(alpha, weights)
"""
from __future__ import annotations

import logging
import math
import os
from datetime import datetime, timedelta

import numpy as np
from sqlalchemy import text

log = logging.getLogger(__name__)

LOOKBACK_DAYS = int(os.getenv("RISK_LOOKBACK_DAYS", "504"))    # ~2y of daily observations
N_STAT_FACTORS = int(os.getenv("RISK_N_STAT_FACTORS", "5"))
MIN_OBS = int(os.getenv("RISK_MIN_OBS", "120"))
TRADING_DAYS = 252.0
# Idiosyncratic variance is floored so a name with a freakishly quiet estimation window cannot be
# handed unbounded weight by the optimiser. This is the single most important guard in the file:
# an under-estimated idio variance is exactly how a mean-variance optimiser concentrates into
# whatever was calmest in-sample.
MIN_IDIO_VOL_ANN = float(os.getenv("RISK_MIN_IDIO_VOL", "0.05"))


class RiskModel:
    """Sigma = B F B' + D, stored factored. Never materialises the N x N covariance."""

    def __init__(self, symbols, loadings, factor_cov, idio_var, factor_names, n_obs):
        self.symbols = list(symbols)
        self.index = {s: i for i, s in enumerate(self.symbols)}
        self.B = loadings                  # N x K
        self.F = factor_cov                # K x K  (daily)
        self.d = idio_var                  # N      (daily)
        self.factor_names = list(factor_names)
        self.n_obs = int(n_obs)

    def _vec(self, weights: dict) -> np.ndarray:
        w = np.zeros(len(self.symbols))
        for s, x in weights.items():
            i = self.index.get(s)
            if i is not None and x == x:
                w[i] = float(x)
        return w

    def variance(self, weights: dict) -> float:
        """Annualised portfolio variance. O(NK) — the factored form, never an N x N product."""
        w = self._vec(weights)
        f = self.B.T @ w                                   # K
        return float((f @ self.F @ f + float(self.d @ (w * w))) * TRADING_DAYS)

    def vol(self, weights: dict) -> float:
        return math.sqrt(max(0.0, self.variance(weights)))

    def factor_exposures(self, weights: dict) -> dict:
        """B'w — what the book is actually betting on, as opposed to what it meant to bet on.
        This is the number a platform charges its PMs for and that this stack has never had."""
        f = self.B.T @ self._vec(weights)
        return {n: round(float(v), 4) for n, v in zip(self.factor_names, f)}

    def marginal_risk(self, weights: dict) -> dict:
        """d(sigma)/d(w_i) — the risk each position adds at the margin. Sigma w without Sigma."""
        w = self._vec(weights)
        sw = self.B @ (self.F @ (self.B.T @ w)) + self.d * w
        s = math.sqrt(max(1e-18, float(w @ sw)))
        return {sym: float(sw[i] / s) for sym, i in self.index.items()}

    @staticmethod
    def transfer_coefficient(alpha: dict, weights: dict) -> float | None:
        """Cross-sectional correlation between the alpha forecast and the delivered weights.

        THE number this whole module exists to raise. A tercile sort discards score magnitude and
        zeroes the middle third; TC measures exactly how much of the forecast survives into
        positions. Reported for the old and new construction so the gain is measured, not assumed."""
        keys = [k for k in alpha if k in weights and alpha[k] is not None and weights[k] is not None]
        if len(keys) < 10:
            return None
        a = np.array([float(alpha[k]) for k in keys])
        w = np.array([float(weights[k]) for k in keys])
        a -= a.mean(); w -= w.mean()
        da, dw = float(np.sqrt(a @ a)), float(np.sqrt(w @ w))
        return float(a @ w / (da * dw)) if da > 0 and dw > 0 else None


def _returns_panel(conn, symbols, anchor: str, lookback: int):
    """(T x N daily returns, kept symbols). STRICTLY PIT — dates < anchor, never <=.

    Uses sharadar_sep.closeadj, the split+dividend-adjusted series, so the risk model and the
    factor panel agree on what a return is."""
    d0 = (datetime.strptime(anchor, "%Y-%m-%d").date() - timedelta(days=lookback)).isoformat()
    rows = conn.execute(text("""
        SELECT ticker, CAST(date AS text), closeadj FROM sharadar_sep
         WHERE ticker = ANY(:t) AND date >= :d0 AND date < :a
           AND closeadj IS NOT NULL AND closeadj > 0
         ORDER BY ticker, date"""), {"t": list(symbols), "d0": d0, "a": anchor}).fetchall()
    px: dict = {}
    for t, d, c in rows:
        px.setdefault(str(t), {})[d] = float(c)
    dates = sorted({d for s in px.values() for d in s})
    if len(dates) < MIN_OBS + 1:
        return None, []
    keep, cols = [], []
    for s, series in px.items():
        v = [series.get(d) for d in dates]
        # require a near-complete history; forward-fill only small gaps
        if sum(1 for x in v if x is not None) < 0.9 * len(dates):
            continue
        last = None
        filled = []
        for x in v:
            last = x if x is not None else last
            filled.append(last)
        if filled[0] is None:
            continue
        arr = np.array(filled, dtype=float)
        keep.append(s)
        cols.append(np.diff(arr) / arr[:-1])
    if len(keep) < 20:
        return None, []
    return np.array(cols).T, keep          # T x N


def fit(R: np.ndarray, symbols, sectors: dict | None = None, *, n_stat: int = N_STAT_FACTORS):
    """THE NUMERICAL CORE, as a pure function of a T x N return matrix.

    Split out from `estimate` deliberately: the first version of the test reimplemented this maths
    inline, which meant the test could pass while the real estimator was broken (and did the
    reverse). A test that reimplements the thing it is testing is not a test. Everything numerical
    lives here so the guards exercise the code that actually runs."""
    T, N = R.shape
    R = R - R.mean(axis=0, keepdims=True)

    # --- named factors: market + sector dummies -----------------------------------------------
    names = ["market"]
    cols = [np.ones(N)]
    secs = sorted({sectors.get(s) for s in symbols if sectors and sectors.get(s)}) if sectors else []
    for sec in secs:
        names.append(f"sector:{sec}")
        cols.append(np.array([1.0 if (sectors.get(s) == sec) else 0.0 for s in symbols]))
    B_named = np.array(cols).T                             # N x K_named

    # Cross-sectional regression per day -> factor RETURNS (the Barra construction: loadings are
    # known, factor returns are estimated, not the other way round).
    G = B_named.T @ B_named
    G += np.eye(G.shape[0]) * 1e-8                         # ridge: market + sector dummies are collinear
    M = np.linalg.solve(G, B_named.T)                      # K_named x N; f_t = M @ r_t
    f_named = R @ M.T                                      # T x K_named
    resid = R - f_named @ B_named.T

    # --- statistical factors on the RESIDUAL ---------------------------------------------------
    # Eigendecompose whichever side is SMALLER. The production panel is T << N (~504 days vs ~3,000
    # names), where the T x T Gram is both correct and the only tractable route — forming the N x N
    # covariance there is the 9M-float blow-up this design exists to avoid. On a narrow panel the
    # ordering reverses (N=60, T=600: N x N is 3.6k floats, the Gram 360k).
    #
    # This is an EFFICIENCY choice, not a correctness one, and the comment says so because the first
    # version of it claimed otherwise. The Gram branch was suspected of degrading the fit on narrow
    # panels via its null-space eigenvectors; sabotage-testing the branch (force the Gram path
    # always) leaves every guard GREEN, so the eigenvalue filter below already handles that and the
    # real defect was entirely the contamination bias corrected further down.
    B_all, f_all, names_all = B_named, f_named, list(names)
    if n_stat > 0 and min(T, N) > n_stat + 2:
        if N <= T:
            # wide-enough panel: decompose the N x N residual covariance directly
            cov_r = resid.T @ resid / max(1, T)            # N x N
            vals, vecs = np.linalg.eigh(cov_r)
            idx = [i for i in np.argsort(vals)[::-1][:n_stat] if vals[i] > 1e-14]
            if idx:
                B_stat = vecs[:, idx]                      # N x k, orthonormal loadings
                f_stat = resid @ B_stat                    # T x k, the factor RETURNS
        else:
            gram = resid @ resid.T / max(1, N)             # T x T
            vals, vecs = np.linalg.eigh(gram)
            idx = [i for i in np.argsort(vals)[::-1][:n_stat] if vals[i] > 1e-14]
            if idx:
                f_stat = vecs[:, idx]                      # T x k, orthonormal
                B_stat = resid.T @ f_stat                  # N x k
        if idx:
            ok = np.linalg.norm(B_stat, axis=0) > 1e-12
            if ok.any():
                B_stat, f_stat = B_stat[:, ok], f_stat[:, ok]
                B_all = np.hstack([B_named, B_stat])
                f_all = np.hstack([f_named, f_stat])
                names_all += [f"stat:{i+1}" for i in range(B_stat.shape[1])]
                resid = resid - f_stat @ B_stat.T

    # --- idiosyncratic variance, FLOORED --------------------------------------------------------
    d = resid.var(axis=0)
    floor = (MIN_IDIO_VOL_ANN ** 2) / TRADING_DAYS
    n_floored = int((d < floor).sum())
    d = np.maximum(d, floor)
    if n_floored:
        log.info("risk_model: floored idio var on %d/%d names", n_floored, N)

    F = np.cov(f_all, rowvar=False)
    if F.ndim == 0:
        F = F.reshape(1, 1)

    # --- de-contaminate the NAMED factor block --------------------------------------------------
    # A cross-sectional regression estimates the factor return as f_hat = f + M @ eps, so cov(f_hat)
    # overstates the true factor covariance by exactly M D M'. This is not noise that averages out:
    # it is a positive bias that is then charged at FULL weight to any portfolio aligned with a
    # factor loading, on top of the diagonal idio the same portfolio already pays. On the market
    # factor at N = 3,000 it is ~0.1% of market variance and ignorable — but a sector holding 8 names
    # in that day's cross-section picks up d/8, comparable to the sector's own variance. Uncorrected,
    # the model over-charges risk precisely where a concentrated book sits, and the optimiser would
    # read that as a reason to avoid the concentration it is being asked to price.
    #
    # No equivalent correction is applied to the statistical block: those loadings are ESTIMATED from
    # the residual rather than imposed, so the closed form above does not hold, and the PCA is fit on
    # a residual from which the named factors are already gone. Left uncorrected deliberately, and
    # in the conservative (over-stating) direction.
    K_named = B_named.shape[1]
    if K_named:
        E = (M * d) @ M.T                                  # K x K, never forms diag(d)
        F[:K_named, :K_named] -= E

    # The subtraction can push F non-PSD (a near-empty sector where the correction exceeds the
    # measured variance). Clip rather than accept a negative variance, which would let the optimiser
    # find "risk-free" directions that do not exist.
    ev, evec = np.linalg.eigh((F + F.T) / 2)
    n_clipped = int((ev < 0).sum())
    if n_clipped:
        log.info("risk_model: clipped %d/%d negative factor eigenvalues after de-contamination",
                 n_clipped, len(ev))
        F = evec @ np.diag(np.maximum(ev, 0.0)) @ evec.T
    F = F + np.eye(F.shape[0]) * 1e-12
    return RiskModel(symbols, B_all, F, d, names_all, T)


def estimate(conn, anchor: str, symbols, sectors: dict | None = None, *,
             lookback: int = LOOKBACK_DAYS, n_stat: int = N_STAT_FACTORS):
    """Fit the PIT factor model at `anchor`. Returns a RiskModel, or None if not estimable.

    Never raises — a missing risk model must degrade the caller to its existing construction rather
    than crash a book build."""
    try:
        R, keep = _returns_panel(conn, symbols, anchor, lookback)
        if R is None:
            log.warning("risk_model: not estimable at %s (insufficient panel)", anchor)
            return None
        return fit(R, keep, sectors, n_stat=n_stat)
    except Exception as e:  # noqa: BLE001
        log.warning("risk_model.estimate(%s) failed: %s", anchor, e)
        return None

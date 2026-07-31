# app/evals/deflated_sharpe.py
"""Deflated Sharpe Ratio (F6) — make the cost of the search visible in the statistic.

Bailey & Lopez de Prado (2014), "The Deflated Sharpe Ratio: Correcting for Selection Bias, Backtest
Overfitting and Non-Normality".

WHY THIS EXISTS. The pod program searched 22 candidate books and admitted ~10 on
`pod_admission(corr < 0.30, sharpe > 0.20)` — two unargued constants, evaluated on full-sample
series, with no family-wise correction anywhere. And the search was not 22 single shots: the memos
honestly record the repair loop in prose (credit HYG -> LQD; COT v1 -> v2; carry v1 -> v2 ->
per-market after the demean lesson). Each of those is an additional specification. The prose records
them; the statistics never saw them.

The same applies to the equity leg: `factor_blend.BLENDS` holds NINE candidate specifications
(blend3/qv/qvm/qvlv/cons plus four singles) and `qv` was selected. A Sharpe chosen as the best of
nine is not the same evidence as a Sharpe specified in advance.

The correction has two parts, and BOTH matter:
  * `expected_max_sharpe(n_trials, var)` — under the null of zero true skill, the BEST of N trials
    still has a positive expected Sharpe. That benchmark, not zero, is what a selected result must
    beat.
  * `deflated_sharpe(...)` — the probability the observed Sharpe exceeds that benchmark, adjusted
    for series length and for non-normality (skew and kurtosis), both of which inflate a naive t.

Pure numpy-free arithmetic; no new dependency.
"""
from __future__ import annotations

import math

EULER_MASCHERONI = 0.5772156649015329


def _norm_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def _norm_ppf(p: float) -> float:
    """Inverse normal CDF (Acklam's rational approximation, ~1e-9 accurate). Avoids a scipy dep."""
    if p <= 0.0 or p >= 1.0:
        raise ValueError("p must be in (0,1)")
    a = (-3.969683028665376e+01, 2.209460984245205e+02, -2.759285104469687e+02,
         1.383577518672690e+02, -3.066479806614716e+01, 2.506628277459239e+00)
    b = (-5.447609879822406e+01, 1.615858368580409e+02, -1.556989798598866e+02,
         6.680131188771972e+01, -1.328068155288572e+01)
    c = (-7.784894002430293e-03, -3.223964580411365e-01, -2.400758277161838e+00,
         -2.549732539343734e+00, 4.374664141464968e+00, 2.938163982698783e+00)
    d = (7.784695709041462e-03, 3.224671290700398e-01, 2.445134137142996e+00, 3.754408661907416e+00)
    plow, phigh = 0.02425, 1 - 0.02425
    if p < plow:
        q = math.sqrt(-2 * math.log(p))
        return (((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / \
               ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1)
    if p > phigh:
        q = math.sqrt(-2 * math.log(1 - p))
        return -(((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / \
               ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1)
    q = p - 0.5
    r = q * q
    return (((((a[0] * r + a[1]) * r + a[2]) * r + a[3]) * r + a[4]) * r + a[5]) * q / \
           (((((b[0] * r + b[1]) * r + b[2]) * r + b[3]) * r + b[4]) * r + 1)


def _moments(returns) -> tuple:
    n = len(returns)
    mu = sum(returns) / n
    var = sum((x - mu) ** 2 for x in returns) / (n - 1)
    sd = math.sqrt(var) if var > 0 else 1e-12
    skew = sum(((x - mu) / sd) ** 3 for x in returns) / n
    kurt = sum(((x - mu) / sd) ** 4 for x in returns) / n
    return mu, sd, skew, kurt


def expected_max_sharpe(n_trials: int, sharpe_variance: float) -> float:
    """E[max Sharpe] across `n_trials` independent strategies with NO true skill.

    This is the benchmark a selected result has to clear. Beating zero is not evidence when the
    result was chosen as the best of many."""
    if n_trials <= 1:
        return 0.0
    sd = math.sqrt(max(sharpe_variance, 0.0))
    g = EULER_MASCHERONI
    return sd * ((1 - g) * _norm_ppf(1 - 1.0 / n_trials)
                 + g * _norm_ppf(1 - 1.0 / (n_trials * math.e)))


def deflated_sharpe(returns, *, n_trials: int, periods_per_year: float = 12.0,
                    trial_sharpes=None) -> dict:
    """Probability the observed Sharpe reflects skill rather than the best draw of `n_trials`.

    `trial_sharpes` — the PERIOD (not annualized) Sharpes of every specification actually tried. Their
    variance is what sets the selection benchmark; supplying them is much better than assuming a
    variance, because a search over near-identical specs deserves a smaller penalty than a search
    over wildly different ones. Never raises."""
    try:
        r = [float(x) for x in returns if x is not None]
        n = len(r)
        if n < 12:
            return {"ok": False, "reason": f"only {n} observations"}
        mu, sd, skew, kurt = _moments(r)
        sr = mu / sd                                     # per-period
        if trial_sharpes and len(trial_sharpes) > 1:
            m = sum(trial_sharpes) / len(trial_sharpes)
            var_sr = sum((x - m) ** 2 for x in trial_sharpes) / (len(trial_sharpes) - 1)
        else:
            var_sr = (1.0 / n) * (1 - skew * sr + (kurt - 1) / 4.0 * sr ** 2)
        sr0 = expected_max_sharpe(n_trials, var_sr)
        denom = math.sqrt(max(1e-12, 1 - skew * sr + (kurt - 1) / 4.0 * sr ** 2))
        z = (sr - sr0) * math.sqrt(n - 1) / denom
        return {"ok": True, "n_obs": n, "n_trials": n_trials,
                "sharpe_ann": round(sr * math.sqrt(periods_per_year), 4),
                "benchmark_sharpe_ann": round(sr0 * math.sqrt(periods_per_year), 4),
                "skew": round(skew, 3), "kurtosis": round(kurt, 3),
                "deflated_sharpe_prob": round(_norm_cdf(z), 4),
                "passes_at_95": bool(_norm_cdf(z) > 0.95),
                "note": ("probability the Sharpe exceeds what the BEST of n_trials would show with "
                         "no skill; > 0.95 to claim the result survives the search")}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "reason": str(e)[:200]}

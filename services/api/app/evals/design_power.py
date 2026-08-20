# app/evals/design_power.py
"""Achievable power BEFORE a threshold is chosen.

WHY THIS EXISTS. Two pre-registrations in this repo set a decision bar that no true effect
of the observed size could have cleared on the data available:

  * N3 (`prereg-exclusion-book-v1.md`) — exclusion book, mechanism gate PASSED, every §2
    directional prediction held, and gate 1 missed at 0.824 against a required 0.90. The
    post-hoc note records "a 0.90 threshold on an IR difference of ~0.16 needs ~43 years of
    monthly data" and calls the registration a design error.
  * Arm C (`prereg-score-calibration-v1.md`) — beat production on Sharpe, drawdown AND t,
    DSR 0.997, and missed at 0.772 against the same 0.90.

Both are recorded as KILLS. A bar no true effect could clear does not produce evidence of
absence; it produces no evidence at all. The lesson was written down — "compute achievable
power BEFORE choosing a threshold" — with no instrument to enforce it. This is that
instrument.

TWO DISTINCT QUANTITIES, AND CONFLATING THEM IS THE TRAP.

The bars in this repo are written as "paired bootstrap fraction > 0 must be >= 0.90". That
fraction is itself a random variable. So there are two different questions:

  1. `expected_fraction_at(n)` — where will the bootstrap fraction land ON AVERAGE at sample
     size n, given the effect? This is what the recorded "bootstrapped power at the observed
     effect: 0.842 @259mo, 0.912 @518, 0.954 @777" numbers actually are. It reproduces here
     to within bootstrap noise.
  2. `prob_clear_bar(n)` — the probability the test ACTUALLY CLEARS the bar. This is power in
     the ordinary sense and it is much lower, because the observed fraction scatters around
     its expectation. At N3's effect the expected fraction reaches 0.90 at ~518 months, but
     the PROBABILITY of clearing 0.90 is still only ~0.55 there, and 0.80 power needs ~1160
     months (~97 years), not 43.

Report both. Set thresholds against (2).

MODEL. For a paired difference over n periods with per-period effect/noise ratio d, the
t-statistic is t = d*sqrt(n) and the bootstrap fraction >0 is approximately Phi(t). Under a
true effect the observed t is approximately N(t_bar, 1), so:

    expected_fraction(n) ~= Phi(t_bar(n)),          t_bar(n) = t_ref * sqrt(n / n_ref)
    prob_clear_bar(n)    ~= Phi(t_bar(n) - z_bar),  z_bar    = Phi^-1(bar)

The sqrt(n) scaling is the load-bearing part and is exact for iid periods. For OVERLAPPING
observations pass `block` so the effective sample size is n/block — the same correction
`book_backtest.block_for` applies, for the same reason.

Pure stdlib arithmetic; no numpy, no new dependency. Mirrors `deflated_sharpe.py` in style.
"""
from __future__ import annotations

import math

__all__ = [
    "norm_cdf", "norm_ppf", "t_from_fraction", "t_from_ir",
    "expected_fraction_at", "prob_clear_bar", "required_n",
    "assess_bar", "format_assessment",
]


def norm_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def norm_ppf(p: float) -> float:
    """Inverse standard normal CDF (Acklam's rational approximation, |err| < 1.2e-9)."""
    if not (0.0 < p < 1.0):
        raise ValueError(f"norm_ppf needs 0 < p < 1, got {p}")
    a = (-3.969683028665376e+01, 2.209460984245205e+02, -2.759285104469687e+02,
         1.383577518672690e+02, -3.066479806614716e+01, 2.506628277459239e+00)
    b = (-5.447609879822406e+01, 1.615858368580409e+02, -1.556989798598866e+02,
         6.680131188771972e+01, -1.328068155288572e+01)
    c = (-7.784894002430293e-03, -3.223964580411365e-01, -2.400758277161838e+00,
         -2.549732539343734e+00, 4.374664141464968e+00, 2.938163982698783e+00)
    d = (7.784695709041462e-03, 3.224671290700398e-01, 2.445134137142996e+00,
         3.754408661907416e+00)
    plow, phigh = 0.02425, 1.0 - 0.02425
    if p < plow:
        q = math.sqrt(-2.0 * math.log(p))
        return (((((c[0]*q+c[1])*q+c[2])*q+c[3])*q+c[4])*q+c[5]) / ((((d[0]*q+d[1])*q+d[2])*q+d[3])*q+1.0)
    if p > phigh:
        q = math.sqrt(-2.0 * math.log(1.0 - p))
        return -(((((c[0]*q+c[1])*q+c[2])*q+c[3])*q+c[4])*q+c[5]) / ((((d[0]*q+d[1])*q+d[2])*q+d[3])*q+1.0)
    q = p - 0.5
    r = q * q
    return (((((a[0]*r+a[1])*r+a[2])*r+a[3])*r+a[4])*r+a[5])*q / (((((b[0]*r+b[1])*r+b[2])*r+b[3])*r+b[4])*r+1.0)


def _eff_n(n_periods: float, block: float = 1.0) -> float:
    """Effective independent sample size. `block` > 1 for overlapping observations."""
    if n_periods <= 0:
        raise ValueError("n_periods must be positive")
    if block is None or block <= 0:
        block = 1.0
    return n_periods / float(block)


def t_from_fraction(fraction: float) -> float:
    """Back out the standardized effect implied by an OBSERVED bootstrap fraction >0.

    This is how you seed the calculator from a study that already ran: the fraction is the
    statistic those pre-registrations reported.
    """
    eps = 1e-9
    return norm_ppf(min(max(float(fraction), eps), 1.0 - eps))


def t_from_ir(delta_ir: float, n_periods: float, *, periods_per_year: float = 12.0,
              block: float = 1.0) -> float:
    """Standardized effect for an ANNUALIZED Sharpe/IR difference over n periods.

    An annualized IR difference of `delta_ir` means a per-period effect/noise ratio of
    delta_ir / sqrt(periods_per_year), so t = delta_ir * sqrt(effective_years).
    """
    n_eff = _eff_n(n_periods, block)
    return float(delta_ir) * math.sqrt(n_eff / float(periods_per_year))


def expected_fraction_at(t_ref: float, n_ref: float, n_target: float,
                         *, block: float = 1.0) -> float:
    """Where the bootstrap fraction lands ON AVERAGE at `n_target` periods.

    This is the quantity the recorded "bootstrapped power" numbers measure. It is NOT the
    probability of clearing a bar — see `prob_clear_bar`.
    """
    t_bar = t_ref * math.sqrt(_eff_n(n_target, block) / _eff_n(n_ref, block))
    return norm_cdf(t_bar)


def prob_clear_bar(t_ref: float, n_ref: float, n_target: float, bar: float,
                   *, block: float = 1.0) -> float:
    """Probability the test ACTUALLY CLEARS `bar` at `n_target` periods. Power, properly."""
    t_bar = t_ref * math.sqrt(_eff_n(n_target, block) / _eff_n(n_ref, block))
    return norm_cdf(t_bar - norm_ppf(bar))


def required_n(t_ref: float, n_ref: float, bar: float, *, target_power: float = 0.80,
               block: float = 1.0, max_n: float = 1e7) -> float | None:
    """Periods needed for `target_power` probability of clearing `bar`. None if unreachable.

    Closed form: we need t_bar >= z_bar + z_power, and t_bar scales as sqrt(n).
    """
    if t_ref <= 0:
        return None
    need_t = norm_ppf(bar) + norm_ppf(target_power)
    if need_t <= 0:
        return _eff_n(n_ref, block) * block
    n_eff_ref = _eff_n(n_ref, block)
    n_eff_needed = n_eff_ref * (need_t / t_ref) ** 2
    n = n_eff_needed * (block if block and block > 0 else 1.0)
    return None if n > max_n else n


def assess_bar(*, bar: float, n_periods: float,
               observed_fraction: float | None = None,
               delta_ir: float | None = None,
               periods_per_year: float = 12.0,
               block: float = 1.0,
               target_power: float = 0.80,
               label: str = "") -> dict:
    """The pre-registration gate. Supply the bar and the plausible effect; get the verdict.

    Seed the effect EITHER with `observed_fraction` (from a prior study) OR `delta_ir` (the
    annualized Sharpe/IR difference you consider a success). Returns a dict; never raises on
    ordinary inputs.

    `achievable` is False when the design cannot reach `target_power` on the data available.
    A registration whose bar is not achievable should be redesigned, not run.
    """
    try:
        if observed_fraction is not None:
            t_ref = t_from_fraction(observed_fraction)
            effect_src = f"observed bootstrap fraction {observed_fraction:.3f}"
        elif delta_ir is not None:
            t_ref = t_from_ir(delta_ir, n_periods, periods_per_year=periods_per_year, block=block)
            effect_src = f"annualized IR difference {delta_ir:+.3f}"
        else:
            return {"ok": False, "reason": "supply observed_fraction or delta_ir"}

        exp_frac = expected_fraction_at(t_ref, n_periods, n_periods, block=block)
        power_now = prob_clear_bar(t_ref, n_periods, n_periods, bar, block=block)
        n_need = required_n(t_ref, n_periods, bar, target_power=target_power, block=block)
        # Where the EXPECTED fraction (not power) first reaches the bar — the weaker,
        # more flattering number, reported so the two cannot be confused.
        z_bar = norm_ppf(bar)
        n_exp = (_eff_n(n_periods, block) * (z_bar / t_ref) ** 2 * (block or 1.0)) if t_ref > 0 else None

        yrs = lambda n: (n / periods_per_year) if n else None  # noqa: E731
        return {
            "ok": True,
            "label": label,
            "bar": bar,
            "target_power": target_power,
            "n_periods": n_periods,
            "block": block,
            "effective_n": _eff_n(n_periods, block),
            "effect_source": effect_src,
            "implied_t": round(t_ref, 4),
            "expected_fraction_at_n": round(exp_frac, 4),
            "prob_clear_bar_at_n": round(power_now, 4),
            "n_for_expected_fraction_to_reach_bar": (round(n_exp, 1) if n_exp else None),
            "years_for_expected_fraction": (round(yrs(n_exp), 1) if n_exp else None),
            "n_for_target_power": (round(n_need, 1) if n_need else None),
            "years_for_target_power": (round(yrs(n_need), 1) if n_need else None),
            "achievable": bool(n_need is not None and n_need <= n_periods),
            "verdict": ("ACHIEVABLE — the design can reach the bar on the data available"
                        if (n_need is not None and n_need <= n_periods)
                        else "NOT ACHIEVABLE — this bar cannot be cleared at this effect "
                             "and sample size; a miss would be uninformative, not negative"),
        }
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "reason": str(e)[:200]}


def format_assessment(a: dict) -> str:
    if not a.get("ok"):
        return f"design_power: FAILED — {a.get('reason')}"
    L = [f"DESIGN POWER{(' — ' + a['label']) if a.get('label') else ''}",
         f"  effect from            : {a['effect_source']}  (implied t = {a['implied_t']})",
         f"  n periods              : {a['n_periods']:g}"
         + (f"  (block={a['block']:g} -> effective {a['effective_n']:.1f})" if a["block"] and a["block"] != 1 else ""),
         f"  bar                    : {a['bar']}",
         f"  expected fraction @ n  : {a['expected_fraction_at_n']}",
         f"  P(clear bar) @ n       : {a['prob_clear_bar_at_n']}   <-- this is power",
         f"  n for E[fraction]=bar  : {a['n_for_expected_fraction_to_reach_bar']} "
         f"({a['years_for_expected_fraction']} yrs)",
         f"  n for power={a['target_power']}      : {a['n_for_target_power']} "
         f"({a['years_for_target_power']} yrs)",
         f"  {a['verdict']}"]
    return "\n".join(L)

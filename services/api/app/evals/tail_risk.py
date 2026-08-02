# app/evals/tail_risk.py
"""Tail-conditional correlation + a fixed stress panel (F10).

WHY UNCONDITIONAL rho IS THE WRONG GATE. `pod_admission` admits on `corr_to_book < 0.30`, an
UNCONDITIONAL Pearson correlation. The admitted book contains, by its own annotations in
`combined_book.deterministic_multistrat_specs`:

    merger_arb    "CRISIS-FRAGILE (GFC -1.09, maxDD -57%)"
    fx_carry      "Risk-ON / crisis-fragile (GFC -0.18) -> NOT a hedge"
    credit_carry  IG credit carry — a short-credit-spread position by construction
    qv_factor     value is itself a crash-beta trade

Four books whose unconditional rho is low PRECISELY BECAUSE their dependence is concentrated in the
left tail. Unconditional Pearson is the one statistic that structurally cannot see this: it averages
the quiet 90% of months, where these pods genuinely are independent, with the 10% that decide whether
a levered book survives. The measured leave-one-out correlations (-0.21 to +0.07) look excellent and
are, for the tail question, uninformative.

TWO MEASUREMENTS, both of which the desks run and neither of which this stack had:

  tail_conditional_corr — correlation computed ONLY over the book's own worst months. If a pod's
    tail-rho is far above its unconditional rho, its diversification is fair-weather.

  stress_pnl — realised P&L over NAMED historical windows. This is the measurement the CRISIS-HEDGE
    pods should have been judged on all along: `pod_admission` has an explicit `crisis_hedge` branch,
    but nothing ever verified the hedging. A pod admitted as insurance must PAY in the stress
    windows; a standalone Sharpe near zero is expected for insurance and is not a defect, whereas
    failing to pay when it matters is disqualifying.

Windows are FIXED here rather than passed in, so they cannot be tuned per-pod after seeing results.
Coverage is reported per window — several pods postdate the earlier crises, and a window a pod did
not live through must read as "no data", never as "no loss".
"""
from __future__ import annotations

import logging
import math

log = logging.getLogger(__name__)

# Pre-registered stress windows (inclusive YYYY-MM bounds). Chosen as the standard crisis set, and
# frozen in code so a disappointing result cannot be answered by moving a boundary.
STRESS_WINDOWS = (
    ("asia_ltcm_1998", "1998-07", "1998-10"),
    ("dotcom_2000_02", "2000-03", "2002-10"),
    ("gfc_2008", "2007-10", "2009-03"),
    ("eu_debt_2011", "2011-05", "2011-10"),
    ("china_deval_2015", "2015-08", "2016-02"),
    ("volmageddon_2018", "2018-01", "2018-03"),
    ("covid_2020", "2020-02", "2020-04"),
    ("inflation_2022", "2022-01", "2022-10"),
)

TAIL_DECILE = 0.10


def _pearson(a, b):
    n = len(a)
    if n < 3:
        return None
    ma, mb = sum(a) / n, sum(b) / n
    num = sum((a[i] - ma) * (b[i] - mb) for i in range(n))
    da = math.sqrt(sum((x - ma) ** 2 for x in a))
    db = math.sqrt(sum((x - mb) ** 2 for x in b))
    return (num / (da * db)) if (da > 0 and db > 0) else None


def tail_conditional_corr(pod: dict, book: dict, *, decile: float = TAIL_DECILE) -> dict:
    """Correlation of `pod` to `book` over the book's WORST `decile` of shared months.

    `book` should EXCLUDE the pod being tested (leave-one-out) — correlating a pod against a book
    containing itself is self-correlation, and it bites hardest for the highest-vol pods, which are
    exactly the crisis-fragile ones. Never raises."""
    ms = sorted(set(pod) & set(book))
    if len(ms) < 24:
        return {"ok": False, "reason": f"only {len(ms)} shared months"}
    k = max(3, int(len(ms) * decile))
    worst = sorted(ms, key=lambda m: book[m])[:k]
    uncond = _pearson([pod[m] for m in ms], [book[m] for m in ms])
    tail = _pearson([pod[m] for m in worst], [book[m] for m in worst])
    pod_in_tail = sum(pod[m] for m in worst) / k
    return {
        "ok": True, "n_months": len(ms), "n_tail": k,
        "corr_unconditional": (round(uncond, 3) if uncond is not None else None),
        "corr_in_book_tail": (round(tail, 3) if tail is not None else None),
        "pod_mean_return_in_book_tail": round(pod_in_tail, 4),
        "fair_weather": bool(tail is not None and uncond is not None and tail > uncond + 0.20),
        "note": ("fair_weather = the pod's correlation RISES materially exactly when the book is "
                 "losing, i.e. its diversification is not there when it is needed"),
    }


def stress_pnl(series: dict, windows=STRESS_WINDOWS) -> dict:
    """Cumulative return per named stress window. Windows with no overlap report None — a pod that
    did not exist through a crisis must never be read as having survived it. Never raises."""
    out = {}
    for name, lo, hi in windows:
        ms = [m for m in series if lo <= m <= hi]
        if not ms:
            out[name] = {"covered": False, "cum_return": None, "n_months": 0}
            continue
        eq = 1.0
        for m in sorted(ms):
            eq *= (1.0 + float(series[m]))
        out[name] = {"covered": True, "cum_return": round(eq - 1.0, 4), "n_months": len(ms)}
    return out


def hedge_verdict(stress: dict, *, min_windows: int = 2) -> dict:
    """Did a pod admitted as a CRISIS HEDGE actually pay when it mattered?

    The bar a hedge must clear is not a Sharpe — insurance is expected to bleed in calm markets. It
    is: positive P&L in a majority of the crises it lived through, across at least `min_windows`.
    Never raises."""
    cov = [(k, v["cum_return"]) for k, v in stress.items() if v.get("covered") and v.get("cum_return") is not None]
    if len(cov) < min_windows:
        return {"ok": False, "reason": f"only {len(cov)} covered windows — cannot verify hedging"}
    pos = [k for k, v in cov if v > 0]
    return {"ok": True, "n_covered": len(cov), "n_positive": len(pos), "positive_windows": pos,
            "pays_in_crisis": len(pos) > len(cov) / 2.0,
            "mean_crisis_return": round(sum(v for _, v in cov) / len(cov), 4)}

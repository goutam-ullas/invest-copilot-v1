"""The outside view, for the Lead Analyst.

`expectations/base_rate_engine` holds 26,194 cohort cells measuring what
companies in the same reference class have actually gone on to do — and until
now nothing on the product path called it. The Lead Analyst picked a five-year
`growth_cagr` from model judgement anchored on trailing CAGR, with no reference
class and no measured fade.

That matters most for growth, because growth is the input least worth a precise
point estimate. Persistence is cohort-dependent rather than uniformly weak:

    Technology x size-decile-9   rev_cagr  r = +0.16 (1y)  +0.25 (3y)  +0.26 (5y)
    Consumer Defensive x d9      rev_cagr  r = -0.01 (1y)  -0.14 (3y)  -0.20 (5y)
    margin_delta, both cohorts   r ~ 0.89-0.93 at 1y

So a single global rule would get both wrong, and the cohort is what carries the
information. Margin change is the genuinely persistent input and deserves more
weight than one year-five level currently gives it.

Two jobs, deliberately separate:

  BEFORE  `briefing_block` — hand the agent its reference class before it picks
          numbers, so an assumption is made in view of the outside base rate
          rather than reconciled against it afterwards.

  AFTER   `score_assumptions` — record where the chosen numbers landed in that
          distribution. Recording it makes "does departing from the base rate
          pay?" a measurable claim about judgement, which is the one thing a
          model can actually be shown to add.

Never raises; every entry point degrades to None so a missing cohort simply
means the run proceeds unregularized, exactly as it does today.
"""
from __future__ import annotations

import logging
import os
from typing import Any

log = logging.getLogger(__name__)

BASE_RATE_CONTEXT_ENABLED = os.getenv(
    "BASE_RATE_CONTEXT_ENABLED", "1").lower() in ("1", "true", "yes")

# Horizons we ask about, per driver. Mirrors what each input actually claims:
# `growth_cagr` is a rate, checkable across spans; margin change is scored at
# one year, where its persistence is strongest.
_DRIVER_HORIZONS: dict[str, tuple[int, ...]] = {
    "rev_cagr": (1, 3, 5),
    "margin_delta": (1, 3),
}


def _cohort(symbol: str, conn, historical: dict | None = None):
    from .expectations import base_rate_engine as br
    from .forward_model import _extract_historical
    h = historical or _extract_historical(symbol, conn)
    if not h:
        return None, None
    bp = br._load_breakpoints(conn)
    if not bp:
        return None, h
    return br.assign_cohort(h, bp), h


def cohort_priors(symbol: str, conn, historical: dict | None = None) -> dict | None:
    """The reference class and its forward distributions, or None."""
    if not BASE_RATE_CONTEXT_ENABLED:
        return None
    try:
        from .expectations import base_rate_engine as br
        cohort, h = _cohort(symbol, conn, historical)
        if not cohort:
            return None
        drivers: dict[str, Any] = {}
        for metric, horizons in _DRIVER_HORIZONS.items():
            rows = {}
            for hz in horizons:
                prior = br.get_prior(cohort, metric, hz, conn=conn)
                if not prior:
                    continue
                rows[f"{hz}y"] = {
                    "mean": round(float(prior["mean"]), 4),
                    "sd": round(float(prior["sd"]), 4),
                    # r_direct is the honest headline: how much the metric's
                    # level at t tells you about t+h in THIS cohort.
                    "r_direct": (round(float(prior["r_direct"]), 3)
                                 if prior.get("r_direct") is not None else None),
                    "n": prior.get("n"),
                    "cohort_level": prior.get("cohort_level"),
                    "fell_back": bool(prior.get("fell_back")),
                }
            if rows:
                drivers[metric] = rows
        if not drivers:
            return None
        return {
            "cohort": cohort,
            "trailing_rev_cagr": (round(float(h.get("rev_cagr_5y")), 4)
                                  if h and h.get("rev_cagr_5y") is not None else None),
            "drivers": drivers,
        }
    except Exception as e:
        log.warning("cohort_priors(%s) failed: %s", symbol, e)
        return None


def score_assumptions(symbol: str, per_scenario_assumptions: dict | None,
                      conn, historical: dict | None = None) -> dict | None:
    """Where each scenario's growth assumption sits in its cohort's outcomes.

    Not a judgement — a location. A 91st-percentile assumption may be right; it
    should simply be visible that it is a top-decile outcome relative to what
    the reference class delivered, which is the thing a reader cannot work out
    for themselves.
    """
    if not BASE_RATE_CONTEXT_ENABLED or not isinstance(per_scenario_assumptions, dict):
        return None
    try:
        from .expectations import base_rate_engine as br
        cohort, _h = _cohort(symbol, conn, historical)
        if not cohort:
            return None
        out: dict[str, Any] = {}
        for scen in ("bear", "base", "bull"):
            a = per_scenario_assumptions.get(scen)
            if not isinstance(a, dict):
                continue
            g = a.get("growth_cagr")
            if g is None:
                continue
            per_h = {}
            for hz in _DRIVER_HORIZONS["rev_cagr"]:
                s = br.score_driver(float(g), cohort, "rev_cagr", hz, conn=conn)
                if not s:
                    continue
                mean = float(s["mean"])
                per_h[f"{hz}y"] = {
                    "percentile": round(float(s["percentile"]), 3),
                    "cohort_mean": round(mean, 4),
                    # Signed distance from the outside view, in pp. This is the
                    # quantity the ledger later marks: did moving away from the
                    # base rate pay?
                    "departure_pp": round((float(g) - mean) * 100, 2),
                    "n": s.get("n"),
                    "cohort_level": s.get("cohort_level"),
                    "low_confidence": bool(s.get("low_confidence")),
                }
            if per_h:
                out[scen] = {"growth_cagr": float(g), "vs_cohort": per_h}
        if not out:
            return None
        return {"cohort": cohort, "by_scenario": out}
    except Exception as e:
        log.warning("score_assumptions(%s) failed: %s", symbol, e)
        return None


def briefing_block(symbol: str, conn, historical: dict | None = None) -> str | None:
    """Prose for the prompt: the reference class, before any number is chosen."""
    priors = cohort_priors(symbol, conn, historical)
    if not priors:
        return None
    c = priors["cohort"]
    lines = [
        "## Outside view — what this company's reference class actually did",
        "",
        f"Cohort: {c.get('sector')}, size decile {c.get('size_decile')}, "
        f"trailing-growth quintile {c.get('growth_quintile')}.",
    ]
    tr = priors.get("trailing_rev_cagr")
    if tr is not None:
        lines.append(f"This company's trailing 5y revenue CAGR: {tr * 100:.1f}%.")
    lines.append("")

    rev = priors["drivers"].get("rev_cagr") or {}
    if rev:
        lines.append("Forward revenue CAGR actually delivered by this cohort:")
        for hz in ("1y", "3y", "5y"):
            d = rev.get(hz)
            if not d:
                continue
            r = d.get("r_direct")
            lines.append(
                f"  {hz}: mean {d['mean'] * 100:.1f}%, sd {d['sd'] * 100:.1f}%, n={d['n']}"
                + (f", persistence r={r}" if r is not None else "")
                + (" (cohort widened — thin cell)" if d.get("fell_back") else "")
            )
        lines += [
            "",
            "`r` is how much trailing growth predicted forward growth IN THIS COHORT. "
            "Where it is near zero or negative, the trailing rate is not evidence and "
            "your growth assumption should sit near the cohort mean unless you can name "
            "a specific, durable reason it should not. Where it is positive, trailing "
            "carries some signal and a departure is easier to justify.",
        ]

    marg = priors["drivers"].get("margin_delta") or {}
    if marg:
        d = marg.get("1y")
        if d:
            lines += [
                "",
                f"Forward 1y margin change in this cohort: mean {d['mean'] * 100:+.1f}pp, "
                f"sd {d['sd'] * 100:.1f}pp, n={d['n']}"
                + (f", persistence r={d['r_direct']}" if d.get("r_direct") is not None else ""),
                "Margin change is far more persistent than growth, so a margin call is "
                "better evidenced than a growth call and deserves the more careful work.",
            ]
    return "\n".join(lines)

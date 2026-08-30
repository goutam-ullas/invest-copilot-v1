"""Is what the price requires actually reachable -- on BOTH legs.

The product sentence is "for the price to be true growth and margins have to
evolve like this, and we believe that is feasible or not because...". Everything
before "and" was already computed. This is the "and".

The diagnosis that shaped it: the margin leg was second class. Growth had a
cohort prior (`rev_cagr`), a published percentile, a burden rule and a
falsifier; margin had a hardcoded global band of 2%-60% and nothing else -- even
though a `margin_delta` cohort prior has been sitting in `base_rate_cohorts` the
whole time (1,641 cohorts at the 5y horizon, n up to 2,424) with no reader.

Two bugs fell straight out of that asymmetry:

  * high-margin businesses got NO frontier at all -- NVDA clipped at a GLOBAL
    60% ceiling that says nothing about semiconductors, so two grid points
    survived against a minimum of three; and
  * bear/base/bull carried identical falsifiers, because the positions differ by
    MARGIN and nothing ever tested the margin leg.

Scoring both legs separates claims that a single percentile blurs. AVGO needs
34.7% revenue growth (p95 of its cohort -- extreme) while its margin assumption
is -3.0pp against a cohort median of -3.13pp (p50 -- utterly ordinary). The
price is a stretch on growth alone, and saying so is far more useful than "p95".

Deterministic: cohort priors and arithmetic, no LLM. Never raises.
"""
from __future__ import annotations

import logging
import os
from typing import Any

log = logging.getLogger(__name__)

# Where the burden of proof sits (architecture 2.4a). Above the high mark the
# REACHABILITY carries the burden and doubt is close to the default reading;
# inside the ordinary band the DISAGREEMENT carries it and needs a mechanism.
_BURDEN_HI = float(os.getenv("XE_FEASIBILITY_BURDEN_HI", "0.90"))
_BURDEN_LO = float(os.getenv("XE_FEASIBILITY_BURDEN_LO", "0.60"))

_HORIZON = 5


def _leg(value: float | None, cohort: dict | None, metric: str,
         conn: Any) -> dict | None:
    """One leg's position in its own reference class."""
    if value is None:
        return None
    try:
        from . import base_rate_engine as bre
        sc = bre.score_driver(value, cohort, metric, _HORIZON, conn=conn)
        if not sc or sc.get("percentile") is None:
            return None
        p = float(sc["percentile"])
        return {
            "required": value,
            "percentile": p,
            "cohort_median": sc.get("median"),
            "cohort_n": sc.get("n"),
            "low_confidence": bool(sc.get("low_confidence")),
            "fell_back": bool(sc.get("fell_back")),
            "reading": ("extreme" if p >= _BURDEN_HI
                        else "demanding" if p >= _BURDEN_LO
                        else "ordinary"),
        }
    except Exception as e:
        log.debug("feasibility leg(%s) skipped: %s", metric, e)
        return None



# How much easier the best point on the curve must be before it is worth saying
# the curve offers a way out. Measured across the See-it-live names the best
# point beats the prior point by 0-1pp, so the honest default reading is "there
# is no way out", and only a real gap should ever say otherwise.
_MATERIAL_PP = float(os.getenv("XE_FEASIBILITY_MATERIAL_PP", "0.05"))


def best_on_curve(card: dict, cohort: dict | None, conn: Any) -> dict | None:
    """The least demanding combination anywhere on the frontier.

    `assess` scores ONE point -- the min-Mahalanobis solution -- which invites
    the obvious objection that we picked a convenient one. This scores every
    point and reports `min over points of max(growth_pct, margin_pct)`: at best,
    how unusual does this company have to be, whichever way the price is right.

    It is allocation-free by construction, and it exposes the trade the single
    point hides. AVGO's prior point reads growth p95 / margin p46 -- one leg
    extreme, one ordinary -- while its best point reads p94 / p91. Making margin
    ordinary is precisely what forces growth to p95; moving 5pp of margin buys
    one percentile of growth and costs 45 of margin. There is no escape by
    trading, and the single-point view cannot say so.

    Never raises.
    """
    try:
        from . import base_rate_engine as bre
        pp = (card or {}).get("prior_point") or {}
        m0 = pp.get("margin_start")
        pts = ((card or {}).get("frontier") or {}).get("points") or []
        if m0 is None or not pts:
            return None

        best = None
        for p in pts:
            g = bre.score_driver(p.get("implied_5y_cagr"), cohort, "rev_cagr",
                                 _HORIZON, conn=conn)
            m = bre.score_driver(p.get("terminal_margin") - m0, cohort,
                                 "margin_delta", _HORIZON, conn=conn)
            if not g or not m:
                continue
            gp, mp = g.get("percentile"), m.get("percentile")
            if gp is None or mp is None:
                continue
            worst = max(gp, mp)
            if best is None or worst < best["percentile"]:
                best = {"percentile": worst,
                        "margin_delta_pp": p.get("margin_delta_pp"),
                        "growth_percentile": gp,
                        "margin_percentile": mp}
        return best
    except Exception as e:
        log.debug("best_on_curve skipped: %s", e)
        return None

def assess(card: dict, conn: Any = None, *, cohort: dict | None = None) -> dict:
    """Feasibility of the required path, growth leg and margin leg separately.

    Returns `{"ok": bool, growth, margin, burden, verdict, reason}`. A leg with
    no cohort prior comes back None and is SAID to be absent rather than
    defaulted -- an unscored leg is not a passing leg.
    """
    try:
        pp = (card or {}).get("prior_point") or {}
        path = (card or {}).get("required_path") or []
        if not pp or not path:
            return {"ok": False, "reason": "no_required_path"}

        growth = _leg(pp.get("implied_5y_cagr"), cohort, "rev_cagr", conn)

        # `prior_point` carries the SOLVED driver vector, so the terminal margin
        # is `mstar` -- there is no `terminal_margin` key on it. Reading one
        # returned None for every symbol and the margin leg went unscored
        # universe-wide while the unit tests passed, because the fixture was
        # written from the assumed shape rather than a measured one.
        # Measured keys: T, chosen_by, g0, growth_durability_pct,
        # implied_5y_cagr, lam, margin_start, mstar, percentiles.
        m_end = pp.get("mstar", pp.get("terminal_margin"))
        m_now = pp.get("margin_start")
        if m_now is None and path:
            m_now = path[0].get("ebitda_margin")
        margin = None
        if m_now is not None and m_end is not None:
            margin = _leg(m_end - m_now, cohort, "margin_delta", conn)

        legs = [x for x in (growth, margin) if x]
        if not legs:
            return {"ok": False, "reason": "no_cohort_priors"}

        # The binding leg is the one furthest into its own tail. Feasibility is
        # a conjunction: the price needs BOTH, so the harder one governs.
        binding = max(legs, key=lambda x: x["percentile"])
        which = "growth" if binding is growth else "margin"
        p = binding["percentile"]

        if p >= _BURDEN_HI:
            burden = "reachability"
            verdict = "not_supported"
        elif p >= _BURDEN_LO:
            burden = "reachability"
            verdict = "demanding"
        else:
            burden = "disagreement"
            verdict = "ordinary"

        # Whole-curve robustness. Answers "you picked a convenient point" with a
        # number rather than an assurance.
        best = best_on_curve(card, cohort, conn)
        if best is not None:
            best["materially_easier"] = bool(p - best["percentile"] >= _MATERIAL_PP)

        return {
            "ok": True,
            "growth": growth,
            "margin": margin,
            "best_on_curve": best,
            "binding_leg": which,
            "binding_percentile": p,
            "burden": burden,
            "verdict": verdict,
            "both_legs_scored": growth is not None and margin is not None,
        }
    except Exception as e:
        log.warning("feasibility.assess failed: %s", e)
        return {"ok": False, "reason": str(e)}


def own_history(symbol: str, conn: Any, required_cagr: float | None,
                required_margin: float | None) -> dict | None:
    """The company's OWN record, as a second reference frame beside the cohort.

    The cohort answers "how unusual is this among comparable firms". It does not
    answer "how unusual is this FOR THIS COMPANY", and measured across the
    See-it-live eight the two frames disagree sharply:

        NVDA   needs 22.1%  ·  has done 68.3%  ->  0.32x  ·  cohort p92
        AAPL   needs 14.6%  ·  has done  3.3%  ->  4.47x  ·  cohort p91

    Against their cohorts those two are indistinguishable. Against their own
    records they are opposites — NVDA's price embeds a two-thirds deceleration
    while AAPL's needs four and a half times its recent pace. A page showing
    only the percentile would call them the same stock.

    Reads what `forward_model._extract_historical` already computes; nothing new
    is measured here. Returns None when the history is too thin to compare.
    Never raises.
    """
    try:
        from ..forward_model import _extract_historical
        h = _extract_historical(symbol.strip().upper(), conn) or {}
        own_cagr = h.get("rev_cagr_5y")
        yrs = h.get("years_available")
        if own_cagr is None or not yrs or yrs < 3:
            return None

        ratio = None
        if required_cagr is not None and own_cagr not in (None, 0):
            # Only meaningful when the company actually grew. A ratio against a
            # negative or ~zero base is arithmetic, not a comparison.
            if own_cagr > 0.01:
                ratio = required_cagr / own_cagr

        m_now = h.get("ebitda_margin_latest")
        m_avg = h.get("ebitda_margin_avg")
        return {
            "own_rev_cagr_5y": own_cagr,
            "required_vs_own_ratio": ratio,
            "reading": (None if ratio is None
                        else "undemanding" if ratio < 0.75
                        else "in line" if ratio <= 1.25
                        else "demanding" if ratio <= 2.0
                        else "far above its own record"),
            "margin_latest": m_now,
            "margin_avg_5y": m_avg,
            "margin_trend": h.get("ebitda_margin_trend"),
            "required_margin": required_margin,
            "margin_direction": (None if (required_margin is None or m_now is None)
                                 else "easing" if required_margin < m_now
                                 else "expansion"),
            "years_available": yrs,
            "revenue_volatility": h.get("rev_std_dev"),
        }
    except Exception as e:
        log.debug("own_history(%s) skipped: %s", symbol, e)
        return None

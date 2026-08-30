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

        return {
            "ok": True,
            "growth": growth,
            "margin": margin,
            "binding_leg": which,
            "binding_percentile": p,
            "burden": burden,
            "verdict": verdict,
            "both_legs_scored": growth is not None and margin is not None,
        }
    except Exception as e:
        log.warning("feasibility.assess failed: %s", e)
        return {"ok": False, "reason": str(e)}

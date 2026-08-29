# app/engines/expectations/resolve_expectations.py
"""Re-solve the inversion with a judgement applied, and report the distance.

This is the enforcement point for the architecture's central rule: everything
the judgement layer produces is an INPUT TO A RECOMPUTATION, never an output.
A seat does not state a growth rate — it states notches on the prior, and the
same Newton-KKT solve runs again against the same spot. The result is therefore
price-consistent by construction: a judgement can choose WHICH member of the
price-consistent set to argue for, but cannot invent one off the curve and
cannot move the curve.

MEMBERSHIP IS TESTED BY PRICE REPRODUCTION, NOT BY THE PUBLISHED RANGE.
Measured on MSFT: a +4 notch on g0 re-solves to 23.2% CAGR and reproduces
$505.66 against a $505.43 spot — genuinely price-consistent — yet it falls
outside the published `cagr_range` of 15.2-19.3%, because `implied_frontier`
freezes lam and T at the prior-only solution and the re-solve moves them. The
published range is a 1-D slice of a 3-D manifold, which is right for SHOWING a
reader the growth/margin substitution curve and wrong for deciding whether a
re-solved point is a member. Testing membership against the slice would file
legitimate judgements as disagreements and contaminate the off-frontier
population the forward ledger scores (R3).

So `off_frontier` is never inferred here. It is DECLARED by the seat
(`forecast_seats.normalize_position`) and means "we do not believe this business
runs this trajectory" — a claim about the business that no amount of re-solving
can produce, because the solve only ever returns price-consistent points.

Engine contract: returns {"ok": bool, ...}; never raises.
"""
from __future__ import annotations

import logging
import os
from typing import Any

from ...db import get_engine

log = logging.getLogger(__name__)

# The on-frontier clip. A selection that CLAIMS to describe the price may not
# wander most of the way across the set it claims to describe. Published, not
# tuned -- and it binds on on_frontier only: an off_frontier disagreement is
# never clipped, because its magnitude IS the claim (AVGO at 1.08x span and
# ADBE at 8.3x publish as 1.08x and 8.3x).
KAPPA = float(os.getenv("XE_ONFRONTIER_KAPPA", "0.5"))

# Price reproduction tolerance for calling a re-solved point price-consistent.
_REPRO_TOL = float(os.getenv("XE_RESOLVE_REPRO_TOL", "0.01"))

# Bisection steps for the on-frontier clip.
_CLIP_BISECT_STEPS = int(os.getenv("XE_CLIP_BISECT_STEPS", "8"))


def resolve(symbol: str, notches: dict[str, float] | None = None,
            *, position: str | None = None, disagreement: dict | None = None,
            region: str = "us", conn: Any = None,
            anchor_date: str | None = None) -> dict:
    """Re-solve with `notches` applied and report where the judgement landed.

    `position` / `disagreement` come from the seat and are recorded, never
    derived: this function cannot discover a disagreement, only a displacement.
    """
    owns = False
    try:
        if conn is None:
            conn = get_engine().connect()
            owns = True
        from .expectations_inversion import invert_expectations

        base = invert_expectations(symbol.upper(), region=region, conn=conn,
                                   anchor_date=anchor_date, apply_fix=True)
        if not base.get("ok") or not base.get("invertible"):
            return {"ok": False, "symbol": symbol.upper(),
                    "reason": base.get("reason") or "not_invertible"}

        prior_cagr = (base.get("implied") or {}).get("implied_5y_cagr")
        rng = (base.get("frontier") or {}).get("cagr_range") or []
        span = (rng[1] - rng[0]) if len(rng) == 2 and None not in rng else None

        if not notches:
            return _shape(base, base, prior_cagr, span, {}, position,
                          disagreement, clipped=False)

        judged = invert_expectations(symbol.upper(), region=region, conn=conn,
                                     anchor_date=anchor_date, apply_fix=True,
                                     prior_notches=notches)
        if not judged.get("ok") or not judged.get("invertible"):
            return _shape(base, base, prior_cagr, span, {}, position,
                          disagreement, clipped=False,
                          note="re-solve failed; prior-only point stands")

        # Clip only an on_frontier selection, and clip by RE-SOLVING with
        # scaled notches rather than by editing the answer -- a clipped point
        # that no longer reproduces spot would be exactly the off-curve number
        # this whole design exists to prevent.
        clipped = False
        if position != "off_frontier" and span and span > 0 and prior_cagr is not None:

            def _frac(res):
                c = (res.get("implied") or {}).get("implied_5y_cagr")
                return None if c is None else abs(c - prior_cagr) / span

            f = _frac(judged)
            if f is not None and f > KAPPA:
                # BISECT the notch scale, do not scale once. Displacement is
                # not linear in notch magnitude -- a single KAPPA/frac pass
                # left mstar at 0.87x span while reporting that the cap had
                # bound, which is a cap that lies. Each step is a full re-solve,
                # so the point stays price-consistent at every candidate.
                lo_s, hi_s, best = 0.0, 1.0, None
                for _ in range(_CLIP_BISECT_STEPS):
                    mid = (lo_s + hi_s) / 2.0
                    cand = invert_expectations(
                        symbol.upper(), region=region, conn=conn,
                        anchor_date=anchor_date, apply_fix=True,
                        prior_notches={k: v * mid for k, v in notches.items()})
                    cf = _frac(cand) if (cand.get("ok") and cand.get("invertible")) else None
                    if cf is not None and cf <= KAPPA:
                        best, lo_s = cand, mid      # admissible, try larger
                    else:
                        hi_s = mid                  # too far, pull back
                if best is not None:
                    judged, clipped = best, True
                else:
                    # Even a vanishing notch overshoots — the prior-only point
                    # is the only admissible on-frontier answer. Say so rather
                    # than publishing an over-cap point flagged as clipped.
                    judged, clipped = base, True

        return _shape(base, judged, prior_cagr, span,
                      judged.get("prior_notches_applied") or {},
                      position, disagreement, clipped=clipped)
    except Exception as e:
        log.warning("resolve_expectations(%s) failed: %s", symbol, e)
        return {"ok": False, "symbol": symbol.upper(), "error": str(e)}
    finally:
        if owns and conn is not None:
            try:
                conn.close()
            except Exception:
                pass


def _shape(base: dict, judged: dict, prior_cagr, span, applied: dict,
           position, disagreement, *, clipped: bool, note: str | None = None) -> dict:
    im = judged.get("implied") or {}
    sv = judged.get("solve") or {}
    spot = judged.get("spot")
    pc = sv.get("price_check")
    reproduces = bool(spot and pc and abs(pc - spot) / spot <= _REPRO_TOL)
    cagr = im.get("implied_5y_cagr")
    disp = (cagr - prior_cagr) if (cagr is not None and prior_cagr is not None) else None

    out = {
        "ok": True,
        "symbol": judged.get("symbol"),
        "kernel_id": None,
        "prior_only_cagr": prior_cagr,
        "judged_cagr": cagr,
        "judged_terminal_margin": im.get("terminal_margin"),
        "judged_required_path": judged.get("required_path"),
        "displacement_pp": round(disp * 100.0, 3) if disp is not None else None,
        "displacement_frac_of_span": (round(abs(disp) / span, 4)
                                      if disp is not None and span else None),
        "frontier_span_pp": round(span * 100.0, 2) if span else None,
        "notches_applied": applied,
        "clipped_to_kappa": clipped,
        "kappa": KAPPA,
        # The membership test that matters: does the judged point still
        # reproduce the price it is a statement about?
        "price_consistent": reproduces,
        "price_check": pc,
        "spot": spot,
        # Recorded from the seat, never derived here.
        "position": position,
        "disagreement": disagreement,
    }
    try:
        from .expectations_inversion import kernel_id
        out["kernel_id"] = kernel_id(judged.get("sector"))
    except Exception:
        pass
    if note:
        out["note"] = note
    return out


def disagreement_price(symbol: str, driver: str, our_value: float, *,
                       region: str = "us", conn: Any = None,
                       anchor_date: str | None = None) -> dict:
    """What the same model returns if the business does what WE think.

    An off-frontier position raises the obvious next question -- so what is it
    worth? -- and this is where a price legitimately re-enters, but strictly as
    the arithmetic CONSEQUENCE of a stated disagreement rather than as a
    free-standing forecast:

        value_under_our_view = implied_price(ctx, drivers with our value)

    Same kernel, same WACC, same spot-reproducing machinery; only the one driver
    we disagree about changes. The output is a conditional and must be published
    as one: "if AMD compounds at 20% rather than the 33.9% the price needs, the
    same model that reproduces today's price returns $X."

    That is the only construction under which a number like $X is honest here.
    It is not a target, not a forecast, and not probability-weighted -- it is a
    consequence the reader can see, evaluate and reject, and if they reject the
    20% they can watch the number move.

    An `on_frontier` position has no such number BY CONSTRUCTION, because it
    does not disagree with the price. The absence is informative: today every
    run produces a price whether or not it has anything to disagree about.

    Never raises.
    """
    owns = False
    try:
        if conn is None:
            conn = get_engine().connect()
            owns = True
        from ...evals.assumption_formation import build_pit_kernel
        from .expectations_inversion import (implied_price, kernel_id,
                                             _implied_5y_cagr, required_path)
        from datetime import datetime, timezone

        anchor = anchor_date or datetime.now(timezone.utc).strftime("%Y-%m-%d")
        k = build_pit_kernel(symbol.upper(), conn, anchor, region=region,
                             apply_fix=True)
        if not k or k.get("ctx") is None:
            return {"ok": False, "symbol": symbol.upper(),
                    "reason": "no_kernel_at_anchor"}
        ctx = k["ctx"]
        market = dict(k.get("market_drivers") or {})
        if driver not in market:
            return {"ok": False, "symbol": symbol.upper(),
                    "reason": f"driver_not_solved:{driver}"}

        ours = dict(market)
        ours[driver] = float(our_value)

        spot = k.get("spot")
        implied_at_market = implied_price(market, ctx)
        value = implied_price(ours, ctx)

        return {
            "ok": True,
            "symbol": symbol.upper(),
            "kernel_id": kernel_id(k.get("sector")),
            "spot": spot,
            # Sanity: the market vector should reprice to roughly spot. If it
            # does not, the conditional below is being computed off a kernel
            # that no longer reproduces the price, and the number is not
            # interpretable -- so it is reported rather than hidden.
            "market_vector_reprices_to": round(implied_at_market, 2),
            "driver": driver,
            "market_value_of_driver": market.get(driver),
            "our_value_of_driver": float(our_value),
            "value_under_our_view": round(value, 2),
            "market_implied_5y_cagr": _implied_5y_cagr(market, ctx),
            "our_implied_5y_cagr": _implied_5y_cagr(ours, ctx),
            "required_path_under_our_view": [
                {"year": r["year"], "revenue": round(r["revenue"], 2),
                 "revenue_growth": round(r["revenue_growth"], 6),
                 "ebitda_margin": round(r["ebitda_margin"], 6)}
                for r in required_path(ours, ctx)
            ],
            "basis": "same kernel and WACC; only the disputed driver differs",
            "is_conditional_not_a_target": True,
        }
    except Exception as e:
        log.warning("disagreement_price(%s) failed: %s", symbol, e)
        return {"ok": False, "symbol": symbol.upper(), "error": str(e)}
    finally:
        if owns and conn is not None:
            try:
                conn.close()
            except Exception:
                pass


def _g0_for_cagr(target_cagr: float, market: dict, ctx: Any,
                 *, steps: int = 60) -> float | None:
    """The year-one growth that produces `target_cagr` over five years, holding
    the fade rate and terminal growth the PRICE implies.

    `disagreement_price` takes a solved driver (g0, lam, mstar, T), but an
    analyst authors a five-year CAGR, which is a function of g0 AND lam. Some
    choice has to be made about which of the two moves, and this states it:
    only the LEVEL moves, the fade shape stays as the price has it.

    That choice is a real assumption and must be published with the number --
    it is one point on the same substitution curve the rest of this module
    exists to expose, not a unique answer.

    Bisection rather than Newton: `_implied_5y_cagr` is monotone in g0 with lam
    and g_term fixed, so bisection cannot diverge, and 60 halvings of [-0.9, 3.0]
    lands well inside float noise.
    """
    from .expectations_inversion import _implied_5y_cagr
    try:
        lo, hi = -0.9, 3.0
        probe = dict(market)

        def cagr_at(g0: float) -> float:
            probe["g0"] = g0
            return _implied_5y_cagr(probe, ctx)

        if not (cagr_at(lo) <= target_cagr <= cagr_at(hi)):
            return None          # outside what this kernel can express
        for _ in range(steps):
            mid = 0.5 * (lo + hi)
            if cagr_at(mid) < target_cagr:
                lo = mid
            else:
                hi = mid
        return 0.5 * (lo + hi)
    except Exception as e:
        log.debug("_g0_for_cagr failed: %s", e)
        return None


def disagreement_price_for_cagr(symbol: str, our_cagr: float, *,
                                region: str = "us", conn: Any = None,
                                anchor_date: str | None = None) -> dict:
    """`disagreement_price` addressed by five-year CAGR instead of by driver.

    See `_g0_for_cagr` for the assumption this makes, which is echoed back in
    `holding_fixed` so it travels with the number rather than living only here.

    Never raises.
    """
    try:
        from ...evals.assumption_formation import build_pit_kernel
        from datetime import datetime, timezone
        owns = False
        if conn is None:
            conn = get_engine().connect()
            owns = True
        try:
            anchor = anchor_date or datetime.now(timezone.utc).strftime("%Y-%m-%d")
            k = build_pit_kernel(symbol.upper(), conn, anchor, region=region,
                                 apply_fix=True)
            if not k or k.get("ctx") is None:
                return {"ok": False, "symbol": symbol.upper(),
                        "reason": "no_kernel_at_anchor"}
            market = dict(k.get("market_drivers") or {})
            if "g0" not in market:
                return {"ok": False, "symbol": symbol.upper(),
                        "reason": "driver_not_solved:g0"}
            g0 = _g0_for_cagr(float(our_cagr), market, k["ctx"])
            if g0 is None:
                return {"ok": False, "symbol": symbol.upper(),
                        "reason": "cagr_not_reachable_in_kernel"}
        finally:
            if owns:
                try:
                    conn.close()
                except Exception:
                    pass
        out = disagreement_price(symbol, "g0", g0, region=region,
                                 anchor_date=anchor_date)
        if out.get("ok"):
            out["addressed_by"] = "five_year_cagr"
            out["our_five_year_cagr"] = float(our_cagr)
            out["holding_fixed"] = ("fade rate and terminal growth as the price "
                                    "implies them; only the level moves")
        return out
    except Exception as e:
        log.debug("disagreement_price_for_cagr(%s) failed: %s", symbol, e)
        return {"ok": False, "symbol": symbol.upper(), "reason": str(e)}

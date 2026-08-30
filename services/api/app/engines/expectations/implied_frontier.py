# app/engines/expectations/implied_frontier.py
"""The SET of (growth, margin) pairs consistent with the market price.

WHY THIS EXISTS. The reverse-DCF is under-determined: many (g0, lam, mstar, T)
vectors reproduce one spot price. The solve breaks the tie by minimising weighted
distance from a prior — and the weights are two standard deviations,
`sigma["mstar"]=0.05` against `sigma["g0"]~0.06+`, which encode no economics at
all. Premium therefore flows to whichever driver happens to have the looser prior.

MEASURED 2026-07-31 (n=86, prod): `capped_at_bound` was False for 20 of 20 names
checked, so no channel is saturated — the split really is decided by relative
prior tightness. AVGO came back with revenue compounding 46%/yr while its margin
was dragged DOWN (37.6% -> 34.4%) toward a backward-looking anchor, for a company
whose margins are expanding. Against sell-side consensus the tail over-attributes
by a median +14.5pp; the 20 names implying >20% growth are the whole problem, while
41 of 86 sit within 5pp and are fine.

Publishing "the market implies 36.4% revenue growth" states one arbitrary tie-break
AS A FACT. The price is equally consistent with moderate growth and expanding
margins, and the model has no basis for preferring either. This module reports the
frontier instead of the point.

WHAT IT DELIBERATELY DOES NOT DO — anchor on consensus. Setting the margin prior
from sell-side estimates is the cheap fix, and for this engine it is the wrong one:
the value proposition is independence from the street, there is a live metric for it
(rho 0.49, 30% direction disagreement), and a consensus-derived prior would degrade
that BY CONSTRUCTION — manufacturing agreement and then reporting it as a finding.
The frontier is derived from the deterministic kernel and the price alone, so it
imports nothing and stays non-circular with respect to the LLM arms measured against it.

Zero LLM. Never raises; returns None when the name is not invertible.
"""
from __future__ import annotations

import logging
import os

log = logging.getLogger(__name__)

# Grid of terminal margins to solve growth against, expressed as ABSOLUTE
# percentage-point offsets from the company's current margin. Anchored on the
# company rather than on a fixed 0..60% ladder so the frontier spans the range
# that is actually plausible for it — a fixed ladder would ask what growth SHOP
# needs at a 50% terminal margin, which is not a question about SHOP.
_MARGIN_OFFSETS_PP = tuple(
    float(x) for x in os.getenv(
        "XE_FRONTIER_MARGIN_OFFSETS_PP", "-5,0,5,10,15,20").split(",")
)
_MSTAR_LO, _MSTAR_HI = 0.02, 0.60
_MAX_BISECT = 48
# Minimum grid points before this is a FRONTIER rather than a point with extra
# words. MEASURED 2026-08-02 on ru:v2 (n=122, prod, fixes A+B live): 7 names came
# back with a SINGLE solved point and a span of 0.00pp — NVDA among them, whose
# 61.7% margin sits above `_MSTAR_HI`, so every offset at or above 0pp was clipped
# and only −5pp survived. `_describe` then rendered "consistent with 21.1%–21.1%
# depending on the terminal margin assumed", which reads as a range and is not
# one. That is the exact failure the module's own docstring disclaims ("never a
# partially-filled frontier presented as complete"), so it returns None instead.
# Cost of the guard, stated: frontier coverage 87 → 74 of 122.
_MIN_POINTS = int(os.getenv("XE_FRONTIER_MIN_POINTS", "3"))
# NO hardcoded CAGR search range. The first version used a fixed [-0.30, 0.80] on
# the reasoning that the compound rate spans wider than the g0 driver bound — and
# it returned None for 18 of 18 names, because both endpoints lie OUTSIDE what the
# g0 bounds can produce, so the bracket was empty before any solve ran. The
# reachable interval is a property of the kernel, so it is computed per name.
_BRACKET_EPS = 1e-4


def _solve_cagr_for_margin(ctx, spot: float, base_drivers: dict,
                           terminal_margin: float) -> float | None:
    """The 5y revenue CAGR that reprices to `spot` at a FIXED terminal margin.

    Mirrors assumption_formation.reprice_cagr in reverse: that maps
    (cagr, margin) -> price; this inverts price -> cagr at fixed margin. Bisection
    is valid because price is monotone increasing in growth at fixed margin.

    Returns None rather than a clamped endpoint when spot lies outside the
    reachable range. An endpoint would look like a solved answer and quietly
    become "the market implies 80% growth" — the same class of error this module
    exists to remove.
    """
    from . import expectations_inversion as xinv

    def price_at_cagr(target_cagr: float) -> float | None:
        # inner bisection on g0 to hit the target compound rate, holding the
        # fade shape fixed — the same construction the point solve uses.
        lo, hi = xinv._BOUNDS["g0"]
        d = dict(base_drivers)
        d["mstar"] = terminal_margin

        def cagr_at(g0: float) -> float:
            dd = dict(d); dd["g0"] = g0
            return xinv._implied_5y_cagr(dd, ctx)

        if target_cagr <= cagr_at(lo) or target_cagr >= cagr_at(hi):
            return None
        for _ in range(_MAX_BISECT):
            mid = (lo + hi) / 2.0
            if cagr_at(mid) < target_cagr:
                lo = mid
            else:
                hi = mid
            if hi - lo < 1e-7:
                break
        d["g0"] = (lo + hi) / 2.0
        return xinv.implied_price(d, ctx)

    # The reachable CAGR interval at this margin, read off the g0 bounds rather
    # than assumed. Anything outside it is unsolvable by construction.
    g0_lo, g0_hi = xinv._BOUNDS["g0"]
    d0 = dict(base_drivers); d0["mstar"] = terminal_margin

    def _cagr_at_g0(g0: float) -> float:
        dd = dict(d0); dd["g0"] = g0
        return xinv._implied_5y_cagr(dd, ctx)

    try:
        c_lo, c_hi = _cagr_at_g0(g0_lo), _cagr_at_g0(g0_hi)
    except Exception:
        return None
    if not (c_hi > c_lo):
        return None
    lo, hi = c_lo + _BRACKET_EPS, c_hi - _BRACKET_EPS
    if hi <= lo:
        return None
    p_lo, p_hi = price_at_cagr(lo), price_at_cagr(hi)
    if p_lo is None or p_hi is None:
        return None
    if not (p_lo <= spot <= p_hi):
        return None                      # spot unreachable at this margin
    for _ in range(_MAX_BISECT):
        mid = (lo + hi) / 2.0
        pm = price_at_cagr(mid)
        if pm is None:
            return None
        if pm < spot:
            lo = mid
        else:
            hi = mid
        if hi - lo < 1e-6:
            break
    return (lo + hi) / 2.0



def margin_offsets_for(margin_now: float) -> list[float]:
    """The margin grid to scan around today's margin, in percentage points.

    `_MARGIN_OFFSETS_PP` runs UPWARD (-5, 0, +5 ... +20) against `_MSTAR_HI`, so a
    business already near the ceiling has every upward offset clipped and the
    frontier comes back empty -- measured on NVDA (56.2% against a 60% cap): two
    usable points against `_MIN_POINTS` of 3, hence no frontier, no scenarios and
    no falsifiers, for exactly the names where "can margin go higher" is the live
    question. A clipped offset is reflected below today's margin, which asks what
    is actually live for a high-margin name: what must growth do if margin FALLS.

    Reflection fires ONLY when the bare grid is starved. Reflecting whenever
    anything clips quietly widened frontiers that were already fine -- AVGO's
    published range went 27.3-35.4% to 27.3-46.0% off its single clipped +20pp
    offset, with five points surviving and nothing needing rescue. Widening a
    range nobody asked to widen changes the claim the product makes, and moves
    every card_id with it.

    Extracted so it can be TESTED rather than reimplemented by a test: the first
    guard for this reproduced the selection inline, so mutating the module left
    it green.
    """
    offsets = list(_MARGIN_OFFSETS_PP)
    in_bounds = [o for o in offsets
                 if _MSTAR_LO <= margin_now + o / 100.0 <= _MSTAR_HI]
    if len(in_bounds) >= _MIN_POINTS:
        return sorted(offsets)
    reflected = []
    for off in offsets:
        if not (_MSTAR_LO <= margin_now + off / 100.0 <= _MSTAR_HI):
            mirror = -off
            if (_MSTAR_LO <= margin_now + mirror / 100.0 <= _MSTAR_HI
                    and all(abs(mirror - o) > 0.05 for o in offsets)):
                reflected.append(mirror)
    return sorted(set(offsets + reflected)) if reflected else sorted(offsets)


def implied_frontier(kernel: dict, *, point_cagr: float | None = None) -> dict | None:
    """(growth, margin) pairs consistent with `kernel["spot"]`.

    `kernel` is the build_pit_kernel shape: {ctx, spot, market_drivers,
    margin_start, ...}. Returns None unless at least `_MIN_POINTS` of the grid
    solve — never a partially-filled frontier presented as complete.
    """
    try:
        ctx = kernel.get("ctx")
        spot = kernel.get("spot")
        base = dict(kernel.get("market_drivers") or {})
        margin_now = kernel.get("margin_start")
        if ctx is None or not spot or not base or margin_now is None:
            return None
        margin_now = float(margin_now)

        # The grid runs from a fixed offset band around today's margin, but the
        # point solution is free to land outside it — AAPL solves to a terminal
        # margin of 29.5% against a 34.8% start, below the -5pp floor, so its
        # 15.2% CAGR sat just above the frontier's 14.9% maximum. Publishing a
        # point that is not on its own curve is the one incoherence this module
        # exists to prevent, so the solved margin is always a grid point.
        offsets = margin_offsets_for(margin_now)

        try:
            m_point = float(base.get("mstar"))
            off_point = round((m_point - margin_now) * 100.0, 4)
            if all(abs(off_point - o) > 0.05 for o in offsets):
                offsets.append(off_point)
                offsets.sort()
        except (TypeError, ValueError):
            pass

        points = []
        for off in offsets:
            m = margin_now + off / 100.0
            if not (_MSTAR_LO <= m <= _MSTAR_HI):
                continue
            g = _solve_cagr_for_margin(ctx, float(spot), base, m)
            if g is None:
                continue
            points.append({"terminal_margin": round(m, 4),
                           "margin_delta_pp": round(off, 1),
                           "implied_5y_cagr": round(g, 4)})
        if len(points) < _MIN_POINTS:
            return None

        flat = next((p for p in points if abs(p["margin_delta_pp"]) < 1e-9), None)
        return {
            "ok": True,
            "margin_start": round(margin_now, 4),
            "spot": float(spot),
            "points": points,
            # The headline the point solve would have published, kept alongside so
            # the frontier can be read as a widening of it rather than a
            # replacement nobody can reconcile.
            "point_solution_cagr": point_cagr,
            "at_flat_margin_cagr": (flat or {}).get("implied_5y_cagr"),
            # The point solution is a member of this family by construction —
            # it reproduces the same spot — so it belongs in the range even
            # when the grid's own solve lands a fraction of a point away from
            # it. Without this the published range could exclude the very
            # figure it is presented as containing.
            "cagr_range": [
                min([p["implied_5y_cagr"] for p in points]
                    + ([point_cagr] if isinstance(point_cagr, (int, float)) else [])),
                max([p["implied_5y_cagr"] for p in points]
                    + ([point_cagr] if isinstance(point_cagr, (int, float)) else [])),
            ],
            "interpretation": _describe(points, flat),
        }
    except Exception as e:
        log.warning("implied_frontier failed: %s", e)
        return None


def _describe(points: list[dict], flat: dict | None) -> str:
    """One sentence a reader can act on.

    Deliberately states the TRADE-OFF rather than a single number: the whole point
    is that "the market implies X% growth" is not a fact the model knows.
    """
    lo = min(points, key=lambda p: p["implied_5y_cagr"])
    hi = max(points, key=lambda p: p["implied_5y_cagr"])
    if flat is not None:
        return (f"To justify today's price the market needs "
                f"{flat['implied_5y_cagr']:.1%} 5y revenue CAGR at today's margin, "
                f"or {lo['implied_5y_cagr']:.1%} if margin reaches "
                f"{lo['terminal_margin']:.1%} ({lo['margin_delta_pp']:+.0f}pp). "
                f"Growth and margin are substitutes here; the price alone does not "
                f"say which the market expects.")
    return (f"Price is consistent with {lo['implied_5y_cagr']:.1%}-"
            f"{hi['implied_5y_cagr']:.1%} 5y revenue CAGR depending on the terminal "
            f"margin assumed ({lo['terminal_margin']:.1%}-{hi['terminal_margin']:.1%}).")


def frontier_for_symbol(symbol: str, conn, anchor: str, region: str = "us") -> dict | None:
    """Convenience: build the PIT kernel and return its frontier. Never raises."""
    try:
        from ...evals.assumption_formation import build_pit_kernel
        k = build_pit_kernel(symbol, conn, anchor, region=region, apply_fix=True)
        if not k:
            return None
        return implied_frontier(k, point_cagr=k.get("implied_5y_cagr"))
    except Exception as e:
        log.warning("frontier_for_symbol(%s) failed: %s", symbol, e)
        return None

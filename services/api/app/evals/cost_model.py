# app/evals/cost_model.py
"""Transaction costs (F9) — per instrument, on actual weight change, at a stated AUM.

WHAT WAS WRONG. `COST_BPS = 10.0` was used identically across all 22 pods: a mid-cap single-stock
long/short book, country ETFs, futures, credit ETFs, and G10 FX. Real one-way costs span roughly
1-2bps (G10 FX, ES futures) to 30-80bps (mid-cap shorts, thin single-country ETFs) — a ~40x range
collapsed to one constant.

Worse, in the equity leg turnover was a NAME-SET DELTA:

    fl_ = len(cur_long - prev_long) / len(cur_long)

which charges the ENTRY of new names, never the EXIT of dropped ones, ignores weight drift within
retained names, and ignores that both legs rebalance. `turnover_from_weights` replaces it with
Σ|Δw|, the quantity you actually trade.

And the square-root market-impact model that would make a figure AUM-specific already existed — in
`qv_capacity._capacity`, used only in a standalone capacity study, never in the sealed series. So
every published Sharpe was implicitly "at zero AUM". `impact_bps` brings it into the series so a
number carries the size it is true at, which is how the desks quote everything.

STATUS: the per-instrument levels are CALIBRATED ASSUMPTIONS, not measurements — we have no
execution record. They are set from published cross-sections and are deliberately conservative for
the classes where our books are thinnest. Report as "net of modelled cost at $X AUM".
"""
from __future__ import annotations

import logging
import math
import os

log = logging.getLogger(__name__)

# One-way cost in bps of traded notional, by instrument class. Spread + commission + slippage,
# EXCLUDING market impact (which scales with AUM and is added separately by `impact_bps`).
CLASS_BPS: dict[str, float] = {
    "fx_g10": 1.5,             # deep, tight; the cheapest thing we trade
    "futures_liquid": 2.0,     # ES/NQ/CL/GC and the liquid rates complex
    "etf_broad": 3.0,          # SPY/IEF/LQD-class
    "etf_sector": 5.0,         # US sector SPDRs
    "etf_country": 12.0,       # single-country — wider, and wider still in stress
    "etf_vol": 15.0,           # VIXM/VXZ — structurally wide
    "equity_large": 5.0,
    "equity_mid": 15.0,        # where the equity book actually lives
    "equity_small": 40.0,
    "default": 15.0,           # unknown -> the mid-cap assumption, not the cheap one
}

# Which class each pod trades. A pod missing here pays `default`, which is deliberately not cheap.
POD_CLASS: dict[str, str] = {
    "qv_factor": "equity_mid",
    "qv_factor_v2": "equity_mid",
    "qv_active_lo": "equity_mid",
    "macro_rotation": "etf_sector",
    "country_rotation": "etf_country",
    "carry_curve": "etf_broad",
    "credit_carry": "etf_broad",
    "long_vol_tail_mt": "etf_vol",
    "futures_trend": "futures_liquid",
    "trend_tsmom": "etf_broad",
    "cot_positioning": "futures_liquid",
    "fx_carry": "fx_g10",
    "merger_arb": "equity_mid",
}

# Square-root impact: bps = IMPACT_COEF * sqrt(traded_notional / ADV) * 1e4, capped. Same functional
# form and coefficient as qv_capacity._capacity, so the sealed series and the capacity study agree.
IMPACT_COEF = float(os.getenv("EVAL_IMPACT_COEF", "0.1"))
IMPACT_CAP_BPS = float(os.getenv("EVAL_IMPACT_CAP_BPS", "1500"))
DEFAULT_AUM = float(os.getenv("EVAL_AUM", "50000000"))     # $50M — state it, never imply zero


def cost_bps_for(book_type: str) -> float:
    """One-way cost in bps for a pod's instrument class, impact excluded."""
    return CLASS_BPS.get(POD_CLASS.get(book_type, "default"), CLASS_BPS["default"])


def turnover_from_weights(prev: dict | None, cur: dict) -> float:
    """Σ|Δw| — one-way traded notional as a fraction of gross, over the UNION of both books.

    The name-set delta it replaces missed three things at once: names dropped entirely (an exit is a
    trade), weight drift within retained names, and the short leg rebalancing alongside the long."""
    if not cur:
        return 0.0
    if not prev:
        return sum(abs(float(w)) for w in cur.values())
    keys = set(prev) | set(cur)
    return sum(abs(float(cur.get(k, 0.0)) - float(prev.get(k, 0.0))) for k in keys)


def impact_bps(weight: float, adv: float | None, aum: float = DEFAULT_AUM,
               *, coef: float = IMPACT_COEF) -> float:
    """Square-root market impact in bps for trading `weight` of `aum` against `adv` dollar volume.

    Unknown ADV returns the cap rather than zero: an instrument we cannot size is one we should
    assume is expensive, and returning zero would make illiquidity free."""
    if not adv or adv <= 0:
        return IMPACT_CAP_BPS
    notional = abs(float(weight)) * float(aum)
    return min(IMPACT_CAP_BPS, coef * math.sqrt(notional / float(adv)) * 1e4)


def rebalance_cost(prev: dict | None, cur: dict, book_type: str,
                   adv: dict | None = None, aum: float = DEFAULT_AUM) -> float:
    """Total one-way rebalance cost as a return drag (a POSITIVE number to subtract).

    Spread/commission on Σ|Δw| at the pod's instrument rate, plus per-name square-root impact when
    ADV is supplied. Never raises."""
    try:
        turn = turnover_from_weights(prev, cur)
        drag = turn * cost_bps_for(book_type) / 1e4
        if adv:
            keys = set(cur) | set(prev or {})
            for k in keys:
                dw = abs(float(cur.get(k, 0.0)) - float((prev or {}).get(k, 0.0)))
                if dw > 0:
                    drag += dw * impact_bps(dw, adv.get(k), aum) / 1e4
        return drag
    except Exception as e:  # noqa: BLE001
        log.warning("rebalance_cost(%s) failed: %s", book_type, e)
        return 0.0


def provenance(book_type: str, aum: float = DEFAULT_AUM) -> dict:
    """Travels with any figure this module touches — a cost figure without its AUM is not a figure."""
    return {
        "instrument_class": POD_CLASS.get(book_type, "default"),
        "one_way_bps": cost_bps_for(book_type),
        "turnover_measure": "sum|dw| over the union of both books",
        "impact_model": f"sqrt, coef {IMPACT_COEF}, capped {IMPACT_CAP_BPS}bps",
        "aum": aum,
        "kind": "CALIBRATED ASSUMPTION — no execution record exists",
        "report_as": f"net of modelled cost at ${aum:,.0f} AUM",
    }

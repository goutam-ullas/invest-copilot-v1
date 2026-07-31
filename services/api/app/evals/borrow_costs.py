# app/evals/borrow_costs.py
"""Short-side borrow cost for L/S books (F4) — a STATED ASSUMPTION, not a measurement.

WHY THE BOOK NEEDS THIS. `COST_BPS` was the entire friction model across all 22 pods: no stock-loan
fee, no hard-to-borrow screen, no short-availability constraint anywhere. The QV short leg is by
construction the bottom tercile on quality AND value within each sector — the low-quality, expensive,
often-distressed population, which is exactly where borrow is expensive and intermittent. `ftd_pod`
already said this in prose ("in the hard-to-borrow / meme tail you often CAN'T actually short ... if
the whole edge is the untradable short leg, it is a MIRAGE") but the check was built for one pod and
never reached the leg that carries the book.

WHY THIS IS AN ASSUMPTION AND NOT A MEASUREMENT — read this before quoting any number from here.
The plan was to derive tiers from `finra_short_interest`, which is ingested. It holds **exactly one
settlement date (2026-06-15)** across 22,180 symbols. There is no history. Applying a 2026 snapshot
to a 2008 anchor would be both a look-ahead and simply wrong, since short interest turns over
completely across eighteen years. **No PIT borrow-cost measurement is possible from data in hand.**
Closing that gap needs a dated borrow feed (ORTEX/IHS Markit, ~$350-950/yr and up) — see the
data-requirements matrix.

So this module does the honest second-best: a STRUCTURAL tier model on characteristics that ARE
observable point-in-time (price, market cap), with the levels set from the published cross-section of
borrow fees rather than fitted to our own returns, and a mandatory SENSITIVITY SWEEP so no result
ever rests on one assumed level. The literature this leans on — D'Avolio (2002), "The market for
borrowing stock" — establishes the shape that matters here: the large majority of names are general
collateral at a few tens of bps, and the expensive tail is concentrated in small, low-priced,
high-volatility stocks. The SHAPE is well established; the LEVELS are ours and are assumptions.

Report any figure produced here as "net of assumed borrow at tier X", never as "net of borrow".

    from .borrow_costs import annual_borrow_bps, is_hard_to_borrow, SWEEP
"""
from __future__ import annotations

import logging
import os

log = logging.getLogger(__name__)

# Tier thresholds are PIT-observable (price and market cap at the anchor).
# Levels are ASSUMPTIONS, in annual bps of short notional.
GC_BPS = float(os.getenv("BORROW_GC_BPS", "30"))          # general collateral: large, liquid, high-priced
MID_BPS = float(os.getenv("BORROW_MID_BPS", "100"))       # ordinary mid-cap
HARD_BPS = float(os.getenv("BORROW_HARD_BPS", "300"))     # small-cap / low-priced
SPECIAL_BPS = float(os.getenv("BORROW_SPECIAL_BPS", "1000"))   # micro / distressed — often unborrowable

# Above this, assume the name cannot be shorted at all rather than pretending a price clears it.
# Excluding is the conservative direction: it REMOVES short-leg names, so if the book's edge lived in
# the unborrowable tail, the exclusion is what exposes it.
HTB_MKTCAP = float(os.getenv("BORROW_HTB_MKTCAP", "300000000"))    # < $300M
HTB_PRICE = float(os.getenv("BORROW_HTB_PRICE", "5.0"))            # < $5

# Every headline must be swept, not quoted at one level. 0.0 reproduces the pre-F4 figures.
SWEEP = (0.0, 0.5, 1.0, 2.0)


def annual_borrow_bps(price, mktcap, *, multiplier: float = 1.0) -> float:
    """Assumed annual borrow fee in bps of short notional, from PIT-observable characteristics.

    Missing inputs resolve to the EXPENSIVE tier, not the cheap one: an unknown name is more likely
    to be an obscure one, and guessing cheap would flatter the book."""
    if price is None or mktcap is None:
        return SPECIAL_BPS * multiplier
    try:
        p, mc = float(price), float(mktcap)
    except (TypeError, ValueError):
        return SPECIAL_BPS * multiplier
    if mc >= 5e9 and p >= 10.0:
        b = GC_BPS
    elif mc >= 1e9:
        b = MID_BPS
    elif mc >= HTB_MKTCAP:
        b = HARD_BPS
    else:
        b = SPECIAL_BPS
    return b * multiplier


def is_hard_to_borrow(price, mktcap) -> bool:
    """Can this name realistically be borrowed at all? Unknown -> assume NOT borrowable.

    This is the `ftd_pod` question applied to the equity leg: if the book's edge is concentrated in
    names you cannot actually short, the edge is a mirage regardless of what fee you assume."""
    if price is None or mktcap is None:
        return True
    try:
        return float(mktcap) < HTB_MKTCAP or float(price) < HTB_PRICE
    except (TypeError, ValueError):
        return True


def monthly_short_drag(short_weights: dict, chars: dict, *, multiplier: float = 1.0) -> float:
    """Monthly borrow drag (a POSITIVE number to subtract) for one month's short book.

    `short_weights` = {ticker: weight}, weights positive-magnitude on the short side.
    `chars` = {ticker: (price, mktcap)}. Never raises."""
    if not short_weights or multiplier <= 0:
        return 0.0
    tot = 0.0
    for t, w in short_weights.items():
        p, mc = (chars.get(t) or (None, None))
        tot += abs(w) * annual_borrow_bps(p, mc, multiplier=multiplier) / 10000.0 / 12.0
    return tot


def provenance() -> dict:
    """Travels with any figure this module touches, so an assumption is never read as a measurement."""
    return {
        "kind": "ASSUMPTION — not measured",
        "why": ("finra_short_interest holds a single settlement date (2026-06-15); no PIT borrow "
                "history exists in data in hand, so tiers are structural, not observed"),
        "tiers_bps": {"general_collateral": GC_BPS, "mid": MID_BPS, "hard": HARD_BPS,
                      "special": SPECIAL_BPS},
        "htb_exclusion": {"min_mktcap": HTB_MKTCAP, "min_price": HTB_PRICE},
        "shape_source": "D'Avolio (2002), The market for borrowing stock — shape, not levels",
        "sweep": list(SWEEP),
        "report_as": "net of ASSUMED borrow at tier X, never 'net of borrow'",
    }

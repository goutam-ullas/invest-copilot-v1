# app/evals/realized.py
"""The one place that decides whether a REALIZED forward return may be modified. (F2)

WHY THIS MODULE EXISTS. Three independent code paths — `qv_pod.rebuild_series`,
`qv_pod.rebuild_series_v2`, `qv_capacity._ls`, and `pod_orthogonality._realized_at_horizon` —
each carried their own copy of a p2/p98 clip applied to the realized forward-return
cross-section before the L/S spread was formed. That clip is a LOOK-AHEAD: the percentiles
of the forward-return distribution are not knowable at trade time, so no book could have
been constructed that earned the clipped return. Its dominant effect is to cut variance,
which raises Sharpe mechanically.

The damage was not limited to the headline. `pod_orthogonality` is the POD ADMISSION GATE,
so pods were compared to one another on clipped outcomes — systematically under-crediting a
pod whose edge lives in the tail relative to one whose edge is a smooth middle-of-distribution
tilt. That is a DIRECTIONAL distortion of which pods hold seats in the book, not just a
level shift in a reported number.

THE DISTINCTION THAT MATTERS:
  * winsorizing the SCORE cross-section is legitimate and stays — it is a capacity/
    concentration control, implementable at trade time, and `book_construction` does it
    deliberately (see BOOK_SCORE_WINSOR).
  * winsorizing the OUTCOME is not implementable and is removed here.

If tail returns genuinely destabilise an estimate, the correct controls are PIT-estimable:
trailing-vol-scaled sizing and the per-name cap that `book_construction` already applies.

The flag exists ONLY to make the re-quote a clean A/B (run the same code with
EVAL_WINSOR_REALIZED=1 to reproduce the pre-remediation numbers). It defaults OFF and the
default is the honest path — it is not a knob to be turned back on for a nicer figure.

    EVAL_WINSOR_REALIZED=1 python -m app.evals.qv_pod rebuild    # reproduce the OLD numbers
"""
from __future__ import annotations

import os

# Default OFF: the honest path is the default path.
WINSOR_REALIZED_ENABLED = os.getenv("EVAL_WINSOR_REALIZED", "0").lower() in ("1", "true", "yes")

# The p used by every legacy site, kept so the A/B reproduces the old numbers exactly.
LEGACY_WINSOR_P = 0.02


def clip_bounds(returns, p: float = LEGACY_WINSOR_P):
    """(lo, hi) bounds to clip a realized-return cross-section to, or None to leave it alone.

    Returns None whenever outcome clipping is disabled (the default), whenever `p` is falsy,
    or whenever the cross-section is too small for the percentile to be meaningful — so
    callers can always write:

        b = clip_bounds(rets)
        if b:
            ...apply...

    and get the honest behaviour without a branch on the flag. Never raises."""
    if not WINSOR_REALIZED_ENABLED or not p or p <= 0:
        return None
    try:
        vals = sorted(float(r) for r in returns if r is not None)
    except (TypeError, ValueError):
        return None
    if len(vals) < 5:
        return None
    from .factor_confirm import _pctl
    return _pctl(vals, p), _pctl(vals, 1 - p)


def clip(value, bounds):
    """Apply `bounds` from clip_bounds to a single return. No-op when bounds is None."""
    if bounds is None or value is None:
        return value
    lo, hi = bounds
    return min(hi, max(lo, value))


def provenance() -> dict:
    """Travels with any re-quoted number so a reader can tell which convention produced it."""
    return {
        "outcome_winsorization": "on" if WINSOR_REALIZED_ENABLED else "off",
        "p": LEGACY_WINSOR_P if WINSOR_REALIZED_ENABLED else None,
        "note": ("realized-return winsorization is a look-ahead (F2); OFF is the honest "
                 "default. ON reproduces the pre-2026-07-31 published figures."),
    }

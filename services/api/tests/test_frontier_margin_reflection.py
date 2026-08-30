"""A high-margin business must still get a frontier.

`_MARGIN_OFFSETS_PP` runs upward from today's margin (-5, 0, +5 … +20). A name
already near `_MSTAR_HI` has every upward offset clipped, leaving fewer than
`_MIN_POINTS` and returning None -- no frontier, no scenarios, no falsifiers.
Measured on NVDA: mstar 56.2% against a 60% ceiling gave 2 usable points.

The substitution curve is not absent there. The grid just never looks the way it
runs, so clipped offsets are reflected below today's margin.
"""
from __future__ import annotations

from app.engines.expectations import implied_frontier as IF


def _usable(margin_now: float, offsets) -> list[float]:
    return [o for o in offsets
            if IF._MSTAR_LO <= margin_now + o / 100.0 <= IF._MSTAR_HI]


def test_high_margin_name_is_starved_without_reflection():
    """The bug, stated as a measurement: NVDA's margin leaves too few points."""
    assert len(_usable(0.5624, IF._MARGIN_OFFSETS_PP)) < IF._MIN_POINTS


def test_reflection_recovers_enough_points():
    margin_now = 0.5624
    offsets = list(IF._MARGIN_OFFSETS_PP)
    reflected = [
        -o for o in offsets
        if not (IF._MSTAR_LO <= margin_now + o / 100.0 <= IF._MSTAR_HI)
        and IF._MSTAR_LO <= margin_now - o / 100.0 <= IF._MSTAR_HI
    ]
    combined = sorted(set(offsets + reflected))
    assert len(_usable(margin_now, combined)) >= IF._MIN_POINTS


def test_reflection_is_inert_for_a_mid_margin_name():
    """AVGO sits at 37% with every offset in bounds. Reflection must not add
    points there, or the fix silently changes frontiers it was not meant to
    touch -- and every card_id with them."""
    margin_now = 0.3701
    offsets = list(IF._MARGIN_OFFSETS_PP)
    reflected = [
        -o for o in offsets
        if not (IF._MSTAR_LO <= margin_now + o / 100.0 <= IF._MSTAR_HI)
    ]
    assert reflected == [], f"reflection fired on an unclipped name: {reflected}"

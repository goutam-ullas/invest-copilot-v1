"""A high-margin business must still get a frontier -- and nothing else may move.

`_MARGIN_OFFSETS_PP` runs upward from today's margin (-5, 0, +5 … +20) against
`_MSTAR_HI` = 60%. NVDA solves near 56%, so every upward offset clips and 2 points
survive against `_MIN_POINTS` of 3: implied_frontier returns None and the symbol
gets no frontier, no scenarios, no falsifiers.

The first fix reflected every clipped offset unconditionally and widened
frontiers that were already fine -- AVGO 27.3-35.4% -> 27.3-46.0%. The test that
was supposed to catch that used the SOLVED mstar (0.3701) as today's margin
instead of the real input (0.4079), so it passed while production changed. These
tests use production's input and drive the real offset logic.
"""
from __future__ import annotations

from app.engines.expectations import implied_frontier as IF


# The module's own function. An earlier version of this file REIMPLEMENTED the
# selection here, so mutating the module left every test green -- it guarded
# nothing. Call the real thing or do not test it.
_grid = IF.margin_offsets_for


def _usable(margin_now, offsets):
    return [o for o in offsets
            if IF._MSTAR_LO <= margin_now + o / 100.0 <= IF._MSTAR_HI]


NVDA_MARGIN = 0.5624      # solved terminal margin, near the 60% ceiling
AVGO_MARGIN = 0.4079      # TODAY's margin -- what production passes


def test_nvda_is_starved_on_the_bare_grid():
    assert len(_usable(NVDA_MARGIN, IF._MARGIN_OFFSETS_PP)) < IF._MIN_POINTS


def test_reflection_rescues_the_starved_name():
    assert len(_usable(NVDA_MARGIN, _grid(NVDA_MARGIN))) >= IF._MIN_POINTS


def test_a_name_with_ONE_clipped_offset_is_untouched():
    """AVGO clips at +20pp but keeps five points. It must not gain any, or its
    published range widens and its card_id moves for no reason. This is the
    case the first version got wrong."""
    assert len(_usable(AVGO_MARGIN, IF._MARGIN_OFFSETS_PP)) >= IF._MIN_POINTS
    assert _grid(AVGO_MARGIN) == sorted(IF._MARGIN_OFFSETS_PP)


def test_reflection_never_fires_when_nothing_clips():
    assert _grid(0.30) == sorted(IF._MARGIN_OFFSETS_PP)

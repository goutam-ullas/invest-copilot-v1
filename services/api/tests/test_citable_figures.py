"""Every figure we advertise as citable must actually be accepted.

Four narratives fell back to the canonical template citing +20.0%, +25.0%,
+46.0% and +28.0% — every one a round number, none within 1pp of anything the
model had computed. The rules told the model WHERE its numbers could come from
and left it to find and combine them across a long payload; it approximated
instead.

The allowlist fixes that only if the list and the validator agree. If the
payload advertises a figure the validator then rejects, the model is being set
up to fail — so this is a property test over the whole list, not a spot check.
"""
from __future__ import annotations

import re

import pytest

from app.engines.narrative_composer import (
    _citable_figures, _citable_block, _validate_narrative, NarrativeValidationError,
)

VERDICT = {
    "target_low": 340.49, "target_base": 380.43, "target_high": 471.14,
    "expected_price": 393.0,
    "per_scenario_method_prices": {
        "base": {"dcf": 380.43, "forward_pe": 512.66,
                 "consensus_pt": 547.74, "segment_sotp": 740.68}},
    "scenario_probabilities": {"bull": 0.32, "base": 0.40, "bear": 0.28},
}
SPOT = 505.43


def _narrative(first_line: str) -> dict:
    return {
        "thesis": first_line + " Cloud growth remains the swing factor into next "
                  "year, and the capex line is what separates the readings. The "
                  "primary risk is that spending outruns realised demand.",
        "explanation_short": "Our methods disagree on this name.",
        "why_now": "Earnings land in three weeks and capex guidance moves both readings.",
        "primary_risk": "Capex outruns cloud demand and the payback period stretches.",
        "variant_perception": "Consensus underweights the capex drag on near-term free "
                              "cash flow and treats the buildout as fully funded.",
    }


def test_every_advertised_dollar_figure_is_accepted():
    """A list that promises what the validator refuses is worse than no list."""
    for label, val in _citable_figures(VERDICT, SPOT):
        for dollar in re.findall(r"\$(\d+\.\d{2})", val):
            nar = _narrative(f"Our {label} sits at ${dollar} on this name.")
            try:
                _validate_narrative(nar, VERDICT, "MSFT", current_price=SPOT, source_pool=None)
            except NarrativeValidationError as e:
                if "anchor" in str(e) or "upside" in str(e):
                    raise AssertionError(f"advertised ${dollar} ({label}) rejected: {e}")


def test_headline_eligible_percentages_are_accepted_in_the_first_line():
    from app.engines.narrative_composer import _may_headline
    for label, val in _citable_figures(VERDICT, SPOT):
        m = re.search(r"\(([-+]\d+\.\d)% vs current\)", val)
        if not m or not _may_headline(label):
            continue
        pct = m.group(1)
        nar = _narrative(f"Our {label} implies {pct}% against the current price.")
        try:
            _validate_narrative(nar, VERDICT, "MSFT", current_price=SPOT, source_pool=None)
        except NarrativeValidationError as e:
            if "anchor" in str(e) or "upside" in str(e):
                raise AssertionError(f"advertised {pct}% ({label}) rejected: {e}")


def test_bull_and_bear_are_legal_later_but_must_not_open_the_thesis():
    """The headline check is stricter than the general one on purpose — a thesis
    that opens on the bull case reads as a recommendation. Both rules are right;
    the payload has to say which figure may go where, or the prose opens on the
    wrong one. That is what the failing runs did."""
    from app.engines.narrative_composer import _may_headline
    assert not _may_headline("bull case") and not _may_headline("bear case")
    assert _may_headline("base case") and _may_headline("DCF base")

    # leading with the bull case: refused
    with pytest.raises(NarrativeValidationError):
        _validate_narrative(_narrative("Our bull case implies -6.8% against the current price."),
                            VERDICT, "MSFT", current_price=SPOT, source_pool=None)

    # same figure, after a legal opener: accepted
    nar = _narrative("Our base case implies -24.7% against the current price. "
                     "The bull case implies -6.8% on the same basis.")
    _validate_narrative(nar, VERDICT, "MSFT", current_price=SPOT, source_pool=None)


def test_a_figure_outside_tolerance_is_still_refused():
    """The guard's real job. -20.0% traces to nothing computed — which is exactly
    the shape of the four production failures."""
    nar = _narrative("Our base case implies -20.0% against the current price.")
    with pytest.raises(NarrativeValidationError):
        _validate_narrative(nar, VERDICT, "MSFT", current_price=SPOT, source_pool=None)


def test_the_block_says_the_list_is_complete_and_forbids_rounding():
    block = _citable_block(VERDICT, SPOT)
    assert "copy verbatim" in block and "do NOT round" in block
    assert "wrong by definition" in block
    # business percentages must stay exempt or the fix breaks the earlier one
    assert "not price\n  returns and are exempt" in block or "are exempt" in block
    # and it must say which figures may open the thesis
    assert "may open the thesis" in block
    assert "must NOT open the thesis" in block


def test_no_figures_yields_no_block():
    assert _citable_block({}, None) == ""


def test_the_block_actually_reaches_the_payload():
    """Building the block and never sending it is the failure this whole fix is
    supposed to prevent."""
    from app.engines.narrative_composer import _build_prompt_payload
    payload = _build_prompt_payload(VERDICT, "MSFT", SPOT, "Technology", None)
    assert "### CITABLE FIGURES" in payload
    assert "may open the thesis" in payload
    assert "$380.43" in payload

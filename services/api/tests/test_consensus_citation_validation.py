"""Regression tests for _validate_consensus_citations.

Closes the AAPL force-accept loop where the 40-char regex window misread
sibling figures in a method-breakdown parenthetical as wrong consensus
citations. See plan in ${PROJECT_ROOT}
(Phase X1) and the postmortem in this file's docstring above the tests.

Each test calls _validate_consensus_citations with a stub'd stored consensus
(via params-echoed fall-through), so they don't hit the network /
consensus_engine path. The fallback echo path is exercised by passing
sell_side_pt_mean / sell_side_pt_low / sell_side_pt_high in `params`
and omitting `symbol=` (so the fetch_consensus_signals branch is skipped).
"""
from __future__ import annotations

from app.engines.analyst_tools import _validate_consensus_citations


def _params(thesis: str, *, mean: float = 324.21, low: float = 253.0, high: float = 400.0) -> dict:
    """Build the params dict the validator reads: thesis text + echoed
    sell-side PT fields used by the fallback-stored-refs path."""
    return {
        "thesis": thesis,
        "sell_side_pt_mean": mean,
        "sell_side_pt_low": low,
        "sell_side_pt_high": high,
    }


# ── Regressions for the AAPL force-accept bug ─────────────────────────


def test_aapl_method_breakdown_parenthetical_does_not_error():
    """The exact AAPL string that drove three reconciliation retries.

    DCF $186 and Forward P/E = $231 are sibling figures in the same
    parenthetical as the (correct) sell-side PT $324.21 citation. The
    pre-fix 40-char window caught $186 within range of "sell-side" and
    flagged it as a wrong consensus citation. Negating triggers ("dcf",
    "forward p") in the gap text now drop those candidates; only the
    actual sell-side $324.21 citation remains, which passes the ±5%
    tolerance."""
    thesis = (
        "AAPL screens as modestly overvalued at $308.82 despite elite quality. "
        "Blended-method base target $225 (DCF $186, Forward P/E 27x NTM EPS = "
        "$231, sell-side PT $324.21) implies modest downside through FY2026."
    )
    errors = _validate_consensus_citations(_params(thesis))
    assert errors == [], f"expected no errors, got: {errors}"


def test_aapl_bear_print_attribution_does_not_error():
    """The variant_perception phrasing from the same AAPL run:
    "$172.24 print that sell-side appears to be discounting". The figure
    is Dawo's bear scenario print, not a sell-side target — "print" is
    in the gap, so the negating-trigger filter drops the match."""
    text = (
        "the bear catalyst set carries 25% probability and a $172.24 print "
        "that sell-side appears to be discounting"
    )
    errors = _validate_consensus_citations(_params(text, mean=324.21))
    assert errors == [], f"expected no errors, got: {errors}"


def test_blended_method_target_paired_with_sellside_does_not_error():
    """Trigger word 'blended' in the gap drops the spurious $225 match."""
    thesis = "Blended base target $225, well below sell-side consensus $324.21."
    errors = _validate_consensus_citations(_params(thesis))
    assert errors == [], f"expected no errors, got: {errors}"


# ── True positives — the validator must still catch real mis-citations ─


def test_wrong_sellside_citation_still_errors():
    """No negating triggers, value 70% off stored mean → must error."""
    thesis = "Sell-side target of $99 reflects pessimism on AI iPhone cycle."
    errors = _validate_consensus_citations(_params(thesis))
    assert len(errors) == 1
    assert "99.00" in errors[0]
    assert "sell-side" in errors[0].lower() or "consensus" in errors[0].lower()


def test_correct_sellside_citation_passes():
    """Verbatim consensus mean citation → no error."""
    thesis = "Sell-side PT $324.21 aligns with our base case."
    errors = _validate_consensus_citations(_params(thesis))
    assert errors == []


def test_consensus_mean_with_5pct_drift_passes():
    """±5% rounded prose tolerance preserved (key MSFT case lesson)."""
    thesis = "Consensus mean of $330 vs our $325 base."  # 1.8% high
    errors = _validate_consensus_citations(_params(thesis, mean=324.21))
    assert errors == [], f"expected ±5% tolerance to allow, got: {errors}"


def test_consensus_mean_outside_5pct_still_errors():
    """Above the 5% band → must error (MSFT-style 5.8% drift)."""
    thesis = "Consensus mean is $586 versus our base."
    errors = _validate_consensus_citations(_params(thesis, mean=551.75))
    assert len(errors) == 1
    assert "586" in errors[0]


# ── Per-share-ratio carve-out preserved ────────────────────────────────


def test_eps_under_20_dollar_threshold_ignored():
    """Sub-$20 figures near a consensus keyword are EPS / FCF / div per
    share — agents shouldn't be hallucinating those as price targets, and
    the validator pre-empts the false positive by skipping cited < 20."""
    thesis = "Street estimates NTM EPS at $7.20."
    errors = _validate_consensus_citations(_params(thesis))
    assert errors == []


# ── Window-narrowing sanity ────────────────────────────────────────────


def test_keyword_25_chars_away_no_longer_matches():
    """The new 20-char window means a distant pairing without an explicit
    citation verb is not flagged. This is a deliberate sensitivity drop —
    real wrong citations almost always sit adjacent to the keyword."""
    thesis = "Our base of $99 is far below where Wall Street consensus expectations sit today."
    # Distance from $99 to "consensus" exceeds 20 chars → no match.
    errors = _validate_consensus_citations(_params(thesis))
    assert errors == []

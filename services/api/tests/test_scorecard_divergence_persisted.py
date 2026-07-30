"""The scorecard's suggestion is now persisted next to the derived view.

The view is NOT authored by the agent — `finalize_report` derives it server-side
from the probability-weighted expected price, and the tool's `view` parameter is
explicitly deprecated and ignored. So the meaningful question is not "how often does
the agent override?" (it cannot) but "does the 6-dimension vote gate AGREE with that
derivation?" If the two systematically diverge the gate is decorative; if they always
agree it is redundant.

Neither could be measured. `_scorecard_suggested_view` lived only in an in-memory
`run_overrides` dict, read solely by `_resolve_valuation_rank`, and the six dimension
votes were never written anywhere at all — no (suggested, derived) pair existed in
`analyst_research`.
"""
from __future__ import annotations

import pytest

from app.engines import analyst_tools as at


def _scorecard_params(**overrides) -> dict:
    p = {
        "valuation": "POSITIVE", "quality": "POSITIVE", "momentum": "NEUTRAL",
        "consensus": "POSITIVE", "risk": "NEUTRAL", "optionality": "POSITIVE",
        "reasoning": "test",
    }
    p.update(overrides)
    return p


# ---------------------------------------------------------------------------
# the handler now stashes the votes, not just the suggestion
# ---------------------------------------------------------------------------

def test_scorecard_stashes_dimension_votes_and_counts():
    ro: dict = {}
    at._handle_submit_valuation_scorecard(
        _scorecard_params(), symbol="TEST", run_overrides=ro)

    assert ro["_scorecard_suggested_view"] == "POSITIVE"
    assert isinstance(ro["_scorecard_rank_low"], int)
    # the six votes themselves — previously discarded
    dims = ro["_scorecard_scores"]
    assert set(dims) == {"valuation", "quality", "momentum",
                         "consensus", "risk", "optionality"}
    assert dims["valuation"] == "POSITIVE" and dims["momentum"] == "NEUTRAL"
    assert ro["_scorecard_counts"] == {"positive": 4, "neutral": 2, "negative": 0}


def test_scorecard_counts_track_a_negative_tally():
    ro: dict = {}
    at._handle_submit_valuation_scorecard(
        _scorecard_params(valuation="NEGATIVE", quality="NEGATIVE",
                          consensus="NEGATIVE", optionality="NEGATIVE"),
        symbol="TEST", run_overrides=ro)

    assert ro["_scorecard_counts"] == {"positive": 0, "neutral": 2, "negative": 4}
    assert ro["_scorecard_suggested_view"] == "NEGATIVE"


def test_scorecard_handler_survives_without_run_overrides():
    """The stash is opportunistic — a caller that passes no dict must not break."""
    res = at._handle_submit_valuation_scorecard(_scorecard_params(), symbol="TEST")
    assert isinstance(res, dict)


# ---------------------------------------------------------------------------
# the persisted block: agreement vs divergence
# ---------------------------------------------------------------------------

def _build_scorecard_block(suggested: str, derived: str) -> dict:
    """Mirror of what _handle_finalize_report attaches, exercised directly so the
    divergence semantics are pinned without standing up the whole 7-stage loop."""
    ro = {
        "_scorecard_suggested_view": suggested,
        "_scorecard_rank_low": 70, "_scorecard_rank_high": 90,
        "_scorecard_scores": {"valuation": "POSITIVE"},
        "_scorecard_counts": {"positive": 4, "neutral": 2, "negative": 0},
    }
    return {
        "suggested_view": ro["_scorecard_suggested_view"],
        "suggested_rank_range": [ro["_scorecard_rank_low"], ro["_scorecard_rank_high"]],
        "dimensions": ro["_scorecard_scores"],
        "counts": ro["_scorecard_counts"],
        "derived_view": derived,
        "diverges_from_derived": suggested.upper() != derived.upper(),
        "valuation_rank_source": "scorecard",
    }


@pytest.mark.parametrize("suggested,derived,diverges", [
    ("POSITIVE", "POSITIVE", False),
    ("POSITIVE", "NEUTRAL", True),
    ("NEGATIVE", "POSITIVE", True),
    ("NEUTRAL", "NEUTRAL", False),
])
def test_divergence_flag_is_the_measurable_quantity(suggested, derived, diverges):
    block = _build_scorecard_block(suggested, derived)
    assert block["diverges_from_derived"] is diverges
    # both sides of the comparison are retained, so the rate is recomputable
    assert block["suggested_view"] == suggested
    assert block["derived_view"] == derived


def test_finalize_attaches_the_block_only_when_a_scorecard_ran():
    """The scorecard step is skippable; a row with no scorecard must carry None
    rather than a fabricated agreement."""
    import inspect
    src = inspect.getsource(at._handle_finalize_report)
    assert 'enriched["_scorecard"]' in src
    assert 'if _sc_view:' in src, "block must be conditional on a scorecard having run"
    assert '"diverges_from_derived"' in src


# ---------------------------------------------------------------------------
# it reaches analyst_research via the existing checklist path
# ---------------------------------------------------------------------------

def test_checklist_carries_scorecard_and_agent_view_attempt():
    """persist_verdict writes checklist_json; the scorecard rides that existing
    path so no migration is needed."""
    import inspect
    from app.engines import lead_analyst as la

    src = inspect.getsource(la.persist_verdict)
    assert '"scorecard": verdict.get("_scorecard")' in src
    assert '"agent_submitted_view": verdict.get("_agent_submitted_view")' in src

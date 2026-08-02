# tests/test_de_admitted_enforcement.py
"""The DE-ADMITTED use rule must be enforced by CODE, not by hand-maintained omission.

`book_registry.DE_ADMITTED_USE_RULE` states a de-admitted pod is "excluded from any combined-book
figure regardless of performance". Until 2026-08-02 that was enforced by both spec builders simply
not listing `options_flow`, with a comment. Nothing stopped it being re-added, and nothing covered
the window before it had been removed.

That window is not hypothetical. options_flow was de-admitted 2026-07-27 for LOOKAHEAD; the
multistrat books sealed at 12:43 and 17:52–17:55 that day carry ~5% of gross in options_flow-only
legs (156 symbols no admitted pod holds), while `multistrat_mvf`, sealed the next morning, is clean.
Those seals are write-once and are disclosed rather than rewritten.
"""
from __future__ import annotations

import pytest

from app.evals import combined_book as cb
from app.evals.book_registry import DE_ADMITTED

pytestmark = pytest.mark.unit


def test_de_admitted_pods_are_stripped_from_any_spec_list():
    """The enforcement point. A caller may pass anything; de-admitted pods must not survive."""
    specs = [("mv1", "qv_factor"), ("mv2", "options_flow"),
             ("mv3", "trend_tsmom"), ("mv4", "macro_rotation")]
    kept = [bt for _mv, bt in cb.drop_de_admitted(specs, who="test")]
    assert kept == ["qv_factor", "macro_rotation"], kept
    assert set(DE_ADMITTED).isdisjoint(kept)


def test_both_production_spec_builders_route_through_the_filter():
    """Not just 'they happen to omit it' — they must PASS THROUGH the enforcement.

    A hand-omission satisfies an output assertion while leaving the next editor free to re-add the
    pod. Asserting the call is what makes the rule structural.
    """
    import inspect
    for fn in (cb.default_multistrat_specs, cb.deterministic_multistrat_specs):
        src = inspect.getsource(fn)
        assert "drop_de_admitted(" in src, f"{fn.__name__} does not route through the filter"


def test_live_spec_builders_contain_no_de_admitted_pod():
    """The behavioural counterpart to the source check above."""
    for fn in (cb.default_multistrat_specs, cb.deterministic_multistrat_specs):
        bts = [bt for _mv, bt in fn()]
        bad = [b for b in bts if b in DE_ADMITTED]
        assert not bad, f"{fn.__name__} returned de-admitted pods: {bad}"


def test_contaminated_anchors_are_declared_not_silently_carried():
    """The five sealed books that predate enforcement are write-once, so they must be DISCLOSED.

    Rewriting them would break the seal, which is the one thing the ledger must never do; leaving
    them undocumented would let a ~5%-contaminated book be read as clean.
    """
    c = cb.CONTAMINATED_MULTISTRAT_ANCHORS
    assert ("multistrat_mv", "2026-07-27") in c
    assert ("multistrat_det_ec_ds", "2026-07-28") in c
    # multistrat_mvf was sealed AFTER the exclusion landed and measured clean — it must NOT be listed,
    # or the disclosure over-claims and loses meaning.
    assert not any(bt == "multistrat_mvf" for bt, _a in c), (
        "multistrat_mvf was measured clean; listing it would over-claim the contamination")

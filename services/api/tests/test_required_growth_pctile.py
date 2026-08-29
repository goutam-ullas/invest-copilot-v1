"""The required-path percentile is its own field, not a redefined valuation_rank.

Redefining was considered and rejected on four grounds, each of which one of
these tests pins:

  ORIENTATION — a high valuation_rank means ATTRACTIVE (POSITIVE bands 71-100,
    magnitude from expected upside); a high percentile means DEMANDING, because
    the price requires a path the reference class has rarely delivered. Folding
    one into the other would invert the meaning of 2,140 sealed rows under a
    column name that then reads as its own opposite.

  DIFFERENT QUANTITIES — valuation_rank blends six judged dimensions; this
    measures one thing against base rates. A company can require a p95 path and
    still be a wonderful business.

  NOT CROSS-SECTIONAL — the percentile is against each name's OWN cohort, and
    assignment is not uniform. Two names at p92 are demanding relative to
    different reference classes.

  COVERAGE — ~27 of 122 names never invert, financials by design.
"""
from __future__ import annotations

import inspect

from app.engines import lead_analyst as la


def test_a_non_inverting_name_yields_no_fields(monkeypatch):
    """Routed-out sectors get an absence, not a number."""
    class _C:
        @staticmethod
        def build_card(*a, **k):
            return {"ok": True, "invertible": False, "reason": "sector_routed"}
    import sys
    monkeypatch.setitem(sys.modules, "app.engines.expectations.expectations_card", _C)
    assert la._required_path_fields("JPM") == {}


def test_a_missing_percentile_is_ABSENT_not_zero(monkeypatch):
    """The branch that matters, and the first version of this test never reached
    it — it used JPM, which exits on `invertible` several lines earlier, so a
    mutation returning 0.0 here passed.

    0.0 would read as "the price requires the LEAST demanding path this cohort
    has ever produced", which is the confident opposite of "we cannot say"."""
    class _C:
        @staticmethod
        def build_card(*a, **k):
            return {"ok": True, "invertible": True,
                    "prior_point": {"growth_durability_pct": None},
                    "cohort_snapshot_id": "x", "kernel_id": "k"}
    import sys
    monkeypatch.setitem(sys.modules, "app.engines.expectations.expectations_card", _C)
    out = la._required_path_fields("T")
    assert out == {}, f"a null percentile must be absent, got {out}"


def test_the_percentile_never_travels_without_its_cohort_snapshot():
    """Without the snapshot the number is not comparable to any other row,
    including the same symbol next week — and someone will rank on it."""
    src = inspect.getsource(la._required_path_fields)
    assert "cohort_snapshot_id" in src
    # and it must be in the same return, not a separate optional path
    ret = src[src.index("return {"):]
    assert "required_growth_pctile" in ret and "cohort_snapshot_id" in ret


def test_it_carries_the_kernel_that_solved_the_path():
    src = inspect.getsource(la._required_path_fields)
    assert "kernel_id" in src


def test_it_is_read_from_the_deterministic_card_not_the_model():
    """The whole point is that this is measured, not authored. If it ever reads
    from the verdict or a tool result, it has become a judgement."""
    src = inspect.getsource(la._required_path_fields)
    assert "build_card" in src
    assert "verdict" not in src, "the percentile must not come from model output"


def test_the_persist_cannot_be_failed_by_a_missing_percentile():
    """~27 of 122 names do not invert. That is a normal outcome, and the
    analysis has already been paid for by the time this runs."""
    src = inspect.getsource(la._required_path_fields)
    assert "except Exception" in src
    assert "return {}" in src


def test_valuation_rank_is_not_being_redefined():
    """The orientation clash, pinned. If someone later assigns the percentile
    into valuation_rank, high-demanding would start reading as high-attractive."""
    from app.engines.analyst_tools import _RANK_BANDS
    assert _RANK_BANDS["POSITIVE"] == (71, 100)
    assert _RANK_BANDS["NEGATIVE"] == (1, 29)
    src = inspect.getsource(la)
    assert "valuation_rank=verdict.get(\"valuation_rank\")" in src, (
        "valuation_rank is still sourced from the verdict; if that changed to "
        "the percentile, the column now means its own opposite")


def test_persistence_accepts_the_new_fields():
    from app.engines.analyst_modules import persistence
    sig = inspect.signature(persistence.persist_analyst_research
                            if hasattr(persistence, "persist_analyst_research")
                            else [f for n, f in inspect.getmembers(persistence, inspect.isfunction)
                                  if "valuation_rank" in inspect.signature(f).parameters][0])
    for p in ("required_growth_pctile", "cohort_snapshot_id", "kernel_id"):
        assert p in sig.parameters, f"{p} not threaded through persistence"

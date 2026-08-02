"""build_pit_kernel must build the SAME kernel production runs.

It read `ebitda_margin_avg` directly (ignoring Phase 0 fix A) and omitted
`s2c`/`maint_pct` (so fix C could never fire). An A/B routed through it therefore
measured a DIFFERENT kernel from prod and would return a confident false null for a
flag it was structurally incapable of exercising — the most dangerous kind of test
result, because it looks like evidence of no effect.
"""
from __future__ import annotations

import inspect

from app.evals import assumption_formation as af
from app.engines.expectations import expectations_inversion as xe


def _src() -> str:
    return inspect.getsource(af.build_pit_kernel)


def test_margin_start_delegates_to_the_engine_not_a_raw_column():
    src = _src()
    assert "xe._margin_now(historical)" in src
    assert 'historical.get("ebitda_margin_avg")' not in src, (
        "reading the raw column bypasses fix A, so this helper runs a different "
        "kernel from production")


def test_the_reinvestment_fields_are_passed_so_fix_C_CAN_fire():
    src = _src()
    assert "s2c=" in src and "maint_pct=" in src, (
        "_Ctx defaults these to None; omitted, the fix-C branch is unreachable and "
        "the helper reports 'no difference' for a flag it never exercised")
    assert "invested_capital" in src, "s2c needs invested capital"


def test_ctx_exposes_the_fields_the_reinvestment_branch_reads():
    assert "s2c" in xe._Ctx.__slots__
    assert "maint_pct" in xe._Ctx.__slots__


def test_margin_now_honours_the_flag_in_both_states(monkeypatch):
    """The delegation is only worth anything if _margin_now actually switches."""
    h = {"ebitda_margin_avg": 0.20, "ebitda_margin_latest": 0.55}
    monkeypatch.setattr(xe, "XE_INVERSION_MARGIN_START_LATEST", False)
    assert xe._margin_now(h) == 0.20
    monkeypatch.setattr(xe, "XE_INVERSION_MARGIN_START_LATEST", True)
    assert xe._margin_now(h) == 0.55

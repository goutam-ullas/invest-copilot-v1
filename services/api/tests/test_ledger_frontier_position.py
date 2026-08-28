"""Two rows per run, and each stamped with where it sits against the price.

R2 in prereg-expectations-forward-ledger-v1 asks whether the authored point
beats the prior-only point. That question is unanswerable unless BOTH are
written at publication -- a year of authored rows resolves into an accuracy
number with no counterfactual attached. R3/R4 ask whether off-frontier
disagreements were right, which needs the position and the reachability
percentile stamped at the same moment: the frontier moves with spot and, far
more, with kernel configuration, so recomputing either at resolution answers a
different question.
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines import assumption_ledger as al


CTX = {"lo": 0.285, "hi": 0.366, "kernel_id": "abc123", "required_growth_pctile": 0.95}


def test_inside_the_range_is_on_frontier():
    p = al._position_in(CTX, 0.30)
    assert p["frontier_position"] == "on_frontier"
    assert p["distance_outside_pp"] == 0.0
    assert p["distance_frac_of_span"] == 0.0


def test_below_the_range_is_off_frontier_with_a_signed_distance():
    # AVGO's real shape: authored 23% against a price needing 28.5-36.6%.
    p = al._position_in(CTX, 0.23)
    assert p["frontier_position"] == "off_frontier"
    assert p["distance_outside_pp"] == pytest.approx(5.5, abs=0.01)
    # 5.5pp outside an 8.1pp range.
    assert p["distance_frac_of_span"] == pytest.approx(5.5 / 8.1, abs=0.002)


def test_above_the_range_is_also_off_frontier():
    p = al._position_in(CTX, 0.42)
    assert p["frontier_position"] == "off_frontier"
    assert p["distance_outside_pp"] == pytest.approx(5.4, abs=0.01)


def test_distance_can_exceed_one_full_span():
    """Phase 2.1 found 7 of 17 misses beyond a full span (ADBE at 8.3x). The
    figure is the CONTENT of an off-frontier claim, so it must never be clipped
    to the range width."""
    p = al._position_in(CTX, 0.05)
    assert p["distance_frac_of_span"] > 1.0


def test_the_licensing_percentile_and_kernel_ride_along():
    """A position without its kernel cannot later be told apart from a position
    that moved because the kernel moved. A NULL percentile reads as
    measured-and-nothing-there, which is worse than the column not existing."""
    p = al._position_in(CTX, 0.30)
    assert p["kernel_id"] == "abc123"
    assert p["required_growth_pctile"] == 0.95


def test_no_frontier_yields_no_position_rather_than_a_guess():
    assert al._position_in({}, 0.30) == {}
    assert al._position_in(CTX, None) == {}


@pytest.fixture
def db(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path/'t.db'}")
    run_migrations(engine=eng)
    return eng


def test_prior_only_is_its_own_scenario_row(db, monkeypatch):
    """`prior_only` must not collide with the authored scenarios on the
    (symbol, region, run_ts, scenario) unique index, and the resolver groups by
    scenario without filtering, so it scores with no further wiring."""
    monkeypatch.setattr(al, "_frontier_context", lambda *a, **k: CTX)
    monkeypatch.setattr(al, "_baseline", lambda *a, **k: {
        "latest_revenue": 1000.0, "ebitda_margin_latest": 0.2,
        "latest_period_end": "2025-12-31"})

    class _Inv:
        @staticmethod
        def invert_expectations(*a, **k):
            return {"ok": True, "invertible": True,
                    "implied": {"implied_5y_cagr": 0.359, "terminal_margin": 0.55}}

    import sys
    monkeypatch.setitem(
        sys.modules, "app.engines.expectations.expectations_inversion", _Inv)

    with db.connect() as c:
        al.record_forecast_assumptions(
            "AVGO", "2026-08-28T00:00:00+00:00",
            {"base": {"growth_cagr": 0.23, "margin_y5": 0.55}}, conn=c)
        c.commit()
        r = al.record_prior_only_baseline(
            "AVGO", "2026-08-28T00:00:00+00:00", conn=c)
        assert r["written"] == 1

        rows = dict(c.execute(text(
            "SELECT scenario, frontier_position FROM forecast_assumptions"
        )).fetchall())

    assert set(rows) == {"base", "prior_only"}
    # The authored base disagrees with the price; the price's own answer cannot.
    assert rows["base"] == "off_frontier"
    assert rows["prior_only"] == "on_frontier"

# tests/test_expectations_degenerate_target.py
"""Degenerate published target guard (the 0.35x-spot clamp artifact).

The published fair-value quantiles are winsorized into a spot-relative band
[XE_FV_FINAL_CLAMP_LO x spot, XE_FV_FINAL_CLAMP_HI x spot]. That clamp is
monotone but NOT strictly increasing: everything below the floor maps ONTO the
floor. A name whose whole fair-value distribution sits under 0.35x spot
therefore published a "price target" of exactly -65% with base == low (CAH, SYY)
or, when p90 was under the floor too, a range collapsed to a single point
(TSLA). Those are clamp constants, not valuations.

Asserts:
  - common.degenerate_target_reason names each degenerate shape and clears a
    legitimately-cheap-but-wide one;
  - run_symbol ABSTAINS on each shape instead of publishing (step 7e) and the
    compat payload carries no target_range / upside_pct / expected_price;
  - a genuinely deep-discount name with a wide distribution STILL publishes,
    including one whose p10 is clamped onto the floor;
  - the persistence-time guard nulls a degenerate target even when handed a
    hand-built compat payload that never went through run_symbol;
  - XE_DEGENERATE_TARGET_GUARD=0 reverts to the pre-fix behaviour.
"""
from __future__ import annotations

import json

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines.expectations import common
from app.engines.expectations import expectations_pipeline as P

from tests.helpers import create_analyst_research_table
from tests.test_expectations_pipeline import (  # reuse the mocked pipeline rig
    _ANALYST_RANKINGS_DDL,
    _install_mocks,
    _prior,
)


@pytest.fixture
def db_engine(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path/'degen.db'}")
    run_migrations(engine=eng)
    with eng.begin() as c:
        create_analyst_research_table(c)
        c.execute(text(_ANALYST_RANKINGS_DDL))
    return eng


_SPOT = 100.0   # so the clamp band is [35.0, 300.0]


def _aggregate_with(quantiles: dict):
    """A minimal aggregate() result that clears every non-integrity abstention
    trigger, so the ONLY thing under test is the published-quantile shape."""
    prior = _prior()

    def _agg(symbol, region, _prior_arg, seats, conn=None, horizon_days=365,
             n=None, seed=12345):
        return {
            "ok": True, "invertible": True, "symbol": symbol, "region": region,
            "sector": "Technology", "cohort_key": prior.get("cohort_key"),
            "spot": _SPOT, "wacc": 0.09,
            "posteriors": {"growth_2_5": {"notch_iqr": 0.5, "n_seats": 3}},
            "p_exceed": {"growth_y1": 0.5, "growth_2_5": 0.5},
            "fundamental_path": None,
            "fair_value": {"quantiles": dict(quantiles), "mean": quantiles.get("p50")},
            "samples": [], "n_draws": 2000, "seed": seed,
            "n_seats": 4, "n_seats_used": 4, "n_seats_abstained": 0,
            "posterior_prior": prior,
        }
    return _agg


def _run(db_engine, monkeypatch, quantiles: dict, symbol: str = "NVDA"):
    from app.engines.expectations import forecast_aggregator
    monkeypatch.setattr(P, "get_engine", lambda: db_engine)
    _install_mocks(monkeypatch)
    monkeypatch.setattr(forecast_aggregator, "aggregate", _aggregate_with(quantiles))
    # no calibration widening — the test controls the published quantiles directly
    from app.engines.expectations import interval_calibration
    monkeypatch.setattr(interval_calibration, "widen_quantiles",
                        lambda q, **k: dict(q))
    with db_engine.connect() as conn:
        return P.run_symbol(symbol, "us", conn=conn, run_llm=False)


# ── the detector ────────────────────────────────────────────────────────────

def test_detector_names_collapsed_band():
    # TSLA shape: p10 == p50 == p90 == 0.35 x spot
    q = {"p10": 35.0, "p50": 35.0, "p90": 35.0}
    assert common.degenerate_target_reason(q, _SPOT) == "collapsed_band"


def test_detector_names_base_pinned_to_low():
    # CAH / SYY shape: floor bound p10 AND p50; p90 survived above the floor
    q = {"p10": 35.0, "p50": 35.0, "p90": 207.0}
    assert common.degenerate_target_reason(q, _SPOT) == "base_pinned_to_low"


def test_detector_names_base_pinned_to_high():
    q = {"p10": 12.0, "p50": 300.0, "p90": 300.0}
    assert common.degenerate_target_reason(q, _SPOT) == "base_pinned_to_high"


def test_detector_names_median_sitting_on_the_clamp_floor():
    """upside_pct of exactly -0.6500 with a band wide on BOTH sides is still a
    clamp artifact: the median IS the floor constant.

    Unreachable straight out of the winsor (a p50 on the floor drags p10 onto it
    too → base_pinned_to_low), but reachable when a LATER transform recenters the
    median onto the bound, and on any payload that reaches persist_compat_rows
    from somewhere other than run_symbol — which is what the persistence guard is
    for."""
    q = {"p10": 20.0, "p50": 35.0, "p90": 210.0}
    assert common.degenerate_target_reason(q, _SPOT) == "median_at_clamp_floor"


def test_detector_names_median_sitting_on_the_clamp_ceiling():
    q = {"p10": 120.0, "p50": 300.0, "p90": 900.0}
    assert common.degenerate_target_reason(q, _SPOT) == "median_at_clamp_ceiling"


def test_detector_clears_a_legitimately_cheap_wide_read():
    """A real deep-discount call — p10 clamped onto the floor, but p50 sits
    meaningfully above it and p90 above spot. base > low → publishable."""
    q = {"p10": 35.0, "p50": 62.0, "p90": 140.0}
    assert common.degenerate_target_reason(q, _SPOT) is None


def test_detector_clears_a_normal_read():
    assert common.degenerate_target_reason(
        {"p10": 90.0, "p50": 120.0, "p90": 165.0}, _SPOT) is None


def test_detector_handles_junk():
    assert common.degenerate_target_reason(None, _SPOT) == "no_fair_value"
    assert common.degenerate_target_reason({}, _SPOT) == "no_fair_value"
    assert common.degenerate_target_reason({"p50": 0.0}, _SPOT) == "no_fair_value"
    assert common.degenerate_target_reason({"p50": "junk"}, _SPOT) == "no_fair_value"
    # spot unknown → the shape checks still work, the clamp-bound ones are skipped
    assert common.degenerate_target_reason({"p10": 5, "p50": 5, "p90": 9}, None) \
        == "base_pinned_to_low"
    assert common.degenerate_target_reason({"p10": 20, "p50": 35, "p90": 210}, None) is None


def test_clamp_bounds_follow_the_env():
    assert common.published_clamp_bounds(_SPOT) == (35.0, 300.0)
    assert common.published_clamp_bounds(0) is None
    assert common.published_clamp_bounds(None) is None


# ── run_symbol abstains instead of publishing ───────────────────────────────

@pytest.mark.parametrize("quantiles,expected", [
    # TSLA: the whole distribution under the floor → every quantile clamps to 35
    ({"p10": 4.0, "p25": 6.0, "p50": 8.0, "p75": 10.0, "p90": 12.0},
     "collapsed_band"),
    # CAH / SYY: p10 + p50 under the floor, p90 above it → base == low
    ({"p10": 10.0, "p25": 15.0, "p50": 20.0, "p75": 90.0, "p90": 207.0},
     "base_pinned_to_low"),
    # the mirror bug at the ceiling: p50 + p90 over 3x spot → base == high
    ({"p10": 120.0, "p25": 260.0, "p50": 400.0, "p75": 600.0, "p90": 900.0},
     "base_pinned_to_high"),
])
def test_run_symbol_abstains_on_degenerate_target(db_engine, monkeypatch,
                                                  quantiles, expected):
    res = _run(db_engine, monkeypatch, quantiles)
    assert res["ok"] is True
    assert res["abstain"] is True, f"expected abstain for {quantiles}"
    dec = res["abstain_decision"]
    # the reason is recorded whether the step-7 gate caught it (integrity:<shape>)
    # or the step-7e post-transform guard did (integrity:degenerate_target:<shape>)
    assert any(expected in r for r in dec["reasons"]), dec["reasons"]
    assert dec["triggers"]["degenerate_target"]["reason"] == expected
    assert dec["contested"] is False


def test_abstained_row_publishes_no_target_at_all(db_engine, monkeypatch):
    """The bug wasn't only that we failed to abstain — TSLA DID abstain and the
    compat adapter published the collapsed range anyway."""
    res = _run(db_engine, monkeypatch,
               {"p10": 4.0, "p25": 6.0, "p50": 8.0, "p75": 10.0, "p90": 12.0})
    compat = res["compat"]
    assert compat["view"] == "NEUTRAL"
    assert compat["target_range"] is None
    assert compat["upside_pct"] is None
    ck = compat["checklist"]
    assert ck["target_suppressed"] is True
    assert ck["target_suppressed_reason"] == "collapsed_band"
    # the headline price the frontend reads from stress_summary is blanked too
    ss = ck["stress_summary"]
    assert ss["expected_price"] is None
    assert ss["fair_value_p50"] is None
    assert ss["spot"] == _SPOT           # spot is not a claim of ours — keep it
    # …but the withheld numbers survive as diagnostics
    assert ck["suppressed_target"]["target_range"]["base"] == pytest.approx(35.0)


def test_no_scoreable_ledger_row_for_a_degenerate_target(db_engine, monkeypatch):
    """A floor-pinned quantile set must not poison the calibration ledger either
    — persist_symbol already skips the ledger on abstain, so routing the shape to
    abstention gets that for free."""
    monkeypatch.setenv("XE_ENGINE_WRITE_COMPAT", "1")
    res = _run(db_engine, monkeypatch,
               {"p10": 10.0, "p25": 15.0, "p50": 20.0, "p75": 90.0, "p90": 207.0})
    with db_engine.connect() as conn:
        w = P.persist_symbol(conn, res)
        conn.commit()
        n_led = conn.execute(text(
            "SELECT count(*) FROM forecast_ledger WHERE symbol='NVDA' "
            "AND model_version='expectations_engine:v1'")).scalar()
        row = conn.execute(text(
            "SELECT target_range, upside_pct FROM analyst_research "
            "WHERE symbol='NVDA'")).fetchone()
    assert w["ledger"] is False
    assert n_led == 0
    # the compat row IS written (an honest "no confident call") but with no target
    assert row is not None
    assert row[0] is None
    assert row[1] is None


# ── a genuinely cheap name still publishes ──────────────────────────────────

def test_legitimate_deep_discount_still_publishes(db_engine, monkeypatch):
    """p10 clamped onto the floor, p50 well above it, p90 above spot: a real
    -38% call with a wide distribution. Must publish, unchanged."""
    res = _run(db_engine, monkeypatch,
               {"p10": 25.0, "p25": 45.0, "p50": 62.0, "p75": 100.0, "p90": 140.0})
    assert res["abstain"] is False
    compat = res["compat"]
    tr = compat["target_range"]
    assert tr is not None
    assert tr["low"] == pytest.approx(35.0)      # the floor did bind on p10…
    assert tr["base"] == pytest.approx(62.0)     # …but the median is our own
    assert tr["high"] == pytest.approx(140.0)
    assert tr["low"] < tr["base"] < tr["high"]
    assert compat["upside_pct"] == pytest.approx(-0.38, abs=1e-3)
    assert compat["checklist"]["target_suppressed"] is False
    assert compat["checklist"]["stress_summary"]["expected_price"] == pytest.approx(62.0)


def test_normal_name_is_untouched(db_engine, monkeypatch):
    res = _run(db_engine, monkeypatch,
               {"p10": 90.0, "p25": 105.0, "p50": 120.0, "p75": 140.0, "p90": 165.0})
    assert res["abstain"] is False
    assert res["compat"]["target_range"] == {"low": 90.0, "base": 120.0, "high": 165.0}
    assert res["compat"]["upside_pct"] == pytest.approx(0.20)


# ── the persistence-time guard (independent of run_symbol) ──────────────────

def _compat(target_range: dict, upside):
    return {
        "symbol": "ZZZ", "region": "us", "run_ts": "2026-07-30T00:00:00+00:00",
        "model_version": P.MODEL_VERSION, "view": "NEGATIVE", "conviction": 20,
        "upside_pct": upside, "target_range": target_range,
        "variant_perception": "rich", "thesis": "t", "risks": "",
        "checklist": {"engine": "expectations_engine:v1",
                      "p_beat_sector_pct": 20.0,
                      "stress_summary": {
                          "fair_value_p10": target_range.get("low"),
                          "fair_value_p50": target_range.get("base"),
                          "fair_value_p90": target_range.get("high"),
                          "expected_price": target_range.get("base"),
                          "spot": 227.72}},
        "spot": 227.72, "sector": "Healthcare",
    }


@pytest.mark.parametrize("tr,upside,reason", [
    # CAH, verbatim from prod
    ({"low": 79.702, "base": 79.702, "high": 471.9497}, -0.65, "base_pinned_to_low"),
    # TSLA-shape at CAH's spot
    ({"low": 79.702, "base": 79.702, "high": 79.702}, -0.65, "collapsed_band"),
    # median exactly on the floor, band wide on both sides
    ({"low": 40.0, "base": 79.702, "high": 471.9497}, -0.65, "median_at_clamp_floor"),
])
def test_persist_guard_refuses_degenerate_targets(db_engine, tr, upside, reason):
    with db_engine.connect() as conn:
        out = P.persist_compat_rows(conn, _compat(tr, upside))
        conn.commit()
        r = conn.execute(text(
            "SELECT target_range, upside_pct, checklist_json FROM analyst_research "
            "WHERE symbol='ZZZ'")).fetchone()
        rk = conn.execute(text(
            "SELECT target_range, upside_pct FROM analyst_rankings "
            "WHERE symbol='ZZZ'")).fetchone()
    assert out["research"] is True and out["rankings"] is True
    # the row lands (the view/conviction are still meaningful) but with NO target
    assert r[0] is None and r[1] is None
    assert rk[0] is None and rk[1] is None
    ck = json.loads(r[2])
    assert ck["target_suppressed"] is True
    assert ck["target_suppressed_reason"] == reason
    assert ck["stress_summary"]["expected_price"] is None
    assert ck["suppressed_target"]["target_range"]["base"] == pytest.approx(tr["base"])


def test_persist_guard_leaves_a_healthy_target_alone(db_engine):
    tr = {"low": 150.0, "base": 240.0, "high": 400.0}
    with db_engine.connect() as conn:
        P.persist_compat_rows(conn, _compat(tr, 0.054))
        conn.commit()
        r = conn.execute(text(
            "SELECT target_range, upside_pct FROM analyst_research "
            "WHERE symbol='ZZZ'")).fetchone()
    assert json.loads(r[0]) == tr
    assert r[1] == pytest.approx(0.054)


# ── kill-switch ─────────────────────────────────────────────────────────────

def test_guard_off_restores_the_pre_fix_behaviour(db_engine, monkeypatch):
    """XE_DEGENERATE_TARGET_GUARD=0 → the CAH shape publishes the -65% target
    again (the exact bug), proving the fix is the guard and nothing else."""
    monkeypatch.setenv("XE_DEGENERATE_TARGET_GUARD", "0")
    res = _run(db_engine, monkeypatch,
               {"p10": 10.0, "p25": 15.0, "p50": 20.0, "p75": 90.0, "p90": 207.0})
    assert res["abstain"] is False
    tr = res["compat"]["target_range"]
    assert tr["low"] == tr["base"] == pytest.approx(35.0)
    assert res["compat"]["upside_pct"] == pytest.approx(-0.65)


def test_guard_off_still_abstains_on_a_fully_collapsed_band(db_engine, monkeypatch):
    """The legacy collapsed-band check predates this fix and must survive the
    kill-switch — including its pre-fix quirk of publishing the collapsed range
    alongside the abstention (the kill-switch restores the OLD payload in full,
    not a half-fixed one)."""
    monkeypatch.setenv("XE_DEGENERATE_TARGET_GUARD", "0")
    res = _run(db_engine, monkeypatch,
               {"p10": 4.0, "p25": 6.0, "p50": 8.0, "p75": 10.0, "p90": 12.0})
    assert res["abstain"] is True
    assert res["compat"]["target_range"] == {"low": 35.0, "base": 35.0, "high": 35.0}


def test_abstaining_for_any_other_reason_also_publishes_no_target(db_engine, monkeypatch):
    """Suppression is tied to the ABSTENTION, not just to the clamp shape: a
    seats-disagree abstention on a perfectly healthy distribution must not ship a
    precise target under an 'Expectations Engine abstained' thesis either."""
    from app.engines.expectations import forecast_aggregator

    monkeypatch.setattr(P, "get_engine", lambda: db_engine)
    _install_mocks(monkeypatch)
    healthy = {"p10": 90.0, "p25": 105.0, "p50": 120.0, "p75": 140.0, "p90": 165.0}
    base_agg = _aggregate_with(healthy)

    def _wild(*a, **k):
        out = base_agg(*a, **k)
        # notch IQR past the HARD threshold → seats_disagree → hard abstain
        out["posteriors"] = {"growth_2_5": {"notch_iqr": 9.0, "n_seats": 3}}
        return out

    monkeypatch.setattr(forecast_aggregator, "aggregate", _wild)
    with db_engine.connect() as conn:
        res = P.run_symbol("NVDA", "us", conn=conn, run_llm=False)
    assert res["abstain"] is True
    assert "seats_disagree" in res["abstain_decision"]["reasons"]
    assert res["compat"]["target_range"] is None
    assert res["compat"]["upside_pct"] is None
    assert res["compat"]["checklist"]["target_suppressed_reason"] == "abstained"

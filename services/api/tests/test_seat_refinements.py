# tests/test_seat_refinements.py
"""Stage-B2 refinements to forecast_seats (the 3 folded-in fixes):

  (a) the _BLIND_CONTRACT carries the fundamental-falsifier line.
  (b) the deterministic seats emit signals for well-covered names instead of
      abstaining — the root cause was consensus_snapshot(as_of=None), which
      silently dropped every forward period (period_end > 'None' lexical filter).
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines.expectations import forecast_seats as FS


@pytest.fixture
def db_engine(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path/'seats.db'}")
    run_migrations(engine=eng)
    return eng



def _fwd_quarters(n: int = 5) -> list[str]:
    """`n` quarter-ends strictly in the FUTURE, relative to today.

    The consensus seat reads FORWARD periods only, so hardcoded period_end dates are a time bomb:
    these tests pinned 2026-04-30..2027-04-30 and passed when written, then silently changed meaning
    as the clock advanced past the first two. By 2026-08-02 only 3 of the 5 were still forward, which
    flips `_fwd_growth_rate` from its >=5-period year-ahead branch to the 2-4 period first->last
    branch — 13.3% instead of 30.8%, inside the neutral band, so no notch fired and the assertion
    failed for reasons that had nothing to do with the code under test.
    """
    from datetime import date
    today = date.today()
    out, y, m = [], today.year, today.month
    for _ in range(n):
        m += 3
        while m > 12:
            m -= 12
            y += 1
        d = 31 if m in (1, 3, 5, 7, 8, 10, 12) else (30 if m != 2 else 28)
        out.append(f"{y}-{m:02d}-{d:02d}")
    return out


# ── (a) the falsifier line is in the blind contract ─────────────────────────

def test_blind_contract_has_fundamental_falsifier_line():
    contract = FS._BLIND_CONTRACT
    assert "Falsifier thresholds must be FUNDAMENTAL" in contract
    assert "NEVER a stock price" in contract


# ── (b) consensus seat emits for a covered name (the as_of=None fix) ─────────

def test_consensus_seat_emits_for_covered_name(db_engine):
    with db_engine.begin() as c:
        # forward quarterly estimates, growing revenue (NVDA-like)
        q = list(zip(_fwd_quarters(5),
                     [1.00, 1.05, 1.12, 1.20, 1.30],
                     [26000, 28000, 30000, 32000, 34000]))
        for pe, eps, rev in q:
            c.execute(text(
                "INSERT INTO consensus_estimates(symbol,region,period_end,"
                "eps_est_mean,rev_est_mean,num_analysts,fetched_at) "
                "VALUES('NVDA','us',:pe,:e,:r,40,'2026-03-01')"),
                {"pe": pe, "e": eps, "r": rev})
    with db_engine.connect() as conn:
        out = FS._seat_consensus_implied(conn, "NVDA", "us")
    # NOT abstained (the as_of=None bug used to make this always abstain)
    assert out["abstained"] is False
    # revenue growth ~21% >> 8% ref → a decisive up notch
    assert any(n["driver"] == "growth_y1" and n["delta_sigma"] > 0
               for n in out["notches"])
    assert out["_diag"]["growth_basis"] == "revenue"


def test_consensus_seat_abstains_when_truly_no_data(db_engine):
    with db_engine.connect() as conn:
        out = FS._seat_consensus_implied(conn, "NODATA", "us")
    assert out["abstained"] is True
    assert out["abstain_reason"] == "no_consensus"


def test_fwd_growth_rate_prefers_year_ahead():
    periods = [{"rev_est_mean": 100.0}, {"rev_est_mean": 105.0},
               {"rev_est_mean": 110.0}, {"rev_est_mean": 115.0},
               {"rev_est_mean": 120.0}]
    # 5 periods → year-ahead index 4: (120/100)-1 = 0.20
    g = FS._fwd_growth_rate(periods, "rev_est_mean")
    assert abs(g - 0.20) < 1e-9


def test_fwd_growth_rate_none_when_thin():
    assert FS._fwd_growth_rate([{"rev_est_mean": 100.0}], "rev_est_mean") is None


def test_consensus_ref_basis_aware_moderate_growth_neutral(db_engine):
    """A typical large-cap (~12% YoY revenue growth) must cast the NEUTRAL 0.50
    vote, not trip the bull branch — the basis-aware reference/band fix. With the
    old fixed 0.08±0.05 band, 12% would have forced a +1 notch."""
    with db_engine.begin() as c:
        # 5 quarters, ~12% YoY revenue growth (rev[4]/rev[0]-1 ≈ 0.12)
        revs = [1000, 1028, 1057, 1086, 1120]
        pes = _fwd_quarters(5)
        for pe, rev in zip(pes, revs):
            c.execute(text(
                "INSERT INTO consensus_estimates(symbol,region,period_end,"
                "eps_est_mean,rev_est_mean,num_analysts,fetched_at) "
                "VALUES('BIGCO','us',:pe,1.0,:r,40,'2026-03-01')"),
                {"pe": pe, "r": rev})
    with db_engine.connect() as conn:
        out = FS._seat_consensus_implied(conn, "BIGCO", "us")
    assert out["abstained"] is False
    # ~12% is within the neutral band (ref 0.10 ± 0.07 → 3%..17%) → NO notch
    assert all(n["driver"] != "growth_y1" or n["delta_sigma"] == 0
               for n in out["notches"])
    # but a neutral vote is cast
    assert out["p_exceed"].get("growth_y1") == 0.50


def test_consensus_ref_high_growth_trips_bull(db_engine):
    """Genuinely high YoY growth (>17%) still trips the bull branch."""
    with db_engine.begin() as c:
        revs = [1000, 1060, 1120, 1180, 1250]  # ~25% YoY
        pes = _fwd_quarters(5)
        for pe, rev in zip(pes, revs):
            c.execute(text(
                "INSERT INTO consensus_estimates(symbol,region,period_end,"
                "eps_est_mean,rev_est_mean,num_analysts,fetched_at) "
                "VALUES('HIGH','us',:pe,1.0,:r,40,'2026-03-01')"),
                {"pe": pe, "r": rev})
    with db_engine.connect() as conn:
        out = FS._seat_consensus_implied(conn, "HIGH", "us")
    assert any(n["driver"] == "growth_y1" and n["delta_sigma"] > 0
               for n in out["notches"])


def test_consensus_growth_ref_basis_aware():
    rev_ref, rev_band = FS._consensus_growth_ref("revenue")
    eps_ref, eps_band = FS._consensus_growth_ref("eps")
    # both references higher than the old 0.08, with a wider band than the old 0.05
    assert rev_ref >= 0.10 and rev_band >= 0.07
    assert eps_ref >= 0.10 and eps_band >= 0.07


def test_factor_seat_quality_only_votes_margin_not_growth(db_engine):
    """A row with ONLY score_quality present must cast a MARGIN neutral vote, not
    a growth_y1 vote (no-data vote on the wrong driver)."""
    with db_engine.begin() as c:
        c.execute(text(
            "CREATE TABLE IF NOT EXISTS screen_results ("
            "symbol TEXT, region TEXT, run_ts TEXT, score_growth REAL, "
            "score_momentum REAL, score_quality REAL, score_total REAL)"))
        # only quality present; growth/momentum NULL
        c.execute(text(
            "INSERT INTO screen_results(symbol,region,run_ts,score_growth,"
            "score_momentum,score_quality,score_total) "
            "VALUES('QONLY','us','2026-07-01',NULL,NULL,0.3,50.0)"))
    with db_engine.connect() as conn:
        out = FS._seat_factor_momentum(conn, "QONLY")
    assert out["abstained"] is False
    assert "growth_y1" not in out["p_exceed"]  # no growth vote off quality-only
    assert out["p_exceed"].get("margin") == 0.50


# ── (b) factor seat emits a neutral vote for a factor-neutral covered name ──

def test_factor_seat_neutral_name_does_not_abstain(db_engine):
    # screen_results is a legacy runtime table — create it minimally
    with db_engine.begin() as c:
        c.execute(text(
            "CREATE TABLE IF NOT EXISTS screen_results ("
            "symbol TEXT, region TEXT, run_ts TEXT, score_growth REAL, "
            "score_momentum REAL, score_quality REAL, score_total REAL)"))
        # a factor-neutral mega-cap: all z-scores near 0 (< 1σ)
        c.execute(text(
            "INSERT INTO screen_results(symbol,region,run_ts,score_growth,"
            "score_momentum,score_quality,score_total) "
            "VALUES('KO','us','2026-07-01',0.1,-0.2,0.3,50.0)"))
    with db_engine.connect() as conn:
        out = FS._seat_factor_momentum(conn, "KO")
    # covered but factor-neutral → a neutral p_exceed vote, NOT an abstain
    assert out["abstained"] is False
    assert out["p_exceed"].get("growth_y1") == 0.50


def test_factor_seat_abstains_when_no_row(db_engine):
    with db_engine.begin() as c:
        c.execute(text(
            "CREATE TABLE IF NOT EXISTS screen_results ("
            "symbol TEXT, region TEXT, run_ts TEXT, score_growth REAL, "
            "score_momentum REAL, score_quality REAL, score_total REAL)"))
    with db_engine.connect() as conn:
        out = FS._seat_factor_momentum(conn, "NOSCREEN")
    assert out["abstained"] is True
    assert out["abstain_reason"] == "no_screen_scores"


def test_factor_seat_emits_notch_for_strong_factor(db_engine):
    with db_engine.begin() as c:
        c.execute(text(
            "CREATE TABLE IF NOT EXISTS screen_results ("
            "symbol TEXT, region TEXT, run_ts TEXT, score_growth REAL, "
            "score_momentum REAL, score_quality REAL, score_total REAL)"))
        c.execute(text(
            "INSERT INTO screen_results(symbol,region,run_ts,score_growth,"
            "score_momentum,score_quality,score_total) "
            "VALUES('NVDA','us','2026-07-01',2.0,1.5,1.2,90.0)"))
    with db_engine.connect() as conn:
        out = FS._seat_factor_momentum(conn, "NVDA")
    assert out["abstained"] is False
    assert any(n["driver"] == "growth_y1" and n["delta_sigma"] > 0
               for n in out["notches"])

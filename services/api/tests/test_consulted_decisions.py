"""The north-star rollup, and the four properties that keep it honest.

Every one of these is a way the metric could be made simpler and stop meaning
what it says: counting occasions instead of dollars, counting opens instead of
use, scoring a quiet quarter as failure, or letting the denominator be
manufactured.
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines import consulted_decisions as CD


@pytest.fixture
def conn():
    eng = create_engine("sqlite://")
    run_migrations(engine=eng)
    c = eng.connect()
    yield c
    c.close()


def _occ(conn, sym, expo, opened=True, how="asked", user="u1",
         surfaced="2026-08-30 10:00:00"):
    conn.execute(text("""
        INSERT INTO user_occasion (user_id, symbol, region, kind, dedupe_key,
            headline, exposure_pct, materiality, surfaced_at, opened_at,
            resolved_at, resolved_how)
        VALUES (:u, :s, 'us', 'price_move', :dk, 'h', :e, 1.0, :sf, :op, :rs, :how)
    """), {"u": user, "s": sym, "dk": f"{sym}-{how}-{expo}",
           "e": expo, "sf": surfaced,
           "op": "2026-08-30 11:00:00" if opened else None,
           "rs": "2026-08-30 11:05:00" if how else None, "how": how})


def test_the_score_is_DOLLAR_weighted_not_a_count(conn):
    # One resolved question on 30% of the portfolio must outweigh three on
    # rounding errors. Counting occasions gets this exactly backwards.
    _occ(conn, "BIG", 30.0, opened=True, how="asked")
    for s in ("T1", "T2", "T3"):
        _occ(conn, s, 1.0, opened=False, how=None)
    r = CD.compute(conn, "u1", as_of="2026-08-31")
    assert r["moments"] == 4 and r["consulted"] == 1
    assert r["score"] == pytest.approx(30.0 / 33.0, abs=0.001)


def test_OPENING_is_not_consulting(conn):
    """A glance at a card is not reliance.

    If opening counted, the number would rise by making cards more tempting
    rather than more useful — which is the whole failure mode being designed
    against.
    """
    _occ(conn, "NVDA", 30.0, opened=True, how=None)
    r = CD.compute(conn, "u1", as_of="2026-08-31")
    assert r["consulted"] == 0 and r["score"] == 0.0


def test_engaging_without_opening_does_not_count_either(conn):
    _occ(conn, "NVDA", 30.0, opened=False, how="asked")
    assert CD.compute(conn, "u1", as_of="2026-08-31")["consulted"] == 0


def test_a_reasoned_HOLD_counts_as_loudly_as_a_trade(conn):
    # The outcome we most want. A trade-only metric scores it zero.
    _occ(conn, "NVDA", 30.0, opened=True, how="unchanged")
    assert CD.compute(conn, "u1", as_of="2026-08-31")["score"] == 1.0


def test_a_quiet_quarter_is_NULL_not_zero(conn):
    # Nothing happened, so nothing was left unconsulted. Scoring that as 0%
    # punishes a calm portfolio exactly as hard as being ignored.
    r = CD.compute(conn, "u1", as_of="2026-08-31")
    assert r["moments"] == 0 and r["score"] is None


def test_moments_outside_the_window_are_excluded(conn):
    _occ(conn, "OLD", 30.0, surfaced="2026-01-01 10:00:00")
    assert CD.compute(conn, "u1", as_of="2026-08-31")["moments"] == 0


def test_one_users_moments_are_not_anothers(conn):
    _occ(conn, "NVDA", 30.0, user="u1")
    _occ(conn, "NVDA", 30.0, user="u2", how="unchanged")
    assert CD.compute(conn, "u2", as_of="2026-08-31")["moments"] == 1


def test_the_snapshot_is_idempotent_per_day(conn):
    _occ(conn, "NVDA", 30.0)
    CD.snapshot(conn, "u1", as_of="2026-08-31")
    CD.snapshot(conn, "u1", as_of="2026-08-31")
    n = conn.execute(text("SELECT count(*) FROM consulted_decisions_daily")).scalar()
    assert n == 1


def test_diagnostics_separate_being_opened_from_being_used(conn):
    _occ(conn, "A", 10.0, opened=True, how="asked")       # deep
    _occ(conn, "B", 10.0, opened=True, how="unchanged")   # engaged, not deep
    _occ(conn, "C", 10.0, opened=False, how=None)         # not even opened
    d = CD.diagnostics(conn, "u1", as_of="2026-08-31")
    assert d["return_on_trigger"] == pytest.approx(2 / 3, abs=0.01)
    assert d["engagement_rate"] == pytest.approx(2 / 3, abs=0.01)
    assert d["interrogation_rate"] == pytest.approx(1 / 3, abs=0.01)

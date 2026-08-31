"""Occasions — the rules that stop a reliance metric becoming an engagement one.

Every test here is a rule from the design that a reasonable implementation
would otherwise drop for simplicity: the cap, the dollar ranking, the story-level
dedupe, and open-until-resolved. Drop any one and the surface still works while
the metric stops meaning what it says.
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines import occasions as OC


@pytest.fixture
def conn():
    eng = create_engine("sqlite://")          # in-memory, one connection
    run_migrations(engine=eng)
    c = eng.connect()
    yield c
    c.close()


def _rec(conn, sym, expo, mat=1.0, kind="price_move", detail=None, user="u1"):
    return OC.record(conn, user, sym, "us", kind, f"{sym} moved",
                     detail or {"direction": "down", "window": "7d"}, expo, mat)


def test_dollars_at_stake_outrank_drama(conn):
    # A dramatic move on a rounding error must not outrank a quiet break in the
    # largest holding. Materiality alone gets this backwards.
    ranked = OC.rank([
        {"symbol": "TINY", "exposure_pct": 1.0, "materiality": 3.0},
        {"symbol": "BIG",  "exposure_pct": 29.0, "materiality": 1.0},
    ])
    assert [r["symbol"] for r in ranked] == ["BIG", "TINY"]


def test_exposure_alone_does_not_decide_either(conn):
    # And the biggest position should not lead when nothing happened to it.
    ranked = OC.rank([
        {"symbol": "BIG",  "exposure_pct": 30.0, "materiality": 0.1},
        {"symbol": "MID",  "exposure_pct": 10.0, "materiality": 2.0},
    ])
    assert [r["symbol"] for r in ranked] == ["MID", "BIG"]


def test_the_cap_holds(conn):
    for i, sym in enumerate(["A", "B", "C", "D", "E"]):
        _rec(conn, sym, expo=float(30 - i))
    got = OC.open_for_user(conn, "u1")
    assert len(got) == 3, "a list of fifteen is a feed, and a feed gets scrolled past"
    assert [g["symbol"] for g in got] == ["A", "B", "C"]


def test_the_same_STORY_cannot_be_reserved_daily(conn):
    # The dedupe key describes the story, not the moment. A key carrying the
    # price or the date would make every day's drift a new occasion.
    _rec(conn, "NVDA", 29.0, detail={"direction": "down", "window": "7d"})
    _rec(conn, "NVDA", 27.0, detail={"direction": "down", "window": "7d"})
    assert len(OC.open_for_user(conn, "u1")) == 1


def test_a_DIFFERENT_story_on_the_same_name_is_a_new_occasion(conn):
    _rec(conn, "NVDA", 29.0, detail={"direction": "down", "window": "7d"})
    _rec(conn, "NVDA", 29.0, kind="earnings", detail={"period": "Q3-FY27"})
    assert len(OC.open_for_user(conn, "u1")) == 2


def test_an_occasion_stays_open_until_it_is_resolved(conn):
    _rec(conn, "NVDA", 29.0)
    got = OC.open_for_user(conn, "u1")
    OC.mark_opened(conn, got[0]["id"], "u1")
    # Opening is not resolving — reading it and moving on leaves it live.
    assert len(OC.open_for_user(conn, "u1")) == 1
    OC.resolve(conn, got[0]["id"], "u1", "unchanged")
    assert OC.open_for_user(conn, "u1") == []


def test_first_open_wins(conn):
    """The metric measures hours-to-open, so a later view must not overwrite it.

    Written with an explicit past timestamp rather than two quick calls: SQLite's
    CURRENT_TIMESTAMP has one-second resolution, so back-to-back writes produce
    identical values and the test passes whether or not the guard exists. It did
    exactly that until a mutation exposed it.
    """
    _rec(conn, "NVDA", 29.0)
    oid = OC.open_for_user(conn, "u1")[0]["id"]
    conn.execute(text("UPDATE user_occasion SET opened_at = :t WHERE id = :i"),
                 {"t": "2020-01-01 00:00:00", "i": oid})
    OC.mark_opened(conn, oid, "u1")
    assert conn.execute(text("SELECT opened_at FROM user_occasion WHERE id=:i"),
                        {"i": oid}).scalar() == "2020-01-01 00:00:00"


def test_one_user_cannot_resolve_anothers_occasion(conn):
    _rec(conn, "NVDA", 29.0, user="u1")
    oid = OC.open_for_user(conn, "u1")[0]["id"]
    OC.resolve(conn, oid, "someone_else", "unchanged")
    assert len(OC.open_for_user(conn, "u1")) == 1


def test_exposure_is_recorded_AT_SURFACE_time(conn):
    # A position sold afterwards must not retroactively shrink the moment that
    # caused the sale.
    _rec(conn, "NVDA", 29.0)
    got = OC.open_for_user(conn, "u1")[0]
    assert got["exposure_pct"] == 29.0

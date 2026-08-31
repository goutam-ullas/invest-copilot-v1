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


# ---------------------------------------------------------------------------
# Earnings — the source that fires in a quiet market
# ---------------------------------------------------------------------------

def _positions(conn, rows):
    return [{"symbol": s, "qty": 10, "mkt_value": v} for s, v in rows]


def test_earnings_within_the_window_create_an_occasion(conn, monkeypatch):
    """Measured on the demo portfolio: eight mega-caps, all moving under 5%,
    one of them reporting in two days. Without this source a calm market
    produces an empty surface for a portfolio that genuinely has something
    coming."""
    monkeypatch.setattr(OC, "_recent_move", lambda c, s, r, days=7: None)
    monkeypatch.setattr(OC, "_days_to_earnings",
                        lambda c, s, r: 2 if s == "AVGO" else None)
    monkeypatch.setattr(OC, "_next_earnings_date", lambda c, s, r: "2026-09-02")
    OC.build_for_user(conn, "u9", _positions(conn, [("AVGO", 8000.0), ("AAPL", 2000.0)]))
    items = OC.open_for_user(conn, "u9")
    assert [i["symbol"] for i in items] == ["AVGO"]
    assert "reports in 2 days" in items[0]["headline"]


def test_earnings_outside_the_window_do_not(conn, monkeypatch):
    monkeypatch.setattr(OC, "_recent_move", lambda c, s, r, days=7: None)
    monkeypatch.setattr(OC, "_days_to_earnings", lambda c, s, r: 40)
    monkeypatch.setattr(OC, "_next_earnings_date", lambda c, s, r: "2026-10-10")
    OC.build_for_user(conn, "u10", _positions(conn, [("AVGO", 8000.0)]))
    assert OC.open_for_user(conn, "u10") == []


def test_an_unknown_calendar_is_skipped_CLEANLY(conn, monkeypatch):
    """None must mean "we do not know", not "imminent" and not "far away".

    The build must also SUCCEED while skipping it. Asserting only that no
    occasion appeared passed for the wrong reason: a version that treated None
    as day zero crashed on the comparison instead, the surrounding handler
    swallowed it, and the empty result looked like the guard working.
    """
    monkeypatch.setattr(OC, "_recent_move", lambda c, s, r, days=7: None)
    monkeypatch.setattr(OC, "_days_to_earnings", lambda c, s, r: None)
    res = OC.build_for_user(conn, "u11", _positions(conn, [("AVGO", 8000.0)]))
    assert res["ok"] is True, "an unknown calendar must be skipped, not blow up the build"
    assert res["created"] == 0
    assert OC.open_for_user(conn, "u11") == []


def test_an_imminent_report_outranks_a_slightly_larger_distant_one(conn, monkeypatch):
    """Proximity has to do real work in the ranking.

    Written first with equal exposures, where a stable sort preserved insertion
    order and the test passed whether or not materiality varied at all — a
    mutation removing the proximity term survived it.
    """
    monkeypatch.setattr(OC, "_recent_move", lambda c, s, r, days=7: None)
    monkeypatch.setattr(OC, "_days_to_earnings",
                        lambda c, s, r: 1 if s == "AVGO" else 6)
    monkeypatch.setattr(OC, "_next_earnings_date",
                        lambda c, s, r: "2026-09-01" if s == "AVGO" else "2026-09-06")
    # AAPL holds MORE money; only the proximity term can put AVGO first.
    OC.build_for_user(conn, "u12", _positions(conn, [("AVGO", 4200.0), ("AAPL", 5800.0)]))
    assert OC.open_for_user(conn, "u12")[0]["symbol"] == "AVGO"


def test_earnings_and_a_price_move_are_different_occasions(conn, monkeypatch):
    monkeypatch.setattr(OC, "_recent_move",
                        lambda c, s, r, days=7: {"pct": -12.0, "window": "7d"})
    monkeypatch.setattr(OC, "_days_to_earnings", lambda c, s, r: 2)
    monkeypatch.setattr(OC, "_next_earnings_date", lambda c, s, r: "2026-09-02")
    OC.build_for_user(conn, "u13", _positions(conn, [("AVGO", 9000.0)]))
    kinds = {i["kind"] for i in OC.open_for_user(conn, "u13")}
    assert kinds == {"earnings", "price_move"}

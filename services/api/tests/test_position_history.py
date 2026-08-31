"""Trades read out of position snapshots — and what that inference must refuse.

The value of this file is the refusals. A naive diff reports the market as
trading activity and dividend reinvestment as decisions, and the resulting
metric would show near-total "pre-trade consultation" on activity the user never
performed.
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine

from app.migrations.runner import run_migrations
from app.engines import position_history as PH


@pytest.fixture
def conn():
    eng = create_engine("sqlite://")
    run_migrations(engine=eng)
    c = eng.connect()
    yield c
    c.close()


def _snap(conn, day, rows, user="u1"):
    PH.snapshot(conn, user, [{"symbol": s, "qty": q, "mkt_value": v}
                             for s, q, v in rows], on_date=day)


def test_a_reduced_quantity_is_a_trim(conn):
    _snap(conn, "2026-08-01", [("NVDA", 100.0, 20000.0)])
    _snap(conn, "2026-08-08", [("NVDA", 60.0, 12000.0)])
    t = PH.detect_trades(conn, "u1")
    assert len(t) == 1
    assert t[0]["direction"] == "trim" and t[0]["fraction"] == 0.4


def test_price_movement_alone_is_NOT_a_trade(conn):
    """The market moving is not the user acting.

    Reading value changes as trades would mark every holding traded every day
    and make the pre-trade consultation rate meaningless.
    """
    _snap(conn, "2026-08-01", [("NVDA", 100.0, 20000.0)])
    _snap(conn, "2026-08-08", [("NVDA", 100.0, 31000.0)])
    assert PH.detect_trades(conn, "u1") == []


def test_dividend_reinvestment_is_not_a_decision(conn):
    # 0.4 shares on 400 is drift, not a call.
    _snap(conn, "2026-08-01", [("VOO", 400.0, 200000.0)])
    _snap(conn, "2026-08-08", [("VOO", 400.4, 200200.0)])
    assert PH.detect_trades(conn, "u1") == []


def test_a_new_position_is_a_buy_and_a_vanished_one_is_an_exit(conn):
    _snap(conn, "2026-08-01", [("NVDA", 100.0, 20000.0), ("AAPL", 0.0, 0.0)])
    _snap(conn, "2026-08-08", [("NVDA", 0.0, 0.0), ("AAPL", 50.0, 16000.0)])
    got = {t["symbol"]: t["direction"] for t in PH.detect_trades(conn, "u1")}
    assert got == {"NVDA": "exit", "AAPL": "buy"}


def test_a_single_snapshot_yields_nothing(conn):
    # With no prior there is no diff. Reporting the whole portfolio as buys on
    # first sync would credit us with consultation on positions we never saw
    # being opened.
    _snap(conn, "2026-08-01", [("NVDA", 100.0, 20000.0)])
    assert PH.detect_trades(conn, "u1") == []


def test_snapshotting_twice_in_a_day_updates_rather_than_duplicates(conn):
    _snap(conn, "2026-08-01", [("NVDA", 100.0, 20000.0)])
    _snap(conn, "2026-08-01", [("NVDA", 120.0, 24000.0)])
    _snap(conn, "2026-08-08", [("NVDA", 120.0, 24000.0)])
    assert PH.detect_trades(conn, "u1") == []      # 120 -> 120, no trade


def test_exposure_comes_from_the_portfolio_total_not_the_position(conn):
    _snap(conn, "2026-08-01", [("NVDA", 100.0, 20000.0), ("AAPL", 10.0, 30000.0)])
    _snap(conn, "2026-08-08", [("NVDA", 60.0, 12000.0), ("AAPL", 10.0, 30000.0)])
    t = [x for x in PH.detect_trades(conn, "u1") if x["symbol"] == "NVDA"][0]
    assert t["exposure_pct"] == pytest.approx(28.57, abs=0.05)   # 12000 / 42000

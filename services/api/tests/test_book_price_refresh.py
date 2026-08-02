"""The price refresher must target exactly what the MARK LAYER reads — no more, no less.

TWO DESIGN ERRORS THIS FILE PINS DOWN, both caught before the code ran but neither obvious:

  1. Scope. The first version returned every book holding and reported 5,271 of 5,273 stale. Equities
     are priced from `sharadar_sep`, not `market_price_daily`, so it would have hammered the vendor
     with thousands of daily fetches for names it does not price.
  2. Threshold. With an arbitrary 3-day staleness bound, 157 of 158 ETFs reported stale — normal
     weekend and settlement lag. The question is not "how old is this price" but "is it too old for
     the thing that reads it", so the bound is tied to `daily_marks.PRICE_WINDOW_DAYS`.
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text


@pytest.fixture
def conn(tmp_path):
    e = create_engine(f"sqlite:///{tmp_path/'t.db'}")
    with e.connect() as c:
        c.execute(text("CREATE TABLE paper_book_positions (symbol TEXT, region TEXT)"))
        c.execute(text("CREATE TABLE sharadar_sep (ticker TEXT, date TEXT)"))
        c.execute(text("CREATE TABLE market_price_daily "
                       "(symbol TEXT, region TEXT, ts TEXT, close REAL, close_tr REAL)"))
        yield c


def _hold(c, *syms):
    for s in syms:
        c.execute(text("INSERT INTO paper_book_positions VALUES (:s,'us')"), {"s": s})


def test_equities_are_not_this_layers_job(conn):
    """AAPL is priced from sharadar_sep; refreshing it here is wasted vendor traffic."""
    from app.evals.book_price_refresh import book_symbols
    _hold(conn, "AAPL", "SPY")
    conn.execute(text("INSERT INTO sharadar_sep VALUES ('AAPL','2026-08-01')"))
    assert book_symbols(conn) == ["SPY"]


def test_futures_and_fx_are_excluded(conn):
    """Futures read `close` deliberately (no dividends); FX settles through the forward hook."""
    from app.evals.book_price_refresh import book_symbols
    _hold(conn, "@ES", "FX_EURUSD", "TLT")
    assert book_symbols(conn) == ["TLT"]


def test_stale_bound_follows_the_mark_layer_not_an_arbitrary_number(conn):
    from app.evals import book_price_refresh as bpr
    from app.evals.daily_marks import PRICE_WINDOW_DAYS
    assert bpr.STALE_AFTER_DAYS == PRICE_WINDOW_DAYS


def test_a_price_inside_the_mark_window_is_not_stale(conn):
    """It already marks fine, so refreshing it changes no outcome."""
    from app.evals.book_price_refresh import stale_symbols
    conn.execute(text("INSERT INTO market_price_daily VALUES ('TLT','us','2026-07-30',100.0,100.0)"))
    assert stale_symbols(conn, ["TLT"], as_of="2026-08-03", max_age_days=10) == []


def test_a_price_outside_the_mark_window_is_stale(conn):
    from app.evals.book_price_refresh import stale_symbols
    conn.execute(text("INSERT INTO market_price_daily VALUES ('DBA','us','2026-07-22',20.0,20.0)"))
    assert stale_symbols(conn, ["DBA"], as_of="2026-08-03", max_age_days=10) == ["DBA"]


def test_a_never_ingested_symbol_is_stale(conn):
    """TAIL had zero rows — absence must count as stale, not silently pass."""
    from app.evals.book_price_refresh import stale_symbols
    assert stale_symbols(conn, ["TAIL"], as_of="2026-08-03", max_age_days=10) == ["TAIL"]


def test_expanding_bindparam_works_on_sqlite(conn):
    """`= ANY(:t)` is Postgres-only and once degraded SILENTLY to zero coverage here."""
    from app.evals.book_price_refresh import stale_symbols
    syms = [f"E{i:03d}" for i in range(150)]
    assert len(stale_symbols(conn, syms, as_of="2026-08-03", max_age_days=10)) == 150


def test_refresh_never_raises_and_names_its_refusals(monkeypatch):
    """One dead feed must not abort the run, and '2 failed' is not actionable — the tickers are."""
    from app.evals import book_price_refresh as bpr
    monkeypatch.setattr(bpr, "_refresh_one",
                        lambda eng, s: {"symbol": s, "ok": False, "reason": "no_data_from_vendor"})
    monkeypatch.setattr(bpr, "book_symbols", lambda c, region="us": ["DEAD1", "DEAD2"])
    monkeypatch.setattr(bpr, "stale_symbols", lambda c, s, **k: ["DEAD1", "DEAD2"])
    r = bpr.refresh_book_prices()
    assert r["ok"] is True and r["refreshed"] == 0
    assert [x["symbol"] for x in r["refused"]] == ["DEAD1", "DEAD2"]
    assert all(x["reason"] for x in r["refused"])

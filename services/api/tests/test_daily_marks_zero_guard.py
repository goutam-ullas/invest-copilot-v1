"""A mark must never record a return that is zero BY CONSTRUCTION.

WHAT HAPPENED. `qv_active_lo`, `qv_calib_lo` and `qv_excl_lo` were sealed at 2026-07-31 and
2026-08-02 while `sharadar_sep` ended 2026-07-30. Price-at-anchor and price-at-mark therefore
resolved to the same row, and every mark recorded `raw=+0.0000 ACTIVE=+0.0000` across 3,006 names
with `n_priced=3006` and `refused=0` — full success, measuring nothing. Nine books were affected.

`mark_date > anchor` was already guarded ("a zero dressed up as one"). This is the same failure one
level down: the dates differ but the DATA does not reach them.

A 0.0000 meaning "no data" is indistinguishable from a 0.0000 meaning "no move". The only honest
outcome is a refusal with a named reason.
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text


@pytest.fixture
def conn(tmp_path):
    e = create_engine(f"sqlite:///{tmp_path/'t.db'}")
    with e.connect() as c:
        c.execute(text("CREATE TABLE sharadar_sep (ticker TEXT, date TEXT, closeadj REAL)"))
        c.execute(text("CREATE TABLE market_price_daily "
                       "(symbol TEXT, region TEXT, ts TEXT, close REAL, close_tr REAL)"))
        yield c


def _eq(c, t, d, px):
    c.execute(text("INSERT INTO sharadar_sep VALUES (:t,:d,:p)"), {"t": t, "d": d, "p": px})


def test_last_price_date_reads_the_equity_panel(conn):
    from app.evals.daily_marks import _last_price_date
    _eq(conn, "AAPL", "2026-07-30", 100.0)
    assert _last_price_date(conn, ["AAPL"]) == "2026-07-30"


def test_last_price_date_takes_the_NEWEST_across_both_panels(conn):
    from app.evals.daily_marks import _last_price_date
    _eq(conn, "AAPL", "2026-07-30", 100.0)
    conn.execute(text("INSERT INTO market_price_daily VALUES ('TLT','us','2026-08-01',90.0,90.0)"))
    assert _last_price_date(conn, ["AAPL", "TLT"]) == "2026-08-01"


def test_unknown_symbols_return_none_not_a_false_date(conn):
    """None must not be mistaken for a date; the coverage checks handle 'no prices' better."""
    from app.evals.daily_marks import _last_price_date
    assert _last_price_date(conn, ["NOPE"]) is None
    assert _last_price_date(conn, []) is None


def test_the_real_qv_active_lo_case_is_refused(conn, monkeypatch):
    """The live failure: anchor 2026-08-02, panel ends 2026-07-30."""
    import app.evals.daily_marks as dm
    _eq(conn, "AAPL", "2026-07-30", 100.0)
    monkeypatch.setattr(dm, "_weights", lambda *a, **k: {"AAPL": 1.0})
    out = dm.mark_book(conn, "2026-08-02", "qv_active:v1", "qv_active_lo", "2026-08-03", "us")
    assert out["ok"] is False, "recorded a structurally-zero mark instead of refusing"
    assert out["error"] == "anchor_after_last_price"
    assert out["last_price_date"] == "2026-07-30"


def test_a_book_whose_panel_reaches_past_the_anchor_still_marks(conn, monkeypatch):
    """The guard must not swallow legitimate marks."""
    import app.evals.daily_marks as dm
    _eq(conn, "AAPL", "2026-07-30", 100.0)
    _eq(conn, "AAPL", "2026-08-03", 110.0)
    monkeypatch.setattr(dm, "_weights", lambda *a, **k: {"AAPL": 1.0})
    monkeypatch.setattr(dm, "_upsert_sql", lambda c: "SELECT 1")
    out = dm.mark_book(conn, "2026-07-30", "qv_active:v1", "qv_active_lo", "2026-08-03", "us")
    assert out.get("error") != "anchor_after_last_price"


def test_refusal_names_the_reason_not_just_a_count(conn, monkeypatch):
    """'2 books refused' is unactionable; the anchor and the panel's last date are."""
    import app.evals.daily_marks as dm
    _eq(conn, "AAPL", "2026-07-30", 100.0)
    monkeypatch.setattr(dm, "_weights", lambda *a, **k: {"AAPL": 1.0})
    out = dm.mark_book(conn, "2026-08-02", "mv", "bt", "2026-08-03", "us")
    assert out["anchor"] == "2026-08-02" and out["last_price_date"] == "2026-07-30"
    assert "zero by construction" in out["note"]

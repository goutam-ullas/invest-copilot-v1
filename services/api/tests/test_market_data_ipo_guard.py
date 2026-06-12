"""Pre-IPO price-ingestion guard — ticker-collision pollution (SPCX bug).

A freshly-listed ticker often reuses a delisted company's symbol; providers
backfill that prior holder's history. _drop_pre_ipo_rows (called inside the
_upsert_history_rows chokepoint on every ingestion) drops any row dated before
the symbol's ipo_calendar ipo_date — durably, so it survives the provider
re-fetch that previously undid manual deletions.
"""
from __future__ import annotations

from datetime import datetime, timezone

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.data import market_data


@pytest.fixture
def db_engine(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path / 'guard.db'}")
    run_migrations(engine=eng)
    return eng


def _add_ipo(eng, sym, ipo_date):
    with eng.begin() as c:
        c.execute(text(
            "INSERT INTO ipo_calendar (symbol, region, ipo_date, status, source, fetched_at) "
            "VALUES (:s, 'us', :d, 'upcoming', 'test', :n)"
        ), {"s": sym, "d": ipo_date, "n": datetime.now(timezone.utc).isoformat()})


def _row(day, close):
    return {"ts": datetime.fromisoformat(day).replace(tzinfo=timezone.utc), "close": close}


def test_drops_pre_ipo_rows(db_engine, monkeypatch):
    monkeypatch.setattr("app.data.market_data.get_engine", lambda: db_engine)
    _add_ipo(db_engine, "SPCX", "2026-06-12")
    payload = [
        _row("2021-06-10", 22.0),    # prior holder → drop
        _row("2026-04-23", 22.14),   # prior holder → drop
        _row("2026-06-12", 173.78),  # real SpaceX → keep
        _row("2026-06-15", 165.0),   # real SpaceX → keep
    ]
    kept = market_data._drop_pre_ipo_rows("SPCX", payload)
    assert [r["close"] for r in kept] == [173.78, 165.0]


def test_cutoff_reads_ipo_date(db_engine, monkeypatch):
    monkeypatch.setattr("app.data.market_data.get_engine", lambda: db_engine)
    _add_ipo(db_engine, "SPCX", "2026-06-12")
    assert market_data._get_ipo_cutoff("SPCX") == datetime(2026, 6, 12, tzinfo=timezone.utc)
    assert market_data._get_ipo_cutoff("spcx") == datetime(2026, 6, 12, tzinfo=timezone.utc)  # case-insensitive


def test_non_ipo_symbol_unfiltered(db_engine, monkeypatch):
    monkeypatch.setattr("app.data.market_data.get_engine", lambda: db_engine)
    payload = [_row("2021-06-10", 100.0), _row("2026-06-12", 120.0)]
    assert market_data._get_ipo_cutoff("AAPL") is None
    assert market_data._drop_pre_ipo_rows("AAPL", payload) == payload  # no entry → no filtering


def test_withdrawn_ipo_not_guarded(db_engine, monkeypatch):
    monkeypatch.setattr("app.data.market_data.get_engine", lambda: db_engine)
    with db_engine.begin() as c:
        c.execute(text(
            "INSERT INTO ipo_calendar (symbol, region, ipo_date, status, source, fetched_at) "
            "VALUES ('DEAD','us','2026-06-12','withdrawn','test',:n)"
        ), {"n": datetime.now(timezone.utc).isoformat()})
    assert market_data._get_ipo_cutoff("DEAD") is None  # withdrawn → no cutoff

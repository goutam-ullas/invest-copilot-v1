"""Tests for IPO calendar engine."""
from __future__ import annotations

import pytest
from datetime import datetime, timedelta, timezone
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines.ipo_calendar_engine import (
    refresh_ipo_calendar,
    get_upcoming_ipos,
    get_recent_ipos,
    get_ipo_info,
    get_all_ipo_symbols,
    get_peer_ipo_comps,
    _parse_price_range,
    _safe_float,
    _safe_int,
    _determine_status,
)


@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    return eng


def _insert_ipo(conn, symbol, ipo_date, status="upcoming", sector="Technology",
                offer_price=None, region="us"):
    conn.execute(text("""
        INSERT INTO ipo_calendar (symbol, company_name, region, exchange, ipo_date,
            status, sector, source, fetched_at)
        VALUES (:sym, :name, :region, 'NASDAQ', :date, :status, :sector, 'test', :now)
    """), {
        "sym": symbol, "name": f"{symbol} Inc.", "region": region,
        "date": ipo_date, "status": status, "sector": sector,
        "now": datetime.now(timezone.utc).isoformat(),
    })
    if offer_price:
        conn.execute(text("""
            UPDATE ipo_calendar SET offer_price = :price WHERE symbol = :sym AND region = :region
        """), {"price": offer_price, "sym": symbol, "region": region})


class TestParseHelpers:
    def test_parse_price_range_valid(self):
        low, high = _parse_price_range("$14.00 - $16.00")
        assert low == 14.0
        assert high == 16.0

    def test_parse_price_range_no_dollar(self):
        low, high = _parse_price_range("14 - 16")
        assert low == 14.0
        assert high == 16.0

    def test_parse_price_range_empty(self):
        assert _parse_price_range("") == (None, None)
        assert _parse_price_range(None) == (None, None)

    def test_parse_price_range_invalid(self):
        assert _parse_price_range("abc") == (None, None)

    def test_safe_float(self):
        assert _safe_float(3.14) == 3.14
        assert _safe_float("2.5") == 2.5
        assert _safe_float(None) is None
        assert _safe_float("abc") is None

    def test_safe_int(self):
        assert _safe_int(42) == 42
        assert _safe_int("100") == 100
        assert _safe_int(None) is None
        assert _safe_int("xyz") is None


class TestDetermineStatus:
    def test_upcoming_no_date(self):
        assert _determine_status(None, None, datetime.now(timezone.utc)) == "upcoming"

    def test_upcoming_future_date(self):
        future = (datetime.now(timezone.utc) + timedelta(days=30)).strftime("%Y-%m-%d")
        assert _determine_status(future, None, datetime.now(timezone.utc)) == "upcoming"

    def test_priced_same_day(self):
        today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        assert _determine_status(today_str, 25.0, datetime.now(timezone.utc)) == "priced"

    def test_trading_past_date(self):
        past = (datetime.now(timezone.utc) - timedelta(days=10)).strftime("%Y-%m-%d")
        assert _determine_status(past, 25.0, datetime.now(timezone.utc)) == "trading"


class TestRefreshIpoCalendar:
    def test_disabled(self, monkeypatch):
        monkeypatch.setattr("app.engines.ipo_calendar_engine.IPO_ENGINE_ENABLED", False)
        result = refresh_ipo_calendar()
        assert result["ok"] is True
        assert result["skipped"] is True

    def test_fmp_returns_none(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.engines.ipo_calendar_engine.get_engine", lambda: db_engine)
        monkeypatch.setattr("app.engines.ipo_calendar_engine.IPO_ENGINE_ENABLED", True)
        monkeypatch.setattr("app.engines.ipo_calendar_engine.fmp_client.get_ipo_calendar",
                            lambda *a, **kw: None)
        result = refresh_ipo_calendar()
        assert result["ok"] is False

    def test_upserts_data(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.engines.ipo_calendar_engine.get_engine", lambda: db_engine)
        monkeypatch.setattr("app.engines.ipo_calendar_engine.IPO_ENGINE_ENABLED", True)

        future_date = (datetime.now(timezone.utc) + timedelta(days=30)).strftime("%Y-%m-%d")
        mock_data = [
            {
                "symbol": "NEWCO",
                "company": "NewCo Inc.",
                "exchange": "NASDAQ",
                "date": future_date,
                "priceRange": "$18.00 - $20.00",
                "price": None,
                "sharesOffered": 5000000,
            },
        ]
        monkeypatch.setattr("app.engines.ipo_calendar_engine.fmp_client.get_ipo_calendar",
                            lambda *a, **kw: mock_data)
        result = refresh_ipo_calendar()
        assert result["ok"] is True
        assert result["count"] == 1

        # Verify it was persisted
        with db_engine.connect() as conn:
            row = conn.execute(text(
                "SELECT * FROM ipo_calendar WHERE symbol = 'NEWCO'"
            )).fetchone()
        assert row is not None
        d = dict(row._mapping)
        assert d["company_name"] == "NewCo Inc."
        assert d["status"] == "upcoming"


class TestGetUpcomingIpos:
    def test_empty_table(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.engines.ipo_calendar_engine.get_engine", lambda: db_engine)
        result = get_upcoming_ipos()
        assert result == []

    def test_returns_upcoming(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.engines.ipo_calendar_engine.get_engine", lambda: db_engine)
        future = (datetime.now(timezone.utc) + timedelta(days=10)).strftime("%Y-%m-%d")
        past = (datetime.now(timezone.utc) - timedelta(days=10)).strftime("%Y-%m-%d")

        with db_engine.connect() as conn:
            _insert_ipo(conn, "FUTR", future, "upcoming")
            _insert_ipo(conn, "PAST", past, "trading")
            conn.commit()

        result = get_upcoming_ipos()
        assert len(result) == 1
        assert result[0]["symbol"] == "FUTR"


class TestGetRecentIpos:
    def test_returns_recent_trading(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.engines.ipo_calendar_engine.get_engine", lambda: db_engine)
        recent = (datetime.now(timezone.utc) - timedelta(days=5)).strftime("%Y-%m-%d")
        old = (datetime.now(timezone.utc) - timedelta(days=200)).strftime("%Y-%m-%d")

        with db_engine.connect() as conn:
            _insert_ipo(conn, "RCNT", recent, "trading")
            _insert_ipo(conn, "OLD", old, "trading")
            conn.commit()

        result = get_recent_ipos()
        assert len(result) == 1
        assert result[0]["symbol"] == "RCNT"


class TestGetIpoInfo:
    def test_found(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.engines.ipo_calendar_engine.get_engine", lambda: db_engine)
        with db_engine.connect() as conn:
            _insert_ipo(conn, "XIPO", "2026-07-01", "upcoming")
            conn.commit()

        info = get_ipo_info("XIPO")
        assert info is not None
        assert info["symbol"] == "XIPO"

    def test_not_found(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.engines.ipo_calendar_engine.get_engine", lambda: db_engine)
        assert get_ipo_info("NOPE") is None


class TestGetAllIpoSymbols:
    def test_excludes_withdrawn(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.engines.ipo_calendar_engine.get_engine", lambda: db_engine)
        future = (datetime.now(timezone.utc) + timedelta(days=10)).strftime("%Y-%m-%d")
        with db_engine.connect() as conn:
            _insert_ipo(conn, "GOOD", future, "upcoming")
            _insert_ipo(conn, "GONE", future, "withdrawn")
            conn.commit()

        symbols = get_all_ipo_symbols()
        assert "GOOD" in symbols
        assert "GONE" not in symbols


class TestGetPeerIpoComps:
    def test_finds_same_sector(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.engines.ipo_calendar_engine.get_engine", lambda: db_engine)
        future = (datetime.now(timezone.utc) + timedelta(days=10)).strftime("%Y-%m-%d")
        past = (datetime.now(timezone.utc) - timedelta(days=10)).strftime("%Y-%m-%d")

        with db_engine.connect() as conn:
            _insert_ipo(conn, "MAIN", future, "upcoming", "Technology")
            _insert_ipo(conn, "PEER", past, "trading", "Technology")
            _insert_ipo(conn, "DIFF", past, "trading", "Healthcare")
            conn.commit()

        peers = get_peer_ipo_comps("MAIN")
        assert len(peers) == 1
        assert peers[0]["symbol"] == "PEER"

    def test_no_sector(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.engines.ipo_calendar_engine.get_engine", lambda: db_engine)
        assert get_peer_ipo_comps("NOPE") == []

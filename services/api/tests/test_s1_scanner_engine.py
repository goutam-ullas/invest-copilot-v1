"""Tests for S-1 scanner engine."""
from __future__ import annotations

import pytest
from datetime import datetime, timedelta, timezone
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines.s1_scanner_engine import (
    scan_s1_filings,
    get_s1_filed_ipos,
    _upsert_s1_filing,
)


@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    return eng


def _insert_ipo(conn, symbol, status="upcoming", region="us"):
    now = datetime.now(timezone.utc).isoformat()
    conn.execute(text("""
        INSERT INTO ipo_calendar (symbol, company_name, region, status, source, fetched_at)
        VALUES (:sym, :name, :region, :status, 'test', :now)
    """), {"sym": symbol, "name": f"{symbol} Inc.", "region": region,
           "status": status, "now": now})


class TestUpsertS1Filing:
    def test_insert_new_s1(self, db_engine):
        with db_engine.connect() as conn:
            _upsert_s1_filing(conn, "NEWCO", "NewCo Inc", "1234567", "2026-06-01", "us")
            conn.commit()

            row = conn.execute(text(
                "SELECT * FROM ipo_calendar WHERE symbol = 'NEWCO'"
            )).fetchone()
            assert row is not None
            d = dict(row._mapping)
            assert d["status"] == "s1_filed"
            assert d["source"] == "sec_edgar"
            assert d["company_name"] == "NewCo Inc"

    def test_no_overwrite_upcoming_status(self, db_engine):
        """S-1 upsert should NOT downgrade a more advanced status."""
        with db_engine.connect() as conn:
            _insert_ipo(conn, "LIVE", status="upcoming")
            conn.commit()

            _upsert_s1_filing(conn, "LIVE", "Live Corp", "9999", "2026-06-05", "us")
            conn.commit()

            row = conn.execute(text(
                "SELECT status FROM ipo_calendar WHERE symbol = 'LIVE'"
            )).fetchone()
            assert row[0] == "upcoming"

    def test_no_overwrite_priced_status(self, db_engine):
        with db_engine.connect() as conn:
            _insert_ipo(conn, "PRCD", status="priced")
            conn.commit()

            _upsert_s1_filing(conn, "PRCD", "Priced Corp", "8888", "2026-06-05", "us")
            conn.commit()

            row = conn.execute(text(
                "SELECT status FROM ipo_calendar WHERE symbol = 'PRCD'"
            )).fetchone()
            assert row[0] == "priced"

    def test_no_overwrite_trading_status(self, db_engine):
        with db_engine.connect() as conn:
            _insert_ipo(conn, "TRDG", status="trading")
            conn.commit()

            _upsert_s1_filing(conn, "TRDG", "Trading Corp", "7777", "2026-06-05", "us")
            conn.commit()

            row = conn.execute(text(
                "SELECT status FROM ipo_calendar WHERE symbol = 'TRDG'"
            )).fetchone()
            assert row[0] == "trading"

    def test_overwrite_withdrawn_with_s1(self, db_engine):
        """A withdrawn IPO re-filing should update to s1_filed."""
        with db_engine.connect() as conn:
            _insert_ipo(conn, "BACK", status="withdrawn")
            conn.commit()

            _upsert_s1_filing(conn, "BACK", "Back Corp", "6666", "2026-06-05", "us")
            conn.commit()

            row = conn.execute(text(
                "SELECT status FROM ipo_calendar WHERE symbol = 'BACK'"
            )).fetchone()
            assert row[0] == "s1_filed"

    def test_preserves_existing_company_name(self, db_engine):
        """If the existing row already has a company_name, don't overwrite it."""
        with db_engine.connect() as conn:
            _insert_ipo(conn, "KEEP", status="s1_filed")
            conn.commit()

            _upsert_s1_filing(conn, "KEEP", "New Name", "5555", "2026-06-05", "us")
            conn.commit()

            row = conn.execute(text(
                "SELECT company_name FROM ipo_calendar WHERE symbol = 'KEEP'"
            )).fetchone()
            assert row[0] == "KEEP Inc."


class TestGetS1FiledIpos:
    def test_returns_only_s1_filed(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.engines.s1_scanner_engine.get_engine", lambda: db_engine)
        with db_engine.connect() as conn:
            _insert_ipo(conn, "S1A", status="s1_filed")
            _insert_ipo(conn, "S1B", status="s1_filed")
            _insert_ipo(conn, "UPC", status="upcoming")
            _insert_ipo(conn, "TRD", status="trading")
            conn.commit()

        results = get_s1_filed_ipos(region="us")
        symbols = {r["symbol"] for r in results}
        assert "S1A" in symbols
        assert "S1B" in symbols
        assert "UPC" not in symbols
        assert "TRD" not in symbols

    def test_empty_when_none(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.engines.s1_scanner_engine.get_engine", lambda: db_engine)
        results = get_s1_filed_ipos(region="us")
        assert results == []

    def test_region_filter(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.engines.s1_scanner_engine.get_engine", lambda: db_engine)
        with db_engine.connect() as conn:
            _insert_ipo(conn, "USA", status="s1_filed", region="us")
            _insert_ipo(conn, "GBR", status="s1_filed", region="gb")
            conn.commit()

        us = get_s1_filed_ipos(region="us")
        assert len(us) == 1
        assert us[0]["symbol"] == "USA"


class TestScanS1Filings:
    def test_disabled_returns_skipped(self, monkeypatch):
        monkeypatch.setattr("app.engines.s1_scanner_engine.IPO_ENGINE_ENABLED", False)
        result = scan_s1_filings()
        assert result["ok"] is True
        assert result.get("skipped") is True

    def test_scan_with_mocked_filings(self, db_engine, monkeypatch):
        import app.integrations.sec_gov as sec_mod
        monkeypatch.setattr("app.engines.s1_scanner_engine.get_engine", lambda: db_engine)
        monkeypatch.setattr("app.engines.s1_scanner_engine.IPO_ENGINE_ENABLED", True)

        fake_filings = [
            {"entity_name": "SpaceX Corp", "cik": "1234567", "ticker": "SPCX", "filed_at": "2026-06-01"},
            {"entity_name": "Anthropic PBC", "cik": "7654321", "ticker": None, "filed_at": "2026-06-02"},
        ]
        monkeypatch.setattr(sec_mod, "search_recent_filings", lambda **kw: fake_filings)

        result = scan_s1_filings()
        assert result["ok"] is True
        assert result["discovered"] == 2
        assert result["upserted"] == 2

        with db_engine.connect() as conn:
            rows = conn.execute(text(
                "SELECT symbol, company_name, status FROM ipo_calendar ORDER BY symbol"
            )).fetchall()
            data = {r[0]: dict(zip(["symbol", "company_name", "status"], r)) for r in rows}

        assert "SPCX" in data
        assert data["SPCX"]["status"] == "s1_filed"
        assert "CIK-7654321" in data
        assert data["CIK-7654321"]["company_name"] == "Anthropic PBC"

    def test_scan_handles_exception(self, db_engine, monkeypatch):
        import app.integrations.sec_gov as sec_mod
        monkeypatch.setattr("app.engines.s1_scanner_engine.get_engine", lambda: db_engine)
        monkeypatch.setattr("app.engines.s1_scanner_engine.IPO_ENGINE_ENABLED", True)

        def _raise(**kw):
            raise ConnectionError("EFTS down")

        monkeypatch.setattr(sec_mod, "search_recent_filings", _raise)
        result = scan_s1_filings()
        assert result["ok"] is False
        assert "error" in result

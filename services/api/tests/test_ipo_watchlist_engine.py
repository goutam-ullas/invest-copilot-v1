"""Tests for IPO watchlist engine."""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines.ipo_watchlist_engine import (
    get_active_watchlist,
    add_watchlist_entry,
    remove_watchlist_entry,
    seed_initial_watchlist,
)


@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    return eng


def _insert_calendar(conn, symbol, company_name, region="us", status="upcoming"):
    from datetime import datetime, timezone
    conn.execute(text("""
        INSERT INTO ipo_calendar (symbol, company_name, region, status, source, fetched_at)
        VALUES (:sym, :name, :region, :status, 'test', :now)
    """), {
        "sym": symbol, "name": company_name, "region": region,
        "status": status, "now": datetime.now(timezone.utc).isoformat(),
    })


class TestAddWatchlistEntry:
    def test_add_new_entry(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.engines.ipo_watchlist_engine.get_engine", lambda: db_engine)
        result = add_watchlist_entry("SpaceX", sector="Aerospace & Defense", stage="s1_filed")
        assert result["ok"] is True
        assert result["company_name"] == "SpaceX"

        with db_engine.connect() as conn:
            row = conn.execute(text(
                "SELECT * FROM ipo_watchlist WHERE company_name = 'SpaceX'"
            )).fetchone()
            d = dict(row._mapping)
            assert d["sector"] == "Aerospace & Defense"
            assert d["stage"] == "s1_filed"
            assert d["is_active"] in (1, True)

    def test_upsert_updates_existing(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.engines.ipo_watchlist_engine.get_engine", lambda: db_engine)

        add_watchlist_entry("Stripe", stage="rumored", last_private_valuation=70e9)
        add_watchlist_entry("Stripe", stage="confidential_filing", last_private_valuation=91.5e9)

        with db_engine.connect() as conn:
            rows = conn.execute(text(
                "SELECT * FROM ipo_watchlist WHERE company_name = 'Stripe'"
            )).fetchall()
            assert len(rows) == 1
            d = dict(rows[0]._mapping)
            assert d["stage"] == "confidential_filing"
            assert d["last_private_valuation"] == 91.5e9

    def test_add_with_all_fields(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.engines.ipo_watchlist_engine.get_engine", lambda: db_engine)
        result = add_watchlist_entry(
            company_name="TestCorp",
            symbol="TST",
            region="us",
            sector="Technology",
            stage="rumored",
            last_private_valuation=5e9,
            estimated_timeline="2027",
            source_url="https://example.com",
            notes="Testing notes",
            added_by="test_user",
        )
        assert result["ok"] is True

        with db_engine.connect() as conn:
            row = conn.execute(text(
                "SELECT * FROM ipo_watchlist WHERE company_name = 'TestCorp'"
            )).fetchone()
            d = dict(row._mapping)
            assert d["symbol"] == "TST"
            assert d["estimated_timeline"] == "2027"
            assert d["source_url"] == "https://example.com"
            assert d["notes"] == "Testing notes"
            assert d["added_by"] == "test_user"


class TestGetActiveWatchlist:
    def test_returns_active_entries(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.engines.ipo_watchlist_engine.get_engine", lambda: db_engine)
        add_watchlist_entry("Alpha", stage="rumored")
        add_watchlist_entry("Beta", stage="s1_filed")

        results = get_active_watchlist()
        names = [r["company_name"] for r in results]
        assert "Alpha" in names
        assert "Beta" in names

    def test_excludes_inactive(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.engines.ipo_watchlist_engine.get_engine", lambda: db_engine)
        add_watchlist_entry("Active", stage="rumored")
        add_watchlist_entry("Removed", stage="rumored")
        remove_watchlist_entry("Removed")

        results = get_active_watchlist()
        names = [r["company_name"] for r in results]
        assert "Active" in names
        assert "Removed" not in names

    def test_ordering_by_stage_certainty_then_valuation(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.engines.ipo_watchlist_engine.get_engine", lambda: db_engine)
        add_watchlist_entry("Rumored Co", stage="rumored", last_private_valuation=100e9)
        add_watchlist_entry("Confidential Co", stage="confidential_filing", last_private_valuation=5e9)
        add_watchlist_entry("S1 Filed Co", stage="s1_filed", last_private_valuation=2e9)

        results = get_active_watchlist()
        assert results[0]["company_name"] == "S1 Filed Co"
        assert results[1]["company_name"] == "Confidential Co"
        assert results[2]["company_name"] == "Rumored Co"

    def test_empty_when_none(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.engines.ipo_watchlist_engine.get_engine", lambda: db_engine)
        results = get_active_watchlist()
        assert results == []

    def test_region_filter(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.engines.ipo_watchlist_engine.get_engine", lambda: db_engine)
        add_watchlist_entry("US Co", region="us", stage="rumored")
        add_watchlist_entry("UK Co", region="gb", stage="rumored")

        us = get_active_watchlist(region="us")
        assert len(us) == 1
        assert us[0]["company_name"] == "US Co"


class TestRemoveWatchlistEntry:
    def test_soft_delete(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.engines.ipo_watchlist_engine.get_engine", lambda: db_engine)
        add_watchlist_entry("ToRemove", stage="rumored")

        result = remove_watchlist_entry("ToRemove")
        assert result["ok"] is True

        with db_engine.connect() as conn:
            row = conn.execute(text(
                "SELECT is_active FROM ipo_watchlist WHERE company_name = 'ToRemove'"
            )).fetchone()
            assert row[0] in (0, False)

    def test_remove_nonexistent(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.engines.ipo_watchlist_engine.get_engine", lambda: db_engine)
        result = remove_watchlist_entry("Ghost")
        assert result["ok"] is True


class TestSeedInitialWatchlist:
    def test_seeds_entries(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.engines.ipo_watchlist_engine.get_engine", lambda: db_engine)

        result = seed_initial_watchlist()
        assert result["ok"] is True
        assert result["count"] >= 5

        entries = get_active_watchlist()
        names = {e["company_name"] for e in entries}
        assert "SpaceX" in names
        assert "Anthropic" in names
        assert "Stripe" in names

    def test_seed_idempotent(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.engines.ipo_watchlist_engine.get_engine", lambda: db_engine)

        seed_initial_watchlist()
        seed_initial_watchlist()

        entries = get_active_watchlist()
        spacex_entries = [e for e in entries if e["company_name"] == "SpaceX"]
        assert len(spacex_entries) == 1


class TestWatchlistGraduationDedup:
    """A pre-IPO name that now has an ipo_calendar entry must not appear in both."""

    def test_graduated_hidden_by_alias(self, db_engine, monkeypatch):
        # SpaceX → "Space Exploration Technologies Corp." (SPCX): the common name
        # is not a substring of the legal name, so the curated alias links them.
        monkeypatch.setattr("app.engines.ipo_watchlist_engine.get_engine", lambda: db_engine)
        add_watchlist_entry("SpaceX", stage="s1_filed", last_private_valuation=350e9)
        add_watchlist_entry("Stripe", stage="rumored", last_private_valuation=91.5e9)
        with db_engine.connect() as conn:
            _insert_calendar(conn, "SPCX", "Space Exploration Technologies Corp.")
            conn.commit()

        names = [r["company_name"] for r in get_active_watchlist()]
        assert "SpaceX" not in names   # graduated → hidden from the radar
        assert "Stripe" in names        # still pre-IPO → still shown

    def test_graduated_hidden_by_normalized_name(self, db_engine, monkeypatch):
        # Anthropic → "Anthropic PBC": normalized names match once the suffix
        # is stripped, so no alias is needed.
        monkeypatch.setattr("app.engines.ipo_watchlist_engine.get_engine", lambda: db_engine)
        add_watchlist_entry("Anthropic", stage="s1_filed")
        with db_engine.connect() as conn:
            _insert_calendar(conn, "ANTR", "Anthropic PBC")
            conn.commit()

        names = [r["company_name"] for r in get_active_watchlist()]
        assert "Anthropic" not in names

    def test_withdrawn_calendar_does_not_hide(self, db_engine, monkeypatch):
        # A withdrawn IPO should NOT graduate the company off the radar.
        monkeypatch.setattr("app.engines.ipo_watchlist_engine.get_engine", lambda: db_engine)
        add_watchlist_entry("Anthropic", stage="s1_filed")
        with db_engine.connect() as conn:
            _insert_calendar(conn, "ANTR", "Anthropic PBC", status="withdrawn")
            conn.commit()

        names = [r["company_name"] for r in get_active_watchlist()]
        assert "Anthropic" in names

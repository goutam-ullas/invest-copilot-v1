# tests/test_superinvestor_engine.py
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines.superinvestor_engine import (
    run_superinvestor_refresh,
    fetch_superinvestor_signal,
    fetch_investor_portfolio,
    _compute_change,
)


@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    return eng


# ---------------------------------------------------------------------------
# run_superinvestor_refresh
# ---------------------------------------------------------------------------

def test_run_superinvestor_refresh_disabled(db_engine, monkeypatch):
    """SUPERINVESTOR_ENABLED=False → skipped."""
    monkeypatch.setattr("app.engines.superinvestor_engine.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.superinvestor_engine.SUPERINVESTOR_ENABLED", False)
    result = run_superinvestor_refresh()
    assert result["ok"] is True
    assert result.get("skipped") is True


def test_run_superinvestor_refresh_no_filers(db_engine, monkeypatch):
    """No active filers → ok + count=0."""
    monkeypatch.setattr("app.engines.superinvestor_engine.get_engine", lambda: db_engine)
    # Deactivate all seeded filers
    with db_engine.connect() as conn:
        conn.execute(text("UPDATE superinvestor_filers SET active = 0"))
        conn.commit()
    result = run_superinvestor_refresh()
    assert result["ok"] is True
    assert result["count"] == 0


def test_run_superinvestor_refresh_empty_filings(db_engine, monkeypatch):
    """Filer with no 13F filings → 0 rows, no crash."""
    monkeypatch.setattr("app.engines.superinvestor_engine.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.superinvestor_engine._latest_13f_filings", lambda cik, n: [])
    result = run_superinvestor_refresh()
    assert result["ok"] is True
    assert result["count"] == 0


# ---------------------------------------------------------------------------
# _compute_change
# ---------------------------------------------------------------------------

def test_compute_change_new():
    change_type, change_pct = _compute_change(1000, None)
    assert change_type == "new"
    assert change_pct is None


def test_compute_change_added():
    change_type, change_pct = _compute_change(1500, 1000)
    assert change_type == "added"
    assert change_pct == pytest.approx(0.5)


def test_compute_change_trimmed():
    change_type, change_pct = _compute_change(500, 1000)
    assert change_type == "trimmed"
    assert change_pct == pytest.approx(-0.5)


def test_compute_change_held():
    change_type, change_pct = _compute_change(1000, 1000)
    assert change_type == "held"
    assert change_pct == pytest.approx(0.0)


def test_compute_change_none_shares():
    change_type, change_pct = _compute_change(None, 1000)
    assert change_type == "unknown"


# ---------------------------------------------------------------------------
# fetch_superinvestor_signal
# ---------------------------------------------------------------------------

def test_fetch_superinvestor_signal_missing(db_engine, monkeypatch):
    """No holdings → None."""
    monkeypatch.setattr("app.engines.superinvestor_engine.get_engine", lambda: db_engine)
    result = fetch_superinvestor_signal("AAPL")
    assert result is None


def test_fetch_superinvestor_signal_found(db_engine, monkeypatch):
    """Seeded holdings → returns structured signal."""
    monkeypatch.setattr("app.engines.superinvestor_engine.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        conn.execute(text("""
            INSERT INTO superinvestor_holdings
              (institution_cik, symbol, period_date, shares, value_usd,
               portfolio_pct, change_type, change_pct, filing_date)
            VALUES
              ('0001067983', 'AAPL', '2026-03-31', 100000, 5000000, 12.5, 'held', 0.0, '2026-05-15'),
              ('0001061768', 'AAPL', '2026-03-31', 50000, 2500000, 8.0, 'new', NULL, '2026-05-14')
        """))
        conn.commit()

    result = fetch_superinvestor_signal("AAPL")
    assert result is not None
    assert result["has_known_holders"] is True
    assert result["investor_count"] == 2
    assert len(result["names"]) == 2
    assert result["as_of"] == "2026-03-31"


def test_fetch_superinvestor_signal_exited_not_counted(db_engine, monkeypatch):
    """Exited positions should not appear in active holder count."""
    monkeypatch.setattr("app.engines.superinvestor_engine.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        conn.execute(text("""
            INSERT INTO superinvestor_holdings
              (institution_cik, symbol, period_date, shares, value_usd,
               portfolio_pct, change_type, change_pct, filing_date)
            VALUES
              ('0001067983', 'MSFT', '2026-03-31', 100000, 5000000, 12.5, 'held', 0.0, '2026-05-15'),
              ('0001061768', 'MSFT', '2026-03-31', 0, 0, 0, 'exited', -1.0, '2026-05-14')
        """))
        conn.commit()

    result = fetch_superinvestor_signal("MSFT")
    assert result is not None
    assert result["investor_count"] == 1
    assert result["exited_count"] == 1


# ---------------------------------------------------------------------------
# fetch_investor_portfolio
# ---------------------------------------------------------------------------

def test_fetch_investor_portfolio_missing(db_engine, monkeypatch):
    """No holdings for CIK → None."""
    monkeypatch.setattr("app.engines.superinvestor_engine.get_engine", lambda: db_engine)
    result = fetch_investor_portfolio("0001067983")
    assert result is None


def test_fetch_investor_portfolio_found(db_engine, monkeypatch):
    """Seeded holdings → returns portfolio view."""
    monkeypatch.setattr("app.engines.superinvestor_engine.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        conn.execute(text("""
            INSERT INTO superinvestor_holdings
              (institution_cik, symbol, period_date, shares, value_usd,
               portfolio_pct, change_type, change_pct, filing_date)
            VALUES
              ('0001067983', 'AAPL', '2026-03-31', 100000, 5000000, 40.0, 'held', 0.0, '2026-05-15'),
              ('0001067983', 'KO', '2026-03-31', 200000, 3000000, 25.0, 'added', 0.1, '2026-05-15'),
              ('0001067983', 'NVDA', '2026-03-31', 0, 0, 0, 'exited', -1.0, '2026-05-15')
        """))
        conn.commit()

    result = fetch_investor_portfolio("0001067983")
    assert result is not None
    assert result["name"] == "Berkshire Hathaway"
    assert result["holdings_count"] == 2  # exited excluded
    assert result["holdings"][0]["symbol"] == "AAPL"  # sorted by value_usd DESC

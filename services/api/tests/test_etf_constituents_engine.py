# tests/test_etf_constituents_engine.py
"""Tests for ETF constituents engine — FMP-based full holdings fetch."""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations


@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    return eng


def _seed_etf_reference(eng, symbol="VOO"):
    """Insert a row into etf_reference so is_etf() returns True."""
    with eng.connect() as conn:
        conn.execute(
            text(
                "INSERT OR IGNORE INTO etf_reference (symbol, name, asset_class) "
                "VALUES (:sym, :name, 'equity')"
            ),
            {"sym": symbol, "name": f"{symbol} ETF"},
        )
        conn.commit()


def _count_constituents(eng, etf_symbol):
    with eng.connect() as conn:
        row = conn.execute(
            text("SELECT COUNT(*) FROM etf_constituents WHERE etf_symbol = :etf"),
            {"etf": etf_symbol},
        ).fetchone()
    return row[0]


def _get_sources(eng, etf_symbol):
    with eng.connect() as conn:
        rows = conn.execute(
            text("SELECT DISTINCT source FROM etf_constituents WHERE etf_symbol = :etf"),
            {"etf": etf_symbol},
        ).fetchall()
    return {r[0] for r in rows}


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


MOCK_FMP_RESPONSE = [
    {"asset": "AAPL", "weight": 7.12, "sharesNumber": 184623000},
    {"asset": "MSFT", "weight": 6.50, "sharesNumber": 120000000},
    {"asset": "NVDA", "weight": 6.00, "sharesNumber": 95000000},
    {"asset": "AMZN", "weight": 3.80, "sharesNumber": 80000000},
    {"asset": "META", "weight": 2.50, "sharesNumber": 60000000},
]


def test_refresh_etf_constituents_success(db_engine, monkeypatch):
    """FMP returns data → constituents inserted into DB."""
    monkeypatch.setattr(
        "app.engines.etf_constituents_engine.get_engine", lambda: db_engine
    )
    monkeypatch.setattr(
        "app.integrations.fmp.get_etf_holders",
        lambda sym: MOCK_FMP_RESPONSE,
    )
    monkeypatch.setattr(
        "app.engines.etf_constituents_engine.get_engine", lambda: db_engine
    )
    # Also patch mark_refreshed to avoid real DB freshness table issues
    monkeypatch.setattr(
        "app.engines.symbol_priority.get_engine", lambda: db_engine
    )

    _seed_etf_reference(db_engine, "VOO")

    from app.engines.etf_constituents_engine import refresh_etf_constituents

    result = refresh_etf_constituents("VOO")
    assert result["ok"] is True
    assert result["count"] == 5

    count = _count_constituents(db_engine, "VOO")
    assert count == 5

    sources = _get_sources(db_engine, "VOO")
    assert sources == {"fmp"}


def test_refresh_replaces_seed_data(db_engine, monkeypatch):
    """FMP refresh should replace existing seed rows."""
    monkeypatch.setattr(
        "app.engines.etf_constituents_engine.get_engine", lambda: db_engine
    )
    monkeypatch.setattr(
        "app.engines.symbol_priority.get_engine", lambda: db_engine
    )

    # Use XETF to avoid collisions with seed data from migration 0068
    _seed_etf_reference(db_engine, "XETF")

    # Insert seed data first
    with db_engine.connect() as conn:
        conn.execute(
            text(
                "INSERT INTO etf_constituents (etf_symbol, constituent_symbol, weight_pct, source) "
                "VALUES ('XETF', 'AAA', 7.0, 'seed')"
            ),
        )
        conn.execute(
            text(
                "INSERT INTO etf_constituents (etf_symbol, constituent_symbol, weight_pct, source) "
                "VALUES ('XETF', 'BBB', 6.5, 'seed')"
            ),
        )
        conn.commit()

    assert _count_constituents(db_engine, "XETF") == 2

    # Now refresh with FMP data
    monkeypatch.setattr(
        "app.integrations.fmp.get_etf_holders",
        lambda sym: MOCK_FMP_RESPONSE,
    )

    from app.engines.etf_constituents_engine import refresh_etf_constituents

    result = refresh_etf_constituents("XETF")
    assert result["ok"] is True
    assert result["count"] == 5

    # Seed rows should be gone, only FMP rows
    sources = _get_sources(db_engine, "XETF")
    assert sources == {"fmp"}
    assert _count_constituents(db_engine, "XETF") == 5


def test_refresh_etf_constituents_fmp_returns_none(db_engine, monkeypatch):
    """FMP returns None → skipped, no data change."""
    monkeypatch.setattr(
        "app.engines.etf_constituents_engine.get_engine", lambda: db_engine
    )
    monkeypatch.setattr(
        "app.integrations.fmp.get_etf_holders",
        lambda sym: None,
    )

    from app.engines.etf_constituents_engine import refresh_etf_constituents

    result = refresh_etf_constituents("UNKNOWN")
    assert result["ok"] is True
    assert result["skipped"] is True


def test_refresh_disabled(db_engine, monkeypatch):
    """Feature disabled → skipped."""
    monkeypatch.setattr(
        "app.engines.etf_constituents_engine.ETF_CONSTITUENTS_REFRESH_ENABLED",
        False,
    )

    from app.engines.etf_constituents_engine import refresh_etf_constituents

    result = refresh_etf_constituents("VOO")
    assert result["ok"] is True
    assert result["skipped"] is True
    assert result["reason"] == "feature_disabled"


def test_is_etf_true(db_engine, monkeypatch):
    """Known ETF in etf_reference → True."""
    monkeypatch.setattr(
        "app.engines.etf_constituents_engine.get_engine", lambda: db_engine
    )
    _seed_etf_reference(db_engine, "VOO")

    from app.engines.etf_constituents_engine import is_etf

    assert is_etf("VOO") is True
    assert is_etf("voo") is True  # case insensitive


def test_is_etf_false(db_engine, monkeypatch):
    """Unknown symbol → False."""
    monkeypatch.setattr(
        "app.engines.etf_constituents_engine.get_engine", lambda: db_engine
    )

    from app.engines.etf_constituents_engine import is_etf

    assert is_etf("AAPL") is False


def test_fetch_etf_holdings_prefers_fmp(db_engine, monkeypatch):
    """fetch_etf_holdings returns FMP data over seed when both exist."""
    monkeypatch.setattr(
        "app.engines.etf_constituents_engine.get_engine", lambda: db_engine
    )

    # Use TETF to avoid seed data collisions
    with db_engine.connect() as conn:
        conn.execute(
            text(
                "INSERT INTO etf_constituents (etf_symbol, constituent_symbol, weight_pct, source) "
                "VALUES ('TETF', 'AAA', 5.0, 'seed')"
            ),
        )
        conn.execute(
            text(
                "INSERT INTO etf_constituents (etf_symbol, constituent_symbol, weight_pct, source) "
                "VALUES ('TETF', 'BBB', 8.0, 'fmp')"
            ),
        )
        conn.commit()

    from app.engines.etf_constituents_engine import fetch_etf_holdings

    result = fetch_etf_holdings("TETF")
    assert result is not None
    # FMP data should be returned (only BBB with source=fmp)
    symbols = [r["symbol"] for r in result]
    assert "BBB" in symbols
    assert len(result) == 1  # only FMP rows returned


def test_fetch_etf_holdings_fallback_to_seed(db_engine, monkeypatch):
    """No FMP data → falls back to seed rows."""
    monkeypatch.setattr(
        "app.engines.etf_constituents_engine.get_engine", lambda: db_engine
    )

    # Use SETF to avoid seed data collisions
    with db_engine.connect() as conn:
        conn.execute(
            text(
                "INSERT INTO etf_constituents (etf_symbol, constituent_symbol, weight_pct, source) "
                "VALUES ('SETF', 'ZZZ', 8.8, 'seed')"
            ),
        )
        conn.commit()

    from app.engines.etf_constituents_engine import fetch_etf_holdings

    result = fetch_etf_holdings("SETF")
    assert result is not None
    assert len(result) == 1
    assert result[0]["symbol"] == "ZZZ"


def test_fetch_etf_holdings_none_when_empty(db_engine, monkeypatch):
    """No data at all → None."""
    monkeypatch.setattr(
        "app.engines.etf_constituents_engine.get_engine", lambda: db_engine
    )

    from app.engines.etf_constituents_engine import fetch_etf_holdings

    result = fetch_etf_holdings("NONEXISTENT")
    assert result is None


def test_portfolio_overlap_fetch_with_fmp_data(db_engine, monkeypatch):
    """portfolio_overlap.fetch_etf_constituents reads FMP-sourced data."""
    monkeypatch.setattr(
        "app.engines.portfolio_overlap.get_engine", lambda: db_engine
    )
    # Prevent on-demand fetch from triggering
    monkeypatch.setattr(
        "app.engines.etf_constituents_engine.get_engine", lambda: db_engine
    )

    # Use PETF to avoid seed data collisions from migration 0068
    with db_engine.connect() as conn:
        for sym, wt in [("AAA", 7.0), ("BBB", 6.5), ("CCC", 6.0)]:
            conn.execute(
                text(
                    "INSERT INTO etf_constituents (etf_symbol, constituent_symbol, weight_pct, source) "
                    "VALUES ('PETF', :sym, :wt, 'fmp')"
                ),
                {"sym": sym, "wt": wt},
            )
        conn.commit()

    from app.engines.portfolio_overlap import fetch_etf_constituents

    result = fetch_etf_constituents("PETF")
    assert len(result) == 3
    symbols = [r["symbol"] for r in result]
    assert "AAA" in symbols
    assert "BBB" in symbols
    assert "CCC" in symbols

"""Tests for the symbol resolver."""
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


def test_cleanup_strips_and_uppercases():
    from app.engines.symbol_resolver import _cleanup
    assert _cleanup("  aapl  ") == "AAPL"
    assert _cleanup("brk.b") == "BRK.B"
    assert _cleanup("  alphabet  inc  ") == "ALPHABET INC"
    assert _cleanup("") == ""
    assert _cleanup(None) == ""  # type: ignore


def test_looks_like_ticker():
    from app.engines.symbol_resolver import _looks_like_ticker
    assert _looks_like_ticker("AAPL")
    assert _looks_like_ticker("BRK.B")
    assert _looks_like_ticker("BRK-A")
    assert _looks_like_ticker("X")
    assert not _looks_like_ticker("APPLE INC")
    assert not _looks_like_ticker("123ABC")
    assert not _looks_like_ticker("")
    assert not _looks_like_ticker("VERYLONGTICKER1234567")


def test_resolve_known_local_ticker(db_engine, monkeypatch):
    """A clean ticker that exists in our local universe should
    short-circuit external lookups."""
    from app.engines import symbol_resolver
    from app import db as db_module

    monkeypatch.setattr(db_module, "get_engine", lambda: db_engine)
    monkeypatch.setattr(symbol_resolver, "get_engine", lambda: db_engine)

    # Pretend AAPL is in the local universe.
    monkeypatch.setattr(
        symbol_resolver, "_is_known_locally",
        lambda ticker, conn: ticker == "AAPL",
    )

    # Stub external search so we can verify it's never called.
    called = []
    monkeypatch.setattr(
        symbol_resolver, "_external_search",
        lambda q: called.append(q) or None,
    )

    result = symbol_resolver.resolve_symbol("aapl")
    assert result["canonical_ticker"] == "AAPL"
    assert result["confidence"] == 1.0
    assert result["source"] == "local_universe"
    assert called == []  # didn't hit external


def test_resolve_uses_polygon_for_company_name(db_engine, monkeypatch):
    from app.engines import symbol_resolver
    from app import db as db_module

    monkeypatch.setattr(db_module, "get_engine", lambda: db_engine)
    monkeypatch.setattr(symbol_resolver, "get_engine", lambda: db_engine)

    monkeypatch.setattr(
        symbol_resolver,
        "_external_search",
        lambda q: {
            "canonical_ticker": "AAPL",
            "confidence": 0.7,
            "resolved_name": "Apple Inc",
            "source": "polygon",
        },
    )

    result = symbol_resolver.resolve_symbol("APPLE")
    assert result["canonical_ticker"] == "AAPL"
    assert result["confidence"] == 0.7
    assert result["resolved_name"] == "Apple Inc"
    assert result["source"] == "polygon"


def test_resolve_caches_results(db_engine, monkeypatch):
    """Second call for the same raw_input hits the alias cache, not
    the external."""
    from app.engines import symbol_resolver
    from app import db as db_module

    monkeypatch.setattr(db_module, "get_engine", lambda: db_engine)
    monkeypatch.setattr(symbol_resolver, "get_engine", lambda: db_engine)

    call_count = {"n": 0}
    def stubbed_search(q):
        call_count["n"] += 1
        return {
            "canonical_ticker": "ENVX",
            "confidence": 0.7,
            "resolved_name": "Enovix Corp",
            "source": "polygon",
        }
    monkeypatch.setattr(symbol_resolver, "_external_search", stubbed_search)

    # First call — writes through to cache.
    r1 = symbol_resolver.resolve_and_cache("ENOVIX")
    assert r1["canonical_ticker"] == "ENVX"
    assert call_count["n"] == 1

    # Second call — same raw_input, should hit cache.
    r2 = symbol_resolver.resolve_and_cache("ENOVIX")
    assert r2["canonical_ticker"] == "ENVX"
    assert r2["cached"] is True
    assert call_count["n"] == 1  # external not hit again


def test_search_candidates_returns_tiered_results(monkeypatch):
    """The autocomplete endpoint should rank exact-ticker > name-prefix >
    substring > fuzzy and return the tier so the UI can highlight the
    strongest match."""
    from app.engines import symbol_resolver

    monkeypatch.setattr(
        "app.integrations.polygon.search_tickers",
        lambda q, limit=15: [
            {"symbol": "AAPB", "description": "GraniteShares 2x Long AAPL ETF"},
            {"symbol": "AAPL", "description": "Apple Inc"},
            {"symbol": "AAPLZ", "description": "Apple zillion thing"},
        ],
    )

    out = symbol_resolver.search_candidates("AAPL", limit=5)
    assert len(out) >= 2
    # First entry must be the exact match.
    assert out[0]["ticker"] == "AAPL"
    assert out[0]["match_tier"] == 1
    assert out[0]["confidence"] == 1.0


def test_search_candidates_prepends_known_local_exact_when_polygon_misses(db_engine, monkeypatch):
    """A clean known ticker must win even if provider autocomplete returns
    related ETFs/funds first and omits the common stock from the page."""
    from app.engines import symbol_resolver

    monkeypatch.setattr(symbol_resolver, "get_engine", lambda: db_engine)
    monkeypatch.setattr(symbol_resolver, "_is_known_locally", lambda ticker, conn: ticker == "JPM")
    monkeypatch.setattr(symbol_resolver, "_local_symbol_name", lambda ticker, conn: "JPMorgan Chase & Co.")
    monkeypatch.setattr(
        "app.integrations.polygon.search_tickers",
        lambda q, limit=15: [
            {"symbol": "BBAG", "description": "JPMorgan BetaBuilders Aggregate Bond ETF"},
            {"symbol": "JPMB", "description": "JPMorgan USD Emerging Markets Sovereign Bond ETF"},
        ],
    )

    out = symbol_resolver.search_candidates("JPM", limit=5)
    assert out[0]["ticker"] == "JPM"
    assert out[0]["match_tier"] == 1
    assert out[0]["name"] == "JPMorgan Chase & Co."
    assert {row["ticker"] for row in out[1:]} == {"BBAG", "JPMB"}


def test_search_candidates_empty_input():
    from app.engines import symbol_resolver
    assert symbol_resolver.search_candidates("") == []
    assert symbol_resolver.search_candidates("   ") == []


def test_external_search_prefers_exact_ticker_over_alphabetical(monkeypatch):
    """Regression: Polygon returns results sorted by ticker ASC. For
    query 'MSFT', the alphabetical first might be 'MSFD' (a Direxion
    bear ETF). The resolver must pick MSFT itself, not MSFD."""
    from app.engines import symbol_resolver

    monkeypatch.setattr(
        "app.integrations.polygon.search_tickers",
        lambda q, limit=15: [
            {"symbol": "MSFB", "description": "Some MSFT-related thing"},
            {"symbol": "MSFD", "description": "Direxion Daily MSFT Bear 1X ETF"},
            {"symbol": "MSFT", "description": "Microsoft Corp"},
            {"symbol": "MSFU", "description": "MSFT 2x Bull ETF"},
        ],
    )

    result = symbol_resolver._external_search("MSFT")
    assert result is not None
    assert result["canonical_ticker"] == "MSFT"
    assert result["confidence"] == 1.0  # exact match wins
    assert result["resolved_name"] == "Microsoft Corp"


def test_external_search_falls_back_to_name_match(monkeypatch):
    """No exact ticker — pick the result whose company name starts
    with the query."""
    from app.engines import symbol_resolver

    monkeypatch.setattr(
        "app.integrations.polygon.search_tickers",
        lambda q, limit=15: [
            {"symbol": "AABB", "description": "Asia Broadband Inc"},
            {"symbol": "AAPL", "description": "Apple Inc"},
            {"symbol": "AAPB", "description": "GraniteShares 2x Long AAPL Daily ETF"},
        ],
    )

    result = symbol_resolver._external_search("APPLE")
    assert result is not None
    assert result["canonical_ticker"] == "AAPL"
    assert result["confidence"] == 0.7  # name match
    assert "Apple Inc" in result["resolved_name"]


def test_resolve_unresolved_returns_null(db_engine, monkeypatch):
    from app.engines import symbol_resolver
    from app import db as db_module
    monkeypatch.setattr(db_module, "get_engine", lambda: db_engine)
    monkeypatch.setattr(symbol_resolver, "get_engine", lambda: db_engine)
    monkeypatch.setattr(symbol_resolver, "_external_search", lambda q: None)

    result = symbol_resolver.resolve_symbol("ZZZNOTAREALTHINGZZZ")
    assert result["canonical_ticker"] is None
    assert result["confidence"] == 0.0
    assert result["source"] == "unresolved"


def test_resolve_empty_input(db_engine, monkeypatch):
    from app.engines import symbol_resolver
    from app import db as db_module
    monkeypatch.setattr(db_module, "get_engine", lambda: db_engine)
    monkeypatch.setattr(symbol_resolver, "get_engine", lambda: db_engine)

    result = symbol_resolver.resolve_symbol("   ")
    assert result["canonical_ticker"] is None
    assert result["source"] == "empty"


def test_add_to_coverage_canonicalizes_company_name(db_engine, monkeypatch):
    """The user types 'APPLE'; we should persist AAPL in coverage_universe
    and the audit note should record the original input."""
    from app.engines import coverage_manager, symbol_resolver
    from app import db as db_module

    monkeypatch.setattr(db_module, "get_engine", lambda: db_engine)
    monkeypatch.setattr(coverage_manager, "get_engine", lambda: db_engine)
    monkeypatch.setattr(symbol_resolver, "get_engine", lambda: db_engine)
    monkeypatch.setattr(
        symbol_resolver,
        "_external_search",
        lambda q: {
            "canonical_ticker": "AAPL",
            "confidence": 0.7,
            "resolved_name": "Apple Inc",
            "source": "polygon",
        },
    )

    result = coverage_manager.add_to_coverage(
        user_id="test-user",
        symbol="APPLE",
        region="us",
        tier="discovery",
    )
    assert result.get("ok") is True

    # Verify what landed in coverage_universe.
    with db_engine.connect() as conn:
        row = conn.execute(text("""
            SELECT symbol, coverage_notes FROM coverage_universe
             WHERE user_id = 'test-user' AND removed_at IS NULL
             LIMIT 1
        """)).fetchone()
    assert row is not None
    d = dict(row._mapping)
    assert d["symbol"] == "AAPL"
    assert "APPLE" in (d["coverage_notes"] or "")


def test_add_to_coverage_passes_through_known_ticker(db_engine, monkeypatch):
    """Already-valid ticker should pass through with no canonicalization
    note added."""
    from app.engines import coverage_manager, symbol_resolver
    from app import db as db_module

    monkeypatch.setattr(db_module, "get_engine", lambda: db_engine)
    monkeypatch.setattr(coverage_manager, "get_engine", lambda: db_engine)
    monkeypatch.setattr(symbol_resolver, "get_engine", lambda: db_engine)

    # Pretend NVDA is in the local universe.
    monkeypatch.setattr(
        symbol_resolver, "_is_known_locally",
        lambda ticker, conn: ticker == "NVDA",
    )

    result = coverage_manager.add_to_coverage(
        user_id="test-user-2",
        symbol="NVDA",
        region="us",
        tier="discovery",
    )
    assert result.get("ok") is True
    with db_engine.connect() as conn:
        row = conn.execute(text("""
            SELECT symbol, coverage_notes FROM coverage_universe
             WHERE user_id = 'test-user-2' AND removed_at IS NULL
             LIMIT 1
        """)).fetchone()
    d = dict(row._mapping)
    assert d["symbol"] == "NVDA"
    # No "[resolved from ...]" annotation because the input was already canonical.
    assert "[resolved from" not in (d["coverage_notes"] or "")

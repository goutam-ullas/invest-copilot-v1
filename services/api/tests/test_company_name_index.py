"""Tests for company_name_index (S4)."""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.engines import company_name_index as cni
from app.migrations.runner import run_migrations


@pytest.fixture
def db_seeded(tmp_path, monkeypatch):
    """In-memory SQLite with symbol_entity_map seeded with the names
    short-seller titles commonly use."""
    eng = create_engine(f"sqlite:///{tmp_path/'cni.db'}")
    run_migrations(engine=eng)
    with eng.begin() as c:
        # Use a minimal direct INSERT; production has more fields.
        rows = [
            ("AAPL", "us", "Apple Inc.", "Apple"),
            ("CVNA", "us", "Carvana Co.", "Carvana"),
            ("RBLX", "us", "Roblox Corporation", "Roblox"),
            ("SMCI", "us", "Super Micro Computer, Inc.", "Super Micro Computer"),
            ("MULN", "us", "Mullen Automotive, Inc.", "Mullen Automotive"),
            ("NKLA", "us", "Nikola Corporation", "Nikola"),
            ("MPT", "us", "Medical Properties Trust, Inc.", "Medical Properties Trust"),
        ]
        for sym, region, cname, wiki in rows:
            c.execute(text("""
                INSERT INTO symbol_entity_map
                  (symbol, region, company_name, wikipedia_title, source)
                VALUES (:s, :r, :c, :w, 'test')
            """), {"s": sym, "r": region, "c": cname, "w": wiki})
    monkeypatch.setattr(cni, "get_engine", lambda: eng)
    # Reset module cache between tests
    cni._reset_index_for_tests()
    # Disable SEC fallback during tests so we don't hit the network
    import requests

    class _FakeRespFail:
        status_code = 404
        def json(self):  # pragma: no cover - never reached
            return {}

    monkeypatch.setattr(requests, "get", lambda *a, **kw: _FakeRespFail())
    return eng


def test_normalize_strips_corporate_suffixes():
    assert cni._normalize("Apple Inc.") == "apple"
    assert cni._normalize("Carvana Co.") == "carvana"
    assert cni._normalize("Roblox Corporation") == "roblox"
    assert cni._normalize("Super Micro Computer, Inc.") == "super micro computer"
    # Parenthetical content is dropped
    assert cni._normalize("Pfizer (NASDAQ: PFE)") == "pfizer"
    # Empty-safe
    assert cni._normalize("") == ""
    assert cni._normalize(None) == ""


# ── Hindenburg / Muddy Waters title patterns ──────────────────────────


def test_hindenburg_title_carvana_resolves(db_seeded):
    out = cni.match_companies_in_text(
        "Carvana: A Father-Son Accounting Grift For The Ages"
    )
    assert "CVNA" in out


def test_hindenburg_title_roblox_resolves(db_seeded):
    out = cni.match_companies_in_text(
        "Roblox: Inflated Key Metrics For Wall Street And A Pedophile Hellscape For Kids"
    )
    assert "RBLX" in out


def test_hindenburg_title_super_micro_resolves(db_seeded):
    out = cni.match_companies_in_text(
        "Super Micro: Fresh Evidence Of Accounting Manipulation, Sibling "
        "Self-Dealing And Sanctions Evasion"
    )
    assert "SMCI" in out


def test_known_symbols_filter_restricts_output(db_seeded):
    out = cni.match_companies_in_text(
        "Carvana: thesis", known_symbols=["AAPL", "NKLA"]
    )
    assert out == set()


def test_fuzzy_match_handles_brand_vs_legal_name(db_seeded):
    """Mullen vs 'Mullen Automotive' — fuzzy threshold should catch this."""
    out = cni.match_companies_in_text("Mullen: another EV fiasco")
    # The fuzzy match should resolve to MULN
    assert "MULN" in out


def test_multiple_companies_in_one_text(db_seeded):
    out = cni.match_companies_in_text(
        "We're short Apple and Nikola: both fraudsters."
    )
    assert "AAPL" in out
    assert "NKLA" in out


def test_empty_text_returns_empty_set(db_seeded):
    assert cni.match_companies_in_text("") == set()
    assert cni.match_companies_in_text(None) == set()  # type: ignore[arg-type]

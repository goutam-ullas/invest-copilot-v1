"""Funds must not be classified as equity.

The records below are the real ones, read out of production on 2026-08-25.
Two bugs were live in `classify_holdings`, both turning non-equity into
equity, and both reaching the transition path — where a bond fund counted as
equity computes a gap against the wrong sleeve and proposes selling the wrong
thing.

  1. `get_enriched_symbols` fills a missing sector with the literal string
     "Unknown", which is truthy. The heuristic asked "does it have a sector?"
     and so answered yes for everything.
  2. ETFs carry a `company_profiles` row (GLD's reads sector "Financial
     Services", industry "Asset Management"), so the operating-company
     fallback swept every fund into equity.
"""
from __future__ import annotations

import pytest

from app.engines.transition import path as P

# Exactly what production returns for each of these.
ENRICHMENT = {
    "GLD":    {"sector": "Unknown", "expense_ratio": 0.4,  "asset_class": "alternatives"},
    "AGGH":   {"sector": "Unknown", "expense_ratio": None, "asset_class": None},
    "AGG":    {"sector": "Unknown", "expense_ratio": 0.03, "asset_class": "fixed_income"},
    "VWRL.L": {"sector": "Unknown", "expense_ratio": None, "asset_class": None},
    "NVDA":   {"sector": "Technology", "industry": "Semiconductors",
               "expense_ratio": None, "asset_class": None},
    "BLK":    {"sector": "Financial Services", "industry": "Asset Management",
               "expense_ratio": None, "asset_class": None},
}

# Symbols that have a company_profiles row. Note GLD does and AGGH does not —
# that asymmetry is what made the two bugs look like one.
PROFILED = {"GLD", "NVDA", "BLK"}


@pytest.fixture(autouse=True)
def wired(monkeypatch):
    monkeypatch.setattr(
        "app.engines.symbol_enrichment.get_enriched_symbols",
        lambda symbols, *a, **k: {s: ENRICHMENT.get(s, {}) for s in symbols},
    )
    monkeypatch.setattr(P, "_profiled_companies", lambda syms: {s for s in syms if s in PROFILED})


def classify(*symbols):
    return P.classify_holdings(list(symbols))["classified"]


def test_a_gold_fund_is_not_equity():
    """GLD declares itself 'alternatives'. That does not map onto a sleeve, so
    it is unknown — it must not fall through to the company-profile fallback
    just because ETFs happen to have profile rows."""
    assert classify("GLD").get("GLD") != "global_equity"


def test_a_bond_fund_without_reference_data_is_not_equity():
    """AGGH's only 'sector' is the string 'Unknown'."""
    assert classify("AGGH").get("AGGH") != "global_equity"


def test_an_unknown_fund_is_unknown_rather_than_guessed():
    result = P.classify_holdings(["GLD", "AGGH", "VWRL.L"])
    assert result["classified"] == {}
    assert set(result["unclassified"]) == {"GLD", "AGGH", "VWRL.L"}


def test_a_fund_that_declares_a_mappable_class_still_works():
    assert classify("AGG")["AGG"] == "nominal_bonds"


def test_an_operating_company_is_still_equity():
    """The fix must not cost the thing the fallback existed for."""
    assert classify("NVDA")["NVDA"] == "global_equity"


def test_a_real_asset_manager_is_still_equity():
    """BLK has exactly the sector and industry FMP gives an ETF, and is a
    company. Excluding funds by industry label would have broken this, which
    is why the discriminator is the declared asset class instead."""
    assert classify("BLK")["BLK"] == "global_equity"


def test_the_unknown_sentinel_is_not_a_sector():
    for sentinel in ("Unknown", "unknown", "N/A", "", "-", None):
        assert P._known(sentinel) is False, sentinel
    assert P._known("Technology") is True


def test_a_mixed_book_lands_where_it_should():
    result = P.classify_holdings(["NVDA", "AGG", "GLD", "BLK"])
    assert result["classified"] == {
        "NVDA": "global_equity",
        "AGG": "nominal_bonds",
        "BLK": "global_equity",
    }
    assert result["unclassified"] == ["GLD"]

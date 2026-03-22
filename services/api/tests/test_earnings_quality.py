# tests/test_earnings_quality.py
"""Tests for extended forensic signals: earnings quality + capital allocation."""
from __future__ import annotations

import pytest
from app.engines.forensic_signals import (
    compute_earnings_quality_extended,
    compute_capital_allocation,
)


def _base_facts(**overrides) -> dict:
    """Build a minimal facts dict with sensible defaults."""
    facts = {
        "revenue_t": 100_000,
        "revenue_t1": 90_000,
        "ni_t": 10_000,
        "ni_t1": 8_000,
        "cfo_t": 12_000,
        "cfo_t1": 9_000,
        "assets_t": 200_000,
        "assets_t1": 180_000,
        "receivables_t": 15_000,
        "receivables_t1": 12_000,
        "cogs_t": 60_000,
        "inventory_t": 8_000,
        "inventory_t1": 7_500,
        "goodwill_t": 30_000,
        "shares_t": 1_000,
        "shares_t1": 1_000,
        "diluted_shares_t": 1_050,
        "diluted_shares_t1": 1_020,
        "deferred_revenue_t": 5_000,
        "deferred_revenue_t1": 4_000,
        "dividends_paid_t": 3_000,
        "buybacks_t": 5_000,
        "capex_t": 8_000,
        "capex_t1": 7_000,
        "ca_t": 50_000,
        "cl_t": 30_000,
        "cash_t": 20_000,
        "std_t": 5_000,
        "dep_t": 10_000,
        "gross_profit_t": 40_000,
    }
    facts.update(overrides)
    return facts


# --- Earnings quality extended ---


class TestEarningsQualityExtended:
    def test_cash_conversion_ratio(self):
        out = compute_earnings_quality_extended(_base_facts())
        assert out is not None
        # CFO=12000, NI=10000 → ratio=1.2
        assert out["cash_conversion_ratio"] == pytest.approx(1.2, rel=0.01)

    def test_cash_conversion_negative_ni(self):
        out = compute_earnings_quality_extended(_base_facts(ni_t=-5000))
        # Negative NI → ratio is negative (CFO / -NI)
        assert out["cash_conversion_ratio"] == pytest.approx(-2.4, rel=0.01)

    def test_receivables_vs_revenue_growth(self):
        out = compute_earnings_quality_extended(_base_facts())
        # AR growth = 15000/12000 - 1 = 0.25, Rev growth = 100000/90000 - 1 = 0.111
        # Diff = 0.25 - 0.111 = 0.139 (red flag: AR growing faster)
        assert out["receivables_vs_revenue_growth"] is not None
        assert out["receivables_vs_revenue_growth"] > 0.1

    def test_receivables_none_when_missing(self):
        out = compute_earnings_quality_extended(_base_facts(receivables_t=None))
        assert out["receivables_vs_revenue_growth"] is None

    def test_inventory_days(self):
        out = compute_earnings_quality_extended(_base_facts())
        # inventory=8000, COGS=60000 → days = 8000 / (60000/365) = 48.7
        assert out["inventory_days"] is not None
        assert 45 < out["inventory_days"] < 52

    def test_inventory_trend_building(self):
        out = compute_earnings_quality_extended(_base_facts(inventory_t=10_000, inventory_t1=7_000))
        assert out["inventory_trend"] == "building"

    def test_inventory_trend_declining(self):
        out = compute_earnings_quality_extended(_base_facts(inventory_t=5_000, inventory_t1=7_000))
        assert out["inventory_trend"] == "declining"

    def test_inventory_trend_stable(self):
        out = compute_earnings_quality_extended(_base_facts(inventory_t=7_600, inventory_t1=7_500))
        assert out["inventory_trend"] == "stable"

    def test_goodwill_pct_assets(self):
        out = compute_earnings_quality_extended(_base_facts())
        # goodwill=30000, assets=200000 → 15%
        assert out["goodwill_pct_assets"] == pytest.approx(0.15, rel=0.01)

    def test_share_dilution(self):
        out = compute_earnings_quality_extended(_base_facts())
        # diluted: 1050/1020 - 1 = 0.0294
        assert out["share_dilution_1y"] is not None
        assert out["share_dilution_1y"] > 0

    def test_deferred_revenue_growth(self):
        out = compute_earnings_quality_extended(_base_facts())
        # 5000/4000 - 1 = 0.25
        assert out["deferred_revenue_growth"] == pytest.approx(0.25, rel=0.01)

    def test_returns_none_on_missing_critical(self):
        # No revenue → still returns partial (not None, since we handle each independently)
        out = compute_earnings_quality_extended(_base_facts(revenue_t=None, revenue_t1=None))
        assert out is not None
        assert out["receivables_vs_revenue_growth"] is None


# --- Capital allocation ---


class TestCapitalAllocation:
    def test_buyback_yield(self):
        out = compute_capital_allocation(_base_facts(), market_cap=500_000)
        assert out is not None
        # buybacks=5000, market_cap=500000 → 0.01
        assert out["buyback_yield"] == pytest.approx(0.01, rel=0.01)

    def test_buyback_yield_none_without_market_cap(self):
        out = compute_capital_allocation(_base_facts(), market_cap=None)
        assert out["buyback_yield"] is None

    def test_dividend_sustainability(self):
        out = compute_capital_allocation(_base_facts(), market_cap=500_000)
        # FCF = CFO(12000) - CapEx(8000) = 4000, dividends=3000 → 1.33
        assert out["dividend_sustainability"] == pytest.approx(1.33, rel=0.05)

    def test_capex_intensity(self):
        out = compute_capital_allocation(_base_facts(), market_cap=500_000)
        # capex=8000, revenue=100000 → 0.08
        assert out["capex_intensity"] == pytest.approx(0.08, rel=0.01)

    def test_capex_trend_investing(self):
        out = compute_capital_allocation(_base_facts(capex_t=12_000, capex_t1=7_000), market_cap=500_000)
        assert out["capex_trend"] == "investing"

    def test_capex_trend_cutting(self):
        out = compute_capital_allocation(_base_facts(capex_t=4_000, capex_t1=7_000), market_cap=500_000)
        assert out["capex_trend"] == "cutting"

    def test_capex_trend_maintaining(self):
        out = compute_capital_allocation(_base_facts(capex_t=7_200, capex_t1=7_000), market_cap=500_000)
        assert out["capex_trend"] == "maintaining"

    def test_tsr_components(self):
        out = compute_capital_allocation(_base_facts(), market_cap=500_000)
        assert "tsr_components" in out
        assert "buyback_yield" in out["tsr_components"]
        assert "dividend_yield" in out["tsr_components"]
        assert "net_margin" in out["tsr_components"]

    def test_returns_none_on_all_missing(self):
        out = compute_capital_allocation({}, market_cap=None)
        assert out is not None
        assert out["buyback_yield"] is None
        assert out["capex_intensity"] is None

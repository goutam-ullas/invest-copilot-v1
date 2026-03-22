# tests/test_reverse_dcf.py
"""Tests for reverse DCF implied growth rate computation."""
from __future__ import annotations

import pytest
from app.engines.analyst import _compute_valuation_signals


def _make_inputs(price=200.0, market_cap=3_000_000_000_000, fcf=100_000_000_000, **overrides):
    """Build minimal inputs for _compute_valuation_signals."""
    screen_row = {
        "symbol": "TEST",
        "market_cap": market_cap,
        "pe_fwd": 25.0,
        "ps_fwd": 7.0,
        "ev_ebitda": 18.0,
        "vol_1y": 0.25,
        **(overrides.get("screen", {})),
    }
    price_snapshot = {"price": price}
    profit = fcf * 0.9 if fcf is not None else None
    facts_out = {
        "facts": {
            "latest": {
                "fcf": fcf,
                "profit": profit,
            },
            "profit": {"points": [{"value": profit}] if profit else []},
        }
    }
    return screen_row, facts_out, price_snapshot


class TestReverseDCF:
    def test_implied_growth_computed(self):
        screen_row, facts_out, price_snapshot = _make_inputs()
        result = _compute_valuation_signals(
            screen_row=screen_row,
            facts_out=facts_out,
            price_snapshot=price_snapshot,
        )
        assert "reverse_dcf_implied_growth" in result
        assert result["reverse_dcf_implied_growth"] is not None
        # Should be a reasonable growth rate between -5% and 30%
        assert -0.05 <= result["reverse_dcf_implied_growth"] <= 0.30

    def test_high_price_implies_high_growth(self):
        """A stock trading at a high multiple implies high growth expectation."""
        # High price relative to FCF → market expects high growth
        screen_row, facts_out, price_snapshot = _make_inputs(
            price=300.0,
            market_cap=4_500_000_000_000,
            fcf=50_000_000_000,
        )
        result = _compute_valuation_signals(
            screen_row=screen_row, facts_out=facts_out, price_snapshot=price_snapshot,
        )
        g_high = result["reverse_dcf_implied_growth"]

        # Low price relative to FCF → market expects low growth
        screen_row2, facts_out2, price_snapshot2 = _make_inputs(
            price=100.0,
            market_cap=1_500_000_000_000,
            fcf=150_000_000_000,
        )
        result2 = _compute_valuation_signals(
            screen_row=screen_row2, facts_out=facts_out2, price_snapshot=price_snapshot2,
        )
        g_low = result2["reverse_dcf_implied_growth"]

        assert g_high is not None and g_low is not None
        assert g_high > g_low  # Higher price → higher implied growth

    def test_no_fcf_returns_none(self):
        screen_row, facts_out, price_snapshot = _make_inputs(fcf=None)
        facts_out["facts"]["latest"]["fcf"] = None
        result = _compute_valuation_signals(
            screen_row=screen_row, facts_out=facts_out, price_snapshot=price_snapshot,
        )
        assert result["reverse_dcf_implied_growth"] is None

    def test_negative_fcf_returns_none(self):
        screen_row, facts_out, price_snapshot = _make_inputs(fcf=-50_000_000_000)
        facts_out["facts"]["latest"]["fcf"] = -50_000_000_000
        result = _compute_valuation_signals(
            screen_row=screen_row, facts_out=facts_out, price_snapshot=price_snapshot,
        )
        assert result["reverse_dcf_implied_growth"] is None

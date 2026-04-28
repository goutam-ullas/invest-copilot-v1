"""Tests for the asset-class classifier (Phase 7.55-D1)."""
from __future__ import annotations

import pytest

from app.data.asset_class import (
    classify_symbol,
    bond_shock,
    is_bond,
    is_cash,
    RATES_DURATION,
    CREDIT_DURATION,
)


# ---------------------------------------------------------------------------
# Classification (no DB connection — falls back to hardcoded table)
# ---------------------------------------------------------------------------


def test_classify_treasury_bond_etfs():
    for sym in ("AGG", "BND", "IEF", "TLT", "SHY", "TIP", "GOVT"):
        assert classify_symbol(sym) == "bond_treasury", sym


def test_classify_cash_equivalents():
    for sym in ("BIL", "SHV", "SGOV"):
        assert classify_symbol(sym) == "cash", sym


def test_classify_ig_corp():
    for sym in ("LQD", "VCIT", "VCSH", "VCLT"):
        assert classify_symbol(sym) == "bond_ig", sym


def test_classify_hy_corp():
    for sym in ("HYG", "JNK", "USHY"):
        assert classify_symbol(sym) == "bond_hy", sym


def test_classify_commodity():
    for sym in ("GLD", "SLV", "USO"):
        assert classify_symbol(sym) == "commodity", sym


def test_classify_intl_equity():
    for sym in ("VXUS", "EFA", "EEM", "IEFA"):
        assert classify_symbol(sym) == "intl_equity", sym


def test_unknown_symbol_defaults_to_equity():
    assert classify_symbol("RANDOMSTOCK") == "equity"
    assert classify_symbol("AAPL") == "equity"
    assert classify_symbol("") == "equity"


def test_case_insensitivity():
    assert classify_symbol("agg") == "bond_treasury"
    assert classify_symbol("  Tlt  ") == "bond_treasury"


# ---------------------------------------------------------------------------
# Bond shock math
# ---------------------------------------------------------------------------


def test_bond_shock_treasury_rate_spike():
    """AGG (D≈6) under +200bp rates: ~-12% loss. No credit move."""
    s = bond_shock("AGG", rates_bp=200, credit_bp=0)
    assert s == pytest.approx(-0.12, abs=0.005)


def test_bond_shock_treasury_rates_drop_in_recession():
    """TLT (D=17) under -100bp rates (flight to quality): ~+17% gain."""
    s = bond_shock("TLT", rates_bp=-100, credit_bp=0)
    assert s == pytest.approx(0.17, abs=0.01)


def test_bond_shock_hy_credit_widening():
    """HYG (rate D=4 + credit D=4) under -50bp rates and +250bp spread:
    ~+0.2% rate gain, ~-10% credit loss → ~-9.8% net."""
    s = bond_shock("HYG", rates_bp=-50, credit_bp=250)
    rates_part = -4.0 * -50 / 10000  # +0.02
    credit_part = -4.0 * 250 / 10000  # -0.10
    expected = rates_part + credit_part
    assert s == pytest.approx(expected, abs=0.005)


def test_bond_shock_ig_combined():
    """LQD (rate D=8.5 + credit D=8) under +100bp rates and +75bp
    spread: rate piece -8.5%, credit piece -6%, total ~-14.5%."""
    s = bond_shock("LQD", rates_bp=100, credit_bp=75)
    expected = -(8.5 * 100 + 8.0 * 75) / 10000
    assert s == pytest.approx(expected, abs=0.005)


def test_bond_shock_unknown_symbol_uses_default():
    """Unknown bond ETF gets D=5, credit D=0.5."""
    s = bond_shock("OBSCUREBONDETF", rates_bp=100, credit_bp=0)
    assert s == pytest.approx(-0.05, abs=0.005)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def test_is_bond_returns_true_for_all_bond_classes():
    assert is_bond("bond_treasury")
    assert is_bond("bond_ig")
    assert is_bond("bond_hy")
    assert not is_bond("equity")
    assert not is_bond("cash")
    assert not is_bond("commodity")


def test_is_cash():
    assert is_cash("cash")
    assert not is_cash("bond_treasury")

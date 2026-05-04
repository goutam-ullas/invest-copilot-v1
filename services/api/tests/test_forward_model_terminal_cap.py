"""Damodaran-aligned terminal-growth cap — fires when input g > rf,
no-op when g ≤ rf, persisted in scenario output for audit."""
from __future__ import annotations

import pytest


def _baseline_historical():
    """Minimal historical input shape that _project_scenario expects."""
    return {
        "revenue_ttm": 100_000_000_000,
        "revenue_history": [80e9, 88e9, 95e9, 100e9],
        "ebitda_margin_history": [0.20, 0.22, 0.23, 0.24],
        "ebitda_margin_avg": 0.225,
        "ebitda_margin_latest": 0.24,
        "ebitda_margin_trend": 0.01,
        "rev_cagr_5y": 0.10,
        "rev_std_dev": 0.05,
        "capex_pct_rev_avg": 0.05,
        "nwc_delta_approx": 0.0,
        "effective_tax_rate": 0.21,
        "share_growth_annual": 0.0,
        "shares_outstanding": 1_000_000_000,
        "total_debt": 0,
        "cash_and_equivalents": 0,
        "years_available": 5,
    }


def test_terminal_cap_fires_when_g_exceeds_rf():
    from app.engines.forward_model import _project_scenario
    historical = _baseline_historical()
    # Force g=0.05 via assumption; rf=0.042 should cap it.
    out = _project_scenario(
        historical=historical, scenario="base", consensus_anchor=None,
        wacc=0.10, risk_free=0.042,
        assumptions={"terminal_growth": 0.05},
    )
    assert out["terminal_growth_capped_at_rf"] is True
    assert out["terminal_growth_requested"] == pytest.approx(0.05)
    assert out["terminal_growth"] == pytest.approx(0.042, abs=1e-3)


def test_terminal_cap_noop_when_g_below_rf():
    from app.engines.forward_model import _project_scenario
    historical = _baseline_historical()
    # g=0.025, rf=0.042 — no clamp.
    out = _project_scenario(
        historical=historical, scenario="base", consensus_anchor=None,
        wacc=0.10, risk_free=0.042,
        assumptions={"terminal_growth": 0.025},
    )
    assert out["terminal_growth_capped_at_rf"] is False
    assert out["terminal_growth_requested"] == pytest.approx(0.025)
    assert out["terminal_growth"] == pytest.approx(0.025, abs=1e-3)


def test_terminal_cap_noop_when_risk_free_omitted_falls_back_to_module_default():
    """If caller omits risk_free, _project_scenario uses WACC_RISK_FREE
    (module default 0.042). g=0.025 < 0.042 → no clamp."""
    from app.engines.forward_model import _project_scenario
    historical = _baseline_historical()
    out = _project_scenario(
        historical=historical, scenario="base", consensus_anchor=None,
        wacc=0.10,  # risk_free omitted on purpose
        assumptions={"terminal_growth": 0.025},
    )
    assert out["terminal_growth_capped_at_rf"] is False


def test_terminal_cap_records_effective_value_not_requested():
    """Output's `terminal_growth` field publishes the *effective* (capped)
    value used in the math; downstream consumers don't accidentally read
    the requested-but-rejected value. NVDA's audit case: g=0.045
    requested, rf=0.042 → effective should be 0.042."""
    from app.engines.forward_model import _project_scenario
    historical = _baseline_historical()
    out = _project_scenario(
        historical=historical, scenario="base", consensus_anchor=None,
        wacc=0.10, risk_free=0.042,
        assumptions={"terminal_growth": 0.045},
    )
    assert out["terminal_growth_requested"] == pytest.approx(0.045)
    # `terminal_growth` is the effective (capped) value, not the requested one.
    assert out["terminal_growth"] != pytest.approx(0.045)
    assert out["terminal_growth"] <= 0.042 + 1e-3

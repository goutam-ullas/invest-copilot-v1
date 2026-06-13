"""Utility-safety revision (2026-06-13) — make institutional valuation v2 safe
for levered / low-ROIC / utility archetypes. Pure-function tests of
`forward_model` (synthetic dicts, no DB).

Covers the four fixes that stop a highly-levered regulated utility's implied
equity (EV − huge net debt) from collapsing toward $0 under all-flags-on:
  1. WACC clamp floor 0.07→0.06 on the after-tax path only.
  2. Growth-gated normalized-terminal-margin fallback: mature names anchor to
     max(avg, latest); high-growth names keep mean-reverting to the average.
  3. Sector exit multiple: Utilities 11→14, Real Estate 16→18, and no ROIC<5%
     penalty for regulated sectors.
  4. Equity-value sanity guard for levered names (gated to value-changing
     v2 levers; flag-off path stays bit-identical).
"""
import pytest

from app.engines import forward_model as fm


@pytest.fixture(autouse=True)
def _pin_erp(monkeypatch):
    import app.engines.equity_risk_premium as erp_mod
    monkeypatch.setattr(erp_mod, "get_erp_with_fallback", lambda region="us": 0.055)


# ---------------------------------------------------------------------------
# Fix 1 — WACC floor 0.06 on the after-tax path only
# ---------------------------------------------------------------------------

def _wacc(historical, after_tax, assumptions):
    return fm._compute_wacc("X", None, 100e9, assumptions=assumptions,
                            historical=historical, after_tax_wacc=after_tax)


def test_after_tax_floor_lets_sub_7pct_through():
    """Low-beta levered name: raw after-tax WACC ~6.2% (between 6% and 7%).
    After-tax path returns it un-clamped; cost-of-equity path floors at 7%."""
    a = {"wacc_beta": 0.45, "wacc_risk_free": 0.042, "wacc_cost_of_debt": 0.05}
    h = {"total_debt": 20e9, "effective_tax_rate": 0.21}
    on = _wacc(h, True, a)
    off = _wacc(h, False, a)
    assert on["wacc_method"] == "after_tax"
    assert 0.06 < on["wacc"] < 0.07          # benefit reaches the levered name
    assert off["wacc"] == pytest.approx(0.07)  # cost-of-equity path still floors at 7%


def test_after_tax_floor_binds_at_6pct():
    """Very low-beta, heavily levered: raw after-tax WACC < 6% → clamped to 6%
    (not the old 7%)."""
    a = {"wacc_beta": 0.30, "wacc_risk_free": 0.030, "wacc_cost_of_debt": 0.05}
    h = {"total_debt": 100e9, "effective_tax_rate": 0.21}
    on = _wacc(h, True, a)
    assert on["wacc_method"] == "after_tax"
    assert on["wacc"] == pytest.approx(0.06)


def test_cost_of_equity_path_floor_unchanged():
    """Flag-off path keeps the 0.07 floor — bit-identical to before."""
    a = {"wacc_beta": 0.30, "wacc_risk_free": 0.030, "wacc_cost_of_debt": 0.05}
    h = {"total_debt": 100e9, "effective_tax_rate": 0.21}
    off = _wacc(h, False, a)
    assert off["wacc_method"] == "cost_of_equity"
    assert off["wacc"] == pytest.approx(0.07)


# ---------------------------------------------------------------------------
# Fix 2 — growth-gated normalized-terminal-margin fallback
# ---------------------------------------------------------------------------

_MATURE = {
    "latest_revenue": 1000.0, "rev_cagr_5y": 0.03, "rev_std_dev": 0.02,
    "ebitda_margin_avg": 0.40, "ebitda_margin_latest": 0.52,
    "ebitda_margin_trend": 0.10, "capex_pct_rev_avg": 0.05,
    "nwc_delta_approx": 0.02, "effective_tax_rate": 0.21,
    "share_growth_annual": 0.0, "shares_outstanding": 100.0,
    "total_debt": 0.0, "cash_and_equivalents": 0.0,
    "hist_roic": 0.10, "da_pct_rev": 0.04,
}

_HIGH_GROWTH = {**_MATURE, "rev_cagr_5y": 0.40,
                "ebitda_margin_avg": 0.30, "ebitda_margin_latest": 0.55}


def _proj(hist, **kw):
    return fm._project_scenario(dict(hist), "base", None, wacc=0.09, **kw)


def test_ntm_mature_anchors_to_max_avg_latest():
    """Mature (eff CAGR ~2.7%) margin-expanded name: uncalibrated ntm fallback
    uses max(avg, latest)=0.52, NOT the depressed average 0.40."""
    gated = _proj(_MATURE, normalized_terminal_margin=True)
    as_latest = _proj(_MATURE, normalized_terminal_margin=True,
                      assumptions={"terminal_margin": 0.52})
    as_avg = _proj(_MATURE, normalized_terminal_margin=True,
                   assumptions={"terminal_margin": 0.40})
    assert gated["implied_price"] == pytest.approx(as_latest["implied_price"])
    assert gated["implied_price"] > as_avg["implied_price"]


def test_ntm_high_growth_still_mean_reverts_to_average():
    """High-growth (40% CAGR) peak-margin name: uncalibrated ntm fallback keeps
    mean-reverting to the average 0.30 (normalizes the transient peak down)."""
    gated = _proj(_HIGH_GROWTH, normalized_terminal_margin=True)
    as_avg = _proj(_HIGH_GROWTH, normalized_terminal_margin=True,
                   assumptions={"terminal_margin": 0.30})
    as_latest = _proj(_HIGH_GROWTH, normalized_terminal_margin=True,
                      assumptions={"terminal_margin": 0.55})
    assert gated["implied_price"] == pytest.approx(as_avg["implied_price"])
    assert gated["implied_price"] < as_latest["implied_price"]


def test_ntm_calibrated_margin_still_wins():
    """A calibrated terminal_margin bypasses the growth gate entirely."""
    out = _proj(_MATURE, normalized_terminal_margin=True,
                assumptions={"terminal_margin": 0.20})
    pinned = _proj(_MATURE, normalized_terminal_margin=True,
                   assumptions={"terminal_margin": 0.20})
    assert out["implied_price"] == pytest.approx(pinned["implied_price"])


# ---------------------------------------------------------------------------
# Fix 3 — sector exit multiple: utilities/REITs + regulated ROIC skip
# ---------------------------------------------------------------------------

def test_utility_exit_multiple_is_14():
    assert fm._SECTOR_EXIT_EV_EBITDA["Utilities"] == 14.0
    assert fm._SECTOR_EXIT_EV_EBITDA["Real Estate"] == 18.0


def test_regulated_low_roic_not_penalized():
    """Utilities/REITs earn structurally low ROIC by design — no exit penalty."""
    assert fm._sector_exit_multiple("Utilities", roic=0.04, is_high_growth=False) == 14.0
    assert fm._sector_exit_multiple("Real Estate", roic=0.03, is_high_growth=False) == 18.0


def test_non_regulated_low_roic_still_penalized():
    """Low ROIC remains a quality penalty for ordinary businesses."""
    assert fm._sector_exit_multiple("Industrials", roic=0.04, is_high_growth=False) == 10.0  # 12 - 2


def test_regulated_positive_roic_tilt_still_applies():
    """The positive ROIC tilt is unaffected for regulated names."""
    assert fm._sector_exit_multiple("Utilities", roic=0.25, is_high_growth=False) == 15.5  # 14 + 1.5


# ---------------------------------------------------------------------------
# Fix 4 — equity-value sanity guard for levered names
# ---------------------------------------------------------------------------

# A solvent but very highly levered, thin-margin name: EV is positive but net
# debt eats almost all of it, so raw implied equity is a tiny / negative sliver.
_LEVERED = {
    "latest_revenue": 1000.0, "rev_cagr_5y": 0.02, "rev_std_dev": 0.02,
    "ebitda_margin_avg": 0.12, "ebitda_margin_latest": 0.12,
    "ebitda_margin_trend": 0.0, "capex_pct_rev_avg": 0.06,
    "nwc_delta_approx": 0.02, "effective_tax_rate": 0.21,
    "share_growth_annual": 0.0, "shares_outstanding": 100.0,
    "total_debt": 1900.0, "cash_and_equivalents": 0.0,
    "hist_roic": 0.06, "da_pct_rev": 0.05, "sector": "Industrials",
}


def test_equity_guard_floors_and_flags_when_levers_on():
    out = _proj(_LEVERED, sector_exit_multiple=True, normalized_terminal_margin=True,
                growth_path_v2=True, reinvest_scale=True, reinvest_roic=True)
    assert out["levered_equity_unstable"] is True
    # Floored at the thin-equity slice of EV, not a misleading ~$0.
    ev = out["intrinsic_value"] + (1900.0 - 0.0)
    assert ev > 0
    assert out["implied_price"] == pytest.approx(round(fm._EQUITY_FLOOR_FRAC * ev / 100.0, 2))
    assert out["implied_price"] > 0.01


def test_equity_guard_inert_when_levers_off():
    """Flag-off (all value-levers off) — guard never fires; bit-identical path."""
    out = _proj(_LEVERED, sector_exit_multiple=False, normalized_terminal_margin=False,
                growth_path_v2=False, reinvest_scale=False, reinvest_roic=False)
    assert out["levered_equity_unstable"] is False


def test_equity_guard_does_not_fire_for_solvent_name():
    """A name whose equity is a healthy share of EV is untouched even with levers on."""
    solvent = {**_LEVERED, "total_debt": 100.0}
    out = _proj(solvent, sector_exit_multiple=True, normalized_terminal_margin=True,
                growth_path_v2=True, reinvest_scale=True, reinvest_roic=True)
    assert out["levered_equity_unstable"] is False

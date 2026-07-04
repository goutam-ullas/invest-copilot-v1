# tests/test_driver_reprice.py
"""Phase A — the "form your own view" driver-override re-price bridge.

The bridge (driver_reprice.reprice_with_driver_adjustments) is pure reuse of the
engine internals (assemble_prior → _apply_posterior_to_prior → run_dcf_distribution
→ calibration+winsor tail → decompose). These tests monkeypatch assemble_prior with
a SYNTHETIC invertible prior so the DETERMINISTIC MC-DCF runs without prod data; the
real prior→reprice path is PG-validated on prod separately.
"""
from __future__ import annotations

import pytest

from app.engines.expectations import driver_reprice as DR


def _synthetic_prior(g25_mean=0.10, margin_mean=0.20, wacc_base=0.09):
    return {
        "ok": True, "invertible": True, "symbol": "TEST", "region": "us",
        "sector": "Technology", "spot": 100.0, "cohort_key": "Technology|d5|q4",
        "wacc": wacc_base,
        "ctx": {"rev0": 1.0e10, "margin_start": 0.18, "capex": 0.04, "nwc": 0.02,
                "tax": 0.21, "net_debt": 0.0, "shares": 1.0e9, "wacc": wacc_base,
                "g_term": 0.025, "midyear": True, "spot": 100.0},
        "params": {
            "growth_y1": {"mean": 0.08, "sd": 0.05},
            "growth_2_5": {"mean": g25_mean, "sd": 0.06, "r_direct": 0.0},
            "margin": {"mstar_mean": margin_mean, "mstar_sd": 0.04,
                       "op_leverage_beta": 0.0, "ramp_years": 5.0},
            "terminal": {"g_mean": 0.025, "g_sd": 0.004, "cap": 0.045,
                         "exit_multiple": 14.0, "exit_multiple_sd": 0.18,
                         "is_high_growth": False},
            "wacc": {"base": wacc_base, "erp": 0.055, "beta": 1.0, "rf": 0.045,
                     "size_premium": 0.0},
        },
        "glide": {"target": 0.025},
        "rerating": {"annual": 0.0},
        "carry": {"annual": 0.01},
        "_detail": {},
    }


@pytest.fixture
def on(db_engine, monkeypatch):
    """Engine on + assemble_prior returns the synthetic prior; get_engine → test DB.

    Widen the FV winsor bands so the synthetic prior's fair value (which is NOT
    inversion-anchored near spot the way a real prior is) isn't floored/capped —
    these directional tests check the DRIVER application, not the winsor behaviour.
    """
    monkeypatch.setenv("XE_REPRICE_ENABLED", "1")
    for k in ("XE_FV_CLAMP_LO", "XE_FV_FINAL_CLAMP_LO"):
        monkeypatch.setenv(k, "0.001")
    for k in ("XE_FV_CLAMP_HI", "XE_FV_FINAL_CLAMP_HI"):
        monkeypatch.setenv(k, "1000")
    monkeypatch.setattr(DR.prior_assembler, "assemble_prior",
                        lambda *a, **k: _synthetic_prior())
    return db_engine


def _p50(res):
    return ((res.get("user") or {}).get("quantiles") or {}).get("p50")


def test_ship_dark_when_flag_off(db_engine, monkeypatch):
    monkeypatch.delenv("XE_REPRICE_ENABLED", raising=False)
    r = DR.reprice_with_driver_adjustments("TEST", {"growth_2_5": 0.15})
    assert r["ok"] is True and r["invertible"] is False and r["reason"] == "ship_dark"


def test_no_override_reproduces_baseline(on):
    r = DR.reprice_with_driver_adjustments("TEST", {})
    assert r["ok"] is True and r["invertible"] is True
    assert _p50(r) and _p50(r) > 0
    assert r["applied_overrides"] == {} and r["clamped"] == {}


def test_raise_growth_raises_p50(on):
    base = _p50(DR.reprice_with_driver_adjustments("TEST", {}))
    up = _p50(DR.reprice_with_driver_adjustments("TEST", {"growth_2_5": 0.20}))
    assert up > base  # more medium-term growth → higher fair value


def test_higher_wacc_lowers_p50(on):
    base = _p50(DR.reprice_with_driver_adjustments("TEST", {}))
    hi = _p50(DR.reprice_with_driver_adjustments("TEST", {"wacc": 0.13}))
    assert hi < base  # a higher discount rate → lower fair value


def test_clamp_records_absurd_margin(on):
    r = DR.reprice_with_driver_adjustments("TEST", {"margin": 5.0})
    assert "margin" in r["clamped"]
    assert r["applied_overrides"]["margin"] == 0.60  # rail hi


def test_terminal_capped_at_rf(on):
    r = DR.reprice_with_driver_adjustments("TEST", {"terminal": 0.20})
    assert "terminal" in r["clamped"] and "risk-free" in r["clamped"]["terminal"]
    assert r["applied_overrides"]["terminal"] == 0.045  # the prior's cap


def test_determinism_same_seed(on):
    a = DR.reprice_with_driver_adjustments("TEST", {"growth_2_5": 0.14}, seed=7)
    b = DR.reprice_with_driver_adjustments("TEST", {"growth_2_5": 0.14}, seed=7)
    assert (a["user"]["quantiles"]) == (b["user"]["quantiles"])


def test_sigma_units(on):
    # +2σ on growth_2_5 (prior sd 0.06) → mean 0.10 + 2×0.06 = 0.22
    r = DR.reprice_with_driver_adjustments("TEST", {"growth_2_5": 2.0}, units="sigma")
    assert abs(r["applied_overrides"]["growth_2_5"] - 0.22) < 1e-6
    assert r["sigma_distance"]["growth_2_5"] == 2.0


def test_non_invertible_passthrough(db_engine, monkeypatch):
    monkeypatch.setenv("XE_REPRICE_ENABLED", "1")
    monkeypatch.setattr(DR.prior_assembler, "assemble_prior",
                        lambda *a, **k: {"ok": True, "invertible": False,
                                         "reason": "sector_not_fcf_invertible"})
    r = DR.reprice_with_driver_adjustments("JPM", {"growth_2_5": 0.15})
    assert r["ok"] is True and r["invertible"] is False
    assert r["reason"] == "sector_not_fcf_invertible"


def test_decomposition_and_deltas_present(on):
    r = DR.reprice_with_driver_adjustments("TEST", {"growth_2_5": 0.14})
    er = r["user"]["expected_return"]
    assert isinstance(er, dict)
    assert "upside_pct" in r["deltas"]  # spot known → upside computed

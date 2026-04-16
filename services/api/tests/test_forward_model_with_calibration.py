"""Level-1 integration: `_project_scenario` and `_compute_wacc` should read
per-call assumptions (calibrated row) when provided and fall back cleanly
to module globals when not.

The critical property these tests enforce: **flag off ⇔ no behavioural
change**. Anything else is a regression.
"""
from __future__ import annotations

import pytest


# Canned historical shape that `_project_scenario` expects
def _mk_hist(**overrides):
    base = {
        "rev_cagr_5y": 0.10,
        "rev_std_dev": 0.05,
        "ebitda_margin_avg": 0.20,
        "ebitda_margin_latest": 0.20,
        "ebitda_margin_trend": 0.0,
        "capex_pct_rev_avg": 0.05,
        "nwc_delta_approx": 0.02,
        "effective_tax_rate": 0.21,
        "share_growth_annual": 0.0,
        "latest_revenue": 100e9,
        "shares_outstanding": 1e9,
        "total_debt": 0.0,
        "cash_and_equivalents": 0.0,
    }
    base.update(overrides)
    return base


# ---------------------------------------------------------------------------
# `_project_scenario`: flag-off (assumptions=None) is the baseline
# ---------------------------------------------------------------------------


@pytest.mark.unit
def test_project_scenario_without_assumptions_matches_baseline():
    """Same inputs with/without `assumptions=None` → bit-identical output."""
    from app.engines.forward_model import _project_scenario

    hist = _mk_hist()
    r_default = _project_scenario(hist, "base", None, wacc=0.10)
    r_null = _project_scenario(hist, "base", None, wacc=0.10, assumptions=None)
    assert r_default == r_null


@pytest.mark.unit
def test_project_scenario_empty_assumptions_matches_baseline():
    """assumptions={} → same as None (every lookup misses)."""
    from app.engines.forward_model import _project_scenario

    hist = _mk_hist()
    r_default = _project_scenario(hist, "base", None, wacc=0.10)
    r_empty = _project_scenario(hist, "base", None, wacc=0.10, assumptions={})
    assert r_default == r_empty


# ---------------------------------------------------------------------------
# Calibrated overrides must flow through
# ---------------------------------------------------------------------------


@pytest.mark.unit
def test_calibrated_exit_multiple_changes_terminal_value():
    """Doubling the exit multiple should meaningfully raise TV + intrinsic."""
    from app.engines.forward_model import _project_scenario

    hist = _mk_hist()
    base = _project_scenario(hist, "base", None, wacc=0.10)
    calibrated = _project_scenario(
        hist, "base", None, wacc=0.10,
        assumptions={"exit_multiple": 30.0},  # vs default 14× for mature
    )
    assert calibrated["exit_multiple_used"] == 30.0
    assert calibrated["tv_exit_multiple"] > base["tv_exit_multiple"]
    assert calibrated["intrinsic_value"] > base["intrinsic_value"]


@pytest.mark.unit
def test_calibrated_growth_base_sets_rev_cagr():
    """`growth_base` directly sets rev_cagr for the base scenario."""
    from app.engines.forward_model import _project_scenario

    hist = _mk_hist()
    result = _project_scenario(
        hist, "base", None, wacc=0.10,
        assumptions={"growth_base": 0.18},
    )
    assert result["revenue_cagr"] == pytest.approx(0.18, abs=0.001)


@pytest.mark.unit
def test_calibrated_terminal_growth_wins_over_tier():
    """terminal_growth override bypasses the effective-cagr tiering."""
    from app.engines.forward_model import _project_scenario

    hist = _mk_hist(rev_cagr_5y=0.30)  # would normally tier to tg=0.045
    result = _project_scenario(
        hist, "base", None, wacc=0.10,
        assumptions={"terminal_growth": 0.02},
    )
    assert result["terminal_growth"] == pytest.approx(0.02, abs=0.001)


@pytest.mark.unit
def test_calibrated_growth_clamped_to_sane_envelope():
    """Even a silly calibrated value gets clamped to _GROWTH_CAPS."""
    from app.engines.forward_model import _project_scenario

    hist = _mk_hist()
    result = _project_scenario(
        hist, "base", None, wacc=0.10,
        assumptions={"growth_base": 5.0},  # 500% — clearly wrong
    )
    # base cap is 0.40
    assert result["revenue_cagr"] <= 0.40


@pytest.mark.unit
def test_calibrated_margin_anchors_terminal_year_margin():
    """`margin_start + margin_y5` should drive y5 margin for base case."""
    from app.engines.forward_model import _project_scenario

    hist = _mk_hist()
    result = _project_scenario(
        hist, "base", None, wacc=0.10,
        assumptions={"margin_start": 0.20, "margin_y5": 0.28},
    )
    # margin_delta = (0.28 - 0.20) / 5 = 0.016 → clamped to 0.02 envelope
    # So y5 = 0.20 + 0.016*5 ≈ 0.28
    assert result["ebitda_margin_y5"] == pytest.approx(0.28, abs=0.01)


# ---------------------------------------------------------------------------
# `_compute_wacc`: calibrated beta must flow through
# ---------------------------------------------------------------------------


@pytest.mark.integration
def test_compute_wacc_uses_calibrated_beta(db_engine):
    """When `assumptions.wacc_beta` is set, it should skip the DB beta lookup."""
    from app.engines.forward_model import _compute_wacc

    with db_engine.connect() as conn:
        # Large-cap → no size premium
        default = _compute_wacc("AAPL", conn, market_cap=1e12)
        calibrated = _compute_wacc(
            "AAPL", conn, market_cap=1e12,
            assumptions={"wacc_beta": 2.0},  # high beta
        )

    assert calibrated["beta"] == 2.0
    assert calibrated["wacc"] > default["wacc"]


@pytest.mark.integration
def test_compute_wacc_custom_risk_free(db_engine):
    """Calibrated risk_free should win over the module global."""
    from app.engines.forward_model import _compute_wacc, WACC_RISK_FREE

    with db_engine.connect() as conn:
        # Bump risk_free by +100 bps → wacc should rise by ~100 bps
        default = _compute_wacc("AAPL", conn, market_cap=1e12)
        bumped = _compute_wacc(
            "AAPL", conn, market_cap=1e12,
            assumptions={"wacc_risk_free": WACC_RISK_FREE + 0.01},
        )
    # WACC is clamped, but with mega-cap + beta=1 the +100bps passes through
    assert bumped["risk_free"] == pytest.approx(WACC_RISK_FREE + 0.01, abs=1e-6)
    # wacc itself may be clamped at 0.15; check either raise OR already at cap
    assert bumped["wacc"] >= default["wacc"]


# ---------------------------------------------------------------------------
# `_load_symbol_assumptions` thin re-export
# ---------------------------------------------------------------------------


@pytest.mark.integration
def test_load_symbol_assumptions_returns_none_when_absent(db_engine, monkeypatch):
    monkeypatch.setattr(
        "app.engines.assumption_calibrator.get_engine", lambda: db_engine
    )
    from app.engines.forward_model import _load_symbol_assumptions
    assert _load_symbol_assumptions("ZZZZ") is None


@pytest.mark.integration
def test_load_symbol_assumptions_reads_persisted_row(db_engine, monkeypatch):
    """End-to-end: calibrator writes → forward_model helper reads."""
    from app.engines import assumption_calibrator
    from app.engines.forward_model import _load_symbol_assumptions

    monkeypatch.setattr(assumption_calibrator, "ASSUMPTION_CALIBRATOR_ENABLED", True)
    monkeypatch.setattr(
        "app.engines.assumption_calibrator.get_engine", lambda: db_engine
    )
    canned = {
        "sector": "Technology",
        "beta_enrich": 1.4,
        "ebitda_margin": 0.30,
        "rev_cagr_3y": 0.20,
        "peer_ev_ebitda": 22.0,
        "consensus_rev_growth": 0.18,
        "latest_revenue": 100e9,
        "margin_trend": 0.01,
    }
    monkeypatch.setattr(
        assumption_calibrator, "_gather_inputs",
        lambda sym, region, conn: canned,
    )
    assumption_calibrator.run_assumption_calibration(["NVDA"])

    loaded = _load_symbol_assumptions("NVDA")
    assert loaded is not None
    assert loaded["wacc_beta"] == 1.4
    assert loaded["exit_multiple"] == 22.0

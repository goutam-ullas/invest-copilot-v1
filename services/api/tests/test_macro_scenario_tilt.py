"""Tests for the Macro Research Desk Track A1 regime-conditional scenario tilt.

The tilt reads its substrate via lazily-imported helpers
(macro_history.fetch_base_rate, macro_regime_outcomes.get_regime_outcomes,
macro_view.get_macro_view, macro_panel.get_latest_panel,
macro_regime.get_latest_regime). We monkeypatch those at their source modules
so the tests are hermetic (no DB, no network).
"""
from __future__ import annotations

import importlib

import pytest

import app.engines.macro_scenario_tilt as mst


# ── Substrate fixtures (monkeypatchable) ───────────────────────────────


def _install_substrate(
    monkeypatch,
    *,
    panel: dict,
    regime: str | None,
    base_rates: dict | None = None,
    sector_outcomes: list | None = None,
    macro_view: dict | None = None,
    epu_baseline: float | None = None,
):
    """Patch all six substrate read helpers at their source modules.

    `epu_baseline` controls the trailing baseline `macro_panel.get_trend`
    returns for the EPU (policy-uncertainty) series — the relative-elevation
    reference. None → no trailing history (forces the absolute-cutoff fallback).
    """
    import app.engines.macro_history as mh
    import app.engines.macro_regime as mr
    import app.engines.macro_regime_outcomes as mro
    import app.engines.macro_view as mv
    import app.engines.macro_panel as mp

    base_rates = base_rates or {}

    def _fetch_base_rate(condition, region="us"):
        if condition in base_rates:
            return {"condition": condition, "prob": base_rates[condition]}
        return None

    def _get_regime_outcomes(reg, dimension=None, region="us"):
        if reg == regime and dimension == "sector":
            return sector_outcomes
        return None

    def _get_macro_view(region="us"):
        return macro_view

    def _get_latest_panel(conn=None):
        return dict(panel)

    def _get_latest_regime(conn=None):
        return {"regime": regime} if regime else {}

    def _get_trend(indicator, lookback_days=90, conn=None):
        if indicator == "gpr_index" and epu_baseline is not None:
            return {"value": panel.get("gpr_index"), "prior": epu_baseline}
        return None

    monkeypatch.setattr(mh, "fetch_base_rate", _fetch_base_rate)
    monkeypatch.setattr(mro, "get_regime_outcomes", _get_regime_outcomes)
    monkeypatch.setattr(mv, "get_macro_view", _get_macro_view)
    monkeypatch.setattr(mp, "get_latest_panel", _get_latest_panel)
    monkeypatch.setattr(mp, "get_trend", _get_trend)
    monkeypatch.setattr(mr, "get_latest_regime", _get_latest_regime)


def _sector_cells(returns_by_sector: dict[str, float], horizon: int = 12) -> list:
    """Build 0c-shaped sector outcome rows for a single horizon."""
    return [
        {
            "regime": "late_cycle",
            "region": "us",
            "dimension": "sector",
            "bucket": sector,
            "horizon_months": horizon,
            "fwd_return_mean": ret,
            "fwd_return_median": ret,
            "fwd_vol": 0.2,
            "sample_n": 5,
        }
        for sector, ret in returns_by_sector.items()
    ]


# A realistic sector return spread for a late-cycle regime: cyclicals at the
# bottom, defensives at the top.
_LATE_CYCLE_SECTORS = {
    "Consumer Discretionary": -0.12,
    "Industrials": -0.08,
    "Materials": -0.06,
    "Financials": -0.02,
    "Energy": 0.01,
    "Information Technology": 0.03,
    "Communication Services": 0.04,
    "Health Care": 0.06,
    "Real Estate": 0.07,
    "Consumer Staples": 0.09,
    "Utilities": 0.11,
}

_BASE = {"bull": 0.30, "base": 0.45, "bear": 0.25}


def _approx_sum_one(probs: dict) -> bool:
    return abs((probs["bull"] + probs["base"] + probs["bear"]) - 1.0) < 1e-6


# ── Core direction tests ───────────────────────────────────────────────


def test_cyclical_late_cycle_inverted_tilts_bear(monkeypatch):
    """High-beta cyclical, late-cycle + inverted curve + LEI rolling over,
    sector bottom-tercile → bear weight should rise."""
    _install_substrate(
        monkeypatch,
        panel={"t10y2y": -0.30, "lei_yoy": -3.5, "bamlh0a0hym2": 5.6, "vixcls": 27, "gpr_index": 120},
        regime="late_cycle",
        base_rates={
            "curve_inverted_3m->recession_12m": 0.53,
            "lei_yoy_below_neg2->recession_12m": 0.60,
            "hy_oas_above_5->recession_12m": 0.55,
            "warning_signal_hit_rate:curve_inverted": 0.30,
            "warning_signal_hit_rate:lei_negative": 0.25,
            "warning_signal_hit_rate:hy_widening": 0.28,
        },
        sector_outcomes=_sector_cells(_LATE_CYCLE_SECTORS),
        macro_view={"favored_exposures": {"avoid": ["cyclicals"], "lean_into": ["Utilities"]}, "confidence": "high"},
    )
    res = mst.compute_macro_scenario_tilt(_BASE, "CAT", "Industrials", region="us")
    assert res["applied"] is True
    assert res["delta_bear_pp"] > 0  # toward bear
    assert res["tilted"]["bear"] > _BASE["bear"]
    assert _approx_sum_one(res["tilted"])


def test_defensive_same_regime_moves_much_less(monkeypatch):
    """A Utilities name in the SAME late-cycle/inverted regime tilts far less
    than the cyclical (low elasticity + top-tercile outcome offsets)."""
    substrate = dict(
        panel={"t10y2y": -0.30, "lei_yoy": -3.5, "bamlh0a0hym2": 5.6, "vixcls": 27, "gpr_index": 120},
        regime="late_cycle",
        base_rates={
            "curve_inverted_3m->recession_12m": 0.53,
            "lei_yoy_below_neg2->recession_12m": 0.60,
            "hy_oas_above_5->recession_12m": 0.55,
            "warning_signal_hit_rate:curve_inverted": 0.30,
            "warning_signal_hit_rate:lei_negative": 0.25,
            "warning_signal_hit_rate:hy_widening": 0.28,
        },
        sector_outcomes=_sector_cells(_LATE_CYCLE_SECTORS),
        macro_view={"favored_exposures": {"avoid": ["cyclicals"], "lean_into": ["Utilities"]}, "confidence": "high"},
    )
    _install_substrate(monkeypatch, **substrate)
    cyc = mst.compute_macro_scenario_tilt(_BASE, "CAT", "Industrials", region="us")

    _install_substrate(monkeypatch, **substrate)
    defn = mst.compute_macro_scenario_tilt(_BASE, "NEE", "Utilities", region="us")

    # The defensive moves MUCH less toward bear than the cyclical (low
    # elasticity + top-tercile + lean_into offsets nearly cancel the bear
    # signals). It carries at most a small residual nudge — a fraction of the
    # cyclical's shift — never a comparable bearish move.
    assert abs(defn["delta_bear_pp"]) < abs(cyc["delta_bear_pp"])
    assert abs(defn["delta_bear_pp"]) <= 0.4 * abs(cyc["delta_bear_pp"])
    assert defn["delta_bear_pp"] <= 2.0  # near-flat, not a real bear tilt


def test_constructive_regime_lean_into_tilts_bull_or_flat(monkeypatch):
    """Expansion regime, no recession conditions met, sector top-tercile +
    lean_into → bull tilt or flat, never spurious bear."""
    expansion_sectors = {
        "Information Technology": 0.14,
        "Consumer Discretionary": 0.12,
        "Industrials": 0.10,
        "Financials": 0.08,
        "Communication Services": 0.07,
        "Materials": 0.05,
        "Energy": 0.04,
        "Health Care": 0.02,
        "Real Estate": 0.01,
        "Consumer Staples": -0.01,
        "Utilities": -0.03,
    }
    _install_substrate(
        monkeypatch,
        panel={"t10y2y": 0.31, "lei_yoy": 1.2, "bamlh0a0hym2": 3.1, "vixcls": 14, "gpr_index": 90},
        regime="expansion",
        base_rates={
            "warning_signal_hit_rate:curve_inverted": 0.30,
            "warning_signal_hit_rate:lei_negative": 0.25,
            "warning_signal_hit_rate:hy_widening": 0.28,
        },
        sector_outcomes=[
            {**c, "regime": "expansion"} for c in _sector_cells(expansion_sectors)
        ],
        macro_view={"favored_exposures": {"lean_into": ["Information Technology"], "avoid": ["Utilities"]}, "confidence": "med"},
    )
    res = mst.compute_macro_scenario_tilt(_BASE, "NVDA", "Information Technology", region="us")
    assert res["applied"] is True
    assert res["delta_bear_pp"] <= 0  # bull tilt or flat, never bearish
    assert res["tilted"]["bull"] >= _BASE["bull"]
    assert _approx_sum_one(res["tilted"])


# ── Conditions-not-met fix ─────────────────────────────────────────────


def test_conditions_not_met_no_recession_tilt(monkeypatch):
    """The eval-gap fix: curve POSITIVE (+31bps), LEI positive, HY tight →
    NO recession base-rate tilt even though the base rate is high (53%)."""
    _install_substrate(
        monkeypatch,
        panel={"t10y2y": 0.31, "lei_yoy": 0.5, "bamlh0a0hym2": 3.2, "vixcls": 15, "gpr_index": 100},
        regime="expansion",
        base_rates={
            # These are high, but NONE of the live conditions are met.
            "curve_inverted_3m->recession_12m": 0.53,
            "lei_yoy_below_neg2->recession_12m": 0.60,
            "hy_oas_above_5->recession_12m": 0.55,
            "warning_signal_hit_rate:curve_inverted": 0.30,
            "warning_signal_hit_rate:lei_negative": 0.25,
            "warning_signal_hit_rate:hy_widening": 0.28,
        },
        sector_outcomes=None,
        macro_view=None,
    )
    # Direct check of the base-rate signal — must contribute exactly 0.
    panel = {"t10y2y": 0.31, "lei_yoy": 0.5, "bamlh0a0hym2": 3.2}
    bear_pp, signals = mst._recession_base_rate_tilt(panel)
    assert bear_pp == 0.0
    assert signals == []

    # End-to-end: no recession tilt; with no other signals firing → no-op.
    res = mst.compute_macro_scenario_tilt(_BASE, "KO", "Consumer Staples", region="us")
    # No conditions met, no outcomes, no view → unchanged.
    assert res["applied"] is False
    assert res["tilted"]["bear"] == pytest.approx(_BASE["bear"])


def test_only_met_condition_contributes(monkeypatch):
    """Only the curve is inverted (LEI + HY are benign) → only the curve base
    rate contributes; LEI/HY base rates are ignored."""
    _install_substrate(
        monkeypatch,
        panel={"t10y2y": -0.10, "lei_yoy": 0.5, "bamlh0a0hym2": 3.0, "vixcls": 16, "gpr_index": 90},
        regime="late_cycle",
        base_rates={
            "curve_inverted_3m->recession_12m": 0.50,
            "lei_yoy_below_neg2->recession_12m": 0.90,  # huge, but condition NOT met
            "hy_oas_above_5->recession_12m": 0.90,      # huge, but condition NOT met
            "warning_signal_hit_rate:curve_inverted": 0.20,
            "warning_signal_hit_rate:lei_negative": 0.20,
            "warning_signal_hit_rate:hy_widening": 0.20,
        },
    )
    panel = {"t10y2y": -0.10, "lei_yoy": 0.5, "bamlh0a0hym2": 3.0}
    bear_pp, signals = mst._recession_base_rate_tilt(panel)
    # Excess = 0.50 - 0.20 = 0.30; *0.30 scale = 0.09; only one signal fired.
    assert bear_pp == pytest.approx(0.30 * mst._BASE_RATE_GAP_SCALE)
    assert len(signals) == 1
    assert "curve inverted" in signals[0]


# ── Policy-uncertainty (EPU) stress signal — relabel + recalibration ───


def test_epu_normal_level_does_not_fire(monkeypatch):
    """EPU at a NORMAL level (150 — routine for the 100–300 series) must NOT
    contribute, even though the old GPR rule fired at >150. No trailing history
    → absolute fallback (≥300); 150 is nowhere near it."""
    import app.engines.macro_panel as mp
    monkeypatch.setattr(mp, "get_trend", lambda *a, **k: None)
    bear, signals = mst._stress_tilt({"vixcls": 15, "gpr_index": 150})
    assert bear == 0.0
    assert signals == []


def test_epu_elevated_relative_to_trailing_fires_small(monkeypatch):
    """EPU genuinely elevated vs its OWN trailing baseline (≥1.40×) fires, but
    with a SMALL weight (≤0.01) and a label that says 'policy uncertainty
    (EPU)', never 'GPR'/'geopolitical'."""
    import app.engines.macro_panel as mp
    monkeypatch.setattr(
        mp, "get_trend",
        lambda indicator, lookback_days=90, conn=None: (
            {"value": 480, "prior": 200} if indicator == "gpr_index" else None
        ),
    )
    # 480 / 200 = 2.4× → clearly elevated.
    bear, signals = mst._stress_tilt({"vixcls": 15, "gpr_index": 480})
    assert bear == pytest.approx(mst._EPU_BEAR)
    assert mst._EPU_BEAR <= 0.01
    assert len(signals) == 1
    s = signals[0].lower()
    assert ("policy uncertainty" in s) or ("epu" in s)
    assert "gpr" not in s
    assert "geopolit" not in s


def test_epu_high_absolute_but_not_above_trailing_does_not_fire(monkeypatch):
    """EPU high in absolute terms (250) but NOT elevated vs its trailing
    baseline (also ~250) → does NOT fire. This is the floor-killer: a
    persistently-elevated EPU regime is the new normal, not a fresh shock."""
    import app.engines.macro_panel as mp
    monkeypatch.setattr(
        mp, "get_trend",
        lambda indicator, lookback_days=90, conn=None: (
            {"value": 250, "prior": 250} if indicator == "gpr_index" else None
        ),
    )
    bear, signals = mst._stress_tilt({"vixcls": 15, "gpr_index": 250})
    assert bear == 0.0
    assert signals == []


def test_epu_absolute_fallback_when_no_trailing_history(monkeypatch):
    """No trailing history → absolute high-cutoff fallback (≈300). 320 fires,
    250 does not — neither is the old median-ish 150 floor."""
    import app.engines.macro_panel as mp
    monkeypatch.setattr(mp, "get_trend", lambda *a, **k: None)
    # 250 < 300 → no fire.
    bear_lo, sig_lo = mst._stress_tilt({"gpr_index": 250})
    assert bear_lo == 0.0 and sig_lo == []
    # 320 ≥ 300 → fires (small).
    bear_hi, sig_hi = mst._stress_tilt({"gpr_index": 320})
    assert bear_hi == pytest.approx(mst._EPU_BEAR)
    assert "epu" in sig_hi[0].lower() or "policy uncertainty" in sig_hi[0].lower()


def test_epu_cannot_dominate_sector_and_view_signals(monkeypatch):
    """Even when EPU fires, it must not out-vote the discriminating signals.
    Construct a name where the sector-outcome + house-view point BULLISH while
    EPU is elevated: the net tilt should still be bullish/flat, proving EPU is
    a minor modifier, not the headline."""
    expansion_sectors = {
        "Information Technology": 0.14,
        "Consumer Discretionary": 0.12,
        "Industrials": 0.10,
        "Financials": 0.08,
        "Communication Services": 0.07,
        "Materials": 0.05,
        "Energy": 0.04,
        "Health Care": 0.02,
        "Real Estate": 0.01,
        "Consumer Staples": -0.01,
        "Utilities": -0.03,
    }
    _install_substrate(
        monkeypatch,
        panel={"t10y2y": 0.31, "lei_yoy": 1.2, "bamlh0a0hym2": 3.1, "vixcls": 14, "gpr_index": 480},
        regime="expansion",
        base_rates={
            "warning_signal_hit_rate:curve_inverted": 0.30,
            "warning_signal_hit_rate:lei_negative": 0.25,
            "warning_signal_hit_rate:hy_widening": 0.28,
        },
        sector_outcomes=[
            {**c, "regime": "expansion"} for c in _sector_cells(expansion_sectors)
        ],
        macro_view={"favored_exposures": {"lean_into": ["Information Technology"], "avoid": ["Utilities"]}, "confidence": "high"},
        epu_baseline=200,  # 480/200 = 2.4× → EPU fires
    )
    res = mst.compute_macro_scenario_tilt(_BASE, "NVDA", "Information Technology", region="us")
    # Bullish sector + bullish house view dominate the tiny EPU bear nudge.
    assert res["applied"] is True
    assert res["delta_bear_pp"] <= 0  # still bull/flat, EPU did NOT flip it bear
    # And no signal string mislabels EPU as GPR / geopolitical.
    joined = " ".join(res["signals"]).lower()
    assert "gpr" not in joined
    assert "geopolit" not in joined


# ── Clamping + renormalisation ─────────────────────────────────────────


def test_clamp_at_limit(monkeypatch):
    """Extreme stacked signals on a full-beta cyclical clamp at ±TILT_CLAMP."""
    _install_substrate(
        monkeypatch,
        panel={"t10y2y": -0.80, "lei_yoy": -6.0, "bamlh0a0hym2": 8.0, "vixcls": 45, "gpr_index": 300},
        regime="recession",
        base_rates={
            "curve_inverted_3m->recession_12m": 0.95,
            "lei_yoy_below_neg2->recession_12m": 0.95,
            "hy_oas_above_5->recession_12m": 0.95,
            "warning_signal_hit_rate:curve_inverted": 0.10,
            "warning_signal_hit_rate:lei_negative": 0.10,
            "warning_signal_hit_rate:hy_widening": 0.10,
        },
        sector_outcomes=[
            {**c, "regime": "recession"} for c in _sector_cells(_LATE_CYCLE_SECTORS)
        ],
        macro_view={"favored_exposures": {"avoid": ["Industrials"]}, "confidence": "high"},
    )
    # Use a base with plenty of weight to shift so the clamp (not the floor)
    # is what binds.
    base = {"bull": 0.25, "base": 0.55, "bear": 0.20}
    res = mst.compute_macro_scenario_tilt(base, "CAT", "Industrials", region="us")
    assert res["applied"] is True
    # Net shift must not exceed the clamp (within fp tolerance).
    shift = res["tilted"]["bear"] - 0.20
    assert shift <= mst.TILT_CLAMP + 1e-6
    assert _approx_sum_one(res["tilted"])


def test_renormalisation_sums_to_one(monkeypatch):
    _install_substrate(
        monkeypatch,
        panel={"t10y2y": -0.30, "lei_yoy": -3.5, "bamlh0a0hym2": 5.6, "vixcls": 30, "gpr_index": 200},
        regime="late_cycle",
        base_rates={
            "curve_inverted_3m->recession_12m": 0.53,
            "warning_signal_hit_rate:curve_inverted": 0.20,
            "warning_signal_hit_rate:lei_negative": 0.20,
            "warning_signal_hit_rate:hy_widening": 0.20,
        },
        sector_outcomes=_sector_cells(_LATE_CYCLE_SECTORS),
    )
    res = mst.compute_macro_scenario_tilt(_BASE, "CAT", "Industrials", region="us")
    assert _approx_sum_one(res["tilted"])
    # And all legs stay non-negative / above floor-ish.
    for k in ("bull", "base", "bear"):
        assert res["tilted"][k] >= 0


# ── Degenerate / missing inputs ────────────────────────────────────────


@pytest.mark.parametrize("bad", [None, {}, {"bull": 0.5}, {"bull": 0, "base": 0, "bear": 0}, {"bull": "x", "base": "y", "bear": "z"}])
def test_degenerate_probs_not_applied(monkeypatch, bad):
    _install_substrate(
        monkeypatch,
        panel={"t10y2y": -0.30, "lei_yoy": -3.5, "bamlh0a0hym2": 5.6},
        regime="late_cycle",
        base_rates={"curve_inverted_3m->recession_12m": 0.53},
    )
    res = mst.compute_macro_scenario_tilt(bad, "CAT", "Industrials", region="us")
    assert res["applied"] is False
    assert res["delta_bear_pp"] == 0.0


def test_missing_substrate_never_raises(monkeypatch):
    """All substrate helpers return empty/None → no-op, no exception."""
    import app.engines.macro_history as mh
    import app.engines.macro_regime as mr
    import app.engines.macro_regime_outcomes as mro
    import app.engines.macro_view as mv
    import app.engines.macro_panel as mp

    monkeypatch.setattr(mh, "fetch_base_rate", lambda *a, **k: None)
    monkeypatch.setattr(mro, "get_regime_outcomes", lambda *a, **k: None)
    monkeypatch.setattr(mv, "get_macro_view", lambda *a, **k: None)
    monkeypatch.setattr(mp, "get_latest_panel", lambda *a, **k: {})
    monkeypatch.setattr(mr, "get_latest_regime", lambda *a, **k: {})

    res = mst.compute_macro_scenario_tilt(_BASE, "CAT", "Industrials", region="us")
    assert res["applied"] is False
    assert res["tilted"]["bear"] == pytest.approx(_BASE["bear"])


def test_substrate_helpers_raising_never_propagates(monkeypatch):
    """Even if substrate helpers RAISE, the tilt swallows + returns no-op."""
    import app.engines.macro_history as mh
    import app.engines.macro_panel as mp

    def _boom(*a, **k):
        raise RuntimeError("substrate down")

    monkeypatch.setattr(mp, "get_latest_panel", _boom)
    monkeypatch.setattr(mh, "fetch_base_rate", _boom)

    res = mst.compute_macro_scenario_tilt(_BASE, "CAT", "Industrials", region="us")
    # Panel read fails → panel={}, no conditions met → no-op (unchanged).
    assert res["applied"] is False
    assert res["tilted"]["bull"] == pytest.approx(_BASE["bull"])


def test_unknown_sector_uses_default_elasticity(monkeypatch):
    """Unknown sector → mid-band elasticity, no sector-outcome cell, still
    safe and never raises."""
    _install_substrate(
        monkeypatch,
        panel={"t10y2y": -0.30, "lei_yoy": -3.5, "bamlh0a0hym2": 5.6, "vixcls": 28, "gpr_index": 90},
        regime="late_cycle",
        base_rates={
            "curve_inverted_3m->recession_12m": 0.53,
            "warning_signal_hit_rate:curve_inverted": 0.20,
            "warning_signal_hit_rate:lei_negative": 0.20,
            "warning_signal_hit_rate:hy_widening": 0.20,
        },
        sector_outcomes=_sector_cells(_LATE_CYCLE_SECTORS),
    )
    res = mst.compute_macro_scenario_tilt(_BASE, "ZZZZ", "Nonexistent Sector", region="us")
    # No matching sector cell, but base-rate + stress can still fire.
    assert _approx_sum_one(res["tilted"]) or res["applied"] is False


# ── lead_analyst flag-off guard ────────────────────────────────────────


def test_lead_analyst_flag_default_off():
    """The hook is gated by MACRO_SCENARIO_TILT_ENABLED, default off."""
    import app.engines.lead_analyst as la
    importlib.reload(la)
    assert la.MACRO_SCENARIO_TILT_ENABLED is False


def test_lead_analyst_flag_off_leaves_probs_untouched(monkeypatch):
    """Simulate the lead_analyst hook with the flag OFF → scenario_probabilities
    untouched (byte-identical behavior)."""
    import app.engines.lead_analyst as la

    monkeypatch.setattr(la, "MACRO_SCENARIO_TILT_ENABLED", False)

    # Mirror the exact gated block: when off, no call, no mutation.
    verdict = {"scenario_probabilities": {"bull": 0.3, "base": 0.45, "bear": 0.25}}
    pre = dict(verdict["scenario_probabilities"])

    if la.MACRO_SCENARIO_TILT_ENABLED:  # off → skipped
        from app.engines.macro_scenario_tilt import compute_macro_scenario_tilt
        t = compute_macro_scenario_tilt(verdict["scenario_probabilities"], "X", None)
        if t.get("applied"):
            verdict["scenario_probabilities"] = t["tilted"]

    assert verdict["scenario_probabilities"] == pre
    assert "_macro_tilt" not in verdict

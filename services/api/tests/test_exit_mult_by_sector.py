# tests/test_exit_mult_by_sector.py
"""Per-sector tv_exit de-bias — XE_FV_EXIT_MULT_SCALE_BY_SECTOR.

One GLOBAL XE_FV_EXIT_MULT_SCALE forces a single de-bias scale across every
sector, so a scale that unbiases the blended fair value out-of-sample drives the
most over-valued sectors (Tech) to an implausibly low exit multiple. This map
lets the tuner calibrate each sector independently:

  XE_FV_EXIT_MULT_SCALE_BY_SECTOR = "Technology:0.6,Energy:0.9,Financials:0.7"

Contract under test:
  * _parse_exit_mult_scale_by_sector(): format parse, canonical normalization,
    garbage-entry skip, clamp.
  * _exit_mult_scale_for_sector(sector): mapped sector → its scale; unmapped
    sector → falls back to the global _exit_mult_scale(); map unset → global.
  * run_dcf_distribution: a mapped Tech sector → lower p50 than unset; a
    non-mapped sector fixture → byte-identical to unset; global scale still works
    when the map is unset (regression); default (both unset) → byte-identical
    with no _sector provenance leak.

Pure functions, no DB.
"""
from __future__ import annotations

import pytest

from app.engines import forward_model as fm


# ---------------------------------------------------------------------------
# builder — mirrors tests/test_exit_mult_scale.py. spot=0.0 disables the
# fair-value winsor band so the exit-multiple effect on p50 is never masked.
# sector drives BOTH the prior["sector"] field and (via the assembler contract)
# tp["_sector"]; here we set both so the fixture matches production shape.
# ---------------------------------------------------------------------------

def _prior(*, rev0=1000.0, margin=0.30, shares=100.0, spot=0.0, net_debt=0.0,
           wacc=0.09, beta=1.1, g_y1=0.12, g_y1_sd=0.04, g25=0.09, g25_sd=0.05,
           r_direct=0.05, mstar=None, mstar_sd=0.03, op_beta=0.1, tg=0.025,
           tg_cap=0.042, rf=0.042, erp=0.055, exit_multiple=18.0,
           is_high_growth=True, sector="Technology", thread_sector=True):
    mstar = margin if mstar is None else mstar
    terminal = {"g_mean": tg, "g_sd": 0.004, "cap": tg_cap,
                "exit_multiple": exit_multiple, "exit_multiple_sd": 0.0,
                "is_high_growth": is_high_growth}
    if thread_sector:
        terminal["_sector"] = sector
    return {
        "ok": True, "invertible": True, "symbol": "T", "sector": sector,
        "ctx": {"rev0": rev0, "margin_start": margin, "capex": 0.04, "nwc": 0.02,
                "tax": 0.21, "net_debt": net_debt, "shares": shares, "wacc": wacc,
                "g_term": min(tg, wacc - 0.01), "midyear": True, "spot": spot},
        "params": {
            "growth_y1": {"mean": g_y1, "sd": g_y1_sd},
            "growth_2_5": {"mean": g25, "sd": g25_sd, "r_direct": r_direct},
            "margin": {"mstar_mean": mstar, "mstar_sd": mstar_sd,
                       "op_leverage_beta": op_beta, "ramp_years": 5.0},
            "terminal": terminal,
            "wacc": {"base": wacc, "erp": erp, "beta": beta, "rf": rf,
                     "size_premium": 0.0},
        },
        "glide": {"target": tg},
        "rerating": {"current_multiple": None, "own_through_cycle_multiple": None,
                     "n_years": 6},
        "carry": {"shareholder_yield": 0.02},
    }


def _clear_env(monkeypatch):
    """No sector scaling in force. Since Phase 0 (2026-09-05) an UNSET map means
    the fit committed in the repo, so "nothing in force" is the explicit
    sentinel, and the global knob is cleared as before."""
    monkeypatch.delenv("XE_FV_EXIT_MULT_SCALE", raising=False)
    monkeypatch.setenv("XE_FV_EXIT_MULT_SCALE_BY_SECTOR", "none")


# ---------------------------------------------------------------------------
# _parse_exit_mult_scale_by_sector() — format parse, normalization, clamp
# ---------------------------------------------------------------------------

def test_parse_sentinel_is_empty(monkeypatch):
    _clear_env(monkeypatch)
    assert fm._parse_exit_mult_scale_by_sector() == {}


def test_parse_unset_uses_the_committed_fit(monkeypatch):
    """Unset -> the scales committed beside the code, exactly as the JSON says
    (normalised keys, clamped values). The env var is the override, not the
    source of truth."""
    import json
    monkeypatch.delenv("XE_FV_EXIT_MULT_SCALE_BY_SECTOR", raising=False)
    fm._committed_scales_cache = None
    with open(fm._COMMITTED_SCALES_PATH) as fh:
        raw = (json.load(fh).get("fitted_scales") or {})
    from app.engines.expectations.sector_taxonomy import normalize_sector
    expected = {normalize_sector(k): fm._clamp(float(v), 0.2, 1.5) for k, v in raw.items()}
    assert fm._parse_exit_mult_scale_by_sector() == expected
    for sec, v in expected.items():
        assert fm._exit_mult_scale_for_sector(sec) == pytest.approx(v)


def test_committed_fit_is_unreadable_means_no_scaling(monkeypatch):
    monkeypatch.setattr(fm, "_COMMITTED_SCALES_PATH", "/nonexistent/scales.json")
    fm._committed_scales_cache = None
    try:
        assert fm._committed_exit_mult_scales() == {}
    finally:
        fm._committed_scales_cache = None


def test_parse_blank_means_unset(monkeypatch):
    """Whitespace is unset, and unset is the committed fit (not empty)."""
    monkeypatch.setenv("XE_FV_EXIT_MULT_SCALE_BY_SECTOR", "   ")
    fm._committed_scales_cache = None
    assert fm._parse_exit_mult_scale_by_sector() == fm._committed_exit_mult_scales()
    assert fm._parse_exit_mult_scale_by_sector() != {}


def test_parse_basic(monkeypatch):
    # map keys are CANONICAL labels (normalize_sector("Technology") ==
    # "Information Technology"), so look up via the normalizer.
    from app.engines.expectations.sector_taxonomy import normalize_sector
    monkeypatch.setenv("XE_FV_EXIT_MULT_SCALE_BY_SECTOR",
                       "Technology:0.6,Energy:0.9,Financials:0.7")
    m = fm._parse_exit_mult_scale_by_sector()
    assert m[normalize_sector("Technology")] == pytest.approx(0.6)
    assert m[normalize_sector("Energy")] == pytest.approx(0.9)
    assert m[normalize_sector("Financials")] == pytest.approx(0.7)


def test_parse_tolerates_spaces_and_blank_pairs(monkeypatch):
    from app.engines.expectations.sector_taxonomy import normalize_sector
    monkeypatch.setenv("XE_FV_EXIT_MULT_SCALE_BY_SECTOR",
                       "  Technology : 0.6 , , Energy:0.9 ,")
    m = fm._parse_exit_mult_scale_by_sector()
    assert m[normalize_sector("Technology")] == pytest.approx(0.6)
    assert m[normalize_sector("Energy")] == pytest.approx(0.9)


def test_parse_canonical_normalization(monkeypatch):
    """A vendor-variant sector string resolves to the same canonical key as its
    canonical label (Information Technology ≡ Technology)."""
    from app.engines.expectations.sector_taxonomy import normalize_sector
    canon = normalize_sector("Information Technology")
    # sanity: the variant canonicalizes to the same bucket as "Technology"
    assert canon == normalize_sector("Technology")
    monkeypatch.setenv("XE_FV_EXIT_MULT_SCALE_BY_SECTOR",
                       "Information Technology:0.55")
    m = fm._parse_exit_mult_scale_by_sector()
    assert m[canon] == pytest.approx(0.55)


def test_parse_skips_garbage_entry(monkeypatch):
    monkeypatch.setenv("XE_FV_EXIT_MULT_SCALE_BY_SECTOR",
                       "Technology:not-a-number,Energy:0.9")
    m = fm._parse_exit_mult_scale_by_sector()
    assert "Technology" not in m       # garbage numeric skipped
    assert m["Energy"] == pytest.approx(0.9)


def test_parse_skips_nan_entry(monkeypatch):
    monkeypatch.setenv("XE_FV_EXIT_MULT_SCALE_BY_SECTOR",
                       "Technology:nan,Energy:0.9")
    m = fm._parse_exit_mult_scale_by_sector()
    assert "Technology" not in m
    assert m["Energy"] == pytest.approx(0.9)


def test_parse_skips_missing_colon(monkeypatch):
    monkeypatch.setenv("XE_FV_EXIT_MULT_SCALE_BY_SECTOR",
                       "Technology0.6,Energy:0.9")
    m = fm._parse_exit_mult_scale_by_sector()
    assert m == {"Energy": pytest.approx(0.9)}


def test_parse_clamps(monkeypatch):
    from app.engines.expectations.sector_taxonomy import normalize_sector
    monkeypatch.setenv("XE_FV_EXIT_MULT_SCALE_BY_SECTOR",
                       "Technology:0.01,Energy:9.0")
    m = fm._parse_exit_mult_scale_by_sector()
    assert m[normalize_sector("Technology")] == pytest.approx(0.2)  # clamp low
    assert m[normalize_sector("Energy")] == pytest.approx(1.5)      # clamp high


# ---------------------------------------------------------------------------
# _exit_mult_scale_for_sector() — mapped / fallback / global
# ---------------------------------------------------------------------------

def test_for_sector_map_unset_falls_back_to_global_default(monkeypatch):
    """Map unset AND global unset → 1.0 (byte-identical fallback)."""
    _clear_env(monkeypatch)
    assert fm._exit_mult_scale_for_sector("Technology") == 1.0


def test_for_sector_map_unset_uses_global(monkeypatch):
    """No sector map in force but global set → the global scale for every sector."""
    monkeypatch.setenv("XE_FV_EXIT_MULT_SCALE_BY_SECTOR", "none")
    monkeypatch.setenv("XE_FV_EXIT_MULT_SCALE", "0.5")
    assert fm._exit_mult_scale_for_sector("Technology") == pytest.approx(0.5)
    assert fm._exit_mult_scale_for_sector("Energy") == pytest.approx(0.5)


def test_for_sector_mapped_wins(monkeypatch):
    monkeypatch.setenv("XE_FV_EXIT_MULT_SCALE_BY_SECTOR", "Technology:0.6")
    assert fm._exit_mult_scale_for_sector("Technology") == pytest.approx(0.6)


def test_for_sector_unmapped_falls_back_to_global(monkeypatch):
    """A sector NOT in the map falls back to the global scale, not the mapped
    sector's scale."""
    monkeypatch.setenv("XE_FV_EXIT_MULT_SCALE_BY_SECTOR", "Technology:0.6")
    monkeypatch.setenv("XE_FV_EXIT_MULT_SCALE", "0.85")
    assert fm._exit_mult_scale_for_sector("Energy") == pytest.approx(0.85)
    # and Tech still gets its mapped value
    assert fm._exit_mult_scale_for_sector("Technology") == pytest.approx(0.6)


def test_for_sector_unmapped_no_global_is_one(monkeypatch):
    monkeypatch.setenv("XE_FV_EXIT_MULT_SCALE_BY_SECTOR", "Technology:0.6")
    monkeypatch.delenv("XE_FV_EXIT_MULT_SCALE", raising=False)
    assert fm._exit_mult_scale_for_sector("Energy") == 1.0


def test_for_sector_canonical_variant_resolves(monkeypatch):
    monkeypatch.setenv("XE_FV_EXIT_MULT_SCALE_BY_SECTOR", "Technology:0.6")
    # a vendor variant of the mapped sector resolves the same
    assert fm._exit_mult_scale_for_sector("Information Technology") == pytest.approx(0.6)


def test_for_sector_none_falls_back(monkeypatch):
    monkeypatch.setenv("XE_FV_EXIT_MULT_SCALE_BY_SECTOR", "Technology:0.6")
    monkeypatch.setenv("XE_FV_EXIT_MULT_SCALE", "0.9")
    # no sector → can't map → global
    assert fm._exit_mult_scale_for_sector(None) == pytest.approx(0.9)


# ---------------------------------------------------------------------------
# run_dcf_distribution — end-to-end through the spine
# ---------------------------------------------------------------------------

def test_dist_mapped_tech_lowers_p50(monkeypatch):
    p = _prior(sector="Technology", is_high_growth=True)
    _clear_env(monkeypatch)
    full = fm.run_dcf_distribution(p, n=4000, seed=11)
    monkeypatch.setenv("XE_FV_EXIT_MULT_SCALE_BY_SECTOR", "Technology:0.5")
    scaled = fm.run_dcf_distribution(p, n=4000, seed=11)
    assert scaled["quantiles"]["p50"] < full["quantiles"]["p50"]
    assert scaled["mean"] < full["mean"]
    # provenance fired
    assert scaled["exit_mult_scale"] == pytest.approx(0.5)
    assert "exit_multiple_base_scaled" in scaled
    assert scaled["exit_mult_scale_sector"] == "Technology"


def test_dist_non_mapped_sector_byte_identical(monkeypatch):
    """A sector NOT in the map (and no global) → byte-identical to unset."""
    p = _prior(sector="Energy", is_high_growth=False, g_y1=0.04, g25=0.03,
               margin=0.22)
    _clear_env(monkeypatch)
    base = fm.run_dcf_distribution(p, n=3000, seed=7)
    monkeypatch.setenv("XE_FV_EXIT_MULT_SCALE_BY_SECTOR", "Technology:0.5")
    monkeypatch.delenv("XE_FV_EXIT_MULT_SCALE", raising=False)
    same = fm.run_dcf_distribution(p, n=3000, seed=7)
    assert base["quantiles"] == same["quantiles"]
    assert base["mean"] == same["mean"]
    # no provenance leak when the resolved scale is 1.0
    assert "exit_mult_scale" not in same
    assert "exit_mult_scale_sector" not in same


def test_dist_global_still_works_when_map_unset(monkeypatch):
    """Regression: the pre-per-sector global XE_FV_EXIT_MULT_SCALE still lowers
    p50 when the per-sector map is unset."""
    p = _prior(sector="Technology", is_high_growth=True)
    _clear_env(monkeypatch)
    full = fm.run_dcf_distribution(p, n=4000, seed=13)
    monkeypatch.setenv("XE_FV_EXIT_MULT_SCALE_BY_SECTOR", "none")
    monkeypatch.setenv("XE_FV_EXIT_MULT_SCALE", "0.6")
    scaled = fm.run_dcf_distribution(p, n=4000, seed=13)
    assert scaled["quantiles"]["p50"] < full["quantiles"]["p50"]
    assert scaled["exit_mult_scale"] == pytest.approx(0.6)


def test_dist_default_byte_identical_no_provenance_leak(monkeypatch):
    """Both knobs unset → byte-identical to the pre-per-sector spine, and NO
    _sector provenance leaks into the output even though tp carries _sector."""
    p = _prior(sector="Technology", is_high_growth=True)   # threads tp["_sector"]
    _clear_env(monkeypatch)
    out = fm.run_dcf_distribution(p, n=3000, seed=42)
    # compare against a fixture WITHOUT tp["_sector"] — threading the sector must
    # not change the numeric output at the default scale.
    p_nosector = _prior(sector="Technology", is_high_growth=True,
                        thread_sector=False)
    out2 = fm.run_dcf_distribution(p_nosector, n=3000, seed=42)
    assert out["quantiles"] == out2["quantiles"]
    assert out["mean"] == out2["mean"]
    assert "exit_mult_scale" not in out
    assert "exit_mult_scale_sector" not in out


def test_dist_prior_sector_used_when_tp_missing(monkeypatch):
    """When tp["_sector"] is absent, the scale still resolves off the
    prior-level "sector" field (fallback thread path)."""
    p = _prior(sector="Technology", is_high_growth=True, thread_sector=False)
    _clear_env(monkeypatch)
    full = fm.run_dcf_distribution(p, n=4000, seed=17)
    monkeypatch.setenv("XE_FV_EXIT_MULT_SCALE_BY_SECTOR", "Technology:0.5")
    scaled = fm.run_dcf_distribution(p, n=4000, seed=17)
    assert scaled["quantiles"]["p50"] < full["quantiles"]["p50"]
    assert scaled["exit_mult_scale_sector"] == "Technology"

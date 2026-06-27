"""Tests for macro_froth (Macro Research Desk — composite froth/bubble score).

Strategy: SQLite tmp DB + run_migrations; monkeypatch the substrate read seams —
`macro_valuation_anchors.get_valuation_anchor`, `macro_regime.get_latest_regime`,
the FRED `_fred_percentile` (so VIX/HY-OAS/leverage are deterministic, no network),
and `market_breadth.compute_breadth` — plus `get_engine`. No network.

We assert:
  • the composite RISES when valuation + complacency are extreme and FALLS when
    everything is calm,
  • INVERSION is correct: a LOW VIX / COMPRESSED HY-OAS reads as HIGHER froth,
  • deferred dimensions are EXCLUDED from the weighting (not stubbed 0/50) and
    reported in components/deferred,
  • idempotent rerun (one row per region+asof_date),
  • get_froth_score is None on empty,
  • never raises on missing substrate,
  • numpy-only (no scipy/sklearn/statsmodels import).
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
import app.engines.macro_froth as mf


@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    return eng


def _patch_db(monkeypatch, db_engine):
    import app.db as appdb
    monkeypatch.setattr(appdb, "get_engine", lambda: db_engine)


# ── Synthetic substrate builders ───────────────────────────────────────


def _patch_substrate(
    monkeypatch,
    *,
    cape_pct=None,
    erp_pct=None,
    vix_pct=None,
    hy_pct=None,
    lev_pct=None,
    breadth_pct=None,
    regime="late_cycle",
):
    """Wire each sub-signal seam to a controlled percentile (None → that dimension
    is unreachable → deferred). Percentiles are the RAW (pre-inversion) percentile
    of the live reading vs its own history, exactly as the real sources return."""

    # Valuation anchors (CAPE percentile direct; ERP percentile inverted in engine).
    def _fake_anchor(metric, regime=None, region="us"):
        if metric == "cape" and cape_pct is not None:
            return {"current_value": 41.3, "percentile_now": cape_pct}
        if metric == "erp" and erp_pct is not None:
            return {"current_value": 2.0, "percentile_now": erp_pct, "regime": regime}
        return None

    import app.engines.macro_valuation_anchors as va
    monkeypatch.setattr(va, "get_valuation_anchor", _fake_anchor)

    import app.engines.macro_regime as mr
    monkeypatch.setattr(mr, "get_latest_regime", lambda conn=None: {"regime": regime})

    # FRED percentile seam — return the raw percentile of the current reading.
    def _fake_fred(series_id, api_key):
        if series_id == mf._FRED_VIX and vix_pct is not None:
            return {"current": 13.0, "percentile": vix_pct, "sample_n": 8000, "asof": "2026-06-01"}
        if series_id == mf._FRED_HY_OAS and hy_pct is not None:
            return {"current": 2.9, "percentile": hy_pct, "sample_n": 7000, "asof": "2026-06-01"}
        if series_id == mf._FRED_CORP_LEVERAGE and lev_pct is not None:
            return {"current": 50.0, "percentile": lev_pct, "sample_n": 300, "asof": "2026-06-01"}
        return None

    monkeypatch.setattr(mf, "_fred_percentile", _fake_fred)

    # Breadth seam.
    def _fake_breadth():
        if breadth_pct is None:
            return None
        return {
            "dimension": "breadth",
            "score": round(100.0 - breadth_pct, 2),
            "percentile": breadth_pct,
            "parts": [{"name": "breadth_12m", "pct_positive_mom_12m": breadth_pct}],
            "detail": f"{breadth_pct:.0f}% in a 12m uptrend",
        }

    monkeypatch.setattr(mf, "_breadth_subscore", _fake_breadth)


# ── Composite directionality ────────────────────────────────────────────


def test_extreme_inputs_produce_high_froth(db_engine, monkeypatch):
    _patch_db(monkeypatch, db_engine)
    # Frothy: CAPE 99th pctile (expensive), ERP 3rd pctile (thin premium → frothy),
    # VIX 8th pctile (complacent), HY-OAS 4th pctile (compressed), narrow breadth 25%.
    _patch_substrate(
        monkeypatch,
        cape_pct=99.0, erp_pct=3.0, vix_pct=8.0, hy_pct=4.0,
        lev_pct=92.0, breadth_pct=25.0,
    )
    res = mf.run_macro_froth("us")
    assert res["ok"] is True
    assert res["froth_score"] is not None
    assert res["froth_score"] > 80.0  # broadly extreme
    assert res["band"] == "extreme"
    assert set(res["covered"]) == {"valuation", "complacency", "breadth", "leverage"}
    assert res["deferred"] == ["issuance"]


def test_calm_inputs_produce_low_froth(db_engine, monkeypatch):
    _patch_db(monkeypatch, db_engine)
    # Calm: CAPE 20th pctile (cheap), ERP 85th pctile (fat premium → calm),
    # VIX 80th pctile (fearful, NOT complacent), HY-OAS 88th pctile (wide spread),
    # broad breadth 75%.
    _patch_substrate(
        monkeypatch,
        cape_pct=20.0, erp_pct=85.0, vix_pct=80.0, hy_pct=88.0,
        lev_pct=20.0, breadth_pct=75.0,
    )
    res = mf.run_macro_froth("us")
    assert res["ok"] is True
    assert res["froth_score"] < 40.0
    assert res["band"] == "calm"


# ── Inversion correctness (the crux) ────────────────────────────────────


def test_low_vix_reads_as_higher_froth_than_high_vix(db_engine, monkeypatch):
    """Holding everything else fixed, a LOW VIX percentile must produce a HIGHER
    froth than a HIGH VIX percentile — the inversion."""
    _patch_db(monkeypatch, db_engine)

    _patch_substrate(monkeypatch, cape_pct=50.0, erp_pct=50.0, vix_pct=5.0, hy_pct=50.0)
    low_vix = mf.run_macro_froth("us")["froth_score"]

    _patch_substrate(monkeypatch, cape_pct=50.0, erp_pct=50.0, vix_pct=95.0, hy_pct=50.0)
    high_vix = mf.run_macro_froth("us")["froth_score"]

    assert low_vix > high_vix


def test_compressed_hy_oas_reads_as_higher_froth(db_engine, monkeypatch):
    """A COMPRESSED (low percentile) HY-OAS must read as HIGHER froth than a wide one."""
    _patch_db(monkeypatch, db_engine)

    _patch_substrate(monkeypatch, cape_pct=50.0, erp_pct=50.0, vix_pct=50.0, hy_pct=3.0)
    tight = mf.run_macro_froth("us")["froth_score"]

    _patch_substrate(monkeypatch, cape_pct=50.0, erp_pct=50.0, vix_pct=50.0, hy_pct=90.0)
    wide = mf.run_macro_froth("us")["froth_score"]

    assert tight > wide


def test_low_erp_reads_as_higher_froth(db_engine, monkeypatch):
    """A LOW ERP percentile (thin risk premium) must read as HIGHER froth."""
    _patch_db(monkeypatch, db_engine)

    _patch_substrate(monkeypatch, cape_pct=50.0, erp_pct=2.0, vix_pct=50.0, hy_pct=50.0)
    thin = mf.run_macro_froth("us")["froth_score"]

    _patch_substrate(monkeypatch, cape_pct=50.0, erp_pct=95.0, vix_pct=50.0, hy_pct=50.0)
    fat = mf.run_macro_froth("us")["froth_score"]

    assert thin > fat


# ── Deferred dimensions are excluded, not stubbed ───────────────────────


def test_deferred_dimensions_excluded_from_weighting(db_engine, monkeypatch):
    """A deferred dimension must NOT be stubbed as 0 or 50 — it's excluded from the
    weighting (renormalized over covered dims) and reported in components/deferred."""
    _patch_db(monkeypatch, db_engine)
    # Only valuation + complacency available; breadth/leverage/issuance deferred.
    _patch_substrate(
        monkeypatch,
        cape_pct=99.0, erp_pct=3.0, vix_pct=8.0, hy_pct=4.0,
        lev_pct=None, breadth_pct=None,
    )
    res = mf.run_macro_froth("us")
    assert res["ok"] is True
    assert set(res["covered"]) == {"valuation", "complacency"}
    assert set(res["deferred"]) == {"breadth", "leverage", "issuance"}

    got = mf.get_froth_score("us")
    comps = got["components"]
    # Covered dims carry an eff_weight that renormalizes to 1.0 across the two.
    eff = comps["valuation"]["eff_weight"] + comps["complacency"]["eff_weight"]
    assert abs(eff - 1.0) < 1e-6
    # Deferred dims are flagged, NOT given a score.
    for d in ("breadth", "leverage", "issuance"):
        assert comps[d]["deferred"] is True
        assert "score" not in comps[d]
    # And the all-extreme covered set still scores extreme (a deferred dim did NOT
    # drag it toward 50).
    assert res["froth_score"] > 80.0


def test_deferred_dim_does_not_pull_score_toward_50(db_engine, monkeypatch):
    """With only an extreme valuation dim covered, the score must reflect THAT dim,
    not a 50-anchored blend with absent dimensions."""
    _patch_db(monkeypatch, db_engine)
    _patch_substrate(
        monkeypatch,
        cape_pct=99.0, erp_pct=1.0, vix_pct=None, hy_pct=None,
        lev_pct=None, breadth_pct=None,
    )
    res = mf.run_macro_froth("us")
    assert res["covered"] == ["valuation"]
    # valuation = mean(CAPE 99, ERP inverted 99) = 99 → near 99, NOT pulled to ~50.
    assert res["froth_score"] > 90.0


# ── Idempotency ─────────────────────────────────────────────────────────


def test_idempotent_rerun_one_row_per_day(db_engine, monkeypatch):
    _patch_db(monkeypatch, db_engine)
    _patch_substrate(monkeypatch, cape_pct=99.0, erp_pct=3.0, vix_pct=8.0, hy_pct=4.0)
    mf.run_macro_froth("us")
    mf.run_macro_froth("us")
    with db_engine.connect() as conn:
        n = conn.execute(text("SELECT COUNT(*) FROM macro_froth WHERE region='us'")).scalar()
    assert n == 1


# ── get_froth_score: None on empty + round-trip ─────────────────────────


def test_get_froth_score_none_on_empty(db_engine, monkeypatch):
    _patch_db(monkeypatch, db_engine)
    assert mf.get_froth_score("us") is None


def test_get_froth_score_roundtrip(db_engine, monkeypatch):
    _patch_db(monkeypatch, db_engine)
    _patch_substrate(monkeypatch, cape_pct=99.0, erp_pct=3.0, vix_pct=8.0, hy_pct=4.0)
    mf.run_macro_froth("us")
    got = mf.get_froth_score("us")
    assert got is not None
    assert got["region"] == "us"
    assert got["band"] == "extreme"
    assert isinstance(got["drivers"], list) and got["drivers"]
    assert isinstance(got["components"], dict)
    # Drivers sorted by contribution desc.
    contribs = [d["contribution"] for d in got["drivers"]]
    assert contribs == sorted(contribs, reverse=True)


# ── Graceful: no substrate, flag off, never raises ──────────────────────


def test_no_dimension_reachable_returns_not_ok(db_engine, monkeypatch):
    _patch_db(monkeypatch, db_engine)
    _patch_substrate(
        monkeypatch,
        cape_pct=None, erp_pct=None, vix_pct=None, hy_pct=None,
        lev_pct=None, breadth_pct=None,
    )
    res = mf.run_macro_froth("us")
    assert res["ok"] is False
    assert res["reason"] == "no_dimension"
    # Nothing persisted.
    with db_engine.connect() as conn:
        n = conn.execute(text("SELECT COUNT(*) FROM macro_froth")).scalar()
    assert n == 0


def test_flag_off_noops(db_engine, monkeypatch):
    _patch_db(monkeypatch, db_engine)
    monkeypatch.setattr(mf, "MACRO_FROTH_ENABLED", False)
    res = mf.run_macro_froth("us")
    assert res["ok"] is True and res.get("skipped") is True


def test_never_raises_on_broken_substrate(db_engine, monkeypatch):
    _patch_db(monkeypatch, db_engine)

    def _boom(*a, **k):
        raise RuntimeError("substrate down")

    import app.engines.macro_valuation_anchors as va
    monkeypatch.setattr(va, "get_valuation_anchor", _boom)
    monkeypatch.setattr(mf, "_fred_percentile", _boom)
    monkeypatch.setattr(mf, "_breadth_subscore", _boom)
    # All sub-builders blow up → all deferred → not ok, but NO raise.
    res = mf.run_macro_froth("us")
    assert res["ok"] is False
    assert mf.get_froth_score("us") is None


# ── numpy-only (no scipy/sklearn/statsmodels) ───────────────────────────


def test_engine_is_numpy_only():
    import inspect
    src = inspect.getsource(mf)
    for banned in ("scipy", "sklearn", "statsmodels"):
        assert banned not in src, f"macro_froth must not import {banned}"


# ── Percentile helper sanity ────────────────────────────────────────────


def test_percentile_rank_basic():
    vals = [1.0, 2.0, 3.0, 4.0, 5.0]
    assert mf._percentile_rank(vals, 5.0) == 100.0
    assert mf._percentile_rank(vals, 1.0) == 20.0
    assert mf._percentile_rank([], 1.0) is None

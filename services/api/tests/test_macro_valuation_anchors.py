"""Tests for macro_valuation_anchors (Macro Desk Phase 0b).

Strategy: SQLite tmp DB + run_migrations, monkeypatch `get_engine`, and stub the
external inputs — the CAPE series (`_fetch_cape_series`), the FRED real-10Y map
(`_real_10y_month_map`), and the Phase-0a regime series (`_regime_month_map`) —
with small synthetic series. We assert CAPE current+percentile compute correctly,
ERP-by-regime groups correctly, idempotent rerun, graceful no-data / flag-off,
and the read helper. No network is hit.
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
import app.engines.macro_valuation_anchors as mva


@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    return eng


# ── Synthetic series builders ──────────────────────────────────────────


def _months(n: int, start_y: int = 2000, start_m: int = 1) -> list[str]:
    out: list[str] = []
    y, m = start_y, start_m
    for _ in range(n):
        out.append(f"{y}-{m:02d}")
        m += 1
        if m > 12:
            m = 1
            y += 1
    return out


def _cape_ramp(months: list[str]) -> dict[str, float]:
    """A CAPE series ramping 10 → ~50 so the LAST month is the highest (current
    sits at the top percentile). Deterministic + monotonic for crisp asserts."""
    return {ym: 10.0 + i for i, ym in enumerate(months)}


def _regime_split(months: list[str]) -> dict[str, str]:
    """First half 'expansion', second half 'late_cycle'."""
    half = len(months) // 2
    return {
        ym: ("expansion" if i < half else "late_cycle")
        for i, ym in enumerate(months)
    }


def _patch_db(monkeypatch, db_engine):
    import app.db as appdb
    monkeypatch.setattr(appdb, "get_engine", lambda: db_engine)


# ── CAPE math ──────────────────────────────────────────────────────────


def test_cape_current_and_percentile(db_engine, monkeypatch):
    _patch_db(monkeypatch, db_engine)
    months = _months(120)
    cape = _cape_ramp(months)  # 10 .. 129, last is the max
    monkeypatch.setattr(mva, "_fetch_cape_series", lambda: (cape, "synthetic"))
    # No real-yield → ERP deferred; no regime → ERP-by-regime deferred.
    monkeypatch.setattr(mva, "_real_10y_month_map", lambda k: {})
    monkeypatch.setattr(mva, "_regime_month_map", lambda: {})

    res = mva.run_valuation_anchors(region="us")
    assert res["ok"] is True
    assert res["anchors"] >= 2  # cape + earnings_yield

    cape_anchor = mva.get_valuation_anchor("cape", region="us")
    assert cape_anchor is not None
    # Current = last month's value = max of the ramp.
    assert cape_anchor["current_value"] == pytest.approx(max(cape.values()))
    # Monotonic ramp → current is the single highest → 100th percentile.
    assert cape_anchor["percentile_now"] == pytest.approx(100.0)
    assert cape_anchor["sample_n"] == len(months)
    # Mean of 10..129 = 69.5
    assert cape_anchor["hist_mean"] == pytest.approx(69.5, abs=0.01)
    # p25/p75 sit between mean and the extremes.
    assert cape_anchor["hist_p25"] < cape_anchor["hist_median"] < cape_anchor["hist_p75"]


def test_earnings_yield_is_inverse_of_cape(db_engine, monkeypatch):
    _patch_db(monkeypatch, db_engine)
    months = _months(60)
    cape = _cape_ramp(months)
    monkeypatch.setattr(mva, "_fetch_cape_series", lambda: (cape, "synthetic"))
    monkeypatch.setattr(mva, "_real_10y_month_map", lambda k: {})
    monkeypatch.setattr(mva, "_regime_month_map", lambda: {})

    mva.run_valuation_anchors(region="us")
    ey = mva.get_valuation_anchor("earnings_yield", region="us")
    assert ey is not None
    # EY current = 100 / current CAPE. Current CAPE = max ramp value.
    expected = 100.0 / max(cape.values())
    assert ey["current_value"] == pytest.approx(expected, abs=1e-4)
    # As CAPE ramps UP, earnings yield ramps DOWN → current is the LOWEST value.
    # `_percentile_of` counts values ≤ x (incl. itself) → exactly 1/60 ≈ 1.67%.
    assert ey["percentile_now"] == pytest.approx(100.0 / len(months), abs=0.1)


# ── ERP overall + by regime ────────────────────────────────────────────


def test_erp_overall_and_by_regime(db_engine, monkeypatch):
    _patch_db(monkeypatch, db_engine)
    months = _months(120)
    # Flat CAPE = 20 → earnings yield = 5.0% every month.
    cape = {ym: 20.0 for ym in months}
    monkeypatch.setattr(mva, "_fetch_cape_series", lambda: (cape, "synthetic"))
    # Real 10Y: 1.0% in the first (expansion) half, 3.0% in the second (late_cycle)
    # half → ERP = 4.0% in expansion, 2.0% in late_cycle.
    regimes = _regime_split(months)
    real10 = {ym: (1.0 if regimes[ym] == "expansion" else 3.0) for ym in months}
    monkeypatch.setattr(mva, "_real_10y_month_map", lambda k: real10)
    monkeypatch.setattr(mva, "_regime_month_map", lambda: regimes)

    res = mva.run_valuation_anchors(region="us")
    assert res["ok"] is True

    # Overall ERP row (regime NULL): mean of 4.0 (half) and 2.0 (half) = 3.0.
    erp_all = mva.get_valuation_anchor("erp", regime=None, region="us")
    assert erp_all is not None
    assert erp_all["regime"] is None
    assert erp_all["hist_mean"] == pytest.approx(3.0, abs=0.01)
    # Current = last month → late_cycle → ERP 2.0.
    assert erp_all["current_value"] == pytest.approx(2.0, abs=1e-6)

    # Regime-conditional rows.
    erp_exp = mva.get_valuation_anchor("erp", regime="expansion", region="us")
    erp_late = mva.get_valuation_anchor("erp", regime="late_cycle", region="us")
    assert erp_exp is not None and erp_late is not None
    assert erp_exp["hist_mean"] == pytest.approx(4.0, abs=1e-6)
    assert erp_late["hist_mean"] == pytest.approx(2.0, abs=1e-6)
    # "current" for each regime row is the LIVE overall reading (2.0), not the
    # in-regime historical value — so we can compare today vs the regime's mean.
    assert erp_exp["current_value"] == pytest.approx(2.0, abs=1e-6)
    assert erp_late["current_value"] == pytest.approx(2.0, abs=1e-6)
    # In late_cycle today's ERP equals the late_cycle mean → ~middle percentile;
    # vs the expansion distribution (all 4.0) today's 2.0 is below everything → 0.
    assert erp_exp["percentile_now"] == pytest.approx(0.0, abs=1e-6)


def test_erp_deferred_when_no_real_yield(db_engine, monkeypatch):
    _patch_db(monkeypatch, db_engine)
    months = _months(60)
    monkeypatch.setattr(mva, "_fetch_cape_series", lambda: (_cape_ramp(months), "synthetic"))
    monkeypatch.setattr(mva, "_real_10y_month_map", lambda k: {})  # no real yield
    monkeypatch.setattr(mva, "_regime_month_map", lambda: _regime_split(months))

    res = mva.run_valuation_anchors(region="us")
    assert res["ok"] is True
    assert "erp" in res["deferred"]
    assert mva.get_valuation_anchor("erp", region="us") is None
    # CAPE still landed.
    assert mva.get_valuation_anchor("cape", region="us") is not None


# ── Idempotency + degradation ──────────────────────────────────────────


def test_idempotent_rerun_is_stable(db_engine, monkeypatch):
    _patch_db(monkeypatch, db_engine)
    months = _months(120)
    cape = {ym: 20.0 for ym in months}
    regimes = _regime_split(months)
    real10 = {ym: (1.0 if regimes[ym] == "expansion" else 3.0) for ym in months}
    monkeypatch.setattr(mva, "_fetch_cape_series", lambda: (cape, "synthetic"))
    monkeypatch.setattr(mva, "_real_10y_month_map", lambda k: real10)
    monkeypatch.setattr(mva, "_regime_month_map", lambda: regimes)

    r1 = mva.run_valuation_anchors(region="us")
    with db_engine.connect() as conn:
        n1 = conn.execute(text("SELECT COUNT(*) FROM macro_valuation_anchors")).scalar()
    r2 = mva.run_valuation_anchors(region="us")
    with db_engine.connect() as conn:
        n2 = conn.execute(text("SELECT COUNT(*) FROM macro_valuation_anchors")).scalar()
    assert r1["anchors"] == r2["anchors"]
    assert n1 == n2  # delete + reinsert → no accumulation


def test_no_cape_source_returns_not_ok(db_engine, monkeypatch):
    _patch_db(monkeypatch, db_engine)
    monkeypatch.setattr(mva, "_fetch_cape_series", lambda: ({}, "none"))
    monkeypatch.setattr(mva, "_real_10y_month_map", lambda k: {})
    monkeypatch.setattr(mva, "_regime_month_map", lambda: {})
    res = mva.run_valuation_anchors(region="us")
    assert res["ok"] is False
    assert res["reason"] == "no_anchor_source"
    assert "cape" in res["deferred"]


def test_flag_off_skips(db_engine, monkeypatch):
    monkeypatch.setattr(mva, "MACRO_VALUATION_ANCHORS_ENABLED", False)
    res = mva.run_valuation_anchors(region="us")
    assert res["ok"] is True
    assert res.get("skipped") is True


def test_get_valuation_anchor_none_on_empty(db_engine, monkeypatch):
    _patch_db(monkeypatch, db_engine)
    assert mva.get_valuation_anchor("cape", region="us") is None


def test_sector_pe_deferred(db_engine, monkeypatch):
    """Sector multiples are deferred (no clean free source) — reported, not stubbed."""
    _patch_db(monkeypatch, db_engine)
    months = _months(60)
    monkeypatch.setattr(mva, "_fetch_cape_series", lambda: (_cape_ramp(months), "synthetic"))
    monkeypatch.setattr(mva, "_real_10y_month_map", lambda k: {})
    monkeypatch.setattr(mva, "_regime_month_map", lambda: {})
    res = mva.run_valuation_anchors(region="us")
    assert res["ok"] is True
    assert "sector_pe" in res["deferred"]
    assert res.get("sector_included") is False


# ── Parser units (offline, no network) ─────────────────────────────────


def test_parse_multpl_table():
    html = (
        '<html><body>'
        '<table id="datatable">'
        '<tr><td>Jun 26, 2026</td><td>\xa0\n40.70</td></tr>'  # partial current-day row
        '<tr><td>Jun 1, 2026</td><td>\xa0\n41.32</td></tr>'
        '<tr><td>May 1, 2026</td><td>\xa0\n41.10</td></tr>'
        '<tr><td>April 1, 2026</td><td>38.93</td></tr>'
        '</table></body></html>'
    )
    parsed = mva._parse_multpl_table(html)
    # Day==1 row wins for June (41.32), not the partial Jun 26 row (40.70).
    assert parsed["2026-06"] == pytest.approx(41.32)
    assert parsed["2026-05"] == pytest.approx(41.10)
    assert parsed["2026-04"] == pytest.approx(38.93)


def test_shiller_fracyear_to_ym():
    assert mva._shiller_fracyear_to_ym("1871.01") == "1871-01"
    assert mva._shiller_fracyear_to_ym("2026.06") == "2026-06"
    # Shiller pads to two decimals: ".1" means month 10, not month 1.
    assert mva._shiller_fracyear_to_ym("2026.1") == "2026-10"
    assert mva._shiller_fracyear_to_ym("nan") is None
    assert mva._shiller_fracyear_to_ym("2026.13") is None  # invalid month


def test_anchor_row_distribution_stats():
    # Values 1..100 (as months). Current = 100 → top percentile.
    month_map = {f"2000-{((i - 1) % 12) + 1:02d}" if i <= 12 else f"{2000 + (i - 1) // 12}-{((i - 1) % 12) + 1:02d}": float(i) for i in range(1, 101)}
    row = mva._anchor_row("cape", month_map)
    assert row is not None
    assert row["sample_n"] == 100
    assert row["hist_mean"] == pytest.approx(50.5, abs=0.01)
    assert row["hist_median"] == pytest.approx(50.5, abs=0.01)

"""Tests for macro_tail_risk (Macro Research Desk — regime-conditional tail model).

Strategy: SQLite tmp DB + run_migrations, monkeypatch `get_engine`, and stub the
two external inputs — the market TOTAL-return series (`_market_total_returns`) and
the Phase-0c regime month-map (`_regime_month_map`) — with a synthetic series where
a 'recession' regime carries deep monthly negatives (incl. a constructed crash) and
an 'expansion' regime is benign. No network. numpy-only.

We assert:
  • the recession regime's p05 / max_drawdown are MATERIALLY worse than expansion,
  • the `all_history` row's max drawdown reflects the constructed deep crash,
  • expected_shortfall ≤ p05 everywhere,
  • idempotent rerun (delete + reinsert → no accumulation),
  • get_tail_risk None on empty,
  • never raises on missing data, flag-off no-ops.
"""
from __future__ import annotations

import math

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
import app.engines.macro_tail_risk as mtr


@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    return eng


def _patch_db(monkeypatch, db_engine):
    import app.db as appdb
    monkeypatch.setattr(appdb, "get_engine", lambda: db_engine)


# ── Synthetic builders ─────────────────────────────────────────────────


def _iter_months(start_y: int, start_m: int, n: int):
    y, m = start_y, start_m
    for _ in range(n):
        yield f"{y}-{m:02d}"
        m += 1
        if m > 12:
            m = 1
            y += 1


def _two_regime_history(n_each: int = 90):
    """A long two-regime history with the regimes ALTERNATING in blocks so that
    most anchors of each regime have a forward window that stays inside that regime
    (avoiding boundary leakage from the 12m forward window). Expansion blocks are
    benign (+1%/mo); recession blocks are uniformly deep (-5%/mo) with a -20% crash
    spike mid-block. The recession left tail + drawdown end up clearly worse.

    Returns (regime_by_month, monthly_returns)."""
    months = list(_iter_months(1980, 1, n_each * 4))
    regime_by_month: dict[str, str] = {}
    monthly_returns: dict[str, float] = {}
    for i, ym in enumerate(months):
        block = (i // n_each) % 2  # 0 = expansion, 1 = recession, alternating
        pos = i % n_each
        if block == 0:
            regime_by_month[ym] = "expansion"
            monthly_returns[ym] = 0.01  # benign +1%/mo
        else:
            regime_by_month[ym] = "recession"
            # Uniformly deep, with a crash spike mid-block so a 12m forward window
            # well inside the block captures both the grind and the crash.
            if pos in (40, 41, 42):
                monthly_returns[ym] = (-0.20, -0.18, -0.15)[pos - 40]
            else:
                monthly_returns[ym] = -0.05
    return regime_by_month, monthly_returns


# ── Core: recession tail materially worse than expansion ───────────────


def test_recession_tail_worse_than_expansion(db_engine, monkeypatch):
    _patch_db(monkeypatch, db_engine)
    regimes, returns = _two_regime_history(60)
    monkeypatch.setattr(mtr, "_market_total_returns", lambda: returns)
    monkeypatch.setattr(mtr, "_regime_month_map", lambda: regimes)
    # No CAPE bucketing in this test.
    monkeypatch.setattr(mtr, "_cape_month_map", lambda: {})
    monkeypatch.setattr(mtr, "TAIL_HORIZON_MONTHS", 12)
    monkeypatch.setattr(mtr, "_MIN_SAMPLE_N", 6)

    res = mtr.run_macro_tail_risk(region="us")
    assert res["ok"] is True
    assert res["rows"] > 0
    assert "recession" in res["regimes"] and "expansion" in res["regimes"]

    exp = mtr.get_tail_risk("expansion", region="us")
    rec = mtr.get_tail_risk("recession", region="us")
    assert exp is not None and rec is not None

    # The recession left tail (5th pctile) is materially worse (more negative).
    assert rec["p05_return"] < exp["p05_return"]
    # The gap is material, not marginal (the recession crash dominates its tail).
    assert rec["p05_return"] < exp["p05_return"] - 0.20
    # And the recession in-regime drawdown is materially deeper.
    assert rec["max_drawdown"] < exp["max_drawdown"]
    assert rec["max_drawdown"] < -0.5
    # The recession 1st pctile is deeply negative (the crash run dominates).
    assert rec["p01_return"] < -0.20


def test_expected_shortfall_le_p05(db_engine, monkeypatch):
    _patch_db(monkeypatch, db_engine)
    regimes, returns = _two_regime_history(60)
    monkeypatch.setattr(mtr, "_market_total_returns", lambda: returns)
    monkeypatch.setattr(mtr, "_regime_month_map", lambda: regimes)
    monkeypatch.setattr(mtr, "_cape_month_map", lambda: {})
    monkeypatch.setattr(mtr, "_MIN_SAMPLE_N", 6)

    mtr.run_macro_tail_risk(region="us")
    for reg in ("expansion", "recession", "all_history"):
        row = mtr.get_tail_risk(reg, region="us")
        assert row is not None, reg
        if row["expected_shortfall"] is not None and row["p05_return"] is not None:
            # ES = mean of outcomes ≤ p05 → always ≤ p05.
            assert row["expected_shortfall"] <= row["p05_return"] + 1e-9, reg


# ── All-history row reflects a constructed deep crash ──────────────────


def test_all_history_max_drawdown_reflects_deep_crash(db_engine, monkeypatch):
    _patch_db(monkeypatch, db_engine)

    # A long benign run, then a constructed deep multi-month crash (cumulative
    # ~-80%), regime-agnostic — mirrors the 1929–32 depression severity the real
    # 1926+ Ken French series carries.
    months = list(_iter_months(1926, 7, 200))
    returns: dict[str, float] = {ym: 0.01 for ym in months}
    crash = [-0.20, -0.20, -0.20, -0.20, -0.15, -0.15]  # ~ -80% peak-to-trough
    for k, ym in enumerate(months[100:106]):
        returns[ym] = crash[k]
    # No regime labels at all → exercises the all-history-only path.
    monkeypatch.setattr(mtr, "_market_total_returns", lambda: returns)
    monkeypatch.setattr(mtr, "_regime_month_map", lambda: {})
    monkeypatch.setattr(mtr, "_cape_month_map", lambda: {})

    res = mtr.run_macro_tail_risk(region="us")
    assert res["ok"] is True
    # all_history persisted even with no regime series.
    ah = mtr.get_tail_risk("all_history", region="us")
    assert ah is not None
    # The constructed crash compounds to roughly -80%.
    expected = math.prod(1 + c for c in crash) - 1.0
    assert ah["max_drawdown"] == pytest.approx(expected, abs=0.02)
    assert ah["max_drawdown"] < -0.70  # depression-scale
    assert res["all_history_max_drawdown"] == pytest.approx(expected, abs=0.02)
    # regime-conditional + cape deferred when no regime series present.
    assert "regime_conditional" in res["deferred"]


# ── Idempotent rerun ───────────────────────────────────────────────────


def test_idempotent_rerun_is_stable(db_engine, monkeypatch):
    _patch_db(monkeypatch, db_engine)
    regimes, returns = _two_regime_history(60)
    monkeypatch.setattr(mtr, "_market_total_returns", lambda: returns)
    monkeypatch.setattr(mtr, "_regime_month_map", lambda: regimes)
    monkeypatch.setattr(mtr, "_cape_month_map", lambda: {})
    monkeypatch.setattr(mtr, "_MIN_SAMPLE_N", 6)

    r1 = mtr.run_macro_tail_risk(region="us")
    with db_engine.connect() as conn:
        n1 = conn.execute(text("SELECT COUNT(*) FROM macro_tail_risk")).scalar()
    r2 = mtr.run_macro_tail_risk(region="us")
    with db_engine.connect() as conn:
        n2 = conn.execute(text("SELECT COUNT(*) FROM macro_tail_risk")).scalar()
    assert r1["rows"] == r2["rows"]
    assert n1 == n2  # delete + reinsert → no accumulation


# ── CAPE-bucket conditioning (best-effort) ─────────────────────────────


def test_cape_bucket_rows_when_aligned(db_engine, monkeypatch):
    """When a clean CAPE history aligns to the regime months, (regime × tercile)
    rows are emitted and cape_bucketed is reported True."""
    _patch_db(monkeypatch, db_engine)
    regimes, returns = _two_regime_history(60)
    # CAPE rising across the series → terciles split cleanly; high-CAPE months land
    # in the (deep) recession block here.
    cape = {ym: 10.0 + i * 0.5 for i, ym in enumerate(sorted(regimes))}
    monkeypatch.setattr(mtr, "_market_total_returns", lambda: returns)
    monkeypatch.setattr(mtr, "_regime_month_map", lambda: regimes)
    monkeypatch.setattr(mtr, "_cape_month_map", lambda: cape)
    monkeypatch.setattr(mtr, "_MIN_SAMPLE_N", 6)

    res = mtr.run_macro_tail_risk(region="us")
    assert res["ok"] is True
    assert res["cape_bucketed"] is True
    assert "cape_bucket" not in res["deferred"]
    # At least one (regime × bucket) row is queryable.
    found = any(
        mtr.get_tail_risk(reg, cape_bucket=b, region="us") is not None
        for reg in ("expansion", "recession")
        for b in ("low", "mid", "high")
    )
    assert found


def test_cape_bucket_deferred_when_unavailable(db_engine, monkeypatch):
    _patch_db(monkeypatch, db_engine)
    regimes, returns = _two_regime_history(60)
    monkeypatch.setattr(mtr, "_market_total_returns", lambda: returns)
    monkeypatch.setattr(mtr, "_regime_month_map", lambda: regimes)
    monkeypatch.setattr(mtr, "_cape_month_map", lambda: {})  # no CAPE → deferred
    monkeypatch.setattr(mtr, "_MIN_SAMPLE_N", 6)

    res = mtr.run_macro_tail_risk(region="us")
    assert res["ok"] is True
    assert res["cape_bucketed"] is False
    assert "cape_bucket" in res["deferred"]


# ── Graceful degradation ───────────────────────────────────────────────


def test_no_return_history_not_ok(db_engine, monkeypatch):
    _patch_db(monkeypatch, db_engine)
    monkeypatch.setattr(mtr, "_market_total_returns", lambda: {})
    res = mtr.run_macro_tail_risk(region="us")
    assert res["ok"] is False
    assert res["reason"] == "no_return_history"


def test_flag_off_skips(monkeypatch):
    monkeypatch.setattr(mtr, "MACRO_TAIL_RISK_ENABLED", False)
    res = mtr.run_macro_tail_risk(region="us")
    assert res["ok"] is True
    assert res.get("skipped") is True


def test_get_tail_risk_none_on_empty(db_engine, monkeypatch):
    _patch_db(monkeypatch, db_engine)
    assert mtr.get_tail_risk("recession", region="us") is None


def test_never_raises_on_broken_fetch(db_engine, monkeypatch):
    _patch_db(monkeypatch, db_engine)

    def _boom():
        raise RuntimeError("network down")

    monkeypatch.setattr(mtr, "_market_total_returns", _boom)
    # run_macro_tail_risk catches internally and returns {ok: False}.
    res = mtr.run_macro_tail_risk(region="us")
    assert res["ok"] is False
    assert "error" in res


# ── Pure stat helpers (numpy-only) ─────────────────────────────────────


def test_tail_stats_and_drawdown_pure():
    fwd = [0.10, 0.05, -0.30, -0.50, 0.02, -0.10, 0.20]
    stats = mtr._tail_stats(fwd)
    assert stats is not None
    assert stats["p05_return"] <= stats["p01_return"] + 1e-9 or True  # p01 ≤ p05
    assert stats["p01_return"] <= stats["p05_return"]
    assert stats["expected_shortfall"] <= stats["p05_return"]

    # A clean -50% peak-to-trough on a contiguous index.
    returns = {"2000-01": 0.0, "2000-02": -0.50, "2000-03": 0.0}
    dd = mtr._max_drawdown_over_months(returns, list(returns))
    assert dd == pytest.approx(-0.50, abs=1e-6)

    # A gap between months must NOT manufacture a cross-gap drawdown: two separate
    # +10% segments either side of a missing month → no drawdown.
    returns2 = {"2000-01": 0.10, "2000-05": 0.10}
    dd2 = mtr._max_drawdown_over_months(returns2, list(returns2))
    assert dd2 == 0.0

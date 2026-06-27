"""Tests for macro_regime_outcomes (Macro Desk Phase 0c).

Strategy: SQLite tmp DB + run_migrations, monkeypatch `get_engine`, and stub the
two external inputs — the Phase-0a regime series (`_regime_month_map`) and the
per-ETF price history (`_etf_monthly_returns`) — with a small synthetic pattern
where one sector outperforms in 'expansion'. Factor fetch (`_build_factor_rows`)
is stubbed off by default so tests don't hit the network.
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
import app.engines.macro_regime_outcomes as mro


@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    return eng


# ── Synthetic data builders ────────────────────────────────────────────


def _alternating_regimes(n_months: int = 60) -> dict[str, str]:
    """A clean two-regime history: 30 months 'expansion' then 30 'recession'.
    Months are 2000-01 .. (n_months later)."""
    out: dict[str, str] = {}
    y, m = 2000, 1
    for i in range(n_months):
        out[f"{y}-{m:02d}"] = "expansion" if i < n_months // 2 else "recession"
        m += 1
        if m > 12:
            m = 1
            y += 1
    return out


def _returns_for(regime_map: dict[str, str], exp_ret: float, rec_ret: float) -> dict[str, float]:
    """Build monthly returns that key off the regime LABEL of each month: a flat
    `exp_ret` in expansion months and `rec_ret` in recession months. Keys match
    the regime map exactly so every anchor month has forward data."""
    return {
        ym: (exp_ret if regime == "expansion" else rec_ret)
        for ym, regime in regime_map.items()
    }


# ── Core population + math ─────────────────────────────────────────────


def test_populates_per_regime_dimension_bucket(db_engine, monkeypatch):
    monkeypatch.setattr(mro, "get_engine", lambda: db_engine, raising=False)
    # patch the get_engine used inside _persist / read helper (imported lazily)
    import app.db as appdb
    monkeypatch.setattr(appdb, "get_engine", lambda: db_engine)

    regimes = _alternating_regimes(60)
    monkeypatch.setattr(mro, "_regime_month_map", lambda: regimes)

    # Two sectors: Tech outperforms in expansion (+3%/mo) and craters in
    # recession (-2%/mo); Utilities is flat-ish both ways.
    def fake_etf(symbol: str) -> dict[str, float]:
        if symbol == "XLK":
            return _returns_for(regimes, exp_ret=0.03, rec_ret=-0.02)
        if symbol == "XLU":
            return _returns_for(regimes, exp_ret=0.005, rec_ret=0.005)
        return {}

    monkeypatch.setattr(mro, "_etf_monthly_returns", fake_etf)
    # Only run two sectors / no regions / no factors to keep it focused.
    monkeypatch.setattr(mro, "_SECTOR_ETFS", {"Information Technology": "XLK", "Utilities": "XLU"})
    monkeypatch.setattr(mro, "_REGION_ETFS", {})
    monkeypatch.setattr(mro, "_build_factor_rows", lambda rbm: ([], False))

    res = mro.run_regime_outcomes(region="us")
    assert res["ok"] is True
    assert res["rows"] > 0
    assert "sector" in res["dimensions"]

    with db_engine.connect() as conn:
        rows = conn.execute(text(
            "SELECT regime, dimension, bucket, horizon_months, fwd_return_mean, sample_n "
            "FROM macro_regime_outcomes ORDER BY bucket, regime, horizon_months"
        )).fetchall()
    assert rows
    # Every row is a sector cell with a positive sample.
    for r in rows:
        assert r[1] == "sector"
        assert r[5] >= mro._MIN_SAMPLE_N


def test_forward_return_math_on_synthetic_pattern(db_engine, monkeypatch):
    import app.db as appdb
    monkeypatch.setattr(appdb, "get_engine", lambda: db_engine)

    regimes = _alternating_regimes(60)
    monkeypatch.setattr(mro, "_regime_month_map", lambda: regimes)

    def fake_etf(symbol: str) -> dict[str, float]:
        # Tech: +3%/mo in expansion, -2%/mo in recession.
        return _returns_for(regimes, exp_ret=0.03, rec_ret=-0.02)

    monkeypatch.setattr(mro, "_etf_monthly_returns", fake_etf)
    monkeypatch.setattr(mro, "_SECTOR_ETFS", {"Information Technology": "XLK"})
    monkeypatch.setattr(mro, "_REGION_ETFS", {})
    monkeypatch.setattr(mro, "_build_factor_rows", lambda rbm: ([], False))
    # Single 6-month horizon for a crisp expected number.
    monkeypatch.setattr(mro, "HORIZONS_MONTHS", (6,))

    mro.run_regime_outcomes(region="us")

    out = mro.get_regime_outcomes("expansion", dimension="sector", region="us")
    assert out is not None
    tech = next(r for r in out if r["bucket"] == "Information Technology")
    # A pure 6-month forward window of expansion months at +3%/mo compounds to
    # 1.03**6 - 1 ≈ 0.1941. Most expansion anchors have a fully-expansion forward
    # window (only the last few before the regime flip cross into recession), so
    # the MEDIAN forward return equals that pure-window number exactly.
    pure_expansion = (1.03 ** 6) - 1.0
    assert tech["fwd_return_median"] == pytest.approx(pure_expansion, abs=1e-3)
    # The mean is dragged down by boundary windows but stays clearly positive.
    assert 0.0 < tech["fwd_return_mean"] <= pure_expansion + 1e-6
    # Recession forward return should be clearly negative and lower than expansion.
    rec = mro.get_regime_outcomes("recession", dimension="sector", region="us")
    rec_tech = next(r for r in rec if r["bucket"] == "Information Technology")
    assert rec_tech["fwd_return_median"] < 0
    assert rec_tech["fwd_return_mean"] < tech["fwd_return_mean"]


def test_idempotent_rerun_is_stable(db_engine, monkeypatch):
    import app.db as appdb
    monkeypatch.setattr(appdb, "get_engine", lambda: db_engine)

    regimes = _alternating_regimes(60)
    monkeypatch.setattr(mro, "_regime_month_map", lambda: regimes)
    monkeypatch.setattr(mro, "_etf_monthly_returns",
                        lambda s: _returns_for(regimes, 0.03, -0.02))
    monkeypatch.setattr(mro, "_SECTOR_ETFS", {"Information Technology": "XLK"})
    monkeypatch.setattr(mro, "_REGION_ETFS", {})
    monkeypatch.setattr(mro, "_build_factor_rows", lambda rbm: ([], False))

    r1 = mro.run_regime_outcomes(region="us")
    with db_engine.connect() as conn:
        n1 = conn.execute(text("SELECT COUNT(*) FROM macro_regime_outcomes")).scalar()
    r2 = mro.run_regime_outcomes(region="us")
    with db_engine.connect() as conn:
        n2 = conn.execute(text("SELECT COUNT(*) FROM macro_regime_outcomes")).scalar()
    assert r1["rows"] == r2["rows"]
    assert n1 == n2  # delete + reinsert → no accumulation


def test_region_dimension_included(db_engine, monkeypatch):
    import app.db as appdb
    monkeypatch.setattr(appdb, "get_engine", lambda: db_engine)

    regimes = _alternating_regimes(60)
    monkeypatch.setattr(mro, "_regime_month_map", lambda: regimes)
    monkeypatch.setattr(mro, "_etf_monthly_returns",
                        lambda s: _returns_for(regimes, 0.02, -0.01))
    monkeypatch.setattr(mro, "_SECTOR_ETFS", {})
    monkeypatch.setattr(mro, "_REGION_ETFS", {"US": "SPY"})
    monkeypatch.setattr(mro, "_build_factor_rows", lambda rbm: ([], False))

    res = mro.run_regime_outcomes(region="us")
    assert res["ok"] is True
    assert "region" in res["dimensions"]
    out = mro.get_regime_outcomes("expansion", dimension="region", region="us")
    assert out is not None
    assert any(r["bucket"] == "US" for r in out)


# ── Graceful degradation ───────────────────────────────────────────────


def test_no_regime_series_returns_not_ok(db_engine, monkeypatch):
    import app.db as appdb
    monkeypatch.setattr(appdb, "get_engine", lambda: db_engine)
    monkeypatch.setattr(mro, "_regime_month_map", lambda: {})
    res = mro.run_regime_outcomes(region="us")
    assert res["ok"] is False
    assert res["reason"] == "no_regime_series"


def test_no_bucket_history_returns_not_ok(db_engine, monkeypatch):
    import app.db as appdb
    monkeypatch.setattr(appdb, "get_engine", lambda: db_engine)
    regimes = _alternating_regimes(60)
    monkeypatch.setattr(mro, "_regime_month_map", lambda: regimes)
    monkeypatch.setattr(mro, "_etf_monthly_returns", lambda s: {})  # no price data
    monkeypatch.setattr(mro, "_build_factor_rows", lambda rbm: ([], False))
    res = mro.run_regime_outcomes(region="us")
    assert res["ok"] is False
    assert res["reason"] == "no_bucket_history"


def test_flag_off_skips(db_engine, monkeypatch):
    monkeypatch.setattr(mro, "MACRO_REGIME_OUTCOMES_ENABLED", False)
    res = mro.run_regime_outcomes(region="us")
    assert res["ok"] is True
    assert res.get("skipped") is True


def test_get_regime_outcomes_none_on_empty(db_engine, monkeypatch):
    import app.db as appdb
    monkeypatch.setattr(appdb, "get_engine", lambda: db_engine)
    assert mro.get_regime_outcomes("expansion", region="us") is None


def test_min_sample_n_filters_thin_cells(db_engine, monkeypatch):
    """A history too short to produce MIN_SAMPLE_N full forward windows for a
    regime yields no rows for that regime (no 1-sample 'authoritative' cells)."""
    import app.db as appdb
    monkeypatch.setattr(appdb, "get_engine", lambda: db_engine)

    # Only 14 months total. For a 12-month horizon, just 2 anchor months can have
    # a full forward window → below the default MIN_SAMPLE_N of 3.
    regimes = _alternating_regimes(14)
    monkeypatch.setattr(mro, "_regime_month_map", lambda: regimes)
    monkeypatch.setattr(mro, "_etf_monthly_returns",
                        lambda s: _returns_for(regimes, 0.01, -0.01))
    monkeypatch.setattr(mro, "_SECTOR_ETFS", {"Information Technology": "XLK"})
    monkeypatch.setattr(mro, "_REGION_ETFS", {})
    monkeypatch.setattr(mro, "_build_factor_rows", lambda rbm: ([], False))
    monkeypatch.setattr(mro, "HORIZONS_MONTHS", (12,))
    monkeypatch.setattr(mro, "_MIN_SAMPLE_N", 3)

    res = mro.run_regime_outcomes(region="us")
    # No cell clears MIN_SAMPLE_N → no usable bucket history.
    assert res["ok"] is False
    assert res["reason"] == "no_bucket_history"


# ── Factor parsing (offline, no network) ───────────────────────────────


def test_parse_ff_monthly_basic():
    csv_text = (
        "This file was created using the test database.\n"
        "\n"
        ",Mkt-RF,SMB,HML,RMW,CMA,RF\n"
        "200001,    5.00,   -1.00,    2.00,    0.50,   -0.30,    0.40\n"
        "200002,   -2.00,    1.50,   -99.99,    0.10,    0.20,    0.40\n"
        "\n"
        "Annual Factors: January-December\n"
        "2000,   12.00,    3.00,    8.00,    1.00,    0.50,    5.00\n"
    )
    parsed = mro._parse_ff_monthly(csv_text, mro._FF_FACTOR_COLS)
    # Percent → decimal.
    assert parsed["Mkt-RF"]["2000-01"] == pytest.approx(0.05)
    assert parsed["SMB"]["2000-02"] == pytest.approx(0.015)
    # -99.99 sentinel dropped.
    assert "2000-02" not in parsed["HML"]
    # Annual section ignored (no '2000' key — only YYYY-MM keys).
    assert all("-" in k for k in parsed["Mkt-RF"])
    assert "2000" not in parsed["Mkt-RF"]


def test_monthly_closes_and_returns():
    rows = [
        {"ts": "2000-01-31T00:00:00+00:00", "close": 100.0},
        {"ts": "2000-02-29T00:00:00+00:00", "close": 110.0},
        {"ts": "2000-02-15T00:00:00+00:00", "close": 105.0},  # earlier in month, loses
        {"ts": "2000-03-31T00:00:00+00:00", "close": 99.0},
    ]
    closes = mro._monthly_closes_from_history(rows)
    assert closes["2000-02"] == 110.0  # last day of month wins
    rets = mro._monthly_returns_from_closes(closes)
    assert rets["2000-02"] == pytest.approx(0.10)
    assert rets["2000-03"] == pytest.approx(99.0 / 110.0 - 1.0)
    # First month has no prior → no return.
    assert "2000-01" not in rets

"""Tests for Macro Research Desk Track A2 — per-stock macro sensitivities.

Covers three things:
  1. The `macro_sensitivity` engine itself — that a constructed rate-sensitive
     price series recovers rate_beta < 0, a credit-sensitive one recovers
     credit_beta < 0, insufficient overlap is skipped (no raise), the upsert is
     idempotent, `get_macro_sensitivity` is None on empty, and everything is
     numpy-only (no scipy/sklearn/statsmodels).
  2. The A1 scenario-tilt integration — a high-sensitivity name tilts MORE than
     a low-sensitivity name in the SAME sector/regime, and a None sensitivity
     falls back to the sector elasticity unchanged.
  3. The A3 macro-fit integration — the sensitivity clause appears for a
     rate-sensitive name, is absent/graceful when there's no data, and stays
     assessment-framed (no imperatives).

The engine reads the factor series via `fred_client.fetch_series` and prices
from `market_price_daily`; we monkeypatch the factor fetch and seed a SQLite DB
so the tests are hermetic (no network).
"""
from __future__ import annotations

import math

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
import app.engines.macro_sensitivity as ms


# ── Synthetic factor + price construction ──────────────────────────────


def _weeks(n: int) -> list[str]:
    """n consecutive Mondays as YYYY-MM-DD (well-defined ISO weeks)."""
    from datetime import date, timedelta

    start = date(2023, 1, 2)  # a Monday
    return [(start + timedelta(weeks=i)).isoformat() for i in range(n)]


def _factor_obs(dates: list[str], values: list[float]) -> list[dict]:
    return [{"date": d, "value": v} for d, v in zip(dates, values)]


def _install_factor_fetch(monkeypatch, *, rate, usd, credit, dates):
    """Patch fred_client.fetch_series to return the three synthetic LEVEL series
    (the engine reduces them to weekly changes internally)."""
    import app.engines.macro_sources.fred_client as fc

    series_map = {
        "DGS10": _factor_obs(dates, rate),
        "DTWEXBGS": _factor_obs(dates, usd),
        "BAMLH0A0HYM2": _factor_obs(dates, credit),
    }

    def _fetch_series(series_id, *, start_date=None, api_key=None):
        return {"ok": True, "series_id": series_id,
                "observations": series_map.get(series_id, [])}

    monkeypatch.setattr(fc, "fetch_series", _fetch_series)
    # Ensure the engine doesn't early-out on a missing key.
    monkeypatch.setenv("FRED_API_KEY", "test-key")


@pytest.fixture
def db_engine(tmp_path, monkeypatch):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    monkeypatch.setattr(ms, "get_engine", lambda: eng, raising=False)
    # Patch the lazily-imported get_engine inside the engine's functions too.
    import app.db as appdb
    monkeypatch.setattr(appdb, "get_engine", lambda: eng)
    return eng


def _seed_prices(eng, symbol: str, dates: list[str], closes: list[float], region="us"):
    with eng.connect() as conn:
        for d, c in zip(dates, closes):
            conn.execute(
                text("""
                    INSERT INTO market_price_daily (symbol, region, ts, close, volume)
                    VALUES (:s, :r, :t, :c, :v)
                """),
                {"s": symbol, "r": region, "t": d + "T00:00:00", "c": c, "v": 1000},
            )
        conn.commit()


def _build_rate_sensitive_closes(dates, rate_levels, *, beta=-8.0, base=100.0):
    """A close series whose WEEKLY return is `beta` × the weekly Δrate (+ a tiny
    deterministic drift). beta<0 → rate-sensitive (hurt by rising rates)."""
    closes = [base]
    for i in range(1, len(dates)):
        d_rate = rate_levels[i] - rate_levels[i - 1]
        ret = beta * d_rate + 0.0005  # small drift
        closes.append(closes[-1] * (1.0 + ret))
    return closes


def _build_credit_sensitive_closes(dates, credit_levels, *, beta=-3.0, base=100.0):
    closes = [base]
    for i in range(1, len(dates)):
        d_credit = credit_levels[i] - credit_levels[i - 1]
        ret = beta * d_credit + 0.0005
        closes.append(closes[-1] * (1.0 + ret))
    return closes


# ── Engine tests ───────────────────────────────────────────────────────


def test_rate_sensitive_series_recovers_negative_rate_beta(db_engine, monkeypatch):
    n = 120
    dates = _weeks(n)
    # A wandering 10Y level; flat USD + credit so rate is the live factor.
    rate = [3.5 + 0.15 * math.sin(i / 3.0) for i in range(n)]
    usd = [120.0 + 0.0 * i for i in range(n)]
    credit = [4.0 + 0.0 * i for i in range(n)]
    _install_factor_fetch(monkeypatch, rate=rate, usd=usd, credit=credit, dates=dates)

    closes = _build_rate_sensitive_closes(dates, rate, beta=-8.0)
    _seed_prices(db_engine, "DURX", dates, closes)

    res = ms.run_macro_sensitivities(symbols=["DURX"], region="us")
    assert res["ok"] is True
    assert res["count"] == 1

    row = ms.get_macro_sensitivity("DURX", region="us")
    assert row is not None
    assert row["rate_beta"] < 0  # hurt by rising rates
    assert row["lookback_weeks"] >= ms.MACRO_SENSITIVITY_MIN_WEEKS
    assert 0.0 <= row["r2"] <= 1.0


def test_credit_sensitive_series_recovers_negative_credit_beta(db_engine, monkeypatch):
    n = 120
    dates = _weeks(n)
    rate = [3.5 + 0.0 * i for i in range(n)]
    usd = [120.0 + 0.0 * i for i in range(n)]
    credit = [4.0 + 0.20 * math.sin(i / 4.0) for i in range(n)]
    _install_factor_fetch(monkeypatch, rate=rate, usd=usd, credit=credit, dates=dates)

    closes = _build_credit_sensitive_closes(dates, credit, beta=-3.0)
    _seed_prices(db_engine, "JUNK", dates, closes)

    res = ms.run_macro_sensitivities(symbols=["JUNK"], region="us")
    assert res["ok"] is True and res["count"] == 1

    row = ms.get_macro_sensitivity("JUNK", region="us")
    assert row is not None
    assert row["credit_beta"] < 0  # hurt by widening spreads


def test_insufficient_overlap_is_skipped_no_raise(db_engine, monkeypatch):
    n = 120
    dates = _weeks(n)
    rate = [3.5 + 0.1 * math.sin(i / 3.0) for i in range(n)]
    usd = [120.0] * n
    credit = [4.0] * n
    _install_factor_fetch(monkeypatch, rate=rate, usd=usd, credit=credit, dates=dates)

    # Only ~10 weeks of prices → well under the 52-week minimum → skipped.
    short_dates = dates[:10]
    closes = _build_rate_sensitive_closes(short_dates, rate[:10])
    _seed_prices(db_engine, "TOOSHORT", short_dates, closes)

    res = ms.run_macro_sensitivities(symbols=["TOOSHORT"], region="us")
    assert res["ok"] is True
    assert res["count"] == 0
    assert res["skipped"] == 1
    assert ms.get_macro_sensitivity("TOOSHORT", region="us") is None


def test_idempotent_upsert(db_engine, monkeypatch):
    n = 120
    dates = _weeks(n)
    rate = [3.5 + 0.15 * math.sin(i / 3.0) for i in range(n)]
    usd = [120.0] * n
    credit = [4.0] * n
    _install_factor_fetch(monkeypatch, rate=rate, usd=usd, credit=credit, dates=dates)
    closes = _build_rate_sensitive_closes(dates, rate)
    _seed_prices(db_engine, "IDEM", dates, closes)

    ms.run_macro_sensitivities(symbols=["IDEM"], region="us")
    ms.run_macro_sensitivities(symbols=["IDEM"], region="us")  # run twice

    with db_engine.connect() as conn:
        cnt = conn.execute(
            text("SELECT COUNT(*) FROM macro_sensitivities WHERE symbol='IDEM'")
        ).scalar()
    assert cnt == 1  # only one row, not two


def test_get_macro_sensitivity_none_on_empty(db_engine):
    assert ms.get_macro_sensitivity("NOPE", region="us") is None


def test_feature_disabled_skips(db_engine, monkeypatch):
    monkeypatch.setattr(ms, "MACRO_SENSITIVITY_ENABLED", False)
    res = ms.run_macro_sensitivities(symbols=["X"], region="us")
    assert res["ok"] is True and res.get("skipped") is True


def test_numpy_only_no_heavy_stats_deps():
    """The engine must use numpy only — no scipy/sklearn/statsmodels IMPORTS.

    (We check import statements, not docstring mentions — the module docstring
    deliberately names the banned libs to document the constraint.)"""
    import ast
    import inspect

    tree = ast.parse(inspect.getsource(ms))
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(a.name.split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])
    for banned in ("scipy", "sklearn", "statsmodels"):
        assert banned not in imported, f"{banned} must not be imported in macro_sensitivity"
    assert "numpy" in imported  # the engine does use numpy


# ── A1 scenario-tilt integration ───────────────────────────────────────


def _install_tilt_substrate(monkeypatch, sensitivity_by_symbol: dict):
    """Minimal late-cycle substrate that yields a non-zero tilt, plus a
    monkeypatched per-name sensitivity lookup."""
    import app.engines.macro_history as mh
    import app.engines.macro_regime as mr
    import app.engines.macro_regime_outcomes as mro
    import app.engines.macro_view as mv
    import app.engines.macro_panel as mp
    import app.engines.macro_sensitivity as msens

    base_rates = {
        "curve_inverted_3m->recession_12m": 0.53,
        "lei_yoy_below_neg2->recession_12m": 0.60,
        "hy_oas_above_5->recession_12m": 0.55,
        "warning_signal_hit_rate:curve_inverted": 0.30,
        "warning_signal_hit_rate:lei_negative": 0.25,
        "warning_signal_hit_rate:hy_widening": 0.28,
    }
    panel = {"t10y2y": -0.30, "lei_yoy": -3.5, "bamlh0a0hym2": 5.6,
             "vixcls": 20, "gpr_index": 120}

    monkeypatch.setattr(mh, "fetch_base_rate",
                        lambda c, region="us": ({"condition": c, "prob": base_rates[c]} if c in base_rates else None))
    monkeypatch.setattr(mro, "get_regime_outcomes", lambda *a, **k: None)
    monkeypatch.setattr(mv, "get_macro_view", lambda region="us": None)
    monkeypatch.setattr(mp, "get_latest_panel", lambda conn=None: dict(panel))
    monkeypatch.setattr(mp, "get_trend", lambda *a, **k: None)
    monkeypatch.setattr(mr, "get_latest_regime", lambda conn=None: {"regime": "late_cycle"})

    def _get_sens(symbol, region="us"):
        return sensitivity_by_symbol.get(symbol.upper())

    monkeypatch.setattr(msens, "get_macro_sensitivity", _get_sens)


def test_high_sensitivity_name_tilts_more_than_low(monkeypatch):
    import app.engines.macro_scenario_tilt as mst

    _install_tilt_substrate(monkeypatch, {
        # Same sector; HIGH has much larger |rate|+|credit| betas.
        "HIGHX": {"rate_beta": -0.08, "credit_beta": -0.06, "fx_beta": 0.0, "r2": 0.4},
        "LOWX": {"rate_beta": -0.001, "credit_beta": -0.001, "fx_beta": 0.0, "r2": 0.4},
    })

    base = {"bull": 0.30, "base": 0.45, "bear": 0.25}
    hi = mst.compute_macro_scenario_tilt(base, "HIGHX", "Industrials", region="us")
    lo = mst.compute_macro_scenario_tilt(base, "LOWX", "Industrials", region="us")

    assert hi["applied"] is True and lo["applied"] is True
    # Both tilt the same direction (bear), but the high-sensitivity name moves
    # MORE in magnitude.
    assert hi["delta_bear_pp"] > 0 and lo["delta_bear_pp"] > 0
    assert abs(hi["delta_bear_pp"]) > abs(lo["delta_bear_pp"])
    # Provenance carries the sensitivity multiplier.
    assert hi.get("sensitivity", {}).get("elasticity_mult", 1.0) > 1.0


def test_none_sensitivity_falls_back_to_sector_elasticity(monkeypatch):
    import app.engines.macro_scenario_tilt as mst

    _install_tilt_substrate(monkeypatch, {})  # no sensitivity rows → None

    base = {"bull": 0.30, "base": 0.45, "bear": 0.25}
    res = mst.compute_macro_scenario_tilt(base, "NONEX", "Industrials", region="us")
    assert res["applied"] is True
    assert res["delta_bear_pp"] > 0
    # No sensitivity provenance and no sensitivity signal → pure sector elasticity.
    assert "sensitivity" not in res
    assert not any("macro-sensitivity" in s for s in res.get("signals", []))


def test_sensitivity_multiplier_never_flips_sign(monkeypatch):
    import app.engines.macro_scenario_tilt as mst

    # Even an extreme sensitivity must not flip a bear tilt into a bull tilt.
    _install_tilt_substrate(monkeypatch, {
        "EXTREME": {"rate_beta": -0.5, "credit_beta": -0.5, "fx_beta": 0.0, "r2": 0.9},
    })
    base = {"bull": 0.30, "base": 0.45, "bear": 0.25}
    res = mst.compute_macro_scenario_tilt(base, "EXTREME", "Industrials", region="us")
    assert res["delta_bear_pp"] > 0  # still bear, sign preserved


# ── A3 macro-fit integration ───────────────────────────────────────────


def _install_fit_substrate(monkeypatch, *, sector_by_symbol, sensitivity_by_symbol):
    import app.engines.macro_regime as mr
    import app.engines.macro_regime_outcomes as mro
    import app.engines.macro_view as mv
    import app.engines.symbol_enrichment as se
    import app.engines.macro_sensitivity as msens

    monkeypatch.setattr(mr, "get_latest_regime", lambda conn=None: {"regime": "late_cycle"})
    # A simple sector-outcome distribution so the fit has substrate.
    cells = [
        {"bucket": "Information Technology", "horizon_months": 12, "fwd_return_mean": 0.03},
        {"bucket": "Utilities", "horizon_months": 12, "fwd_return_mean": 0.10},
        {"bucket": "Energy", "horizon_months": 12, "fwd_return_mean": -0.10},
    ]
    monkeypatch.setattr(mro, "get_regime_outcomes",
                        lambda reg, dimension=None, region="us": cells if dimension == "sector" else None)
    monkeypatch.setattr(mv, "get_macro_view", lambda region="us": None)

    def _enr(symbols, region="us", skip_cache=False):
        out = {}
        for s in symbols:
            su = s.upper()
            if su in sector_by_symbol:
                out[su] = {"sector": sector_by_symbol[su]}
        return out

    monkeypatch.setattr(se, "get_enriched_symbols", _enr)
    monkeypatch.setattr(msens, "get_macro_sensitivity",
                        lambda symbol, region="us": sensitivity_by_symbol.get(symbol.upper()))


_IMPERATIVES = ("avoid", "buy ", "sell ", "you should", "we recommend", "trim", "add to")


def test_fit_sensitivity_clause_appears_for_rate_sensitive(monkeypatch):
    import app.engines.macro_fit as mf

    _install_fit_substrate(
        monkeypatch,
        sector_by_symbol={"DURX": "Information Technology"},
        sensitivity_by_symbol={
            "DURX": {"rate_beta": -0.05, "credit_beta": -0.001, "fx_beta": 0.0, "r2": 0.3},
        },
    )
    res = mf.compute_macro_fit("DURX", region="us")
    assert res is not None
    assert "rate-sensitive" in res["detail"].lower()
    assert "long-duration" in res["detail"].lower()
    # Provenance signal present.
    assert any("sensitivity" in s for s in res["signals"])
    # Still assessment-framed — no imperatives.
    low = (res["headline"] + " " + res["detail"]).lower()
    for imp in _IMPERATIVES:
        assert imp not in low, f"imperative '{imp}' leaked into fit copy"


def test_fit_graceful_when_no_sensitivity_data(monkeypatch):
    import app.engines.macro_fit as mf

    _install_fit_substrate(
        monkeypatch,
        sector_by_symbol={"PLAIN": "Information Technology"},
        sensitivity_by_symbol={},  # no row
    )
    res = mf.compute_macro_fit("PLAIN", region="us")
    assert res is not None  # still renders the regime read
    low = res["detail"].lower()
    assert "rate-sensitive" not in low
    assert "credit-sensitive" not in low
    assert "usd-sensitive" not in low


def test_fit_weak_r2_does_not_add_clause(monkeypatch):
    import app.engines.macro_fit as mf

    _install_fit_substrate(
        monkeypatch,
        sector_by_symbol={"NOISY": "Information Technology"},
        sensitivity_by_symbol={
            # Large beta but R² below the min → not trusted → no clause.
            "NOISY": {"rate_beta": -0.10, "credit_beta": -0.10, "fx_beta": 0.0, "r2": 0.01},
        },
    )
    res = mf.compute_macro_fit("NOISY", region="us")
    assert res is not None
    assert "rate-sensitive" not in res["detail"].lower()

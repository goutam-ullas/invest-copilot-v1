"""Tests for macro_history — the Macro Desk Phase 0a substrate.

Uses a SQLite tmp DB + run_migrations, monkeypatches get_engine, and mocks the
FRED fetch with a small synthetic multi-decade series that encodes a known
"recession after curve inversion" pattern so the base-rate math is checkable.
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines import macro_history
from app.engines.macro_regime import classify_regime


@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    return eng


# ── Synthetic FRED history ─────────────────────────────────────────────
#
# We build ~10 years of monthly data with TWO inversion→recession episodes so
# the base-rate denominators are non-trivial:
#   • Years 2002-2009: long benign expansion (curve positive, low HY OAS).
#   • A curve inversion in 2007 (months 2007-01..2007-12) FOLLOWED by an NBER
#     recession in 2008 (USREC=1 for all of 2008) and elevated HY OAS.
#   • A second inversion in 2010 followed by a 2011 recession (USREC=1 in 2011).
# After 2011 it recovers. This gives a clear "inversion predicts recession"
# signal the base-rate test can assert on.

def _build_synthetic():
    """Return a dict series_id -> [{date, value}] of monthly observations."""
    months = []
    for year in range(2002, 2013):
        for m in range(1, 13):
            months.append(f"{year}-{m:02d}-01")

    def base(val, override):
        return [{"date": d, "value": override.get(d[:7], val)} for d in months]

    # Curve (T10Y2Y): positive most of the time, inverted 2007 and 2010.
    curve_override = {}
    for m in range(1, 13):
        curve_override[f"2007-{m:02d}"] = -0.4
        curve_override[f"2010-{m:02d}"] = -0.3
    t10y2y = base(1.2, curve_override)

    # HY OAS: ~3% normally, spikes >5% during the 2008 + 2011 recessions.
    hy_override = {}
    for m in range(1, 13):
        hy_override[f"2008-{m:02d}"] = 8.0
        hy_override[f"2011-{m:02d}"] = 6.0
    hy = base(3.0, hy_override)

    # Recession prob: low normally, high in recession years.
    rec_override = {}
    for m in range(1, 13):
        rec_override[f"2008-{m:02d}"] = 60.0
        rec_override[f"2011-{m:02d}"] = 55.0
    recproba = base(5.0, rec_override)

    # Unemployment: ~4% normally, elevated in recessions.
    unr_override = {}
    for m in range(1, 13):
        unr_override[f"2008-{m:02d}"] = 8.0
        unr_override[f"2011-{m:02d}"] = 7.0
    unrate = base(4.0, unr_override)

    # USREC ground truth: 1 for all of 2008 + 2011, else 0.
    usrec_override = {}
    for m in range(1, 13):
        usrec_override[f"2008-{m:02d}"] = 1.0
        usrec_override[f"2011-{m:02d}"] = 1.0
    usrec = base(0.0, usrec_override)

    # USPHCI (level → lei_yoy): grow steadily, dip during recessions so YoY < 0.
    usphci = []
    val = 100.0
    for d in months:
        ym = d[:7]
        if ym.startswith("2008") or ym.startswith("2011"):
            val *= 0.97  # contracting → negative YoY
        else:
            val *= 1.004
        usphci.append({"date": d, "value": round(val, 3)})

    return {
        "T10Y2Y": t10y2y,
        "BAMLH0A0HYM2": hy,
        "RECPROUSM156N": recproba,
        "UNRATE": unrate,
        "USREC": usrec,
        "USPHCI": usphci,
        "DGS10": base(3.5, {}),
        "DGS2": base(2.3, {}),
    }


@pytest.fixture
def mock_fred(monkeypatch):
    data = _build_synthetic()

    def fake_fetch_series(series_id, *, start_date=None, api_key=None):
        obs = data.get(series_id)
        if obs is None:
            return {"ok": True, "series_id": series_id, "observations": []}
        return {"ok": True, "series_id": series_id, "observations": obs}

    import app.engines.macro_sources.fred_client as fc
    monkeypatch.setattr(fc, "fetch_series", fake_fetch_series)
    return data


# ── Tests ──────────────────────────────────────────────────────────────


def test_run_populates_all_three_tables(db_engine, monkeypatch, mock_fred):
    monkeypatch.setattr(macro_history, "get_engine", lambda: db_engine, raising=False)
    monkeypatch.setattr("app.db.get_engine", lambda: db_engine)

    result = macro_history.run_macro_history(region="us")
    assert result["ok"] is True
    assert result["episodes"] >= 1
    assert result["transitions"] >= 1
    assert result["base_rates"] >= 1

    with db_engine.connect() as conn:
        ep = conn.execute(text("SELECT COUNT(*) FROM macro_regime_episodes WHERE region='us'")).scalar()
        tr = conn.execute(text("SELECT COUNT(*) FROM macro_regime_transitions WHERE region='us'")).scalar()
        br = conn.execute(text("SELECT COUNT(*) FROM macro_base_rates WHERE region='us'")).scalar()
    assert ep >= 1 and tr >= 1 and br >= 1


def test_classifier_reuse_is_wired(db_engine, monkeypatch, mock_fred):
    """The historical regime series must come from the LIVE classifier — assert
    that a recession-shaped panel built from our synthetic data classifies the
    same way macro_regime.classify_regime does, and that 'recession' episodes
    actually appear in the persisted history for our 2008/2011 recession years.
    """
    monkeypatch.setattr(macro_history, "get_engine", lambda: db_engine, raising=False)
    monkeypatch.setattr("app.db.get_engine", lambda: db_engine)

    # A 2008-style panel → classifier says 'recession'.
    panel = {"recproba": 60.0, "t10y2y": -0.4, "lei_yoy": -3.0, "bamlh0a0hym2": 8.0, "unrate": 8.0}
    assert classify_regime(panel)["regime"] == "recession"

    macro_history.run_macro_history(region="us")
    with db_engine.connect() as conn:
        regimes = [r[0] for r in conn.execute(
            text("SELECT DISTINCT regime FROM macro_regime_episodes WHERE region='us'")
        ).fetchall()]
    # The recession years must surface as recession episodes (proves the live
    # classifier ran over history, not a stub).
    assert "recession" in regimes


def test_base_rate_math_inversion_predicts_recession(db_engine, monkeypatch, mock_fred):
    monkeypatch.setattr(macro_history, "get_engine", lambda: db_engine, raising=False)
    monkeypatch.setattr("app.db.get_engine", lambda: db_engine)

    macro_history.run_macro_history(region="us")

    # Both 2007 and 2010 inversions are followed by a recession within 12 months
    # in the synthetic data → P(recession 12m | curve inverted 1m) should be high.
    br = macro_history.fetch_base_rate("curve_inverted_1m->recession_12m", region="us")
    assert br is not None
    assert br["denominator"] > 0
    assert br["numerator"] > 0
    assert br["prob"] is not None
    # Every inverted month here precedes a recession within 12m → prob == 1.0.
    assert br["prob"] == pytest.approx(1.0, abs=0.01)

    # The 6-month-sustained-inversion condition should also be populated and
    # have prob in [0, 1].
    br6 = macro_history.fetch_base_rate("curve_inverted_6m->recession_12m", region="us")
    assert br6 is not None
    assert 0.0 <= (br6["prob"] or 0.0) <= 1.0

    # LEI and HY conditions exist too.
    lei = macro_history.fetch_base_rate("lei_yoy_below_neg2->recession_12m", region="us")
    hy = macro_history.fetch_base_rate("hy_oas_above_5->recession_12m", region="us")
    assert lei is not None and hy is not None


def test_get_regime_stats(db_engine, monkeypatch, mock_fred):
    monkeypatch.setattr(macro_history, "get_engine", lambda: db_engine, raising=False)
    monkeypatch.setattr("app.db.get_engine", lambda: db_engine)

    macro_history.run_macro_history(region="us")
    stats = macro_history.get_regime_stats("recession", region="us")
    assert stats is not None
    assert stats["regime"] == "recession"
    assert stats["n_episodes"] >= 1
    d = stats["duration_days"]
    assert d["mean"] > 0 and d["median"] > 0
    assert d["p25"] <= d["p75"] or d["min"] == d["max"]
    assert isinstance(stats["follows"], list)


def test_idempotent_rerun(db_engine, monkeypatch, mock_fred):
    monkeypatch.setattr(macro_history, "get_engine", lambda: db_engine, raising=False)
    monkeypatch.setattr("app.db.get_engine", lambda: db_engine)

    macro_history.run_macro_history(region="us")
    with db_engine.connect() as conn:
        n1 = conn.execute(text("SELECT COUNT(*) FROM macro_regime_episodes WHERE region='us'")).scalar()
    macro_history.run_macro_history(region="us")
    with db_engine.connect() as conn:
        n2 = conn.execute(text("SELECT COUNT(*) FROM macro_regime_episodes WHERE region='us'")).scalar()
    # Delete + reinsert → count is stable, not doubled.
    assert n1 == n2


def test_graceful_no_data(db_engine, monkeypatch):
    """When FRED returns nothing, run_macro_history no-ops with ok=False."""
    monkeypatch.setattr(macro_history, "get_engine", lambda: db_engine, raising=False)
    monkeypatch.setattr("app.db.get_engine", lambda: db_engine)

    import app.engines.macro_sources.fred_client as fc
    monkeypatch.setattr(
        fc, "fetch_series",
        lambda series_id, *, start_date=None, api_key=None: {
            "ok": True, "series_id": series_id, "observations": []
        },
    )
    result = macro_history.run_macro_history(region="us")
    assert result["ok"] is False
    assert result.get("reason") == "no_history"


def test_graceful_fred_error(db_engine, monkeypatch):
    """When FRED errors (ok=False), still no-ops gracefully, never raises."""
    monkeypatch.setattr(macro_history, "get_engine", lambda: db_engine, raising=False)
    monkeypatch.setattr("app.db.get_engine", lambda: db_engine)

    import app.engines.macro_sources.fred_client as fc
    monkeypatch.setattr(
        fc, "fetch_series",
        lambda series_id, *, start_date=None, api_key=None: {
            "ok": False, "series_id": series_id, "observations": [], "reason": "http_500"
        },
    )
    result = macro_history.run_macro_history(region="us")
    assert result["ok"] is False


def test_feature_flag_off(db_engine, monkeypatch):
    monkeypatch.setattr(macro_history, "MACRO_HISTORY_ENABLED", False)
    result = macro_history.run_macro_history(region="us")
    assert result["ok"] is True
    assert result.get("skipped") is True


def test_read_helpers_return_none_on_empty(db_engine, monkeypatch):
    monkeypatch.setattr(macro_history, "get_engine", lambda: db_engine, raising=False)
    monkeypatch.setattr("app.db.get_engine", lambda: db_engine)
    assert macro_history.get_regime_stats("expansion", region="us") is None
    assert macro_history.fetch_base_rate("nonexistent->recession_12m", region="us") is None

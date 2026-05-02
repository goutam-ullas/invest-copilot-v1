# services/api/tests/test_calibrator_industry_anchor.py
"""Phase 3 — calibrator industry-anchor wiring tests.

Covers `_lookup_industry_growth_anchor` in `assumptions_researcher.py`:
- uses-industry-when-fresh
- falls-back-when-stale
- falls-back-when-low-confidence
- falls-back-when-missing
- exact parity when feature flag off
"""
from __future__ import annotations

import importlib
from datetime import date, timedelta

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations


@pytest.fixture
def eng(tmp_path):
    db = tmp_path / "test.db"
    e = create_engine(f"sqlite:///{db}")
    # Pre-create analyst_research stub so migration B (0120a) can ALTER it.
    with e.connect() as conn:
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS analyst_research (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT NOT NULL,
                user_id TEXT,
                region TEXT,
                run_ts TEXT,
                view TEXT
            )
        """))
        conn.commit()
    run_migrations(engine=e)
    return e


def _reload_researcher(monkeypatch, *, anchor_enabled: bool = True):
    monkeypatch.setenv("INDUSTRY_ANCHOR_ENABLED", "1" if anchor_enabled else "0")
    import app.engines.assumptions_researcher as ar
    importlib.reload(ar)
    monkeypatch.setattr(ar, "INDUSTRY_ANCHOR_ENABLED", anchor_enabled)
    return ar


def _seed_industry_outlook(eng, *, industry: str, demand_growth_3y: float, confidence: float, days_old: int = 0):
    as_of = (date.today() - timedelta(days=days_old)).isoformat()
    with eng.connect() as conn:
        conn.execute(text("""
            INSERT INTO industry_outlook
              (as_of_date, industry, cycle_position, demand_growth_3y, regulatory_pressure,
               catalysts_json, risks_json, confidence_score, sources_json)
            VALUES
              (:as_of, :ind, 'mid_expansion', :dg3y, 'medium',
               '[]', '[]', :conf, '{}')
        """), {"as_of": as_of, "ind": industry, "dg3y": demand_growth_3y, "conf": confidence})
        conn.commit()


def _seed_symbol_industry(eng, symbol: str, industry: str):
    with eng.connect() as conn:
        conn.execute(
            text("INSERT INTO analyst_research (symbol, industry) VALUES (:s, :i)"),
            {"s": symbol, "i": industry},
        )
        conn.commit()


# ---------------------------------------------------------------------------
# Happy path — uses industry_outlook
# ---------------------------------------------------------------------------


def test_uses_industry_when_fresh_and_confident(monkeypatch, eng):
    ar = _reload_researcher(monkeypatch, anchor_enabled=True)
    industry = "Semiconductors & Semiconductor Equipment"
    _seed_industry_outlook(eng, industry=industry, demand_growth_3y=0.18, confidence=0.75)
    _seed_symbol_industry(eng, "NVDA", industry)

    with eng.connect() as conn:
        anchor, source, meta = ar._lookup_industry_growth_anchor("NVDA", "Technology", conn=conn)

    assert source == "industry_outlook"
    assert anchor == pytest.approx(0.18)
    assert meta["industry"] == industry
    assert meta["confidence_score"] == pytest.approx(0.75)


# ---------------------------------------------------------------------------
# Stale → fallback
# ---------------------------------------------------------------------------


def test_falls_back_when_stale(monkeypatch, eng):
    ar = _reload_researcher(monkeypatch, anchor_enabled=True)
    industry = "Banks"
    _seed_industry_outlook(
        eng,
        industry=industry,
        demand_growth_3y=0.07,
        confidence=0.7,
        days_old=200,  # > _ANCHOR_FRESHNESS_DAYS=120
    )
    _seed_symbol_industry(eng, "JPM", industry)

    with eng.connect() as conn:
        anchor, source, meta = ar._lookup_industry_growth_anchor("JPM", "Financials", conn=conn)

    assert source == "fallback_static_map"
    assert anchor == pytest.approx(0.035)  # _SECTOR_GDP_OUTLOOK["Financials"]
    assert meta.get("stale_industry") == industry
    assert meta.get("stale_age_days", 0) > 120


# ---------------------------------------------------------------------------
# Low confidence → fallback
# ---------------------------------------------------------------------------


def test_falls_back_when_low_confidence(monkeypatch, eng):
    ar = _reload_researcher(monkeypatch, anchor_enabled=True)
    industry = "Energy"
    _seed_industry_outlook(eng, industry=industry, demand_growth_3y=0.04, confidence=0.25)
    _seed_symbol_industry(eng, "XOM", industry)

    with eng.connect() as conn:
        anchor, source, meta = ar._lookup_industry_growth_anchor("XOM", "Energy", conn=conn)

    assert source == "fallback_static_map"
    assert anchor == pytest.approx(0.025)
    assert meta.get("low_conf_industry") == industry
    assert meta.get("low_conf_value") == pytest.approx(0.25)


# ---------------------------------------------------------------------------
# Missing data → fallback
# ---------------------------------------------------------------------------


def test_falls_back_when_no_industry_outlook_row(monkeypatch, eng):
    ar = _reload_researcher(monkeypatch, anchor_enabled=True)
    # Symbol's industry never had an industry_outlook row.
    _seed_symbol_industry(eng, "NEW", "Software & Services")

    with eng.connect() as conn:
        anchor, source, meta = ar._lookup_industry_growth_anchor("NEW", "Technology", conn=conn)

    assert source == "fallback_static_map"
    assert anchor == pytest.approx(0.055)
    assert meta.get("sector") == "Technology"


def test_falls_back_when_symbol_not_in_analyst_research(monkeypatch, eng):
    ar = _reload_researcher(monkeypatch, anchor_enabled=True)

    with eng.connect() as conn:
        anchor, source, meta = ar._lookup_industry_growth_anchor("UNKNOWN", "Industrials", conn=conn)

    assert source == "fallback_static_map"
    assert anchor == pytest.approx(0.035)


def test_falls_back_to_default_when_sector_missing(monkeypatch, eng):
    ar = _reload_researcher(monkeypatch, anchor_enabled=True)

    with eng.connect() as conn:
        anchor, source, meta = ar._lookup_industry_growth_anchor("UNKNOWN", None, conn=conn)

    assert source == "fallback_default"
    assert anchor == pytest.approx(0.035)


# ---------------------------------------------------------------------------
# Feature flag OFF → exact static-map parity
# ---------------------------------------------------------------------------


def test_feature_flag_off_uses_static_map_only(monkeypatch, eng):
    ar = _reload_researcher(monkeypatch, anchor_enabled=False)
    # Even with a fresh confident industry view, flag off → static.
    industry = "Health Care Equipment & Services"
    _seed_industry_outlook(eng, industry=industry, demand_growth_3y=0.12, confidence=0.9)
    _seed_symbol_industry(eng, "ISRG", industry)

    with eng.connect() as conn:
        anchor, source, meta = ar._lookup_industry_growth_anchor("ISRG", "Health Care", conn=conn)

    assert source == "fallback_static_map"
    assert anchor == pytest.approx(0.045)

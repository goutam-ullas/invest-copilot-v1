# services/api/tests/test_top_down_briefing.py
"""Phase 6 — top_down_briefing block tests.

Covers:
- Disabled flag returns empty string
- Full block when all 4 tables have data
- Subsections drop silently when their source is empty
- Block size discipline (< 2000 tokens — proxy: < 8000 chars)
- analyst_research.industry lookup falls through when industry param
  is None
- Industry resolution from analyst_research finds the row
- narrative_sensitivity source enum accepts new top-down values
"""
from __future__ import annotations

import importlib
import json

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations


@pytest.fixture
def eng(tmp_path):
    db = tmp_path / "test.db"
    e = create_engine(f"sqlite:///{db}")
    with e.connect() as conn:
        # analyst_research stub for migration 0120a + run_ts column for industry resolution.
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS analyst_research (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT NOT NULL,
                run_ts TEXT,
                user_id TEXT
            )
        """))
        conn.commit()
    run_migrations(engine=e)
    return e


def _reload_tdb(monkeypatch, *, enabled: bool, eng):
    monkeypatch.setenv("TOP_DOWN_BRIEFING_ENABLED", "1" if enabled else "0")
    import app.engines.top_down_briefing as tdb
    importlib.reload(tdb)
    monkeypatch.setattr(tdb, "TOP_DOWN_BRIEFING_ENABLED", enabled)
    import app.db as db
    monkeypatch.setattr(db, "get_engine", lambda: eng)
    return tdb


def _seed_macro(eng):
    with eng.connect() as conn:
        for ind, val, src, hor, low, high in [
            ("real_gdp_yoy", 2.0, "fomc_sep", "fy1", 1.8, 2.4),
            ("cpi_yoy", 2.4, "fred", "spot", None, None),
            ("fed_funds", 4.0, "fred", "spot", None, None),
            ("ust_10y", 4.3, "fred", "spot", None, None),
            ("ust_3m", 3.5, "fred", "spot", None, None),
            ("recession_prob_12m", 0.35, "derived_yc", "fy1", None, None),
        ]:
            conn.execute(text("""
                INSERT INTO macro_outlook
                  (as_of_date, indicator, horizon, value, central_tendency_low, central_tendency_high, source)
                VALUES ('2026-04-15', :i, :h, :v, :l, :hi, :s)
            """), {"i": ind, "h": hor, "v": val, "l": low, "hi": high, "s": src})
        conn.commit()


def _seed_industry(eng, industry: str = "Semiconductors & Semiconductor Equipment"):
    with eng.connect() as conn:
        conn.execute(text("""
            INSERT INTO industry_outlook
              (as_of_date, industry, cycle_position, demand_growth_12m, demand_growth_3y,
               supply_growth_3y, regulatory_pressure, catalysts_json, risks_json,
               confidence_score, sources_json)
            VALUES ('2026-04-15', :ind, 'mid_expansion', 0.18, 0.15, 0.10, 'medium',
                    :cats, :risks, 0.75, '{}')
        """), {
            "ind": industry,
            "cats": json.dumps([
                {"name": "AI capex acceleration", "horizon_months": 24, "sign": "positive"},
                {"name": "Export-control TAM hit", "horizon_months": 12, "sign": "negative"},
            ]),
            "risks": json.dumps([
                {"name": "China revenue concentration", "severity": "high"},
            ]),
        })
        conn.commit()


def _seed_sector(eng, sector: str = "Information Technology"):
    with eng.connect() as conn:
        conn.execute(text("""
            INSERT INTO sector_strategy
              (as_of_date, sector, composite_score, macro_fit_score, cycle_fit_score,
               industry_aggregate_score, recommendation, market_implied_view,
               priced_in_summary, confidence)
            VALUES ('2026-04-15', :s, 0.45, 0.30, 0.40, 0.55, 'overweight',
                    'Street pays 22x forward P/E for sustained AI capex through 2028.',
                    'Consensus underweights export-control fragility on Greater China revenue.',
                    0.7)
        """), {"s": sector})
        conn.commit()


def _seed_theme(eng, industry: str = "Semiconductors & Semiconductor Equipment"):
    with eng.connect() as conn:
        conn.execute(text("""
            INSERT INTO theme_cascade
              (as_of_date, theme_slug, theme_name, theme_description,
               maturity, time_horizon_months, confidence, sources_json,
               sonnet_cost_usd, sonnet_input_tokens, sonnet_output_tokens)
            VALUES ('2026-04-15', 'ai_capex', 'AI infrastructure capex',
                    'Hyperscaler datacenter buildout drives semis demand.',
                    'accelerating', 24, 0.8, '{}', 0.5, 1000, 200)
        """))
        conn.execute(text("""
            INSERT INTO theme_industry_impact
              (as_of_date, theme_slug, industry, hop_distance, direction, magnitude, rationale)
            VALUES ('2026-04-15', 'ai_capex', :ind, 1, 'positive', 0.85,
                    'Direct exposure: semis fabs and tools are the primary recipients of AI capex.')
        """), {"ind": industry})
        conn.commit()


def _seed_analyst_research_with_industry(eng, symbol: str, industry: str):
    with eng.connect() as conn:
        conn.execute(text(
            "INSERT INTO analyst_research (symbol, run_ts, industry) VALUES (:s, '2026-05-01', :i)"
        ), {"s": symbol, "i": industry})
        conn.commit()


# ---------------------------------------------------------------------------
# Disabled flag
# ---------------------------------------------------------------------------


def test_disabled_flag_returns_empty(monkeypatch, eng):
    tdb = _reload_tdb(monkeypatch, enabled=False, eng=eng)
    out = tdb.build_top_down_block(symbol="NVDA", sector="Information Technology", industry=None)
    assert out == ""


# ---------------------------------------------------------------------------
# Full block
# ---------------------------------------------------------------------------


def test_full_block_when_all_tables_populated(monkeypatch, eng):
    tdb = _reload_tdb(monkeypatch, enabled=True, eng=eng)
    industry = "Semiconductors & Semiconductor Equipment"
    sector = "Information Technology"
    _seed_macro(eng)
    _seed_industry(eng, industry)
    _seed_sector(eng, sector)
    _seed_theme(eng, industry)
    _seed_analyst_research_with_industry(eng, "NVDA", industry)

    out = tdb.build_top_down_block(symbol="NVDA", sector=sector, industry=industry)
    assert "## MACRO + INDUSTRY CONTEXT" in out
    assert "### MACRO ENVIRONMENT" in out
    assert "### INDUSTRY VIEW" in out
    assert industry in out
    assert "### SECTOR STRATEGY" in out
    assert sector in out
    assert "### ACTIVE THEMES" in out
    assert "AI infrastructure capex" in out


def test_subsections_dropped_silently_when_empty(monkeypatch, eng):
    """Only macro seeded; other subsections silently absent."""
    tdb = _reload_tdb(monkeypatch, enabled=True, eng=eng)
    _seed_macro(eng)
    out = tdb.build_top_down_block(symbol="UNKNOWN", sector=None, industry=None)
    assert "### MACRO ENVIRONMENT" in out
    assert "### INDUSTRY VIEW" not in out
    assert "### SECTOR STRATEGY" not in out
    assert "### ACTIVE THEMES" not in out


def test_returns_empty_when_all_tables_empty(monkeypatch, eng):
    tdb = _reload_tdb(monkeypatch, enabled=True, eng=eng)
    out = tdb.build_top_down_block(symbol="X", sector=None, industry=None)
    assert out == ""


def test_block_size_discipline(monkeypatch, eng):
    tdb = _reload_tdb(monkeypatch, enabled=True, eng=eng)
    industry = "Semiconductors & Semiconductor Equipment"
    sector = "Information Technology"
    _seed_macro(eng)
    _seed_industry(eng, industry)
    _seed_sector(eng, sector)
    _seed_theme(eng, industry)

    out = tdb.build_top_down_block(symbol="NVDA", sector=sector, industry=industry)
    # Proxy for ~2000 tokens — char count <= 8000.
    assert len(out) < 8000, f"top-down block too large: {len(out)} chars"


# ---------------------------------------------------------------------------
# Industry resolution
# ---------------------------------------------------------------------------


def test_industry_resolved_from_analyst_research_when_param_none(monkeypatch, eng):
    tdb = _reload_tdb(monkeypatch, enabled=True, eng=eng)
    industry = "Banks"
    _seed_industry(eng, industry)
    _seed_analyst_research_with_industry(eng, "JPM", industry)

    out = tdb.build_top_down_block(symbol="JPM", sector="Financials", industry=None)
    # Even though caller didn't pass industry, lookup found it via
    # analyst_research, so the INDUSTRY VIEW section appears.
    assert "### INDUSTRY VIEW — Banks" in out


# ---------------------------------------------------------------------------
# narrative_sensitivity source enum
# ---------------------------------------------------------------------------


def test_narrative_sensitivity_accepts_industry_outlook_source():
    from app.engines.analyst_tools import _validate_narrative_drivers as _validate_narrative_sensitivity_drivers
    drivers = [
        {"name": "Industry demand_growth_3y delta", "mechanism": "Phase 2 anchor lifts terminal growth +50bps.",
         "maps_to": "terminal_growth",
         "magnitude_dollar": 5.0, "direction": "up", "source": "industry_outlook"},
        {"name": "Theme cascade — AI capex hop1", "mechanism": "Direct AI capex exposure adds revenue tailwind.",
         "maps_to": "base_growth",
         "magnitude_dollar": 8.0, "direction": "up", "source": "theme_cascade"},
        {"name": "Macro recession scenario", "mechanism": "YC-implied recession compresses multiples.",
         "maps_to": "exit_multiple",
         "magnitude_dollar": -6.0, "direction": "down", "source": "macro"},
        {"name": "Risk factor: China export controls", "mechanism": "Listed in 10-K Item 1A — TAM hit.",
         "maps_to": "base_growth",
         "magnitude_dollar": -4.0, "direction": "down", "source": "risk_factor"},
    ]
    cleaned, err = _validate_narrative_sensitivity_drivers(drivers)
    assert err is None
    assert cleaned is not None
    sources = [d["source"] for d in cleaned]
    assert "industry_outlook" in sources
    assert "theme_cascade" in sources

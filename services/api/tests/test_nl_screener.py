"""Tests for the chat NL stock screener parsing + SQL build.

Covers the 2026-05-23 fixes:
  - explicit market-cap thresholds ("market cap > $5B")
  - GARP / EPS-growth intent → factor-score mapping
  - the run selector guards against the score-less screen_results stub
    (a separate writer injects 7 null-score rows with a fresh run_ts;
    keying on bare MAX(run_ts) returned empty screens in chat).
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text
from app.engines.nl_screener import _parse_nl_to_filters, _build_sql, run_nl_screen
import app.engines.nl_screener as nlmod


def _make_screen_results_db(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path / 'sr.db'}")
    with eng.begin() as c:
        c.execute(text("""
            CREATE TABLE screen_results (
              run_ts TEXT, symbol TEXT, sector TEXT, industry TEXT,
              market_cap REAL, pe_fwd REAL, ps_fwd REAL, ev_ebitda REAL,
              price REAL, div_yield REAL, score_growth REAL, score_value REAL,
              score_quality REAL, score_momentum REAL, score_total REAL,
              vol_1y REAL, peg REAL, eps_growth REAL, roe REAL, row_kind TEXT
            )
        """))
        # Older FACTOR run (full scores) — should win.
        c.execute(text("""INSERT INTO screen_results
            (run_ts, symbol, sector, market_cap, score_growth, score_value,
             score_quality, score_total, row_kind)
            VALUES ('2026-05-23 02:00:00','AAA','Technology',12e9,1.2,0.6,0.8,2.5,'factor')"""))
        # NEWER profile stub (no scores) — must NOT win.
        c.execute(text("""INSERT INTO screen_results
            (run_ts, symbol, sector, market_cap, row_kind)
            VALUES ('2026-05-23 07:00:00','ZZZ','Technology',9e9,'profile')"""))
    return eng


def test_run_nl_screen_ignores_newer_profile_stub(tmp_path, monkeypatch):
    eng = _make_screen_results_db(tmp_path)
    monkeypatch.setattr(nlmod, "get_engine", lambda: eng)
    res = run_nl_screen("large cap technology", max_results=10)
    assert res["ok"] is True
    syms = {r["symbol"] for r in res["results"]}
    # Reads the FACTOR run (AAA), not the newer score-less stub (ZZZ).
    assert "AAA" in syms
    assert "ZZZ" not in syms


def _has(filters, field, op=None, value=None):
    for f in filters:
        if f["field"] != field:
            continue
        if op is not None and f["operator"] != op:
            continue
        if value is not None:
            fv = f["value"]
            if isinstance(fv, (int, float)) and isinstance(value, (int, float)):
                if abs(fv - value) >= 1e-6:
                    continue
            elif fv != value:
                continue
        return True
    return False


# --- market-cap thresholds -------------------------------------------------

def test_market_cap_dollar_billions():
    f = _parse_nl_to_filters("stocks with market cap > $5B")
    assert _has(f, "market_cap", ">", 5_000_000_000)


def test_market_cap_billion_word_and_under():
    f = _parse_nl_to_filters("companies with market cap under $2 billion")
    assert _has(f, "market_cap", "<", 2_000_000_000)


def test_market_cap_millions():
    f = _parse_nl_to_filters("mcap above $500M")
    assert _has(f, "market_cap", ">", 500_000_000)


def test_market_cap_trillion():
    f = _parse_nl_to_filters("market cap over $1 trillion")
    assert _has(f, "market_cap", ">", 1_000_000_000_000)


def test_explicit_threshold_beats_qualitative_bucket():
    # "large cap" qualitative shouldn't ALSO fire when an explicit number is given
    f = _parse_nl_to_filters("large cap, market cap > $50B")
    caps = [x for x in f if x["field"] == "market_cap"]
    assert len(caps) == 1 and caps[0]["value"] == 50_000_000_000


# --- GARP / EPS growth intent ---------------------------------------------

def test_garp_maps_to_growth_and_value():
    f = _parse_nl_to_filters("Screen for GARP (growth at a reasonable price), market cap > $5B")
    assert _has(f, "score_growth", ">")
    assert _has(f, "score_value", ">")
    assert _has(f, "market_cap", ">", 5_000_000_000)


def test_peg_phrase_maps_to_garp():
    f = _parse_nl_to_filters("low PEG stocks")
    assert _has(f, "score_growth", ">") and _has(f, "score_value", ">")


def test_growth_literal_maps_to_rev_cagr():
    # EPS CAGR is empty in the pipeline → growth literals filter eps_growth.
    f = _parse_nl_to_filters("companies with EPS growth above 15%")
    assert _has(f, "eps_growth", ">", 0.15)
    assert not _has(f, "score_growth")  # literal suppresses the proxy
    f2 = _parse_nl_to_filters("revenue growth over 20%")
    assert _has(f2, "eps_growth", ">", 0.20)


def test_peg_literal_threshold():
    f = _parse_nl_to_filters("stocks with PEG < 1.5")
    assert _has(f, "peg", "<", 1.5)
    # explicit literal → no GARP growth/value proxy
    assert not _has(f, "score_growth")


def test_roic_maps_to_quality_proxy():
    # No invested-capital column yet → ROIC threshold proxies to quality.
    f = _parse_nl_to_filters("ROIC >= 12%")
    assert _has(f, "score_quality", ">")
    assert not _has(f, "roic")


def test_full_garp_query_uses_literals():
    f = _parse_nl_to_filters(
        "GARP: EPS growth >=15%, PEG <1.5, ROIC >=12%, market cap >$5B"
    )
    assert _has(f, "peg", "<", 1.5)
    assert _has(f, "eps_growth", ">", 0.15)
    assert _has(f, "score_quality", ">")          # roic proxy
    assert _has(f, "market_cap", ">", 5_000_000_000)
    # literals present → no GARP growth/value proxy tilt
    assert not _has(f, "score_value")


# --- Opportunities preset screens (must parse to real filters) ------------

def test_opportunities_preset_screens_parse():
    # Mirrors SCREEN_PRESETS in OpportunitiesScreen.tsx — each preset must
    # yield meaningful filters (not fall through to the default screen).
    presets = {
        "GARP": "GARP: EPS growth >= 15%, PEG < 1.5, market cap > $5B",
        "Quality value": "large-cap quality value stocks with P/E under 18",
        "Dividend income": "dividend stocks with yield above 3%, market cap > $10B",
        "High growth tech": "technology stocks with EPS growth >= 20%",
        "Cheap large caps": "large cap stocks with P/E under 15",
        "Momentum leaders": "large-cap momentum stocks",
    }
    f_garp = _parse_nl_to_filters(presets["GARP"])
    assert _has(f_garp, "peg", "<", 1.5) and _has(f_garp, "eps_growth", ">", 0.15)
    assert _has(f_garp, "market_cap", ">", 5_000_000_000)

    f_qv = _parse_nl_to_filters(presets["Quality value"])
    assert _has(f_qv, "pe_fwd", "<", 18) and _has(f_qv, "score_quality", ">")

    f_div = _parse_nl_to_filters(presets["Dividend income"])
    assert _has(f_div, "div_yield", ">", 0.03) and _has(f_div, "market_cap", ">", 10_000_000_000)

    f_hg = _parse_nl_to_filters(presets["High growth tech"])
    assert _has(f_hg, "sector", "=", "Technology") and _has(f_hg, "eps_growth", ">", 0.20)

    f_cheap = _parse_nl_to_filters(presets["Cheap large caps"])
    assert _has(f_cheap, "pe_fwd", "<", 15) and _has(f_cheap, "market_cap", ">", 10_000_000_000)

    f_mom = _parse_nl_to_filters(presets["Momentum leaders"])
    assert _has(f_mom, "score_momentum", ">")

    # None should fall through to the bare default screen.
    for q in presets.values():
        assert len(_parse_nl_to_filters(q)) >= 2


# --- existing patterns still work -----------------------------------------

def test_pe_under_still_parses():
    f = _parse_nl_to_filters("tech stocks with P/E under 25")
    assert _has(f, "pe_fwd", "<", 25)
    assert _has(f, "sector", "=", "Technology")


def test_peg_does_not_falsely_trigger_pe_filter():
    # "PEG <1.5" must not be read as "PE < 1" by the PE regex
    f = _parse_nl_to_filters("PEG <1.5 stocks")
    assert not _has(f, "pe_fwd")


# --- contamination guard in the run selector ------------------------------

def test_sql_selector_requires_populated_factor_scores():
    sql, _ = _build_sql([{"field": "market_cap", "operator": ">", "value": 1e9}], 10)
    # Must anchor to the latest run that actually has factor scores, not a
    # bare MAX(run_ts) (which can land on the score-less stub rows).
    assert "score_quality IS NOT NULL" in sql
    assert "MAX(run_ts)" in sql
    assert "LIMIT :lim" in sql

"""Tests for the chat NL stock screener parsing + SQL build.

Covers the 2026-05-23 fixes:
  - explicit market-cap thresholds ("market cap > $5B")
  - GARP / EPS-growth intent → factor-score mapping
  - the run selector guards against the score-less screen_results stub
    (a separate writer injects 7 null-score rows with a fresh run_ts;
    keying on bare MAX(run_ts) returned empty screens in chat).
"""
from __future__ import annotations

from app.engines.nl_screener import _parse_nl_to_filters, _build_sql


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


def test_eps_growth_maps_to_growth_factor():
    f = _parse_nl_to_filters("companies with EPS growth above 15%")
    assert _has(f, "score_growth", ">")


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

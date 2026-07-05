# tests/test_cohorts_asof.py
"""T3 (2026-07-05 leakage fix) — base-rate cohorts AS-OF vintages.

The regime-honesty leak: today's cohorts include 2023-2026 outcomes, so for a
2023 anchor the growth-persistence r already "knows" the AI years. The fix:
build_cohorts_asof() persists a snapshot computed ONLY from facts filed <=
anchor under source='xbrl@YYYY-MM-DD'; the PIT path (prior_assembler) selects
the nearest tag <= its anchor via resolve_vintage_tag() and routes every
cohort read to it. The LIVE path (no vintage) must be unchanged.

Load-bearing assertions:
  * the as-of build EXCLUDES post-anchor observations (a growth-regime change
    after the anchor is invisible to the vintage cell)
  * the vintage read prefers the tag and NEVER falls back to current 'xbrl'
  * resolve_vintage_tag picks the nearest tag <= anchor
  * the live read path ignores vintage rows entirely (cohorts + breakpoints)
  * build_cohorts_asof is idempotent per tag
  * the PIT leakage_report marks base_rate_cohorts anchored iff a vintage
    snapshot exists
"""
from __future__ import annotations

import json

import pytest
from sqlalchemy import create_engine, text

from app.engines.expectations import base_rate_engine as bre
from app.engines.expectations import common as xcommon
from app.engines.expectations import prior_assembler as pa
from app.migrations.runner import run_migrations


# ---------------------------------------------------------------------------
# fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def db_engine(tmp_path, monkeypatch):
    eng = create_engine(f"sqlite:///{tmp_path / 'test.db'}")
    run_migrations(engine=eng)
    with eng.begin() as conn:
        conn.execute(text(
            "CREATE TABLE IF NOT EXISTS company_facts "
            "(symbol TEXT, concept TEXT, value REAL, period_end TEXT, "
            " fp TEXT, unit TEXT, filed TEXT)"
        ))
        conn.execute(text(
            "CREATE TABLE IF NOT EXISTS screen_results "
            "(symbol TEXT, sector TEXT, price REAL, market_cap REAL, run_ts TEXT)"
        ))
    monkeypatch.setattr(bre, "get_engine", lambda: eng)
    monkeypatch.setattr(pa, "get_engine", lambda: eng)
    monkeypatch.setattr(xcommon, "get_engine", lambda: eng)
    monkeypatch.setenv("XE_BASE_RATES_ENABLED", "1")
    monkeypatch.setenv("MACRO_OVERLAY_ENABLED", "0")
    return eng


def _add_fact(conn, sym, concept, yr, val):
    """FY fact filed ~2.5 months after fiscal year end (the real-world lag)."""
    conn.execute(text(
        "INSERT INTO company_facts(symbol,concept,value,period_end,fp,unit,filed) "
        "VALUES(:s,:c,:v,:pe,'FY','USD',:f)"
    ), {"s": sym, "c": concept, "v": val, "pe": f"{yr}-12-31", "f": f"{yr+1}-02-15"})


def _seed_regime_change(eng, n=8, flat_through=2017, last_year=2023):
    """Synthetic universe with a POST-ANCHOR growth-regime change:
    revenue is FLAT (growth 0.0) through `flat_through`, then DOUBLES every
    year after. A build anchored before the regime change must see mean 1y
    growth ~0; the current (unanchored) build must see the doublings."""
    syms = [f"AS{i:03d}" for i in range(n)]
    with eng.begin() as conn:
        for i, sym in enumerate(syms):
            conn.execute(text(
                "INSERT INTO screen_results(symbol,sector,price,market_cap,run_ts) "
                "VALUES(:s,'Technology',100,1e10,'2024-01-01')"
            ), {"s": sym})
            rev = 1e9 * (1.0 + 0.1 * i)  # comfortably above _MIN_REV_BASE
            for yr in range(2010, last_year + 1):
                if yr > flat_through:
                    rev = rev * 2.0
                _add_fact(conn, sym, "Revenues", yr, rev)
    return syms


def _cell(conn, *, key="ALL", level="global", metric="rev_cagr", h=3, n=100,
          mean=0.10, sd=0.05, r=0.0, source="xbrl"):
    conn.execute(text("""
        INSERT INTO base_rate_cohorts
          (cohort_key, sector, cohort_level, metric, horizon_yrs, n, mean,
           median, sd, r_direct, quantiles_json, low_confidence, source, computed_at)
        VALUES (:k,'ALL',:lvl,:m,:h,:n,:mean,:mean,:sd,:r,:q,0,:src,'2024-01-01')
    """), {"k": key, "lvl": level, "m": metric, "h": h, "n": n, "mean": mean,
           "sd": sd, "r": r, "src": source,
           "q": json.dumps({"p5": mean - 2 * sd, "p50": mean, "p95": mean + 2 * sd})})


ANCHOR = "2018-06-01"
TAG = "xbrl@2018-06-01"


# ---------------------------------------------------------------------------
# the as-of build excludes post-anchor observations
# ---------------------------------------------------------------------------

def test_asof_build_excludes_post_anchor_observations(db_engine):
    syms = _seed_regime_change(db_engine)

    res = bre.build_cohorts_asof(ANCHOR, symbols=syms, horizons=(1,))
    assert res["ok"] and not res.get("skipped")
    assert res["source"] == TAG
    assert res["cohorts_written"] > 0

    # the current (unanchored) rebuild sees the post-2017 doublings
    full = bre.rebuild_base_rate_cohorts(symbols=syms, horizons=(1,))
    assert full["ok"] and full["cohorts_written"] > 0

    with db_engine.connect() as conn:
        row_asof = conn.execute(text(
            "SELECT mean, n FROM base_rate_cohorts WHERE cohort_key='ALL' "
            "AND metric='rev_cagr' AND horizon_yrs=1 AND source=:s"
        ), {"s": TAG}).fetchone()
        row_cur = conn.execute(text(
            "SELECT mean, n FROM base_rate_cohorts WHERE cohort_key='ALL' "
            "AND metric='rev_cagr' AND horizon_yrs=1 AND source='xbrl'"
        )).fetchone()
    assert row_asof is not None and row_cur is not None
    # anchored: only the flat (growth 0.0) years are visible
    assert abs(row_asof[0]) < 0.02
    # current: the doubling years dominate the mean upward
    assert row_cur[0] > 0.25
    # anchored n is strictly smaller (fewer knowable forward pairs)
    assert row_asof[1] < row_cur[1]

    # the vintage snapshot also persisted its OWN breakpoints meta row
    with db_engine.connect() as conn:
        assert bre._load_breakpoints(conn, TAG) is not None


def test_build_cohorts_asof_idempotent(db_engine):
    syms = _seed_regime_change(db_engine, n=4)
    first = bre.build_cohorts_asof(ANCHOR, symbols=syms, horizons=(1,))
    assert first["ok"] and first["cohorts_written"] > 0
    second = bre.build_cohorts_asof(ANCHOR, symbols=syms, horizons=(1,))
    assert second["ok"] and second.get("skipped") is True
    assert second["reason"] == "vintage_exists"


# ---------------------------------------------------------------------------
# vintage tag resolution + the vintage-preferring read
# ---------------------------------------------------------------------------

def test_resolve_vintage_tag_nearest_at_or_before(db_engine):
    with db_engine.begin() as conn:
        _cell(conn, source="xbrl@2016-01-01", mean=0.05)
        _cell(conn, source="xbrl@2018-06-01", mean=0.02)
        _cell(conn, source="xbrl", mean=0.10)  # live rows never resolve as a tag
    with db_engine.connect() as conn:
        assert bre.resolve_vintage_tag(conn, "2019-01-01") == "xbrl@2018-06-01"
        assert bre.resolve_vintage_tag(conn, "2018-06-01") == "xbrl@2018-06-01"
        assert bre.resolve_vintage_tag(conn, "2017-03-15") == "xbrl@2016-01-01"
        assert bre.resolve_vintage_tag(conn, "2015-12-31") is None


def test_get_prior_prefers_vintage_and_live_ignores_it(db_engine):
    with db_engine.begin() as conn:
        _cell(conn, source="xbrl", mean=0.10)
        _cell(conn, source=TAG, mean=0.02)
    with db_engine.connect() as conn:
        vint = bre.get_prior(None, "rev_cagr", 3, conn=conn, vintage=TAG)
        live = bre.get_prior(None, "rev_cagr", 3, conn=conn)
    assert vint is not None and vint["mean"] == pytest.approx(0.02)
    assert vint["source"] == TAG
    # LIVE path unchanged: the current cell, never the vintage
    assert live is not None and live["mean"] == pytest.approx(0.10)
    assert live["source"] == "xbrl"


def test_vintage_read_never_falls_back_to_current_xbrl(db_engine):
    """A vintage walk must not silently consume current cohorts when the
    snapshot lacks the requested cell — post-anchor outcomes would leak back
    in. With no Mauboussin seed row either, the read returns None."""
    with db_engine.begin() as conn:
        _cell(conn, source="xbrl", metric="margin_delta", h=5, mean=0.03)
        _cell(conn, source=TAG, metric="rev_cagr", h=3, mean=0.02)  # other metric only
    with db_engine.connect() as conn:
        got = bre.get_prior(None, "margin_delta", 5, conn=conn, vintage=TAG)
    assert got is None or got.get("source") != "xbrl"


def test_live_breakpoints_ignore_vintage_meta(db_engine):
    bp_live = {"size_decile": [9.0], "growth_quintile": [0.1]}
    bp_vint = {"size_decile": [8.0], "growth_quintile": [0.2]}
    with db_engine.begin() as conn:
        for src, bp in (("xbrl", bp_live), (TAG, bp_vint)):
            conn.execute(text("""
                INSERT INTO base_rate_cohorts
                  (cohort_key, sector, cohort_level, metric, horizon_yrs, n, mean,
                   median, sd, r_direct, quantiles_json, low_confidence, source, computed_at)
                VALUES ('__meta__','ALL','meta','breakpoints',0,NULL,NULL,NULL,
                        NULL,NULL,:bp,0,:src,'2024-01-01')
            """), {"bp": json.dumps(bp), "src": src})
    with db_engine.connect() as conn:
        assert bre.load_breakpoints(conn) == bp_live
        assert bre.load_breakpoints(conn, vintage=TAG) == bp_vint


# ---------------------------------------------------------------------------
# PIT path wiring in prior_assembler — leak marking
# ---------------------------------------------------------------------------

def _facts_goodco(conn, sym="GOODCO", rev_latest=20e9, g=0.15, margin=0.28,
                  shares=1e9, years=range(2016, 2024)):
    yrs = list(years)
    for k, yr in enumerate(yrs):
        rev = rev_latest / ((1.0 + g) ** (len(yrs) - 1 - k))
        oi = rev * margin
        for concept, val in [
            ("Revenues", rev), ("OperatingIncomeLoss", oi),
            ("DepreciationDepletionAndAmortization", rev * 0.03),
            ("StockholdersEquity", rev * 0.7),
            ("LongTermDebt", 0.0),
            ("CashAndCashEquivalentsAtCarryingValue", 0.0),
            ("IncomeTaxExpenseBenefit", oi * 0.21),
            ("IncomeLossFromContinuingOperationsBeforeIncomeTaxes", oi),
            ("CommonStockSharesOutstanding", shares),
        ]:
            _add_fact(conn, sym, concept, yr, val)
    conn.execute(text(
        "INSERT INTO screen_results(symbol,sector,price,market_cap,run_ts) "
        "VALUES(:s,'Technology',100.0,1e11,'2024-01-01')"
    ), {"s": sym})
    conn.execute(text(
        "INSERT INTO market_price_daily(symbol,region,ts,close) "
        "VALUES(:s,'us','2024-01-02',100.0)"
    ), {"s": sym})


def _seed_baserate_cells(conn, source):
    """Minimal cohort cells (+ breakpoints meta) under `source`."""
    conn.execute(text("""
        INSERT INTO base_rate_cohorts
          (cohort_key, sector, cohort_level, metric, horizon_yrs, n, mean, median,
           sd, r_direct, quantiles_json, low_confidence, source, computed_at)
        VALUES ('__meta__','ALL','meta','breakpoints',0,NULL,NULL,NULL,NULL,NULL,
                :bp,0,:src,'2024-01-01')
    """), {"src": source, "bp": json.dumps({
        "size_decile": [9.0, 9.5, 10.0, 10.3, 10.6, 10.9, 11.2, 11.5, 11.9],
        "growth_quintile": [0.0, 0.05, 0.10, 0.18],
        "margin_tercile": [0.15, 0.30],
        "roic_quintile": [0.05, 0.10, 0.15, 0.22],
    })})
    _cell(conn, metric="rev_cagr", h=1, mean=0.07, sd=0.07, r=-0.02, n=500,
          source=source)
    _cell(conn, metric="rev_cagr", h=3, mean=0.05, sd=0.06, r=0.05, n=500,
          source=source)
    _cell(conn, metric="margin_delta", h=5, mean=0.0, sd=0.04, r=0.65, n=500,
          source=source)
    _cell(conn, metric="multiple_fade", h=5, mean=-0.5, sd=1.0, r=0.3, n=500,
          source=source)


def test_pit_leak_marking_without_and_with_vintage(db_engine):
    with db_engine.begin() as conn:
        _facts_goodco(conn)
        _seed_baserate_cells(conn, "xbrl")

    # LIVE path: no leakage_report at all (byte-identical contract)
    live = pa.assemble_prior("GOODCO")
    assert live["ok"] and live["invertible"]
    assert "leakage_report" not in live

    # PIT, NO vintage snapshot → base_rate_cohorts stays honestly leaked
    p1 = pa.assemble_prior("GOODCO", anchor_date="2024-06-01", anchor_pit=True)
    assert p1["ok"] and p1["invertible"]
    lr1 = p1["leakage_report"]
    assert "base_rate_cohorts" in lr1["leaked"]
    assert "base_rate_cohorts" not in lr1["anchored"]
    assert lr1["cohort_vintage"] is None

    # PIT, vintage snapshot at/<= anchor → anchored, tag recorded
    with db_engine.begin() as conn:
        _seed_baserate_cells(conn, "xbrl@2024-01-01")
    p2 = pa.assemble_prior("GOODCO", anchor_date="2024-06-01", anchor_pit=True)
    assert p2["ok"] and p2["invertible"]
    lr2 = p2["leakage_report"]
    assert "base_rate_cohorts" in lr2["anchored"]
    assert "base_rate_cohorts" not in lr2["leaked"]
    assert lr2["cohort_vintage"] == "xbrl@2024-01-01"
    # honesty: the inversion's internal cohort regularizer is NOT vintage-
    # routed (outside T3 scope) — it must stay explicitly leak-marked even
    # when the vintage wins.
    assert "inversion_base_rate_regularizer" in lr2["leaked"]
    assert "inversion_base_rate_regularizer" not in lr1["leaked"]
    # the cohort-sourced detail actually consumed the vintage cells
    assert p2["_detail"]["growth_2_5"]["source"] == "xbrl@2024-01-01"

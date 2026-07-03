# tests/test_base_rate_engine.py
"""PR-1.4 — base-rate library: the three encoded rules + recompute sanity.

The load-bearing assertions:
  * DIRECT multi-horizon r  (a 4-yr fade uses r_4y, NOT r_1y**4)
  * ASYMMETRIC persistence  (margins level-persistent, growth not)
  * cohort fallback          (sparse full cohort → parent, widened SD)
  * percentile monotonicity  (score_driver monotone in value)
"""
from __future__ import annotations

import json
import math
import random

import pytest
from sqlalchemy import create_engine, text

from app.engines.expectations import base_rate_engine as bre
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
    monkeypatch.setenv("XE_BASE_RATES_ENABLED", "1")
    return eng


def _add_fact(conn, sym, concept, yr, val):
    conn.execute(text(
        "INSERT INTO company_facts(symbol,concept,value,period_end,fp,unit,filed) "
        "VALUES(:s,:c,:v,:pe,'FY','USD',:f)"
    ), {"s": sym, "c": concept, "v": val, "pe": f"{yr}-12-31", "f": f"{yr+1}-02-15"})


def _seed_universe(eng, *, n=80, sectors=("Technology", "Healthcare"),
                   years=range(2007, 2024), rng_seed=7):
    """Synthetic company_facts designed so:
      - margin is a FIXED-per-symbol LEVEL + iid noise  → level-persistence r
        is HIGH and FLAT across horizons (r@1 ≈ r@4), the maximal contrast to
        compounding (r_1y**4 << r_4y).
      - revenue growth increments are iid (pooled)      → growth persistence
        (trailing vs forward CAGR) is near ZERO.
    """
    rng = random.Random(rng_seed)
    with eng.begin() as conn:
        for i in range(n):
            sym = f"SYM{i:03d}"
            sector = sectors[i % len(sectors)]
            conn.execute(text(
                "INSERT INTO screen_results(symbol,sector,price,market_cap,run_ts) "
                "VALUES(:s,:sec,100,:mc,'2024-01-01')"
            ), {"s": sym, "sec": sector, "mc": 10 ** (9 + (i % 10) / 3.0)})
            margin_level = 0.10 + 0.30 * ((i % 7) / 6.0)   # spread across terciles
            roic_level = 0.05 + 0.20 * ((i % 5) / 4.0)
            rev = 10 ** (8.5 + (i % 10) / 2.5)
            for yr in years:
                g = rng.gauss(0.08, 0.14)                  # iid → low growth persistence
                rev = max(1e6, rev * (1.0 + g))
                # noise sized so level-persistence lands ~0.8 (well above 0.6
                # but far enough from 1.0 that r_1y**4 << r_4y — the direct-r test)
                margin = max(0.01, margin_level + rng.gauss(0, 0.05))
                oi = rev * margin
                _add_fact(conn, sym, "Revenues", yr, rev)
                _add_fact(conn, sym, "OperatingIncomeLoss", yr, oi)
                _add_fact(conn, sym, "DepreciationDepletionAndAmortization", yr, rev * 0.04)
                _add_fact(conn, sym, "IncomeTaxExpenseBenefit", yr, oi * 0.21)
                _add_fact(conn, sym, "IncomeLossFromContinuingOperationsBeforeIncomeTaxes", yr, oi)
                # invested capital tuned so NOPAT/IC ≈ roic_level
                nopat = oi * 0.79
                inv_cap = nopat / max(0.01, roic_level + rng.gauss(0, 0.01))
                _add_fact(conn, sym, "StockholdersEquity", yr, max(1e6, inv_cap))
                _add_fact(conn, sym, "LongTermDebt", yr, 0.0)
                _add_fact(conn, sym, "CashAndCashEquivalentsAtCarryingValue", yr, 0.0)
                _add_fact(conn, sym, "CommonStockSharesOutstanding", yr, 1e8)


# ---------------------------------------------------------------------------
# pure math
# ---------------------------------------------------------------------------

def test_percentile_of_monotonic():
    q = {"p5": -0.10, "p25": -0.02, "p50": 0.03, "p75": 0.09, "p95": 0.20}
    xs = [-0.30, -0.10, -0.05, 0.0, 0.03, 0.06, 0.09, 0.15, 0.20, 0.40]
    pcts = [bre.percentile_of(x, q) for x in xs]
    assert all(p is not None for p in pcts)
    # non-decreasing
    assert all(pcts[i] <= pcts[i + 1] + 1e-9 for i in range(len(pcts) - 1))
    # clamps outside the quantile support
    assert bre.percentile_of(-1.0, q) == pytest.approx(0.05)
    assert bre.percentile_of(1.0, q) == pytest.approx(0.95)
    # median maps to ~p50
    assert bre.percentile_of(0.03, q) == pytest.approx(0.50, abs=1e-6)


def test_pearson_and_stats():
    assert bre._pearson([1, 2, 3, 4], [2, 4, 6, 8]) == pytest.approx(1.0)
    assert bre._pearson([1, 2, 3, 4], [8, 6, 4, 2]) == pytest.approx(-1.0)
    assert bre._pearson([1, 1, 1], [1, 2, 3]) is None  # degenerate x
    assert bre._median([3, 1, 2]) == 2
    assert bre._median([4, 1, 2, 3]) == pytest.approx(2.5)


def test_cohort_levels_fallback_chain_dedups():
    chain = bre.cohort_levels("Technology", 7, 3, "mt", 1)
    keys = [k for k, _ in chain]
    assert keys[0] == "Technology|sd7|gq3|mt1"
    assert keys[-1] == "ALL"
    assert ("Technology" in keys) and ("Technology|sd7" in keys)
    assert len(keys) == len(set(keys))  # no dups
    # when growth quintile is None, full collapses toward size — still deduped
    chain2 = bre.cohort_levels("Energy", 2, None)
    assert len(chain2) == len({k for k, _ in chain2})


# ---------------------------------------------------------------------------
# RULE 1 — DIRECT multi-horizon r (never compounded)
# ---------------------------------------------------------------------------

def test_direct_multihorizon_r_not_compounded(db_engine):
    """r_direct at horizon 4 is corr(level_t, level_{t+4}) computed DIRECTLY —
    it must NOT equal (r_1y)**4. With a fixed-level + iid-noise margin process
    the persistence term structure is FLAT (r@1 ≈ r@4), so a compounded fade
    would be far too low."""
    _seed_universe(db_engine, rng_seed=11)
    res = bre.rebuild_base_rate_cohorts(horizons=(1, 4))
    assert res["ok"] and res["observations"] > 0

    with db_engine.connect() as conn:
        r1 = bre._fetch_cell(conn, "ALL", "margin_delta", 1)["r_direct"]
        r4 = bre._fetch_cell(conn, "ALL", "margin_delta", 4)["r_direct"]

    assert r1 is not None and r4 is not None
    # margin level persistence is high and roughly flat across horizons
    assert r1 > 0.6 and r4 > 0.6
    assert abs(r4 - r1) < 0.15                    # flat term structure
    # the whole point: r_4y is NOT the compounded 1-yr fade
    assert abs(r4 - r1 ** 4) > 0.1, (r1, r4, r1 ** 4)


# ---------------------------------------------------------------------------
# RULE 2 — asymmetric persistence (margins persist, growth doesn't)
# ---------------------------------------------------------------------------

def test_asymmetric_persistence(db_engine):
    _seed_universe(db_engine, rng_seed=13)
    bre.rebuild_base_rate_cohorts(horizons=(1, 3))
    with db_engine.connect() as conn:
        margin_r = bre._fetch_cell(conn, "ALL", "margin_delta", 1)["r_direct"]
        growth_r = bre._fetch_cell(conn, "ALL", "rev_cagr", 3)["r_direct"]
    assert margin_r is not None and growth_r is not None
    # margins are level-persistent; growth (iid increments) is not
    assert margin_r > 0.6
    assert abs(growth_r) < 0.35
    assert margin_r - abs(growth_r) > 0.3


# ---------------------------------------------------------------------------
# RULE 3 / fallback — sparse full cohort falls back to parent with widened SD
# ---------------------------------------------------------------------------

def _insert_cell(conn, key, level, metric, h, *, n, mean, sd, r=None,
                 quantiles=None, source="xbrl"):
    conn.execute(text("""
        INSERT INTO base_rate_cohorts
          (cohort_key, sector, cohort_level, metric, horizon_yrs, n, mean,
           median, sd, r_direct, quantiles_json, low_confidence, source, computed_at)
        VALUES (:k,'S',:lvl,:m,:h,:n,:mean,:mean,:sd,:r,:q,0,:src,'2024-01-01')
    """), {"k": key, "lvl": level, "m": metric, "h": h, "n": n, "mean": mean,
           "sd": sd, "r": r, "q": json.dumps(quantiles) if quantiles else None,
           "src": source})


def test_cohort_fallback_widens_sd(db_engine):
    """No 'full' cell but a populated 'size' parent → get_prior falls back,
    flags low_confidence, and WIDENS the SD."""
    with db_engine.begin() as conn:
        _insert_cell(conn, "Technology|sd5", "size", "margin_delta", 3,
                     n=200, mean=0.01, sd=0.04, r=0.8,
                     quantiles={"p5": -0.05, "p50": 0.01, "p95": 0.08})
    cohort = {"sector": "Technology", "size_decile": 5, "growth_quintile": 2,
              "margin_tercile": 1, "roic_quintile": 2}
    prior = bre.get_prior(cohort, "margin_delta", 3)
    assert prior is not None
    assert prior["cohort_level"] == "size"
    assert prior["fell_back"] is True
    assert prior["low_confidence"] is True
    assert prior["sd"] > 0.04           # widened vs the stored 0.04
    assert prior["r_direct"] == pytest.approx(0.8)


def test_full_cohort_preferred_when_populated(db_engine):
    with db_engine.begin() as conn:
        _insert_cell(conn, "Technology|sd5|gq2|mt1", "full", "margin_delta", 3,
                     n=60, mean=0.02, sd=0.03,
                     quantiles={"p5": -0.02, "p50": 0.02, "p95": 0.07})
        _insert_cell(conn, "Technology|sd5", "size", "margin_delta", 3,
                     n=500, mean=0.0, sd=0.05)
    cohort = {"sector": "Technology", "size_decile": 5, "growth_quintile": 2,
              "margin_tercile": 1, "roic_quintile": 2}
    prior = bre.get_prior(cohort, "margin_delta", 3)
    assert prior["cohort_level"] == "full"
    assert prior["fell_back"] is False
    assert prior["mean"] == pytest.approx(0.02)


def test_get_prior_respects_min_n(db_engine):
    """A full cell below MIN_COHORT_N is skipped in favor of a populated parent."""
    with db_engine.begin() as conn:
        _insert_cell(conn, "Technology|sd5|gq2|mt1", "full", "margin_delta", 3,
                     n=5, mean=0.09, sd=0.02)   # < MIN_COHORT_N
        _insert_cell(conn, "Technology|sd5", "size", "margin_delta", 3,
                     n=300, mean=0.01, sd=0.04,
                     quantiles={"p5": -0.05, "p50": 0.01, "p95": 0.08})
    cohort = {"sector": "Technology", "size_decile": 5, "growth_quintile": 2,
              "margin_tercile": 1, "roic_quintile": 2}
    prior = bre.get_prior(cohort, "margin_delta", 3)
    assert prior["cohort_level"] == "size"      # skipped the n=5 full cell
    assert prior["mean"] == pytest.approx(0.01)


def test_get_prior_none_when_empty(db_engine):
    assert bre.get_prior({"sector": "Nowhere"}, "rev_cagr", 5) is None
    # bad metric name
    assert bre.get_prior({"sector": "Technology"}, "not_a_metric", 5) is None


# ---------------------------------------------------------------------------
# score_driver + shrink
# ---------------------------------------------------------------------------

def test_score_driver_percentile_monotone(db_engine):
    with db_engine.begin() as conn:
        _insert_cell(conn, "ALL", "global", "rev_cagr", 5, n=500, mean=0.05, sd=0.06,
                     quantiles={"p5": -0.05, "p25": 0.01, "p50": 0.05,
                                "p75": 0.10, "p95": 0.20})
    prev = -1.0
    for v in [-0.10, 0.0, 0.05, 0.12, 0.30]:
        sd = bre.score_driver(v, None, "rev_cagr", 5)
        assert sd is not None
        assert sd["percentile"] >= prev - 1e-9
        prev = sd["percentile"]
    # a hypergrowth implied CAGR lands in the right tail
    assert bre.score_driver(0.30, None, "rev_cagr", 5)["percentile"] >= 0.9


def test_shrink_uses_direct_r(db_engine):
    """Shrinkage regresses the claim toward the cohort mean by r_direct — and
    uses the horizon-h r directly (not compounded)."""
    with db_engine.begin() as conn:
        # growth: low persistence → hard regression to the mean
        _insert_cell(conn, "ALL", "global", "rev_cagr", 3, n=400, mean=0.06, sd=0.05, r=0.05)
        # margin: high persistence → stays near the claim
        _insert_cell(conn, "ALL", "global", "margin_delta", 3, n=400, mean=0.0, sd=0.03, r=0.85)
    g = bre.shrink(0.30, None, "rev_cagr", 3)          # claim a 30% grower
    assert g["posterior"] == pytest.approx(0.06 + 0.05 * (0.30 - 0.06))
    assert abs(g["posterior"] - 0.06) < 0.02           # pulled hard to base rate
    m = bre.shrink(0.05, None, "margin_delta", 3)      # claim +5pp margin move
    assert m["posterior"] == pytest.approx(0.0 + 0.85 * (0.05 - 0.0))
    assert m["posterior"] > 0.03                        # margin claim mostly survives


# ---------------------------------------------------------------------------
# recompute end-to-end sanity + Mauboussin seed
# ---------------------------------------------------------------------------

def test_rebuild_populates_and_is_flag_gated(db_engine, monkeypatch):
    # flag off → no-op
    monkeypatch.setenv("XE_BASE_RATES_ENABLED", "0")
    off = bre.rebuild_base_rate_cohorts(horizons=(1, 3))
    assert off["ok"] and off.get("skipped")

    monkeypatch.setenv("XE_BASE_RATES_ENABLED", "1")
    _seed_universe(db_engine, rng_seed=5)
    res = bre.rebuild_base_rate_cohorts(horizons=(1, 3, 5))
    assert res["ok"]
    assert res["cohorts_written"] > 0
    with db_engine.connect() as conn:
        # breakpoints stored + loadable
        bp = bre.load_breakpoints(conn)
        assert bp and bp.get("size_decile") and bp.get("growth_quintile")
        # no duplicate (key,metric,horizon,source) rows
        dup = conn.execute(text(
            "SELECT COUNT(*) FROM (SELECT cohort_key,metric,horizon_yrs,source,"
            "COUNT(*) c FROM base_rate_cohorts GROUP BY 1,2,3,4 HAVING c>1)"
        )).scalar()
        assert dup == 0
        # global rev_cagr mean is a sane low-ish number
        g = bre._fetch_cell(conn, "ALL", "rev_cagr", 1)
        assert g and g["mean"] is not None and -0.2 < g["mean"] < 0.5


def test_assign_cohort_uses_breakpoints(db_engine):
    _seed_universe(db_engine, rng_seed=9)
    bre.rebuild_base_rate_cohorts(horizons=(1, 3))
    with db_engine.connect() as conn:
        bp = bre.load_breakpoints(conn)
    hist = {"latest_revenue": 5e10, "rev_cagr_5y": 0.12, "ebitda_margin_avg": 0.25,
            "hist_roic": 0.15, "sector": "Technology"}
    cohort = bre.assign_cohort(hist, bp)
    assert cohort["sector"] == "Technology"
    for k in ("size_decile", "growth_quintile", "margin_tercile", "roic_quintile"):
        assert cohort[k] is None or isinstance(cohort[k], int)
    # no breakpoints → None (inversion runs unregularized)
    assert bre.assign_cohort(hist, None) is None


def test_mauboussin_seed_loads_and_inflation_adjusts():
    seed = bre.load_mauboussin_seed()
    assert seed is not None
    assert seed["margin_persistence_r"]["1"] == 0.91
    rows = bre._seed_rows()
    assert rows, "seed rows should materialize"
    by = {(r["cohort_key"], r["metric"], r["horizon_yrs"]): r for r in rows}
    # margin persistence encoded as global margin_delta r
    assert by[("ALL", "margin_delta", 1)]["r_direct"] == pytest.approx(0.91)
    # sector-specific staples margin persistence
    assert any(r["metric"] == "margin_delta" and r["cohort_level"] == "sector"
               and r["r_direct"] == pytest.approx(0.89) for r in rows)
    # rev_cagr real→nominal: 0.04 real + 0.025 inflation = 0.065 nominal
    rc = by[("ALL", "rev_cagr", 10)]
    assert rc["mean"] == pytest.approx(0.065, abs=1e-6)
    # exactly one global rev_cagr@10 (no key collision across size buckets)
    assert sum(1 for r in rows if r["cohort_key"] == "ALL"
               and r["metric"] == "rev_cagr" and r["horizon_yrs"] == 10) == 1


# ---------------------------------------------------------------------------
# Winsorization / outlier robustness (data-error guards)
# ---------------------------------------------------------------------------

def test_clip_winsorizes():
    assert bre._clip(10.0, (-0.95, 3.0)) == 3.0
    assert bre._clip(-5.0, (-0.95, 3.0)) == -0.95
    assert bre._clip(0.5, (-0.95, 3.0)) == 0.5
    assert bre._clip(None, (-0.95, 3.0)) is None


def test_build_series_drops_future_years_and_clips_bad_margins(db_engine):
    with db_engine.begin() as conn:
        _add_fact(conn, "WZ", "Revenues", 2018, 5e8)
        _add_fact(conn, "WZ", "Revenues", 2019, 6e8)
        _add_fact(conn, "WZ", "OperatingIncomeLoss", 2018, 1e8)     # 20% margin
        _add_fact(conn, "WZ", "OperatingIncomeLoss", 2019, 1.2e8)
        # garbage margin year: OI >> revenue → margin > 100% (data error)
        _add_fact(conn, "WZ", "Revenues", 2020, 6.5e8)
        _add_fact(conn, "WZ", "OperatingIncomeLoss", 2020, 5e9)     # ~769% margin
        # corrupt future-dated fiscal year (typo'd period_end)
        _add_fact(conn, "WZ", "Revenues", 2106, 7e8)
    with db_engine.connect() as conn:
        ser = bre.build_symbol_series(conn, "WZ")
    assert ser is not None
    assert 2106 not in ser                              # future year dropped
    assert 0.15 < ser[2018]["ebitda_margin"] < 0.25     # normal margin kept
    assert "ebitda_margin" not in ser[2020]             # >100% margin excluded


def test_rev_cagr_requires_min_revenue_base(db_engine):
    with db_engine.begin() as conn:
        # tiny base ($1M) exploding to $1B → 1000x CAGR: must be excluded
        _add_fact(conn, "TINY", "Revenues", 2018, 1e6)
        _add_fact(conn, "TINY", "Revenues", 2019, 1e9)
        # a real-scale firm alongside → still produces a bounded observation
        _add_fact(conn, "BIGC", "Revenues", 2018, 5e8)
        _add_fact(conn, "BIGC", "Revenues", 2019, 6e8)
    with db_engine.connect() as conn:
        obs, _ = bre._harvest_observations(conn, ["TINY", "BIGC"], (1,), "us")
    rc = [o for o in obs if o["metric"] == "rev_cagr"]
    syms_note = {round(o["value"], 3) for o in rc}
    # TINY's explosive CAGR is gone; BIGC's ~20% remains and is within bounds
    assert all(bre._CAGR_BOUNDS[0] <= o["value"] <= bre._CAGR_BOUNDS[1] for o in rc)
    assert any(0.15 < o["value"] < 0.25 for o in rc)   # BIGC ~20%
    assert 1000.0 not in syms_note

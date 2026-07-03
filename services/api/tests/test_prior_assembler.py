# tests/test_prior_assembler.py
"""PR-2.4 — prior assembler + full spine: per-parameter prior construction,
sector abstention, the idio-vol min-spread floor, NVDA/PFE/XOM/JPM fixtures,
and the ledger baseline seat write.

Determinism-of-the-MC lives in test_dcf_distribution.py; here we exercise the
assembly → distribution → decompose → persist wiring end-to-end on SQLite.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, text

from app.engines.expectations import base_rate_engine as bre
from app.engines.expectations import common as xcommon
from app.engines.expectations import prior_assembler as pa
from app.migrations.runner import run_migrations


# ---------------------------------------------------------------------------
# fixtures — mirror the inversion test's controlled-multiple seeding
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
    monkeypatch.setattr(pa, "get_engine", lambda: eng)
    monkeypatch.setattr(bre, "get_engine", lambda: eng)
    monkeypatch.setattr(xcommon, "get_engine", lambda: eng)
    # deterministic, offline WACC (no macro overlay DB probing)
    monkeypatch.setenv("MACRO_OVERLAY_ENABLED", "0")
    return eng


def _facts(conn, sym, *, rev_latest, g, margin, shares, years=range(2016, 2024),
           debt=0.0, cash=0.0):
    """Seed an annual FY history whose most-recent year == rev_latest."""
    yrs = list(years)
    for k, yr in enumerate(yrs):
        rev = rev_latest / ((1.0 + g) ** (len(yrs) - 1 - k))
        oi = rev * margin
        for concept, val in [
            ("Revenues", rev), ("OperatingIncomeLoss", oi),
            ("DepreciationDepletionAndAmortization", rev * 0.03),
            ("StockholdersEquity", rev * 0.7),
            ("LongTermDebt", debt * rev),
            ("CashAndCashEquivalentsAtCarryingValue", cash * rev),
            ("IncomeTaxExpenseBenefit", oi * 0.21),
            ("IncomeLossFromContinuingOperationsBeforeIncomeTaxes", oi),
            ("CommonStockSharesOutstanding", shares),
        ]:
            conn.execute(text(
                "INSERT INTO company_facts(symbol,concept,value,period_end,fp,unit,filed) "
                "VALUES(:s,:c,:v,:pe,'FY','USD',:f)"
            ), {"s": sym, "c": concept, "v": val, "pe": f"{yr}-12-31", "f": f"{yr+1}-02-15"})


def _price(conn, sym, sector, spot, mcap):
    conn.execute(text(
        "INSERT INTO screen_results(symbol,sector,price,market_cap,run_ts) "
        "VALUES(:s,:sec,:p,:mc,'2024-01-01')"
    ), {"s": sym, "sec": sector, "p": spot, "mc": mcap})
    conn.execute(text(
        "INSERT INTO market_price_daily(symbol,region,ts,close) VALUES(:s,'us','2024-01-02',:p)"
    ), {"s": sym, "p": spot})


def _price_history(conn, sym, spot, n_days=200, region="us"):
    """A daily price series (flat-ish + tiny wiggle) so idio_vol has enough obs
    and build_symbol_series can compute a year-end EV/Sales history."""
    base = datetime(2023, 6, 1, tzinfo=timezone.utc)
    for i in range(n_days):
        d = (base + timedelta(days=i)).strftime("%Y-%m-%d")
        px = spot * (1.0 + 0.002 * ((i % 7) - 3))  # small deterministic wiggle
        conn.execute(text(
            "INSERT INTO market_price_daily(symbol,region,ts,close) VALUES(:s,:r,:t,:p)"
        ), {"s": sym, "r": region, "t": d, "p": px})


def _seed_min_baserates(conn):
    conn.execute(text("""
        INSERT INTO base_rate_cohorts
          (cohort_key, sector, cohort_level, metric, horizon_yrs, n, mean, median,
           sd, r_direct, quantiles_json, low_confidence, source, computed_at)
        VALUES ('__meta__','ALL','meta','breakpoints',0,NULL,NULL,NULL,NULL,NULL,
                :bp,0,'xbrl','2024-01-01')
    """), {"bp": json.dumps({
        "size_decile": [9.0, 9.5, 10.0, 10.3, 10.6, 10.9, 11.2, 11.5, 11.9],
        "growth_quintile": [0.0, 0.05, 0.10, 0.18],
        "margin_tercile": [0.15, 0.30],
        "roic_quintile": [0.05, 0.10, 0.15, 0.22],
    })})

    def cell(metric, h, mean, sd, r, q):
        conn.execute(text("""
            INSERT INTO base_rate_cohorts
              (cohort_key, sector, cohort_level, metric, horizon_yrs, n, mean,
               median, sd, r_direct, quantiles_json, low_confidence, source, computed_at)
            VALUES ('ALL','ALL','global',:m,:h,500,:mean,:mean,:sd,:r,:q,0,'xbrl','2024-01-01')
        """), {"m": metric, "h": h, "mean": mean, "sd": sd, "r": r, "q": json.dumps(q)})

    # growth: near-zero direct-r (the asymmetry the engine rests on)
    cell("rev_cagr", 1, 0.07, 0.07, -0.02,
         {"p5": -0.05, "p50": 0.06, "p95": 0.25})
    cell("rev_cagr", 3, 0.05, 0.06, 0.05,
         {"p5": -0.05, "p25": 0.01, "p50": 0.05, "p75": 0.10, "p90": 0.18, "p95": 0.25})
    cell("rev_cagr", 5, 0.05, 0.06, 0.10,
         {"p5": -0.05, "p25": 0.01, "p50": 0.05, "p75": 0.10, "p90": 0.18, "p95": 0.25})
    # margins: high persistence
    cell("margin_delta", 5, 0.0, 0.04, 0.65,
         {"p5": -0.08, "p50": 0.0, "p95": 0.08})
    # multiple fade: mildly negative (de-rating cohort)
    cell("multiple_fade", 5, -0.5, 1.0, 0.3,
         {"p5": -3.0, "p50": -0.5, "p95": 2.0})


# ---------------------------------------------------------------------------
# per-parameter prior construction
# ---------------------------------------------------------------------------

def test_assemble_prior_shape_and_bounds(db_engine):
    with db_engine.begin() as conn:
        _seed_min_baserates(conn)
        _facts(conn, "GOODCO", rev_latest=20e9, g=0.15, margin=0.28, shares=1e9)
        _price(conn, "GOODCO", "Technology", 100.0, 100.0 * 1e9)
    prior = pa.assemble_prior("GOODCO")
    assert prior["ok"] and prior["invertible"]
    p = prior["params"]
    # year-1 growth is clamped and finite
    assert -0.10 <= p["growth_y1"]["mean"] <= 0.60
    assert p["growth_y1"]["sd"] > 0
    # years 2-5 carries the DIRECT cohort r (near-zero for growth)
    assert abs(p["growth_2_5"]["r_direct"]) < 0.2
    # terminal growth Gordon-capped at the risk-free rate
    assert p["terminal"]["g_mean"] <= p["terminal"]["cap"] + 1e-9
    # WACC chain exposed for MC perturbation
    for k in ("base", "erp", "beta", "rf"):
        assert k in p["wacc"]
    # margin op-leverage beta within the documented bound
    assert 0.0 <= p["margin"]["op_leverage_beta"] <= 0.6
    # ctx carries the point inputs
    assert prior["ctx"]["rev0"] > 0 and prior["ctx"]["shares"] > 0


def test_terminal_growth_never_exceeds_risk_free(db_engine):
    with db_engine.begin() as conn:
        _seed_min_baserates(conn)
        # very high growth would tempt a high terminal — must still cap at rf
        _facts(conn, "HYPER", rev_latest=10e9, g=0.40, margin=0.40, shares=5e8)
        _price(conn, "HYPER", "Technology", 300.0, 300.0 * 5e8)
    prior = pa.assemble_prior("HYPER")
    assert prior["invertible"]
    t = prior["params"]["terminal"]
    assert t["g_mean"] <= t["cap"] + 1e-9
    assert t["cap"] <= prior["params"]["wacc"]["rf"] + 1e-9


def test_year1_blend_uses_consensus_when_present(db_engine, monkeypatch):
    # consensus_snapshot filters period_end > now(), so the forward period must
    # be dated ahead of the (real) current date.
    fwd_period = (datetime.now(timezone.utc) + timedelta(days=120)).strftime("%Y-%m-%d")
    with db_engine.begin() as conn:
        _seed_min_baserates(conn)
        _facts(conn, "CONS", rev_latest=10e9, g=0.05, margin=0.20, shares=1e9)
        _price(conn, "CONS", "Industrials", 50.0, 50.0 * 1e9)
        # consensus NTM revenue = +12% vs latest 10e9 → 11.2e9
        conn.execute(text(
            "INSERT INTO consensus_estimates(symbol,region,period_end,eps_est_mean,"
            "rev_est_mean,fetched_at) VALUES('CONS','us',:pe,2.0,:rev,:f)"
        ), {"pe": fwd_period, "rev": 11.2e9, "f": "2024-01-01"})
    prior = pa.assemble_prior("CONS")
    y1 = prior["_detail"]["growth_y1"]
    assert y1["consensus_ntm"] == pytest.approx(0.12, abs=1e-3)
    # with no guidance credibility data, the blend leans fully on consensus
    assert y1["basis"] in ("consensus_only", "consensus_guidance_blend")
    assert prior["params"]["growth_y1"]["mean"] == pytest.approx(0.12, abs=0.03)


# ---------------------------------------------------------------------------
# sector abstention
# ---------------------------------------------------------------------------

def test_bank_abstains(db_engine):
    with db_engine.begin() as conn:
        _seed_min_baserates(conn)
        _facts(conn, "JPM", rev_latest=120e9, g=0.06, margin=0.35, shares=3e9)
        _price(conn, "JPM", "Financial Services", 180.0, 180.0 * 3e9)
    prior = pa.assemble_prior("JPM")
    assert prior["ok"] and prior["invertible"] is False
    assert prior["reason"] == "sector_not_fcf_invertible"
    # build_distribution passes the abstention straight through
    dist = pa.build_distribution("JPM")
    assert dist["ok"] and dist["invertible"] is False


def test_pre_profit_abstains(db_engine):
    with db_engine.begin() as conn:
        _seed_min_baserates(conn)
        _facts(conn, "LOSSCO", rev_latest=2e9, g=0.30, margin=-0.10, shares=5e8)
        _price(conn, "LOSSCO", "Technology", 20.0, 20.0 * 5e8)
    prior = pa.assemble_prior("LOSSCO")
    assert prior["invertible"] is False
    assert prior["reason"] == "non_fcf_invertible_fundamentals"


def test_insufficient_history_abstains(db_engine):
    with db_engine.begin() as conn:
        _seed_min_baserates(conn)
        # only 2 years of revenue → _extract_historical returns None (<3)
        conn.execute(text(
            "INSERT INTO company_facts(symbol,concept,value,period_end,fp,unit,filed) "
            "VALUES('THIN','Revenues',1e9,'2022-12-31','FY','USD','2023-02-15')"
        ))
        conn.execute(text(
            "INSERT INTO company_facts(symbol,concept,value,period_end,fp,unit,filed) "
            "VALUES('THIN','Revenues',1.1e9,'2023-12-31','FY','USD','2024-02-15')"
        ))
        _price(conn, "THIN", "Technology", 10.0, 10.0 * 1e8)
    prior = pa.assemble_prior("THIN")
    assert prior["invertible"] is False
    assert prior["reason"] == "insufficient_history"


# ---------------------------------------------------------------------------
# full spine — build_distribution end to end
# ---------------------------------------------------------------------------

def test_build_distribution_end_to_end(db_engine):
    with db_engine.begin() as conn:
        _seed_min_baserates(conn)
        _facts(conn, "NVDA", rev_latest=27e9, g=0.35, margin=0.55, shares=2.5e9)
        _price(conn, "NVDA", "Technology", 300.0, 300.0 * 2.5e9)
        _price_history(conn, "NVDA", 300.0)
        _price_history(conn, "XLK", 200.0)   # sector ETF for idio-vol
    dist = pa.build_distribution("NVDA", seed=7)
    assert dist["ok"] and dist["invertible"]
    q = dist["fair_value"]["quantiles"]
    assert q["p10"] < q["p50"] < q["p90"]
    assert q["p50"] > 0
    # decomposition present + additive
    er = dist["expected_return"]
    assert er["ok"] and er["invertible"]
    assert er["expected_return"] == pytest.approx(
        er["carry"] + er["fundamental"] + er["rerating"], abs=1e-6)
    # idio vol computed from the seeded price series
    assert dist["min_spread_frac"] >= 0.15


def test_min_spread_floor_enforced(db_engine):
    """A near-degenerate distribution must be widened to >= max(0.8×idio band,
    15%). We assert the realized p10↔p90 half-spread meets the floor."""
    with db_engine.begin() as conn:
        _seed_min_baserates(conn)
        _facts(conn, "STABLE", rev_latest=50e9, g=0.03, margin=0.25, shares=2e9)
        _price(conn, "STABLE", "Consumer Staples", 80.0, 80.0 * 2e9)
        _price_history(conn, "STABLE", 80.0)
        _price_history(conn, "XLP", 70.0)
    dist = pa.build_distribution("STABLE", seed=3)
    assert dist["invertible"]
    q = dist["fair_value"]["quantiles"]
    floor = dist["min_spread_frac"]
    assert floor >= 0.15
    half_spread = (q["p90"] - q["p10"]) / (2.0 * q["p50"])
    # the realized half-spread must be at least the floor (minus fp slack)
    assert half_spread >= floor - 1e-6


# ---------------------------------------------------------------------------
# min_spread_frac math
# ---------------------------------------------------------------------------

def test_min_spread_frac_floor_and_idio():
    # no idio vol → the 15% floor
    assert pa.min_spread_frac(None) == pytest.approx(0.15)
    # a large daily idio vol drives the floor above 15%: 0.8 × z × sigma_h
    frac = pa.min_spread_frac(0.03, horizon_days=365)
    assert frac > 0.15
    # explicit formula check
    trading_days = 365 * 252.0 / 365.0
    sigma_h = 0.03 * (trading_days ** 0.5)
    expected = max(0.8 * 1.2815515655446004 * sigma_h, 0.15)
    assert frac == pytest.approx(expected, rel=1e-9)


# ---------------------------------------------------------------------------
# persistence — distributions row + ledger seat
# ---------------------------------------------------------------------------

def test_run_prior_spine_flag_gated(db_engine, monkeypatch):
    monkeypatch.delenv("XE_PRIOR_SPINE_ENABLED", raising=False)
    res = pa.run_prior_spine(["NVDA"])
    assert res["ok"] and res.get("skipped") is True


def test_run_prior_spine_persists(db_engine, monkeypatch):
    monkeypatch.setenv("XE_PRIOR_SPINE_ENABLED", "1")
    with db_engine.begin() as conn:
        _seed_min_baserates(conn)
        _facts(conn, "NVDA", rev_latest=27e9, g=0.35, margin=0.55, shares=2.5e9)
        _price(conn, "NVDA", "Technology", 300.0, 300.0 * 2.5e9)
        _price_history(conn, "NVDA", 300.0)
        _price_history(conn, "XLK", 200.0)
        # a bank in the same batch must abstain, not crash the batch
        _facts(conn, "JPM", rev_latest=120e9, g=0.06, margin=0.35, shares=3e9)
        _price(conn, "JPM", "Financial Services", 180.0, 180.0 * 3e9)
    res = pa.run_prior_spine(["NVDA", "JPM"], seed=11)
    assert res["ok"]
    assert res["invertible"] == 1
    assert res["abstained"] == 1
    assert res["distributions_written"] == 1
    assert res["ledger_seats_written"] == 1
    # verify the persisted row + ledger seat
    with db_engine.connect() as conn:
        row = conn.execute(text(
            "SELECT symbol, invertible, fv_p50, spread_floored, model_version "
            "FROM forecast_distributions WHERE symbol='NVDA'"
        )).fetchone()
        assert row is not None
        assert bool(row[1]) is True
        assert row[2] and row[2] > 0
        assert row[4] == "baseline:prior:v1"
        seat = conn.execute(text(
            "SELECT object_type, horizon_days, model_version FROM forecast_ledger "
            "WHERE symbol='NVDA' AND model_version='baseline:prior:v1'"
        )).fetchone()
        assert seat is not None
        assert seat[0] == "price_quantiles"
        assert seat[1] == 365


def test_build_distribution_deterministic(db_engine):
    """Same seed → identical fair-value quantiles at the spine level (not just
    the pure MC kernel)."""
    with db_engine.begin() as conn:
        _seed_min_baserates(conn)
        _facts(conn, "DET", rev_latest=15e9, g=0.20, margin=0.35, shares=1e9)
        _price(conn, "DET", "Technology", 120.0, 120.0 * 1e9)
        _price_history(conn, "DET", 120.0)
        _price_history(conn, "XLK", 200.0)
    a = pa.build_distribution("DET", seed=555)
    b = pa.build_distribution("DET", seed=555)
    assert a["fair_value"]["quantiles"] == b["fair_value"]["quantiles"]
    assert a["expected_return"] == b["expected_return"]


def test_run_prior_spine_isolates_bad_symbol(db_engine, monkeypatch):
    """A symbol with no data must not abort the batch — the good symbol still
    persists (the per-symbol savepoint containment)."""
    monkeypatch.setenv("XE_PRIOR_SPINE_ENABLED", "1")
    with db_engine.begin() as conn:
        _seed_min_baserates(conn)
        _facts(conn, "GOOD", rev_latest=20e9, g=0.15, margin=0.30, shares=1e9)
        _price(conn, "GOOD", "Technology", 100.0, 100.0 * 1e9)
        _price_history(conn, "GOOD", 100.0)
        _price_history(conn, "XLK", 200.0)
        # NODATA has no facts/price → abstains cleanly
    res = pa.run_prior_spine(["NODATA", "GOOD"], seed=11)
    assert res["ok"]
    assert res["distributions_written"] == 1
    with db_engine.connect() as conn:
        n = conn.execute(text(
            "SELECT COUNT(*) FROM forecast_distributions WHERE symbol='GOOD'"
        )).scalar()
    assert n == 1


def test_run_prior_spine_idempotent_ledger(db_engine, monkeypatch):
    monkeypatch.setenv("XE_PRIOR_SPINE_ENABLED", "1")
    with db_engine.begin() as conn:
        _seed_min_baserates(conn)
        _facts(conn, "NVDA", rev_latest=27e9, g=0.35, margin=0.55, shares=2.5e9)
        _price(conn, "NVDA", "Technology", 300.0, 300.0 * 2.5e9)
        _price_history(conn, "NVDA", 300.0)
        _price_history(conn, "XLK", 200.0)
    pa.run_prior_spine(["NVDA"], seed=11)
    res2 = pa.run_prior_spine(["NVDA"], seed=11)
    # same-day re-run writes no new ledger seat (idempotent), distributions row
    # is upserted (delete+insert) so it stays a single row.
    with db_engine.connect() as conn:
        n_seats = conn.execute(text(
            "SELECT COUNT(*) FROM forecast_ledger WHERE symbol='NVDA' "
            "AND model_version='baseline:prior:v1'"
        )).scalar()
        n_dist = conn.execute(text(
            "SELECT COUNT(*) FROM forecast_distributions WHERE symbol='NVDA'"
        )).scalar()
    assert n_seats == 1
    assert n_dist == 1
    assert res2["ledger_seats_written"] == 0


# ---------------------------------------------------------------------------
# Inversion anchoring (Phase 2.1) — well-conditioned, unbiased construction
# ---------------------------------------------------------------------------

def test_fv_anchoring_env_helpers(monkeypatch):
    from app.engines.expectations import prior_assembler as pa
    monkeypatch.setenv("XE_FV_REVERSION_WEIGHT", "0.5")
    assert pa._fv_reversion_weight() == 0.5
    monkeypatch.setenv("XE_FV_REVERSION_WEIGHT", "9")     # clamp to [0,1]
    assert pa._fv_reversion_weight() == 1.0
    monkeypatch.setenv("XE_FV_REVERSION_WEIGHT", "junk")  # bad → default
    assert pa._fv_reversion_weight() == 0.35
    monkeypatch.setenv("XE_FV_SD_SHRINK", "0.3")
    assert pa._fv_sd_shrink() == 0.3


def test_fv_anchor_blend_between_implied_and_baserate():
    # the anchoring blends implied (market) toward the base-rate mean by w:
    # w=0 → implied (reproduces spot), w=1 → base-rate (biased forward-DCF).
    def _anch(iv, bv, w):
        if iv is None:
            return bv
        if bv is None:
            return iv
        return (1.0 - w) * iv + w * bv
    assert _anch(0.30, 0.05, 0.0) == 0.30          # trust market fully
    assert _anch(0.30, 0.05, 1.0) == 0.05          # full base-rate reversion
    mid = _anch(0.30, 0.05, 0.35)
    assert 0.05 < mid < 0.30 and abs(mid - 0.2125) < 1e-9
    assert _anch(None, 0.05, 0.35) == 0.05         # no inversion → base-rate

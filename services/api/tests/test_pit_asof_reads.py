# tests/test_pit_asof_reads.py
"""T2 (2026-07-05 PIT leakage fix) — anchored as-of reads for the price/facts-
computable leakage categories:

  guidance_track_record  — earnings_actuals filtered by reported_at <= anchor
  wacc_beta              — regression beta from returns <= anchor (vs SPY)
  wacc_rates             — rf/ERP from dated rate rows <= anchor
                           (equity_risk_premium, macro_fred_series DGS10)
  idio_vol               — idio-vol window ending at the anchor
  rerating_multiple_history — EV/Sales history from facts FILED <= anchor
  forensic_carry         — shareholder yield from facts FILED <= anchor

Each test seeds SYNTHETIC pre-anchor + post-anchor rows and asserts the
anchored read consumes ONLY the pre-anchor data; the honest-fallback tests
assert that insufficient pre-anchor data falls back to current behavior with
the leak mark kept (pit_anchored=False / anchored=False). Live-path tests
assert the default (as_of=None) behavior is unchanged.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, text

from app.engines.expectations import base_rate_engine as bre
from app.engines.expectations import common as xcommon
from app.engines.expectations import prior_assembler as pa
from app.engines.quant_briefing import get_guidance_track_record
from app.migrations.runner import run_migrations

ANCHOR = "2025-06-30"


@pytest.fixture
def db_engine(tmp_path, monkeypatch):
    eng = create_engine(f"sqlite:///{tmp_path / 'test.db'}")
    run_migrations(engine=eng)
    with eng.begin() as conn:
        # simplified company_facts mirroring the columns the readers touch
        # (same pattern as test_prior_assembler)
        conn.execute(text(
            "CREATE TABLE IF NOT EXISTS company_facts "
            "(symbol TEXT, concept TEXT, value REAL, period_end TEXT, "
            " fp TEXT, unit TEXT, filed TEXT)"
        ))
    monkeypatch.setattr(pa, "get_engine", lambda: eng)
    monkeypatch.setattr(bre, "get_engine", lambda: eng)
    monkeypatch.setattr(xcommon, "get_engine", lambda: eng)
    monkeypatch.setenv("MACRO_OVERLAY_ENABLED", "0")
    return eng


def _seed_earnings(conn, sym, rows):
    """rows: [(period_end, surprise_dir, reported_at)]"""
    for pe, sd, rep in rows:
        conn.execute(text(
            "INSERT INTO earnings_actuals(symbol, period_end, surprise_dir, reported_at) "
            "VALUES(:s, :pe, :sd, :rep)"
        ), {"s": sym, "pe": pe, "sd": sd, "rep": rep})


def _seed_prices(conn, sym, series, region="us"):
    """series: [(date_str, close)]"""
    for d, px in series:
        conn.execute(text(
            "INSERT INTO market_price_daily(symbol,region,ts,close) "
            "VALUES(:s,:r,:t,:p)"
        ), {"s": sym, "r": region, "t": d, "p": px})


def _daily_dates(start: str, n: int) -> list[str]:
    d0 = datetime.fromisoformat(start)
    return [(d0 + timedelta(days=i)).strftime("%Y-%m-%d") for i in range(n)]


def _fact(conn, sym, concept, value, period_end, filed):
    conn.execute(text(
        "INSERT INTO company_facts(symbol,concept,value,period_end,fp,unit,filed) "
        "VALUES(:s,:c,:v,:pe,'FY','USD',:f)"
    ), {"s": sym, "c": concept, "v": value, "pe": period_end, "f": filed})


# ---------------------------------------------------------------------------
# guidance_track_record — reported_at <= anchor
# ---------------------------------------------------------------------------

def test_guidance_track_record_asof_excludes_post_anchor(db_engine):
    with db_engine.begin() as conn:
        _seed_earnings(conn, "GTR", [
            ("2024-09-30", "beat", "2024-10-25"),
            ("2024-12-31", "beat", "2025-01-28"),
            ("2025-03-31", "beat", "2025-04-24"),
            ("2025-06-30", "beat", "2025-06-29"),   # same quarter, pre-anchor
            # post-anchor prints — must be invisible at the anchor
            ("2025-09-30", "miss", "2025-10-24"),
            ("2025-12-31", "miss", "2026-01-27"),
            ("2026-03-31", "miss", "2026-04-23"),
        ])
    with db_engine.connect() as conn:
        tr = get_guidance_track_record("GTR", conn, as_of=ANCHOR)
        assert tr["quarters_evaluated"] == 4
        assert tr["n_beat"] == 4 and tr["n_miss"] == 0
        assert tr["guidance_credibility_band"] == "HIGH"
        # live path (no as_of) sees all prints — unchanged behavior
        tr_live = get_guidance_track_record("GTR", conn)
        assert tr_live["quarters_evaluated"] == 7
        assert tr_live["n_miss"] == 3


def test_guidance_credibility_fallback_keeps_leak(db_engine):
    # ONLY post-anchor prints exist → anchored read is empty → fall back to
    # the current-data read (all misses) with anchored=False (leak kept)
    with db_engine.begin() as conn:
        _seed_earnings(conn, "GTF", [
            ("2025-09-30", "miss", "2025-10-24"),
            ("2025-12-31", "miss", "2026-01-27"),
        ])
    with db_engine.connect() as conn:
        band, rel, anchored = pa._guidance_credibility(conn, "GTF", as_of=ANCHOR)
        assert anchored is False
        assert band == "LOW" and rel == 0.0
        # anchored success case for contrast
        _seed_earnings(conn, "GTA", [("2025-03-31", "beat", "2025-04-24"),
                                     ("2024-12-31", "met", "2025-01-28")])
        band2, _rel2, anchored2 = pa._guidance_credibility(conn, "GTA", as_of=ANCHOR)
        assert anchored2 is True
        assert band2 == "HIGH"


def test_guidance_live_path_signature_unchanged(db_engine):
    with db_engine.connect() as conn:
        band, rel, anchored = pa._guidance_credibility(conn, "NOSUCH")
        assert band == "INSUFFICIENT" and rel == 0.5 and anchored is False


# ---------------------------------------------------------------------------
# wacc_beta — regression beta from returns <= anchor
# ---------------------------------------------------------------------------

def _seed_beta_prices(conn, sym, *, pre_mult: float, post_mult: float,
                      n_pre: int = 150, n_post: int = 100):
    """SPY alternates ±1% daily; `sym` moves pre_mult× pre-anchor and
    post_mult× after. Pre-anchor window ends exactly at the anchor."""
    pre_dates = _daily_dates("2025-01-01", n_pre)          # ends 2025-05-30 < anchor
    post_dates = _daily_dates("2025-07-05", n_post)        # all post-anchor
    spy, s = 100.0, 100.0
    rows_spy, rows_sym = [], []
    for i, d in enumerate(pre_dates):
        r = 0.01 if i % 2 == 0 else -0.01
        spy *= (1 + r)
        s *= (1 + pre_mult * r)
        rows_spy.append((d, spy))
        rows_sym.append((d, s))
    for i, d in enumerate(post_dates):
        r = 0.01 if i % 2 == 0 else -0.01
        spy *= (1 + r)
        s *= (1 + post_mult * r)
        rows_spy.append((d, spy))
        rows_sym.append((d, s))
    _seed_prices(conn, "SPY", rows_spy)
    _seed_prices(conn, sym, rows_sym)


def test_anchored_beta_uses_only_pre_anchor_returns(db_engine):
    with db_engine.begin() as conn:
        _seed_beta_prices(conn, "BETA2", pre_mult=2.0, post_mult=0.0)
    with db_engine.connect() as conn:
        b_anchor = pa._anchored_beta(conn, "BETA2", "us", ANCHOR)
        assert b_anchor is not None
        assert abs(b_anchor - 2.0) < 0.05
        # a later anchor that includes the flat post-anchor stretch dilutes β
        b_later = pa._anchored_beta(conn, "BETA2", "us", "2025-11-30")
        assert b_later is not None and b_later < b_anchor - 0.2


def test_anchored_beta_insufficient_history_returns_none(db_engine):
    with db_engine.begin() as conn:
        # only 10 pre-anchor observations — below the min-obs floor
        spy = [(d, 100.0 + i) for i, d in enumerate(_daily_dates("2025-06-01", 10))]
        _seed_prices(conn, "SPY", spy)
        _seed_prices(conn, "THIN", [(d, p * 1.5) for d, p in spy])
    with db_engine.connect() as conn:
        assert pa._anchored_beta(conn, "THIN", "us", ANCHOR) is None


# ---------------------------------------------------------------------------
# wacc_rates — dated rate rows <= anchor
# ---------------------------------------------------------------------------

def test_anchored_rates_reads_pre_anchor_erp_row(db_engine):
    with db_engine.begin() as conn:
        conn.execute(text(
            "INSERT INTO equity_risk_premium(computed_at, region, erp, rf_10y, "
            " cash_yield, lt_growth) VALUES(:t,'us',:e,:rf,0.04,0.04)"
        ), {"t": "2025-06-20T12:00:00+00:00", "e": 0.051, "rf": 0.0421})
        conn.execute(text(
            "INSERT INTO equity_risk_premium(computed_at, region, erp, rf_10y, "
            " cash_yield, lt_growth) VALUES(:t,'us',:e,:rf,0.04,0.04)"
        ), {"t": "2025-07-10T12:00:00+00:00", "e": 0.09, "rf": 0.05})  # post-anchor
    with db_engine.connect() as conn:
        rf, erp = pa._anchored_rates(conn, ANCHOR)
        assert erp == pytest.approx(0.051)
        assert rf == pytest.approx(0.0421)


def test_anchored_rates_dgs10_fallback_rf_only(db_engine):
    with db_engine.begin() as conn:
        conn.execute(text(
            "INSERT INTO macro_fred_series(row_id, region, series_id, date, value) "
            "VALUES('r1','us','DGS10','2025-06-27', 4.4)"
        ))
        conn.execute(text(
            "INSERT INTO macro_fred_series(row_id, region, series_id, date, value) "
            "VALUES('r2','us','DGS10','2025-07-02', 9.9)"     # post-anchor
        ))
    with db_engine.connect() as conn:
        rf, erp = pa._anchored_rates(conn, ANCHOR)
        assert erp is None                     # no dated ERP row → rates stay leaked
        assert rf == pytest.approx(0.044)      # percent → fraction, pre-anchor print


def test_anchored_rates_stale_rows_ignored(db_engine):
    with db_engine.begin() as conn:
        conn.execute(text(
            "INSERT INTO equity_risk_premium(computed_at, region, erp, rf_10y, "
            " cash_yield, lt_growth) VALUES('2024-11-01T00:00:00+00:00','us',0.05,0.04,0.04,0.04)"
        ))  # ~8 months before the anchor — stale
        conn.execute(text(
            "INSERT INTO macro_fred_series(row_id, region, series_id, date, value) "
            "VALUES('r1','us','DGS10','2024-10-01', 4.0)"
        ))  # stale too
    with db_engine.connect() as conn:
        rf, erp = pa._anchored_rates(conn, ANCHOR)
        assert rf is None and erp is None


def test_compute_wacc_erp_override_additive(db_engine):
    """forward_model._compute_wacc honours assumptions['wacc_erp'] (PIT-only
    key) and is unchanged when assumptions is None (live path)."""
    from app.engines.forward_model import _compute_wacc
    with db_engine.connect() as conn:
        base = _compute_wacc("WACCTST", conn, 50e9)
        over = _compute_wacc("WACCTST", conn, 50e9,
                             assumptions={"wacc_erp": 0.0777, "wacc_beta": 1.0,
                                          "wacc_risk_free": 0.04})
        assert over["erp"] == pytest.approx(0.0777)
        assert over["beta"] == pytest.approx(1.0)
        assert over["risk_free"] == pytest.approx(0.04)
        assert over["cost_of_equity"] == pytest.approx(0.04 + 1.0 * 0.0777, abs=1e-6)
        # live call carries no wacc_erp key — default ERP source untouched
        assert base["erp"] != pytest.approx(0.0777)


# ---------------------------------------------------------------------------
# idio_vol — window ends at the anchor
# ---------------------------------------------------------------------------

def test_idio_vol_asof_excludes_post_anchor_noise(db_engine):
    with db_engine.begin() as conn:
        # pre-anchor: gentle ±0.5% wiggle vs a flat SPY (small idio vol)
        pre = _daily_dates("2025-01-01", 150)
        spy_rows = [(d, 100.0) for d in pre]
        sym_rows = []
        px = 50.0
        for i, d in enumerate(pre):
            px *= (1.005 if i % 2 == 0 else 0.995)
            sym_rows.append((d, px))
        # post-anchor: violent ±20% swings (would blow up an unanchored read)
        post = _daily_dates("2025-07-05", 100)
        for i, d in enumerate(post):
            spy_rows.append((d, 100.0))
            px *= (1.20 if i % 2 == 0 else 0.80)
            sym_rows.append((d, px))
        _seed_prices(conn, "SPY", spy_rows)
        _seed_prices(conn, "IDIO", sym_rows)
    with db_engine.connect() as conn:
        iv_anchor = pa.idio_vol_vs_sector(conn, "IDIO", None, "us", as_of=ANCHOR)
        assert iv_anchor is not None
        assert iv_anchor < 0.01  # only the gentle pre-anchor wiggle
        # equals a direct computation on the pre-anchor window
        direct = xcommon.idio_vol_daily(conn, "IDIO", "us", ANCHOR)
        assert iv_anchor == pytest.approx(direct)


def test_idio_vol_live_path_sees_all_data(db_engine, monkeypatch):
    # same fixture: the unanchored read (ending today) must exceed the anchored
    # one because it ingests the violent post-anchor stretch — but only if the
    # post-anchor rows fall inside the live 365d window. Freeze nothing; just
    # verify anchored <= unanchored when the live window covers the noise.
    with db_engine.begin() as conn:
        pre = _daily_dates("2025-01-01", 150)
        rows = []
        px = 50.0
        for i, d in enumerate(pre):
            px *= (1.005 if i % 2 == 0 else 0.995)
            rows.append((d, px))
        post = _daily_dates("2025-07-05", 100)
        for i, d in enumerate(post):
            px *= (1.20 if i % 2 == 0 else 0.80)
            rows.append((d, px))
        _seed_prices(conn, "IDIO2", rows)
    with db_engine.connect() as conn:
        iv_anchor = pa.idio_vol_vs_sector(conn, "IDIO2", None, "us", as_of=ANCHOR)
        # window ending after the noisy stretch — anchored at a later date to
        # keep the test deterministic regardless of today's date
        iv_late = pa.idio_vol_vs_sector(conn, "IDIO2", None, "us",
                                        as_of="2025-10-15")
        assert iv_anchor is not None and iv_late is not None
        assert iv_late > iv_anchor * 5


# ---------------------------------------------------------------------------
# rerating_multiple_history — facts FILED <= anchor
# ---------------------------------------------------------------------------

def _seed_rerating_facts(conn, sym):
    # FY2021-2023 filed PRE-anchor; FY2024 filed POST-anchor (2025-08-01)
    for yr, filed in [(2021, "2022-02-15"), (2022, "2023-02-15"),
                      (2023, "2024-02-15"), (2024, "2025-08-01")]:
        rev = 10e9 * (1.1 ** (yr - 2021))
        _fact(conn, sym, "Revenues", rev, f"{yr}-12-31", filed)
        _fact(conn, sym, "CommonStockSharesOutstanding", 1e9, f"{yr}-12-31", filed)
        _fact(conn, sym, "LongTermDebt", 1e9, f"{yr}-12-31", filed)
        _fact(conn, sym, "CashAndCashEquivalentsAtCarryingValue", 5e8,
              f"{yr}-12-31", filed)
        # year-end price so ev_sales is computable
        conn.execute(text(
            "INSERT INTO market_price_daily(symbol,region,ts,close) "
            "VALUES(:s,'us',:t,:p)"
        ), {"s": sym, "t": f"{yr}-12-30", "p": 40.0 + 5 * (yr - 2021)})


def test_anchored_ev_sales_history_excludes_post_anchor_filings(db_engine):
    with db_engine.begin() as conn:
        _seed_rerating_facts(conn, "RER")
    with db_engine.connect() as conn:
        evs = pa._anchored_ev_sales_history(conn, "RER", "us", ANCHOR)
        assert len(evs) == 3  # FY2021-2023 only; the FY2024 filing postdates the anchor
        for m in evs:
            assert 0.0 < m <= bre._EV_SALES_MAX


def test_rerating_prior_pit_anchored_flag_and_fallback(db_engine):
    with db_engine.begin() as conn:
        _seed_rerating_facts(conn, "RER2")
    hist = {"latest_revenue": 12e9, "total_debt": 1e9, "cash_and_equivalents": 5e8}
    with db_engine.connect() as conn:
        out = pa._rerating_prior(conn, "RER2", "us", hist, 50.0, 1e9, as_of=ANCHOR)
        assert out["pit_anchored"] is True
        assert out["n_years"] == 3
        assert out["own_through_cycle_multiple"] is not None
        # live path — no pit_anchored key, uses the full (4-year) series
        out_live = pa._rerating_prior(conn, "RER2", "us", hist, 50.0, 1e9)
        assert "pit_anchored" not in out_live
        assert out_live["n_years"] == 4
        # anchor predating ALL filings → anchored series empty → fallback to
        # the current-data series with the leak mark kept
        out_fb = pa._rerating_prior(conn, "RER2", "us", hist, 50.0, 1e9,
                                    as_of="2020-06-30")
        assert out_fb["pit_anchored"] is False
        assert out_fb["n_years"] == 4  # current-data fallback


# ---------------------------------------------------------------------------
# forensic_carry — facts FILED <= anchor
# ---------------------------------------------------------------------------

def test_carry_anchored_from_facts(db_engine):
    with db_engine.begin() as conn:
        _fact(conn, "CAR", "PaymentsOfDividends", 2e9, "2024-12-31", "2025-02-15")
        _fact(conn, "CAR", "PaymentsForRepurchaseOfCommonStock", 3e9,
              "2024-12-31", "2025-02-15")
        # a post-anchor filing that must be invisible at the anchor
        _fact(conn, "CAR", "PaymentsOfDividends", 9e9, "2025-12-31", "2026-02-15")
    with db_engine.connect() as conn:
        out = pa._carry(conn, "CAR", as_of=ANCHOR, market_cap=1e11)
        assert out["pit_anchored"] is True
        assert out["basis"] == "company_facts_pit"
        assert out["shareholder_yield"] == pytest.approx(0.05)  # (2e9+3e9)/1e11


def test_carry_fallback_to_forensic_signals_keeps_leak(db_engine):
    with db_engine.begin() as conn:
        conn.execute(text(
            "INSERT INTO forensic_signals(symbol, region, run_ts, shareholder_yield) "
            "VALUES('CARF','us','2026-06-01T00:00:00+00:00', 0.031)"
        ))
    with db_engine.connect() as conn:
        # no pre-anchor facts → anchored computation returns None → fall back
        # to the (post-anchor) forensic_signals row, leak mark kept
        out = pa._carry(conn, "CARF", as_of=ANCHOR, market_cap=1e11)
        assert out["pit_anchored"] is False
        assert out["shareholder_yield"] == pytest.approx(0.031)
        # live path — no pit_anchored key at all
        out_live = pa._carry(conn, "CARF")
        assert "pit_anchored" not in out_live
        assert out_live["shareholder_yield"] == pytest.approx(0.031)


def test_carry_anchored_stale_facts_fall_back(db_engine):
    with db_engine.begin() as conn:
        # dividend print ends >550 days before the anchor — too stale to anchor
        _fact(conn, "CARS", "PaymentsOfDividends", 2e9, "2022-12-31", "2023-02-15")
    with db_engine.connect() as conn:
        out = pa._carry(conn, "CARS", as_of=ANCHOR, market_cap=1e11)
        assert out["pit_anchored"] is False
        assert out["shareholder_yield"] is None


# ---------------------------------------------------------------------------
# end-to-end — the leakage_report classification through build_distribution
# ---------------------------------------------------------------------------

def _seed_full_symbol(conn, sym, anchor_day="2024-01-05"):
    """An invertible symbol whose T2 categories are all anchorable at the
    anchor: pre-anchor facts, prices (incl. SPY), earnings prints, an ERP row,
    dividends, and per-year year-end prices for the EV/Sales history."""
    import json as _json
    # base-rate seed (borrowed from test_prior_assembler)
    conn.execute(text("""
        INSERT INTO base_rate_cohorts
          (cohort_key, sector, cohort_level, metric, horizon_yrs, n, mean, median,
           sd, r_direct, quantiles_json, low_confidence, source, computed_at)
        VALUES ('__meta__','ALL','meta','breakpoints',0,NULL,NULL,NULL,NULL,NULL,
                :bp,0,'xbrl','2024-01-01')
    """), {"bp": _json.dumps({
        "size_decile": [9.0, 9.5, 10.0, 10.3, 10.6, 10.9, 11.2, 11.5, 11.9],
        "growth_quintile": [0.0, 0.05, 0.10, 0.18],
        "margin_tercile": [0.15, 0.30],
        "roic_quintile": [0.05, 0.10, 0.15, 0.22],
    })})
    for metric, h, mean, sd, r in [("rev_cagr", 1, 0.07, 0.07, -0.02),
                                   ("rev_cagr", 3, 0.05, 0.06, 0.05),
                                   ("margin_delta", 5, 0.0, 0.04, 0.65),
                                   ("multiple_fade", 5, -0.5, 1.0, 0.3)]:
        conn.execute(text("""
            INSERT INTO base_rate_cohorts
              (cohort_key, sector, cohort_level, metric, horizon_yrs, n, mean,
               median, sd, r_direct, quantiles_json, low_confidence, source, computed_at)
            VALUES ('ALL','ALL','global',:m,:h,500,:mean,:mean,:sd,:r,
                    :q,0,'xbrl','2024-01-01')
        """), {"m": metric, "h": h, "mean": mean, "sd": sd, "r": r,
               "q": _json.dumps({"p5": -0.05, "p50": 0.05, "p95": 0.25})})

    # annual FY facts 2016-2022 all FILED pre-anchor (+ dividends for carry)
    for k, yr in enumerate(range(2016, 2023)):
        rev = 20e9 / (1.15 ** (2022 - yr))
        oi = rev * 0.28
        for concept, val in [
            ("Revenues", rev), ("OperatingIncomeLoss", oi),
            ("DepreciationDepletionAndAmortization", rev * 0.03),
            ("StockholdersEquity", rev * 0.7),
            ("IncomeTaxExpenseBenefit", oi * 0.21),
            ("IncomeLossFromContinuingOperationsBeforeIncomeTaxes", oi),
            ("CommonStockSharesOutstanding", 1e9),
            ("PaymentsOfDividends", rev * 0.02),
        ]:
            _fact(conn, sym, concept, val, f"{yr}-12-31", f"{yr + 1}-02-15")
        # year-end price so the anchored EV/Sales history has entries
        conn.execute(text(
            "INSERT INTO market_price_daily(symbol,region,ts,close) "
            "VALUES(:s,'us',:t,:p)"
        ), {"s": sym, "t": f"{yr}-12-30", "p": 60.0 + 3 * k})

    # daily pre-anchor history for beta + idio-vol (SPY + symbol, correlated)
    dates = _daily_dates("2023-06-01", 210)  # ends before the anchor
    spy, s = 100.0, 90.0
    for i, d in enumerate(dates):
        r = 0.006 if i % 2 == 0 else -0.006
        spy *= (1 + r)
        s *= (1 + 1.2 * r)
        conn.execute(text(
            "INSERT INTO market_price_daily(symbol,region,ts,close) "
            "VALUES('SPY','us',:t,:p)"), {"t": d, "p": spy})
        conn.execute(text(
            "INSERT INTO market_price_daily(symbol,region,ts,close) "
            "VALUES(:s,'us',:t,:p)"), {"s": sym, "t": d, "p": s})

    # pre-anchor guidance prints + a fresh pre-anchor ERP row
    _seed_earnings(conn, sym, [("2023-09-30", "beat", "2023-10-25"),
                               ("2023-06-30", "beat", "2023-07-26")])
    conn.execute(text(
        "INSERT INTO equity_risk_premium(computed_at, region, erp, rf_10y, "
        " cash_yield, lt_growth) VALUES('2023-12-20T00:00:00+00:00','us',0.05,0.042,0.04,0.04)"
    ))
    # sector for the enrichment-independent paths
    conn.execute(text(
        "CREATE TABLE IF NOT EXISTS screen_results "
        "(symbol TEXT, sector TEXT, price REAL, market_cap REAL, run_ts TEXT)"))
    conn.execute(text(
        "INSERT INTO screen_results(symbol,sector,price,market_cap,run_ts) "
        "VALUES(:s,'Technology',:p,:mc,'2023-12-01')"),
        {"s": sym, "p": s, "mc": s * 1e9})


def test_end_to_end_leakage_report_t2_categories(db_engine):
    anchor = "2024-01-05"
    with db_engine.begin() as conn:
        _seed_full_symbol(conn, "E2E", anchor_day=anchor)
    res = pa.build_distribution("E2E", conn=None, n=300, seed=7,
                                anchor_date=anchor, anchor_pit=True)
    prior = res.get("prior") or {}
    lr = prior.get("leakage_report")
    assert lr, f"no leakage_report; res reason={res.get('reason')}"
    anchored, leaked = set(lr["anchored"]), set(lr["leaked"])
    # the legacy merged category must be gone
    assert "wacc_beta_rates" not in anchored | leaked
    # every T2 category is classified exactly once
    for cat in ("guidance_track_record", "wacc_beta", "wacc_rates",
                "rerating_multiple_history", "forensic_carry", "idio_vol"):
        assert (cat in anchored) ^ (cat in leaked), cat
    # with the full pre-anchor substrate seeded, all six anchor cleanly
    assert "guidance_track_record" in anchored
    assert "wacc_beta" in anchored
    assert "wacc_rates" in anchored
    assert "rerating_multiple_history" in anchored
    assert "forensic_carry" in anchored
    if res.get("invertible"):
        # idio_vol is flipped in build_distribution once the anchored window
        # resolves (the seeded 210-day pre-anchor history is enough)
        assert "idio_vol" in anchored
    # base_rate_cohorts stays honestly leaked unless a T3 vintage exists
    assert "base_rate_cohorts" in leaked or "base_rate_cohorts" in anchored


def test_live_assemble_has_no_leakage_report(db_engine):
    with db_engine.begin() as conn:
        _seed_full_symbol(conn, "LIVE")
    prior = pa.assemble_prior("LIVE")
    assert "leakage_report" not in prior
    if prior.get("invertible"):
        # live output dicts carry none of the PIT-only keys
        assert "pit_anchored" not in (prior.get("carry") or {})
        assert "pit_anchored" not in (prior.get("rerating") or {})
        assert "guidance_anchored" not in (prior.get("_detail", {}).get("growth_y1") or {})

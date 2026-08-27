# tests/test_expectations_inversion.py
"""PR-1.4 — expectations inversion: hand-computed projection fixture, spot
reproduction, and the NVDA / KO / JPM golden cases."""
from __future__ import annotations

import json

import pytest
from sqlalchemy import create_engine, text

from app.engines.expectations import base_rate_engine as bre
from app.engines.expectations import expectations_inversion as inv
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
    monkeypatch.setattr(inv, "get_engine", lambda: eng)
    monkeypatch.setattr(bre, "get_engine", lambda: eng)
    # keep WACC deterministic + offline: no macro overlay DB probing
    monkeypatch.setenv("MACRO_OVERLAY_ENABLED", "0")
    return eng


def _facts(conn, sym, *, rev_latest, g, margin, shares, years=range(2016, 2024),
           debt=0.0, cash=0.0, share_growth=0.0, margin_end=None):
    """Seed an annual FY history whose MOST-RECENT year equals `rev_latest`
    (built backward at growth `g`), so the spot / market-cap fed to the
    inversion sets a controlled sales multiple. `share_growth` drifts the
    diluted-share series year-over-year (negative = net buybacks)."""
    yrs = list(years)
    for k, yr in enumerate(yrs):
        # oldest year is rev_latest / (1+g)^(n-1); newest == rev_latest
        rev = rev_latest / ((1.0 + g) ** (len(yrs) - 1 - k))
        # `margin_end` ramps the operating margin linearly from `margin` (oldest)
        # to `margin_end` (newest), so `ebitda_margin_latest` sits above
        # `ebitda_margin_avg` — the DEMONSTRATED expansion the Fix D headroom
        # channel keys on. Default None keeps the margin constant, so every
        # pre-existing caller is byte-identical.
        m = margin if margin_end is None else (
            margin + (margin_end - margin) * (k / max(1, len(yrs) - 1)))
        oi = rev * m
        # diluted shares drift so the NEWEST year == `shares` (matching the
        # backward-built revenue), older years scaled up/down by share_growth.
        diluted = shares / ((1.0 + share_growth) ** (len(yrs) - 1 - k))
        for concept, val in [
            ("Revenues", rev), ("OperatingIncomeLoss", oi),
            ("DepreciationDepletionAndAmortization", rev * 0.03),
            ("StockholdersEquity", rev * 0.7),
            ("LongTermDebt", debt * rev), ("CashAndCashEquivalentsAtCarryingValue", cash * rev),
            ("IncomeTaxExpenseBenefit", oi * 0.21),
            ("IncomeLossFromContinuingOperationsBeforeIncomeTaxes", oi),
            ("CommonStockSharesOutstanding", shares),
            ("WeightedAverageNumberOfDilutedSharesOutstanding", diluted),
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


def _seed_min_baserates(conn):
    """A minimal base-rate library: breakpoints (so assign_cohort resolves) + a
    global rev_cagr / margin_delta distribution (so score_driver returns a
    percentile via the ALL fallback)."""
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
    def cell(metric, h, mean, sd, q):
        conn.execute(text("""
            INSERT INTO base_rate_cohorts
              (cohort_key, sector, cohort_level, metric, horizon_yrs, n, mean,
               median, sd, r_direct, quantiles_json, low_confidence, source, computed_at)
            VALUES ('ALL','ALL','global',:m,:h,500,:mean,:mean,:sd,0.1,:q,0,'xbrl','2024-01-01')
        """), {"m": metric, "h": h, "mean": mean, "sd": sd, "q": json.dumps(q)})
    cell("rev_cagr", 5, 0.05, 0.06,
         {"p5": -0.05, "p25": 0.01, "p50": 0.05, "p75": 0.10, "p90": 0.18, "p95": 0.25})
    cell("rev_cagr", 1, 0.06, 0.07,
         {"p5": -0.05, "p50": 0.06, "p95": 0.25})
    cell("margin_delta", 5, 0.0, 0.04,
         {"p5": -0.08, "p50": 0.0, "p95": 0.08})


# ---------------------------------------------------------------------------
# hand-computed projection fixture
# ---------------------------------------------------------------------------

def test_implied_price_matches_hand_computed():
    """Constant-growth / constant-margin case (g0 == g_term, m* == margin_start)
    verified against an independently-written growing-annuity + Gordon DCF."""
    rev0, margin, tax, capex, nwc = 1000.0, 0.30, 0.21, 0.04, 0.02
    net_debt, shares, wacc, g_term = 200.0, 100.0, 0.10, 0.025
    ctx = inv._Ctx(rev0=rev0, margin_start=margin, capex=capex, nwc=nwc, tax=tax,
                   net_debt=net_debt, shares=shares, wacc=wacc, g_term=g_term,
                   midyear=False)
    drivers = {"g0": g_term, "lam": 5.0, "mstar": margin, "T": 5.0}
    got = inv.implied_price(drivers, ctx)

    # independent reference DCF (no mid-year)
    k = margin * (1 - tax) - capex - nwc           # FCF margin
    rev = rev0
    pv = 0.0
    last = 0.0
    for t in range(1, 11):
        rev *= (1 + g_term)
        fcf = k * rev
        pv += fcf / (1 + wacc) ** t
        last = fcf
    tg = min(g_term, wacc - 0.01)
    tv = last * (1 + tg) / (wacc - tg)
    pv += tv / (1 + wacc) ** 10
    ref = (pv - net_debt) / shares
    assert got == pytest.approx(ref, rel=1e-9)


def test_implied_price_monotone_in_growth_and_margin():
    ctx = inv._Ctx(rev0=1000, margin_start=0.25, capex=0.04, nwc=0.02, tax=0.21,
                   net_debt=0.0, shares=100, wacc=0.10, g_term=0.025, midyear=True)
    base = {"g0": 0.10, "lam": 0.25, "mstar": 0.25, "T": 5.0}
    higher_g = dict(base, g0=0.20)
    higher_m = dict(base, mstar=0.35)
    assert inv.implied_price(higher_g, ctx) > inv.implied_price(base, ctx)
    assert inv.implied_price(higher_m, ctx) > inv.implied_price(base, ctx)


# ---------------------------------------------------------------------------
# buyback / dilution per-share bridge (reverse-DCF inflation fix)
# ---------------------------------------------------------------------------

def _ctx_with(share_growth):
    return inv._Ctx(rev0=1000, margin_start=0.25, capex=0.04, nwc=0.02, tax=0.21,
                    net_debt=0.0, shares=100, wacc=0.10, g_term=0.025,
                    midyear=True, share_growth=share_growth)


def test_share_growth_default_is_identity():
    """share_growth defaults to 0.0 → per-share value unchanged (byte-identical
    to the pre-fix kernel, guaranteeing the sealed R1 seat is untouched)."""
    drivers = {"g0": 0.10, "lam": 0.25, "mstar": 0.25, "T": 5.0}
    ctx_no_field = inv._Ctx(rev0=1000, margin_start=0.25, capex=0.04, nwc=0.02,
                            tax=0.21, net_debt=0.0, shares=100, wacc=0.10,
                            g_term=0.025, midyear=True)
    assert inv.implied_price(drivers, ctx_no_field) == \
        inv.implied_price(drivers, _ctx_with(0.0))


def test_buyback_accretes_dilution_dilutes_per_share_value():
    """For a FIXED driver vector: net buybacks (negative share_growth) raise the
    per-share price, dilution (positive) lowers it."""
    drivers = {"g0": 0.10, "lam": 0.25, "mstar": 0.25, "T": 5.0}
    p_flat = inv.implied_price(drivers, _ctx_with(0.0))
    p_buyback = inv.implied_price(drivers, _ctx_with(-0.03))
    p_dilute = inv.implied_price(drivers, _ctx_with(0.03))
    assert p_buyback > p_flat > p_dilute


def test_buyback_lowers_implied_growth_at_fixed_spot():
    """The core fix: at a FIXED spot, modeling ~3%/yr buybacks lets the solver
    attribute the premium to per-share accretion instead of jamming it all into
    revenue growth → a LOWER (less inflated) implied 5y CAGR."""
    mu = {"g0": 0.10, "lam": 0.25, "mstar": 0.25, "T": 5.0}
    sigma = {"g0": 0.06, "lam": 0.25, "mstar": 0.05, "T": 3.0}
    ctx_flat = _ctx_with(0.0)
    # a demanding, premium spot (1.6x the prior-implied price)
    spot = inv.implied_price(mu, ctx_flat) * 1.6

    _, _, _ = inv._solve_regularized(ctx_flat, spot, mu, sigma)
    cagr_flat = inv._implied_5y_cagr(
        inv._solve_regularized(ctx_flat, spot, mu, sigma)[0], ctx_flat)

    ctx_bb = _ctx_with(-0.03)
    x_bb, _, _ = inv._solve_regularized(ctx_bb, spot, mu, sigma)
    cagr_bb = inv._implied_5y_cagr(x_bb, ctx_bb)

    assert cagr_bb < cagr_flat, (cagr_bb, cagr_flat)


def test_buyback_flag_gates_invert(db_engine, monkeypatch):
    """End-to-end: enabling the flag lowers a buyback name's implied 5y CAGR."""
    with db_engine.begin() as conn:
        _seed_min_baserates(conn)
        # mature name, richly priced, steady net buybacks in the diluted-share series
        _facts(conn, "BUYB", rev_latest=100e9, g=0.08, margin=0.30,
               shares=1.0e9, share_growth=-0.03)
        _price(conn, "BUYB", "Technology", 250.0, 250.0 * 1.0e9)

    monkeypatch.setattr(inv, "XE_INVERSION_BUYBACK_ENABLED", False)
    r_off = inv.invert_expectations("BUYB", apply_fix=True)
    monkeypatch.setattr(inv, "XE_INVERSION_BUYBACK_ENABLED", True)
    r_on = inv.invert_expectations("BUYB", apply_fix=True)

    assert r_off["ok"] and r_on["ok"]
    assert r_off["invertible"] and r_on["invertible"]  # non-vacuous
    assert r_on["implied"]["implied_5y_cagr"] < r_off["implied"]["implied_5y_cagr"]


# ---------------------------------------------------------------------------
# exit-multiple terminal blend (fix #2 — the margin/multiple channel)
# ---------------------------------------------------------------------------

def test_exit_multiple_none_is_identity():
    """exit_multiple defaults to None → pure-Gordon terminal, byte-identical."""
    drivers = {"g0": 0.12, "lam": 0.25, "mstar": 0.30, "T": 5.0}
    ctx_plain = inv._Ctx(rev0=1000, margin_start=0.30, capex=0.04, nwc=0.02,
                         tax=0.21, net_debt=0.0, shares=100, wacc=0.10,
                         g_term=0.025, midyear=True)
    ctx_field = inv._Ctx(rev0=1000, margin_start=0.30, capex=0.04, nwc=0.02,
                         tax=0.21, net_debt=0.0, shares=100, wacc=0.10,
                         g_term=0.025, midyear=True, exit_multiple=None,
                         tv_gordon_weight=1.0)
    assert inv.implied_price(drivers, ctx_plain) == inv.implied_price(drivers, ctx_field)


def test_exit_multiple_raises_price_and_lowers_implied_growth():
    """A richer terminal multiple than pure-Gordon implies raises per-share value
    at fixed drivers → at a fixed premium spot, the solver needs LESS growth."""
    drivers = {"g0": 0.12, "lam": 0.25, "mstar": 0.30, "T": 5.0}
    mu = {"g0": 0.08, "lam": 0.25, "mstar": 0.30, "T": 5.0}
    sigma = {"g0": 0.06, "lam": 0.25, "mstar": 0.05, "T": 3.0}
    ctx_gordon = inv._Ctx(rev0=1000, margin_start=0.30, capex=0.04, nwc=0.02,
                          tax=0.21, net_debt=0.0, shares=100, wacc=0.10,
                          g_term=0.025, midyear=True)
    # Gordon-at-2.5%/(wacc-tg) implies ~13x EBITDA; a 20x terminal multiple is
    # richer → higher price at the same drivers.
    ctx_exit = inv._Ctx(rev0=1000, margin_start=0.30, capex=0.04, nwc=0.02,
                        tax=0.21, net_debt=0.0, shares=100, wacc=0.10,
                        g_term=0.025, midyear=True, exit_multiple=20.0,
                        tv_gordon_weight=0.5)
    assert inv.implied_price(drivers, ctx_exit) > inv.implied_price(drivers, ctx_gordon)

    spot = inv.implied_price(mu, ctx_gordon) * 1.6
    x_g, _, _ = inv._solve_regularized(ctx_gordon, spot, mu, sigma)
    x_e, _, _ = inv._solve_regularized(ctx_exit, spot, mu, sigma)
    assert inv._implied_5y_cagr(x_e, ctx_exit) < inv._implied_5y_cagr(x_g, ctx_gordon)


def test_exit_multiple_ctx_params_gated(monkeypatch):
    hist = {"hist_roic": 0.35, "rev_cagr_5y": 0.08}
    monkeypatch.setattr(inv, "XE_INVERSION_EXIT_MULTIPLE_ENABLED", False)
    assert inv.exit_multiple_ctx_params(hist, "Technology") == (None, 1.0)
    monkeypatch.setattr(inv, "XE_INVERSION_EXIT_MULTIPLE_ENABLED", True)
    em, w = inv.exit_multiple_ctx_params(hist, "Technology")
    assert em is not None and em > 14.0  # Tech 18 + high-ROIC tilt
    assert w == 0.5  # mature (trailing 8% < 15% high-growth threshold)


# ---------------------------------------------------------------------------
# bond-proxy / low-vol WACC compression (fix #3 — the staple residual)
# ---------------------------------------------------------------------------

def test_quality_wacc_compression_gated_and_targeted(monkeypatch):
    """The channel fires ONLY for mature, quality, defensive/low-beta names and
    is zero for growth / cyclical / high-beta / junk names (so AMZN, NVDA, semis
    are preserved)."""
    staple = {"rev_cagr_5y": 0.012, "hist_roic": 0.18}   # KO-like
    growth = {"rev_cagr_5y": 0.37, "hist_roic": 0.71}    # NVDA-like
    junk = {"rev_cagr_5y": 0.02, "hist_roic": 0.03}      # low-quality
    # disabled → always 0.0 (byte-identical guarantee)
    monkeypatch.setattr(inv, "XE_INVERSION_QUALITY_WACC_ENABLED", False)
    assert inv.quality_wacc_compression(0.55, "Consumer Staples", staple) == 0.0

    monkeypatch.setattr(inv, "XE_INVERSION_QUALITY_WACC_ENABLED", True)
    # low-beta defensive staple → beta leg + sector bonus, capped
    c = inv.quality_wacc_compression(0.55, "Consumer Staples", staple)
    assert 0.0 < c <= inv._QWACC_MAX_BPS
    # high-beta growth name → beta leg 0 AND maturity gate fails → 0
    assert inv.quality_wacc_compression(1.7, "Technology", growth) == 0.0
    # mature but high-beta (β≥1) non-defensive (semis-like) → 0 (preserved)
    assert inv.quality_wacc_compression(1.1, "Technology",
                                        {"rev_cagr_5y": 0.002, "hist_roic": 0.19}) == 0.0
    # low-beta but low-quality junk → maturity/quality gate fails → 0
    assert inv.quality_wacc_compression(0.55, "Consumer Staples", junk) == 0.0
    # a defensive name with β≥1 still earns the flat sector bonus only
    only_sector = inv.quality_wacc_compression(1.2, "Utilities", staple)
    assert only_sector == pytest.approx(inv._QWACC_SECTOR_BONUS)


def test_quality_wacc_flag_gates_invert(db_engine, monkeypatch):
    """End-to-end: enabling the channel lowers a defensive staple's implied 5y
    CAGR (a lower discount rate absorbs premium that would otherwise inflate g0)."""
    with db_engine.begin() as conn:
        _seed_min_baserates(conn)
        # mature, slow-growing, richly-priced defensive staple
        _facts(conn, "STPL", rev_latest=40e9, g=0.02, margin=0.28, shares=2.0e9)
        _price(conn, "STPL", "Consumer Staples", 90.0, 90.0 * 2.0e9)

    monkeypatch.setattr(inv, "XE_INVERSION_QUALITY_WACC_ENABLED", False)
    r_off = inv.invert_expectations("STPL", apply_fix=True)
    monkeypatch.setattr(inv, "XE_INVERSION_QUALITY_WACC_ENABLED", True)
    r_on = inv.invert_expectations("STPL", apply_fix=True)

    assert r_off["ok"] and r_on["ok"]
    assert r_off["invertible"] and r_on["invertible"]
    assert r_on["implied"]["implied_5y_cagr"] < r_off["implied"]["implied_5y_cagr"]


def test_apply_fix_default_off_protects_seat(db_engine, monkeypatch):
    """SEAT-SAFETY INVARIANT: with ALL channel env flags ON, the DEFAULT
    call (apply_fix omitted → False, as every seat/eval caller uses) is
    byte-identical to a fully-disabled run — so a globally-set env flag cannot
    reach the sealed R1 forward-ledger seat. Only apply_fix=True opts in."""
    with db_engine.begin() as conn:
        _seed_min_baserates(conn)
        _facts(conn, "SEAT", rev_latest=50e9, g=0.03, margin=0.30,
               shares=1.5e9, share_growth=-0.03)
        _price(conn, "SEAT", "Consumer Staples", 120.0, 120.0 * 1.5e9)
    for f in ("XE_INVERSION_BUYBACK_ENABLED", "XE_INVERSION_EXIT_MULTIPLE_ENABLED",
              "XE_INVERSION_QUALITY_WACC_ENABLED",
              "XE_INVERSION_QUALITY_EXIT_PREMIUM_ENABLED",
              "XE_INVERSION_MARGIN_HEADROOM_ENABLED"):
        monkeypatch.setattr(inv, f, True)
    r_default = inv.invert_expectations("SEAT")               # seat/eval default
    r_optin = inv.invert_expectations("SEAT", apply_fix=True)  # read-path opt-in
    assert r_default["invertible"] and r_optin["invertible"]
    # default path is unmoved by the (globally-on) env flags; opt-in path deflates
    assert r_optin["implied"]["implied_5y_cagr"] < r_default["implied"]["implied_5y_cagr"]


# ---------------------------------------------------------------------------
# quality / duration exit-multiple premium (fix #2b — the staple residual)
# ---------------------------------------------------------------------------

def test_quality_exit_premium_gated_and_targeted(monkeypatch):
    staple = {"rev_cagr_5y": 0.012, "hist_roic": 0.18}     # KO-like defensive
    hi_roic_staple = {"rev_cagr_5y": 0.02, "hist_roic": 0.32}
    growth = {"rev_cagr_5y": 0.20, "hist_roic": 0.30}      # high-growth
    mature_tech = {"rev_cagr_5y": 0.00, "hist_roic": 0.18} # CSCO-like, non-defensive
    # disabled → 1.0 always
    monkeypatch.setattr(inv, "XE_INVERSION_QUALITY_EXIT_PREMIUM_ENABLED", False)
    assert inv.quality_exit_premium(staple, "Consumer Staples", 0.18, False) == 1.0

    monkeypatch.setattr(inv, "XE_INVERSION_QUALITY_EXIT_PREMIUM_ENABLED", True)
    # defensive mature staple → base premium
    assert inv.quality_exit_premium(staple, "Consumer Staples", 0.18, False) == \
        pytest.approx(1.0 + inv._QEXIT_BASE_PREMIUM)
    # very-high-ROIC defensive → base + roic bonus, capped
    p = inv.quality_exit_premium(hi_roic_staple, "Consumer Defensive", 0.32, False)
    assert p == pytest.approx(1.0 + min(inv._QEXIT_BASE_PREMIUM + inv._QEXIT_HIGH_ROIC_BONUS,
                                        inv._QEXIT_MAX_PREMIUM))
    # high-growth → excluded (1.0)
    assert inv.quality_exit_premium(growth, "Consumer Staples", 0.30, True) == 1.0
    # non-defensive mature tech → excluded (1.0, so CSCO/TXN are not over-deflated)
    assert inv.quality_exit_premium(mature_tech, "Technology", 0.18, False) == 1.0


def test_quality_exit_premium_lifts_exit_multiple(monkeypatch):
    """With the exit-multiple channel on, the premium raises a defensive staple's
    terminal multiple (so the solver needs less growth to reach the price)."""
    monkeypatch.setattr(inv, "XE_INVERSION_EXIT_MULTIPLE_ENABLED", True)
    hist = {"rev_cagr_5y": 0.012, "hist_roic": 0.18}
    monkeypatch.setattr(inv, "XE_INVERSION_QUALITY_EXIT_PREMIUM_ENABLED", False)
    em_base, _ = inv.exit_multiple_ctx_params(hist, "Consumer Staples")
    monkeypatch.setattr(inv, "XE_INVERSION_QUALITY_EXIT_PREMIUM_ENABLED", True)
    em_prem, _ = inv.exit_multiple_ctx_params(hist, "Consumer Staples")
    assert em_prem > em_base


# ---------------------------------------------------------------------------
# solver behavior
# ---------------------------------------------------------------------------

def _ctx_and_priors():
    ctx = inv._Ctx(rev0=1000, margin_start=0.25, capex=0.04, nwc=0.02, tax=0.21,
                   net_debt=0.0, shares=100, wacc=0.10, g_term=0.025, midyear=True)
    mu = {"g0": 0.10, "lam": 0.25, "mstar": 0.25, "T": 5.0}
    sigma = {"g0": 0.06, "lam": 0.25, "mstar": 0.05, "T": 3.0}
    return ctx, mu, sigma


def test_solver_reproduces_prior_when_spot_matches():
    ctx, mu, sigma = _ctx_and_priors()
    spot = inv.implied_price(mu, ctx)
    x, price, method = inv._solve_regularized(ctx, spot, mu, sigma)
    assert method == "prior_reproduces_spot"
    assert x == pytest.approx(mu, abs=1e-9)
    assert price == pytest.approx(spot, rel=1e-6)


@pytest.mark.parametrize("mult", [0.5, 0.7, 1.3, 1.8])
def test_solver_reproduces_arbitrary_spot(mult):
    ctx, mu, sigma = _ctx_and_priors()
    spot = inv.implied_price(mu, ctx) * mult
    x, price, method = inv._solve_regularized(ctx, spot, mu, sigma)
    assert abs(price - spot) <= inv._PRICE_TOL * spot, (method, price, spot)
    # a higher-than-prior price implies a higher-than-prior growth path
    cagr = inv._implied_5y_cagr(x, ctx)
    base_cagr = inv._implied_5y_cagr(mu, ctx)
    if mult > 1.0:
        assert cagr >= base_cagr - 1e-6
    else:
        assert cagr <= base_cagr + 1e-6


# ---------------------------------------------------------------------------
# golden cases
# ---------------------------------------------------------------------------

def test_nvda_hypergrowth_high_implied_durability(db_engine):
    with db_engine.begin() as conn:
        _seed_min_baserates(conn)
        # strong fundamentals but priced very richly → high implied growth
        _facts(conn, "NVDA", rev_latest=27e9, g=0.35, margin=0.55, shares=2.5e9)
        _price(conn, "NVDA", "Technology", 300.0, 300.0 * 2.5e9)
    r = inv.invert_expectations("NVDA")
    assert r["ok"] and r["invertible"]
    # Priced richly enough that (depending on the WACC) the growth path either
    # converges within ±_PRICE_TOL or clamps at the g0 ceiling and reproduces
    # spot within the wider cap band — both are valid, meaningful reads.
    solve = r["solve"]
    assert solve["converged"] or solve["capped_at_bound"]
    assert abs(solve["residual"]) <= inv._CAP_TOL + 1e-9
    assert r["implied"]["g0"] > 0.15           # market prices fast growth
    assert r["growth_durability_pct"] is not None
    assert r["growth_durability_pct"] >= 0.6   # a demanding, right-tail path
    assert "growth-durability" in r["interpretation"] or "cohort" in r["interpretation"]


def test_ko_stable_modest_implied_durability(db_engine):
    with db_engine.begin() as conn:
        _seed_min_baserates(conn)
        _facts(conn, "KO", rev_latest=45e9, g=0.04, margin=0.30, shares=4.3e9)
        _price(conn, "KO", "Consumer Defensive", 31.0, 31.0 * 4.3e9)
    r = inv.invert_expectations("KO")
    assert r["ok"] and r["invertible"]
    assert abs(r["solve"]["residual"]) <= inv._PRICE_TOL + 1e-9
    assert r["growth_durability_pct"] is not None
    # a mature staple priced modestly implies a much lower durability percentile
    assert r["growth_durability_pct"] < 0.6


def test_nvda_vs_ko_ordering(db_engine):
    with db_engine.begin() as conn:
        _seed_min_baserates(conn)
        _facts(conn, "NVDA", rev_latest=27e9, g=0.35, margin=0.55, shares=2.5e9)
        _price(conn, "NVDA", "Technology", 300.0, 300.0 * 2.5e9)
        _facts(conn, "KO", rev_latest=45e9, g=0.04, margin=0.30, shares=4.3e9)
        _price(conn, "KO", "Consumer Defensive", 31.0, 31.0 * 4.3e9)
    nv = inv.invert_expectations("NVDA")
    ko = inv.invert_expectations("KO")
    assert nv["implied"]["implied_5y_cagr"] > ko["implied"]["implied_5y_cagr"]
    assert nv["growth_durability_pct"] > ko["growth_durability_pct"]


def test_jpm_bank_not_invertible(db_engine):
    with db_engine.begin() as conn:
        _seed_min_baserates(conn)
        _facts(conn, "JPM", rev_latest=120e9, g=0.05, margin=0.35, shares=2.9e9)
        _price(conn, "JPM", "Financial Services", 170.0, 170.0 * 2.9e9)
    r = inv.invert_expectations("JPM")
    assert r["ok"]
    assert r["invertible"] is False
    assert r["reason"] == "sector_not_fcf_invertible"
    assert r.get("sector_methods")            # framework methods offered instead
    # never a garbage number
    assert "implied" not in r or not r.get("implied")


def test_unreachable_price_not_invertible(db_engine):
    # priced so far beyond the model's growth ceiling that even the clamped
    # g0=0.60 path misses spot by more than _CAP_TOL → NOT a valid inversion.
    # Locks in finding #1: never serve a non-reproducing driver vector as a
    # precise implied-expectations read.
    with db_engine.begin() as conn:
        _seed_min_baserates(conn)
        _facts(conn, "HYPE", rev_latest=5e9, g=0.30, margin=0.40, shares=1e9)
        _price(conn, "HYPE", "Technology", 900.0, 900.0 * 1e9)
    r = inv.invert_expectations("HYPE")
    assert r["ok"] and r["invertible"] is False
    assert r["reason"] == "solve_did_not_converge"
    assert abs(r["solve_residual"]) > inv._CAP_TOL
    assert "implied" not in r or not r.get("implied")


def test_insufficient_data_not_invertible(db_engine):
    # no facts at all → not invertible, records why, never raises
    r = inv.invert_expectations("NOPE")
    assert r["ok"] and r["invertible"] is False
    assert r["reason"] in ("insufficient_history", "insufficient_data")


def test_dual_diagnostic_and_persist(db_engine):
    with db_engine.begin() as conn:
        _seed_min_baserates(conn)
        _facts(conn, "ACME", rev_latest=20e9, g=0.10, margin=0.25, shares=1e9)
        _price(conn, "ACME", "Technology", 90.0, 90.0e9)
    r = inv.invert_expectations("ACME", persist=True)
    assert r["invertible"]
    # dual implied WACC/ERP present and sane
    d = r["dual"]
    assert d["implied_wacc"] is None or 0.03 < d["implied_wacc"] < 0.30
    # round-trips through the store
    latest = inv.fetch_latest_implied("ACME")
    assert latest is not None and latest["symbol"] == "ACME"
    with db_engine.connect() as conn:
        row = conn.execute(text(
            "SELECT invertible, growth_durability_pct, solve_method "
            "FROM implied_expectations WHERE symbol='ACME'"
        )).fetchone()
    assert row is not None and row[0] == 1


def test_implied_brief_render_and_flag_default_on():
    """The read-only briefing block renders for invertible / not-invertible
    cases; the XE_IMPLIED_BRIEF flag now defaults ON.

    It shipped dark and stayed dark, so the Lead Analyst never saw what the
    price was already assuming — it valued each company from scratch and only
    met the price at the end. The block is pure Python and read-only: it
    cannot change a number the analyst produces, only what it knows while
    producing one.
    """
    import os
    from app.engines.quant_briefing import (
        _render_implied_expectations, _implied_brief_enabled,
    )
    os.environ.pop("XE_IMPLIED_BRIEF", None)
    assert _implied_brief_enabled() is True
    assert _render_implied_expectations(None) is None
    assert _render_implied_expectations({"ok": False}) is None

    inv_block = _render_implied_expectations({
        "ok": True, "invertible": True,
        "implied": {"g0": 0.30, "implied_5y_cagr": 0.25, "terminal_margin": 0.5},
        "growth_durability_pct": 0.92, "dual": {"implied_erp": 0.06},
        "interpretation": "Market prices a p92 growth-durability path.",
    })
    assert "IMPLIED EXPECTATIONS" in inv_block
    assert "p92 growth-durability" in inv_block
    assert "not a target" in inv_block                  # framed as the question

    bank_block = _render_implied_expectations({
        "ok": True, "invertible": False,
        "reason": "sector_not_fcf_invertible",
        "sector_methods": ["P/B vs ROE", "Excess return model"],
    })
    assert "Not FCF-invertible" in bank_block
    assert "P/B vs ROE" in bank_block


def test_runs_without_base_rates(db_engine):
    """No base-rate library → still inverts (unregularized), gd_pct is None,
    the flag records no cohort. Graceful, never raises."""
    with db_engine.begin() as conn:
        _facts(conn, "SOLO", rev_latest=10e9, g=0.08, margin=0.20, shares=5e8)
        _price(conn, "SOLO", "Industrials", 50.0, 25e9)
    r = inv.invert_expectations("SOLO")
    assert r["ok"] and r["invertible"]
    assert r["growth_durability_pct"] is None
    assert r["flags"]["no_cohort"] is True
    assert abs(r["solve"]["residual"]) <= inv._PRICE_TOL + 1e-9


# ---------------------------------------------------------------------------
# Product-scoped opt-in (R2/R3): the correction must reach the rows a user
# reads, and must NOT reach the research baselines that share the same helper.
# ---------------------------------------------------------------------------

def test_apply_fix_threads_through_prior_assembler_signatures():
    """assemble_prior / build_distribution must expose apply_fix, defaulting to
    False, so an existing caller keeps the uncorrected behaviour without having
    to opt out."""
    import inspect
    from app.engines.expectations import prior_assembler

    for fn in (prior_assembler.assemble_prior, prior_assembler.build_distribution):
        params = inspect.signature(fn).parameters
        assert "apply_fix" in params, f"{fn.__name__} must accept apply_fix"
        assert params["apply_fix"].default is False, f"{fn.__name__} must default to False"

    inner = inspect.signature(prior_assembler._assemble).parameters
    assert inner["apply_fix"].default is False


def test_product_pipeline_opts_in_and_research_callers_do_not():
    """The product path passes apply_fix=True; eval/journal harnesses that share
    build_distribution must not, or their recorded baselines would shift."""
    import inspect
    from app.engines.expectations import expectations_pipeline

    product_src = inspect.getsource(expectations_pipeline)
    assert "apply_fix=True" in product_src, "product pipeline must opt in"

    # The sealed forward-ledger seat reaches the inversion through
    # assumption_formation.build_pit_kernel, never through prior_assembler.
    from app.engines.expectations import prior_assembler
    assembler_src = inspect.getsource(prior_assembler)
    assert "apply_fix=apply_fix" in assembler_src, "must forward, not hardcode"
    assert "apply_fix=True" not in assembler_src, (
        "prior_assembler must never force the correction on — that would move "
        "the research baselines that share this helper"
    )


@pytest.mark.parametrize("value", [None, 0, -1, float("nan"), float("inf"), "bad"])
def test_invalid_live_spot_override_fails_closed(value):
    from app.engines.expectations.expectations_inversion import _clean_live_spot_override
    assert _clean_live_spot_override(value) is None


def test_pit_never_accepts_live_spot_override():
    from app.engines.expectations.expectations_inversion import _clean_live_spot_override
    assert _clean_live_spot_override(123.45, pit=True) is None
    assert _clean_live_spot_override(123.45, pit=False) == 123.45


# ---------------------------------------------------------------------------
# Fix D — terminal-margin headroom (B.4.1)
# ---------------------------------------------------------------------------

def test_margin_headroom_needs_BOTH_legs():
    """Demonstrated trend AND growth. Either alone changes nothing — that is what
    stops it becoming a blanket loosening of the terminal-margin prior."""
    f = inv.margin_expansion_headroom
    assert f({}) == 1.0                                                   # no data
    assert f({"ebitda_margin_latest": 0.20, "ebitda_margin_avg": 0.22,
              "rev_cagr_5y": 0.15}) == 1.0                                # margin falling
    assert f({"ebitda_margin_latest": 0.22, "ebitda_margin_avg": 0.20,
              "rev_cagr_5y": 0.01}) == 1.0                                # not growing
    assert f({"ebitda_margin_latest": 0.22, "ebitda_margin_avg": 0.20,
              "rev_cagr_5y": 0.10}) > 1.0                                 # both fire


def test_margin_headroom_is_capped():
    """A widened prior must not become NO prior."""
    extreme = {"ebitda_margin_latest": 0.90, "ebitda_margin_avg": 0.05, "rev_cagr_5y": 5.0}
    assert inv.margin_expansion_headroom(extreme) == inv._MHEAD_MAX_MULT


def test_margin_headroom_survives_bad_input():
    assert inv.margin_expansion_headroom(
        {"ebitda_margin_latest": "x", "ebitda_margin_avg": 0.2, "rev_cagr_5y": 0.1}) == 1.0


def test_margin_headroom_is_NOT_sector_gated():
    """#2b was gated to {Consumer Staples, Consumer Defensive, Utilities} and #3's
    beta leg is zero for beta >= 1, so neither could reach Industrials, Healthcare
    or Technology — where the dispersion sits. This must reach them, and the
    function must not consult sector at all."""
    ev = {"ebitda_margin_latest": 0.26, "ebitda_margin_avg": 0.20, "rev_cagr_5y": 0.12}
    base = inv.margin_expansion_headroom(ev)
    assert base > 1.0
    for sector in ("Technology", "Healthcare", "Industrials", "Energy", "Utilities"):
        assert inv.margin_expansion_headroom({**ev, "sector": sector}) == base


def test_margin_headroom_two_key_env_flag_alone_does_nothing(db_engine, monkeypatch):
    """SABOTAGE (key 1): env flag ON but apply_fix omitted — the seat/eval default —
    must be byte-identical to the flag being off."""
    with db_engine.begin() as conn:
        _seed_min_baserates(conn)
        _facts(conn, "MH1", rev_latest=20e9, g=0.14, margin=0.20, shares=1e9,
               margin_end=0.30)
        _price(conn, "MH1", "Technology", 200.0, 200.0 * 1e9)
    monkeypatch.setattr(inv, "XE_INVERSION_MARGIN_HEADROOM_ENABLED", False)
    off = inv.invert_expectations("MH1")
    monkeypatch.setattr(inv, "XE_INVERSION_MARGIN_HEADROOM_ENABLED", True)
    on_no_optin = inv.invert_expectations("MH1")
    assert (off["implied"]["implied_5y_cagr"]
            == on_no_optin["implied"]["implied_5y_cagr"])


def test_margin_headroom_two_key_both_on_LOWERS_the_implied_bar(db_engine, monkeypatch):
    """SABOTAGE (key 2): with both keys turned, the channel must actually move the
    number — and in the right direction. Raising the terminal margin a premium can
    justify means less revenue growth is required to reprice the same spot, so the
    implied bar falls. Fix C failed criterion (b) by moving it the other way."""
    with db_engine.begin() as conn:
        _seed_min_baserates(conn)
        _facts(conn, "MH2", rev_latest=20e9, g=0.14, margin=0.20, shares=1e9,
               margin_end=0.30)
        _price(conn, "MH2", "Technology", 200.0, 200.0 * 1e9)
    monkeypatch.setattr(inv, "XE_INVERSION_MARGIN_HEADROOM_ENABLED", False)
    off = inv.invert_expectations("MH2", apply_fix=True)
    monkeypatch.setattr(inv, "XE_INVERSION_MARGIN_HEADROOM_ENABLED", True)
    on = inv.invert_expectations("MH2", apply_fix=True)
    assert off["invertible"] and on["invertible"]
    assert on["implied"]["implied_5y_cagr"] != off["implied"]["implied_5y_cagr"], \
        "channel is inert with both keys turned — it is not connected"
    assert on["implied"]["implied_5y_cagr"] < off["implied"]["implied_5y_cagr"]


def test_margin_headroom_is_enumerated_in_the_kernel_fingerprint():
    """A channel absent from the fingerprint makes pre- and post-repair cells
    silently incomparable — the QV2_MODEL_VERSION class of hole."""
    from app.evals.arm_registry import PRE_REGISTRATION
    chans = PRE_REGISTRATION["signal_derivation"]["kernel_channels"]
    assert chans.get("margin_headroom") == "XE_INVERSION_MARGIN_HEADROOM_ENABLED"

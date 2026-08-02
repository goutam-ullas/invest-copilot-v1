# tests/test_regime_conditioner.py
"""Factor-conditioner #1 — macro-regime countercyclical ERP.

Covers:
  (a) hot-2021-like fixture → temperature strongly positive → erp_adj > 0
      → wacc up (via the prior_assembler hook);
  (b) cold-2023-bottom-like fixture (high CPI but FEDFUNDS high too, rates
      already peaked, SPY below trend) → temperature near/below 0;
  (c) PIT correctness: rows dated AFTER as_of are EXCLUDED (a post-anchor CPI
      spike does not change the anchor temperature);
  (d) flag off (default) → prior identical (no regime key, wacc unchanged,
      conditioner never invoked);
  (e) missing data → {"ok": False} → neutral no-op in the hook.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, text

from app.engines.expectations import base_rate_engine as bre
from app.engines.expectations import common as xcommon
from app.engines.expectations import prior_assembler as pa
from app.engines.expectations import regime_conditioner as rc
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
    monkeypatch.setattr(pa, "get_engine", lambda: eng)
    monkeypatch.setattr(bre, "get_engine", lambda: eng)
    monkeypatch.setattr(xcommon, "get_engine", lambda: eng)
    monkeypatch.setattr(rc, "get_engine", lambda: eng)
    # deterministic, offline WACC (no macro overlay DB probing); conditioner
    # flag defaults OFF — individual tests opt in.
    monkeypatch.setenv("MACRO_OVERLAY_ENABLED", "0")
    monkeypatch.delenv("XE_REGIME_CONDITIONER_ENABLED", raising=False)
    monkeypatch.delenv("XE_REGIME_ERP_BPS_MAX", raising=False)
    return eng


def _fred(conn, series_id, date, value, region="us"):
    conn.execute(text(
        "INSERT INTO macro_fred_series(row_id, region, series_id, date, value) "
        "VALUES(:id, :r, :sid, :d, :v)"
    ), {"id": f"{region}:{series_id}:{date}", "r": region,
        "sid": series_id, "d": date, "v": value})


def _spy(conn, end_iso, n_days, px_fn, region="us", symbol="SPY"):
    """Daily closes for `n_days` calendar days ENDING at end_iso;
    px_fn(i) with i=0 the oldest day, i=n_days-1 the last."""
    end = datetime.fromisoformat(end_iso).replace(tzinfo=timezone.utc)
    for i in range(n_days):
        d = (end - timedelta(days=n_days - 1 - i)).strftime("%Y-%m-%d")
        conn.execute(text(
            "INSERT INTO market_price_daily(symbol,region,ts,close) "
            "VALUES(:s,:r,:t,:p)"
        ), {"s": symbol, "r": region, "t": d, "p": px_fn(i)})


def _seed_hot_2021(conn):
    """2021-11-like: CPI yoy ~6.3% vs FEDFUNDS 0.08 (Fed far behind the
    curve), DGS2 up modestly, SPY extended well above its 3y trend."""
    _fred(conn, "CPIAUCSL", "2021-10-01", 276.6)
    _fred(conn, "CPIAUCSL", "2020-10-01", 260.2)
    _fred(conn, "FEDFUNDS", "2021-10-01", 0.08)
    _fred(conn, "DGS2", "2021-11-12", 0.52)
    _fred(conn, "DGS2", "2020-11-12", 0.18)
    # steady melt-up: 250 → 470 over ~3 years → last close well above the mean
    _spy(conn, "2021-11-14", 1100, lambda i: 250.0 + 220.0 * i / 1099.0)


def _seed_cold_2023(conn):
    """2023-01-bottom-like: CPI yoy still ~6.5% BUT FEDFUNDS 4.33 (tightening
    largely delivered), DGS2 flat over 12m (hikes already in), SPY washed out
    below its 3y trend."""
    _fred(conn, "CPIAUCSL", "2022-12-01", 296.8)
    _fred(conn, "CPIAUCSL", "2021-12-01", 278.8)
    _fred(conn, "FEDFUNDS", "2022-12-01", 4.33)
    _fred(conn, "DGS2", "2023-01-13", 4.20)
    _fred(conn, "DGS2", "2022-01-13", 3.80)
    # flat 450 for ~2y then a slide to 300 → last close far below the 3y mean
    _spy(conn, "2023-01-14", 1100,
         lambda i: 450.0 if i < 800 else 450.0 - 150.0 * (i - 799) / 300.0)


# ---------------------------------------------------------------------------
# minimal invertible-prior fixture (mirrors test_prior_assembler)
# ---------------------------------------------------------------------------

def _facts(conn, sym, *, rev_latest, g, margin, shares, years=range(2016, 2024)):
    yrs = list(years)
    for k, yr in enumerate(yrs):
        rev = rev_latest / ((1.0 + g) ** (len(yrs) - 1 - k))
        oi = rev * margin
        for concept, val in [
            ("Revenues", rev), ("OperatingIncomeLoss", oi),
            ("DepreciationDepletionAndAmortization", rev * 0.03),
            ("StockholdersEquity", rev * 0.7),
            ("IncomeTaxExpenseBenefit", oi * 0.21),
            ("IncomeLossFromContinuingOperationsBeforeIncomeTaxes", oi),
            ("CommonStockSharesOutstanding", shares),
        ]:
            conn.execute(text(
                "INSERT INTO company_facts(symbol,concept,value,period_end,fp,unit,filed) "
                "VALUES(:s,:c,:v,:pe,'FY','USD',:f)"
            ), {"s": sym, "c": concept, "v": val,
                "pe": f"{yr}-12-31", "f": f"{yr+1}-02-15"})


def _price(conn, sym, sector, spot, mcap):
    conn.execute(text(
        "INSERT INTO screen_results(symbol,sector,price,market_cap,run_ts) "
        "VALUES(:s,:sec,:p,:mc,'2024-01-01')"
    ), {"s": sym, "sec": sector, "p": spot, "mc": mcap})
    conn.execute(text(
        "INSERT INTO market_price_daily(symbol,region,ts,close) "
        "VALUES(:s,'us','2024-01-02',:p)"
    ), {"s": sym, "p": spot})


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
        """), {"m": metric, "h": h, "mean": mean, "sd": sd, "r": r,
               "q": json.dumps(q)})

    cell("rev_cagr", 1, 0.07, 0.07, -0.02, {"p5": -0.05, "p50": 0.06, "p95": 0.25})
    cell("rev_cagr", 3, 0.05, 0.06, 0.05, {"p5": -0.05, "p50": 0.05, "p95": 0.25})
    cell("rev_cagr", 5, 0.05, 0.06, 0.10, {"p5": -0.05, "p50": 0.05, "p95": 0.25})
    cell("margin_delta", 5, 0.0, 0.04, 0.65, {"p5": -0.08, "p50": 0.0, "p95": 0.08})
    cell("multiple_fade", 5, -0.5, 1.0, 0.3, {"p5": -3.0, "p50": -0.5, "p95": 2.0})


def _seed_goodco(eng):
    with eng.begin() as conn:
        _seed_min_baserates(conn)
        _facts(conn, "GOODCO", rev_latest=20e9, g=0.15, margin=0.28, shares=1e9)
        _price(conn, "GOODCO", "Technology", 100.0, 100.0 * 1e9)


# ---------------------------------------------------------------------------
# (a)/(b) — the temperature itself
# ---------------------------------------------------------------------------

def test_hot_2021_like_temperature_strongly_positive(db_engine):
    with db_engine.begin() as conn:
        _seed_hot_2021(conn)
    with db_engine.connect() as conn:
        rt = rc.regime_temperature(conn, as_of="2021-11-15")
    assert rt["ok"] is True
    comps = rt["components"]
    # policy gap ~6.2 pct-pts saturates the normalizer
    assert comps["policy_gap"]["norm"] == pytest.approx(1.0)
    assert comps["rate_impulse"]["raw"] == pytest.approx(0.34, abs=1e-6)
    assert comps["market_extension"]["raw"] > 0.1
    assert rt["temperature"] > 0.5
    assert -1.0 <= rt["temperature"] <= 1.0


def test_cold_2023_bottom_like_temperature_near_or_below_zero(db_engine):
    with db_engine.begin() as conn:
        _seed_cold_2023(conn)
    with db_engine.connect() as conn:
        rt = rc.regime_temperature(conn, as_of="2023-01-15")
    assert rt["ok"] is True
    comps = rt["components"]
    # tightening largely delivered: gap ≈ 6.46 − 4.33 ≈ +2.1 (moderate, not hot)
    assert 0.0 < comps["policy_gap"]["raw"] < 3.0
    # SPY well below its 3y trend
    assert comps["market_extension"]["raw"] < -0.1
    assert rt["temperature"] < 0.0


# ---------------------------------------------------------------------------
# (c) — PIT correctness: post-anchor rows excluded
# ---------------------------------------------------------------------------

def test_pit_rows_after_as_of_are_excluded(db_engine):
    with db_engine.begin() as conn:
        _seed_hot_2021(conn)
    with db_engine.connect() as conn:
        before = rc.regime_temperature(conn, as_of="2021-11-15")
    assert before["ok"] is True
    # post-anchor prints: a massive CPI spike, a hike cycle, a SPY moonshot —
    # none of it knowable at the anchor, none of it may move the temperature.
    with db_engine.begin() as conn:
        _fred(conn, "CPIAUCSL", "2021-12-01", 800.0)
        _fred(conn, "FEDFUNDS", "2021-12-01", 9.9)
        _fred(conn, "DGS2", "2021-12-10", 5.0)
        conn.execute(text(
            "INSERT INTO market_price_daily(symbol,region,ts,close) "
            "VALUES('SPY','us','2021-12-10',10000.0)"
        ))
    with db_engine.connect() as conn:
        after = rc.regime_temperature(conn, as_of="2021-11-15")
    assert after["ok"] is True
    assert after["temperature"] == before["temperature"]
    assert after["components"] == before["components"]


# ---------------------------------------------------------------------------
# missing / partial data
# ---------------------------------------------------------------------------

def test_all_missing_returns_ok_false(db_engine):
    with db_engine.connect() as conn:
        rt = rc.regime_temperature(conn, as_of="2021-11-15")
    assert rt["ok"] is False
    assert rt.get("reason") == "no_components"


def test_partial_components_renormalize_weights(db_engine):
    # only SPY seeded → the single present component carries the full weight
    with db_engine.begin() as conn:
        _spy(conn, "2021-11-14", 1100, lambda i: 250.0 + 220.0 * i / 1099.0)
    with db_engine.connect() as conn:
        rt = rc.regime_temperature(conn, as_of="2021-11-15")
    assert rt["ok"] is True
    comps = rt["components"]
    assert comps["policy_gap"] is None and comps["rate_impulse"] is None
    assert rt["temperature"] == pytest.approx(
        comps["market_extension"]["norm"], abs=1e-4)


def test_stale_prints_treated_as_missing(db_engine):
    # macro prints exist but far predate the as_of → all components missing
    with db_engine.begin() as conn:
        _seed_hot_2021(conn)
    with db_engine.connect() as conn:
        rt = rc.regime_temperature(conn, as_of="2024-06-15")
    assert rt["ok"] is False


# ---------------------------------------------------------------------------
# (d)/(e) + (a)-hook — prior_assembler wiring
# ---------------------------------------------------------------------------

def test_flag_off_default_no_regime_key_and_conditioner_never_invoked(
        db_engine, monkeypatch):
    _seed_goodco(db_engine)
    calls = []
    real = rc.regime_temperature
    monkeypatch.setattr(
        rc, "regime_temperature",
        lambda *a, **k: calls.append(1) or real(*a, **k))
    prior = pa.assemble_prior("GOODCO")
    assert prior["ok"] and prior["invertible"]
    assert "regime" not in prior
    assert calls == []  # flag off → the conditioner is never even consulted


def _pin_inversion_gd(monkeypatch, gd_pct):
    """Pin the hoisted inversion to a fixed growth-durability percentile so the
    SPEC v3 name scale is deterministic. gd_pct is a 0..1 FRACTION (the unit the
    real producer emits — percentile_of → score_driver['percentile']); gd 0.80
    → scale exactly 1.0 → the v2 uniform numbers. Installed BEFORE prior_off so
    on/off share the mock."""
    monkeypatch.setattr(
        pa.inv, "invert_expectations",
        lambda sym, region="us", conn=None, anchor_date=None, persist=False,
               apply_fix=False: {
            "ok": True, "invertible": True, "implied": {},
            "growth_durability_pct": gd_pct})


def test_flag_on_hot_regime_raises_erp_and_wacc(db_engine, monkeypatch):
    _seed_goodco(db_engine)
    _pin_inversion_gd(monkeypatch, 0.80)  # v3 scale = 1.0 → v2 numbers
    prior_off = pa.assemble_prior("GOODCO")
    assert prior_off["invertible"]

    monkeypatch.setenv("XE_REGIME_CONDITIONER_ENABLED", "1")
    monkeypatch.setattr(
        rc, "regime_temperature",
        lambda conn, as_of=None, region="us": {
            "ok": True, "temperature": 1.0,
            "components": {"policy_gap": {"raw": 6.2, "norm": 1.0},
                           "rate_impulse": None, "market_extension": None},
            "as_of": "2026-07-05T00:00:00+00:00"})
    prior_on = pa.assemble_prior("GOODCO")
    assert prior_on["invertible"]
    reg = prior_on["regime"]
    assert reg["temperature"] == 1.0
    assert reg["erp_adj_bps"] == pytest.approx(200.0)
    # +200 bps ERP at beta≈1 → discount rate strictly up, ERP up by ~2 pts
    assert prior_on["wacc"] > prior_off["wacc"]
    assert prior_on["params"]["wacc"]["erp"] == pytest.approx(
        prior_off["params"]["wacc"]["erp"] + 0.02, abs=1e-6)


def test_flag_on_cold_regime_lowers_wacc(db_engine, monkeypatch):
    _seed_goodco(db_engine)
    prior_off = pa.assemble_prior("GOODCO")

    monkeypatch.setenv("XE_REGIME_CONDITIONER_ENABLED", "1")
    monkeypatch.setattr(
        rc, "regime_temperature",
        lambda conn, as_of=None, region="us": {
            "ok": True, "temperature": -0.5,
            "components": {"policy_gap": None, "rate_impulse": None,
                           "market_extension": {"raw": -0.3, "norm": -1.0}},
            "as_of": "2026-07-05T00:00:00+00:00"})
    prior_on = pa.assemble_prior("GOODCO")
    assert prior_on["regime"]["erp_adj_bps"] == pytest.approx(-100.0)
    assert prior_on["wacc"] < prior_off["wacc"]
    assert prior_on["params"]["wacc"]["erp"] == pytest.approx(
        prior_off["params"]["wacc"]["erp"] - 0.01, abs=1e-6)


def test_flag_on_missing_data_is_neutral_noop(db_engine, monkeypatch):
    _seed_goodco(db_engine)
    prior_off = pa.assemble_prior("GOODCO")

    monkeypatch.setenv("XE_REGIME_CONDITIONER_ENABLED", "1")
    monkeypatch.setattr(
        rc, "regime_temperature",
        lambda conn, as_of=None, region="us": {"ok": False,
                                               "reason": "no_components"})
    prior_on = pa.assemble_prior("GOODCO")
    assert prior_on["invertible"]
    assert "regime" not in prior_on
    assert prior_on["wacc"] == prior_off["wacc"]
    assert prior_on["params"]["wacc"] == prior_off["params"]["wacc"]


def test_pit_path_passes_anchor_and_surfaces_leakage_detail(
        db_engine, monkeypatch):
    _seed_goodco(db_engine)
    _pin_inversion_gd(monkeypatch, 0.80)  # v3 scale = 1.0 → v2 numbers
    monkeypatch.setenv("XE_REGIME_CONDITIONER_ENABLED", "1")
    seen = {}

    def _fake_rt(conn, as_of=None, region="us"):
        seen["as_of"] = as_of
        return {"ok": True, "temperature": 0.75,
                "components": {"policy_gap": {"raw": 4.0, "norm": 0.8},
                               "rate_impulse": None, "market_extension": None},
                "as_of": str(as_of)}

    monkeypatch.setattr(rc, "regime_temperature", _fake_rt)
    prior = pa.assemble_prior("GOODCO", anchor_date="2024-01-05",
                              anchor_pit=True)
    assert prior["invertible"]
    # temperature computed AS-OF THE ANCHOR on the PIT path
    assert seen["as_of"] == "2024-01-05"
    assert prior["regime"]["erp_adj_bps"] == pytest.approx(150.0)
    lr = prior["leakage_report"]
    assert lr["regime"]["temperature"] == 0.75
    assert lr["regime"]["erp_adj_bps"] == pytest.approx(150.0)


# ── SPEC v2: the extension gate ──────────────────────────────────────────────

def test_v2_extension_gate_blocks_damping_at_washed_out_bottom(db_engine, monkeypatch):
    """2023-01-like: policy gap hot BUT market below trend → NO positive damping."""
    from app.engines.expectations import regime_conditioner as rc
    monkeypatch.setattr(rc, "_policy_gap", lambda c, d, r: {"raw": 2.1, "norm": 0.42})
    monkeypatch.setattr(rc, "_rate_impulse", lambda c, d, r: {"raw": 0.5, "norm": 0.25})
    monkeypatch.setattr(rc, "_market_extension", lambda c, d, r: {"raw": -0.05, "norm": -0.2})
    with db_engine.connect() as conn:
        rt = rc.regime_temperature(conn)
    assert rt["ok"] and rt["spec_version"] == 3  # v3 bump (name-level scale)
    assert rt["temperature"] > 0                 # raw composite still hot (diagnostic)
    assert rt["damping_temperature"] <= 0.0      # but NO damping — gate holds


def test_v2_extended_market_damping_passes_through(db_engine, monkeypatch):
    """2021-11-like: hot AND extended → damping == temperature."""
    from app.engines.expectations import regime_conditioner as rc
    monkeypatch.setattr(rc, "_policy_gap", lambda c, d, r: {"raw": 6.7, "norm": 1.0})
    monkeypatch.setattr(rc, "_rate_impulse", lambda c, d, r: {"raw": 0.4, "norm": 0.2})
    monkeypatch.setattr(rc, "_market_extension", lambda c, d, r: {"raw": 0.3, "norm": 1.0})
    with db_engine.connect() as conn:
        rt = rc.regime_temperature(conn)
    assert rt["ok"] and rt["damping_temperature"] == rt["temperature"] > 0.5


def test_v2_negative_credit_side_passes_gate(db_engine, monkeypatch):
    """Cold regime (negative temp) is NOT blocked by the gate (credit side intact)."""
    from app.engines.expectations import regime_conditioner as rc
    monkeypatch.setattr(rc, "_policy_gap", lambda c, d, r: {"raw": -2.0, "norm": -0.4})
    monkeypatch.setattr(rc, "_rate_impulse", lambda c, d, r: {"raw": -1.0, "norm": -0.5})
    monkeypatch.setattr(rc, "_market_extension", lambda c, d, r: {"raw": -0.1, "norm": -0.4})
    with db_engine.connect() as conn:
        rt = rc.regime_temperature(conn)
    assert rt["ok"] and rt["damping_temperature"] == rt["temperature"] < 0


# ── SPEC v3: name-level scaling of the macro damping ────────────────────────

def test_v3_name_damping_scale_mapping_edges():
    """The FROZEN v3 mapping in the PRODUCER's unit (gd is a 0..1 FRACTION):
    clamp((gd − 0.30) / 0.50, 0, 1.25); None/NaN → 1.0."""
    assert rc.name_damping_scale(None) == 1.0            # uniform v2 fallback
    assert rc.name_damping_scale(0.20) == 0.0            # p20 — priced for decline
    assert rc.name_damping_scale(0.30) == 0.0            # p30 floor edge
    assert rc.name_damping_scale(0.55) == pytest.approx(0.5)   # p55 cohort-ish
    assert rc.name_damping_scale(0.80) == pytest.approx(1.0)   # p80 full v2 damping
    assert rc.name_damping_scale(0.95) == 1.25           # p95 capped (>= 0.925)
    assert rc.name_damping_scale(1.0) == 1.25            # p100 absolute
    assert rc.name_damping_scale("not-a-number") == 1.0  # never raises
    assert rc.name_damping_scale(float("nan")) == 1.0    # NaN → fallback, not cap


def _hot_rt(monkeypatch, temperature=1.0):
    """Hot + extended regime stub: damping_temperature == temperature > 0."""
    monkeypatch.setattr(
        rc, "regime_temperature",
        lambda conn, as_of=None, region="us": {
            "ok": True, "temperature": temperature,
            "damping_temperature": temperature, "spec_version": 3,
            "components": {"policy_gap": {"raw": 6.7, "norm": 1.0},
                           "rate_impulse": None,
                           "market_extension": {"raw": 0.3, "norm": 1.0}},
            "as_of": "2026-07-05T00:00:00+00:00"})


def test_v3_hook_priced_for_perfection_damps_more_than_priced_for_decline(
        db_engine, monkeypatch):
    """Hot+extended regime: gd 95 (priced for perfection) → 1.25× damping,
    strictly higher wacc; gd 20 (priced for decline) → scale 0 → ~undamped
    (wacc identical to the flag-off prior)."""
    _seed_goodco(db_engine)
    _pin_inversion_gd(monkeypatch, 0.80)
    prior_off = pa.assemble_prior("GOODCO")
    assert prior_off["invertible"]

    monkeypatch.setenv("XE_REGIME_CONDITIONER_ENABLED", "1")
    _hot_rt(monkeypatch)

    _pin_inversion_gd(monkeypatch, 0.95)
    prior_rich = pa.assemble_prior("GOODCO")
    _pin_inversion_gd(monkeypatch, 0.20)
    prior_cheap = pa.assemble_prior("GOODCO")

    # priced for perfection: 200 × 1.0 × 1.25 = 250 bps → wacc strictly up
    assert prior_rich["regime"]["gd_pct"] == 0.95
    assert prior_rich["regime"]["name_scale"] == 1.25
    assert prior_rich["regime"]["erp_adj_bps"] == pytest.approx(250.0)
    assert prior_rich["params"]["wacc"]["erp"] == pytest.approx(
        prior_off["params"]["wacc"]["erp"] + 0.025, abs=1e-6)

    # priced for decline: scale 0 → NO damping, wacc == unconditioned
    assert prior_cheap["regime"]["gd_pct"] == 0.20
    assert prior_cheap["regime"]["name_scale"] == 0.0
    assert prior_cheap["regime"]["erp_adj_bps"] == 0.0
    assert prior_cheap["wacc"] == prior_off["wacc"]
    assert prior_cheap["params"]["wacc"] == prior_off["params"]["wacc"]

    # and MORE damping for the rich name than the cheap one
    assert prior_rich["wacc"] > prior_cheap["wacc"]


def test_v3_credit_side_is_not_name_scaled(db_engine, monkeypatch):
    """NEGATIVE (credit) temperatures keep the exact v2 uniform mapping —
    a gd 0.95 name gets the same −100 bps as v2, name_scale pinned to 1.0."""
    _seed_goodco(db_engine)
    _pin_inversion_gd(monkeypatch, 0.95)
    prior_off = pa.assemble_prior("GOODCO")

    monkeypatch.setenv("XE_REGIME_CONDITIONER_ENABLED", "1")
    monkeypatch.setattr(
        rc, "regime_temperature",
        lambda conn, as_of=None, region="us": {
            "ok": True, "temperature": -0.5, "damping_temperature": -0.5,
            "spec_version": 3,
            "components": {"policy_gap": None, "rate_impulse": None,
                           "market_extension": {"raw": -0.3, "norm": -1.0}},
            "as_of": "2026-07-05T00:00:00+00:00"})
    prior_on = pa.assemble_prior("GOODCO")
    reg = prior_on["regime"]
    assert reg["name_scale"] == 1.0                       # NOT 1.25
    assert reg["erp_adj_bps"] == pytest.approx(-100.0)    # exact v2 credit adj
    assert reg["gd_pct"] == 0.95                          # provenance kept
    assert prior_on["wacc"] < prior_off["wacc"]


def test_v3_non_invertible_inversion_falls_back_to_uniform(
        db_engine, monkeypatch):
    """Inversion unavailable/non-invertible → gd None → scale 1.0 (uniform v2
    continuity), never a crash."""
    _seed_goodco(db_engine)
    monkeypatch.setattr(
        pa.inv, "invert_expectations",
        lambda sym, region="us", conn=None, anchor_date=None, persist=False,
               apply_fix=False: {
            "ok": True, "invertible": False, "reason": "sparse"})
    prior_off = pa.assemble_prior("GOODCO")

    monkeypatch.setenv("XE_REGIME_CONDITIONER_ENABLED", "1")
    _hot_rt(monkeypatch)
    prior_on = pa.assemble_prior("GOODCO")
    reg = prior_on["regime"]
    assert reg["gd_pct"] is None
    assert reg["name_scale"] == 1.0
    assert reg["erp_adj_bps"] == pytest.approx(200.0)     # exact v2 uniform
    assert prior_on["wacc"] > prior_off["wacc"]


def test_v3_flag_off_prior_identical_and_scale_never_consulted(
        db_engine, monkeypatch):
    """Flag off (default) → no regime key AND name_damping_scale is never
    invoked; the hoisted inversion changes nothing observable."""
    _seed_goodco(db_engine)
    calls = []
    real = rc.name_damping_scale
    monkeypatch.setattr(rc, "name_damping_scale",
                        lambda gd: calls.append(gd) or real(gd))
    prior = pa.assemble_prior("GOODCO")
    assert prior["ok"] and prior["invertible"]
    assert "regime" not in prior
    assert calls == []


def test_v3_real_inversion_unit_contract(db_engine, monkeypatch):
    """NO-MOCK integration guard: run the REAL inversion through assemble_prior
    and pin the unit contract between growth_durability_pct (a 0..1 FRACTION)
    and the name scale. This is the test that would have caught the 0-100 vs
    0-1 unit bug — a raw-percentile mock (gd=80) hid it because 80 happens to
    map to a valid scale in EITHER unit, but the real producer emits ~0.55 on
    this fixture, which maps to 0 in the wrong unit and ~0.5 in the right one."""
    _seed_goodco(db_engine)
    monkeypatch.setenv("XE_REGIME_CONDITIONER_ENABLED", "1")
    _hot_rt(monkeypatch)  # stub ONLY the macro temperature, not the inversion

    prior = pa.assemble_prior("GOODCO")
    reg = prior["regime"]
    # the real inversion emits a fraction strictly inside (0, 1) — NOT a 0-100
    # percentile, and NOT 0 (which the buggy unit produced for every name).
    assert reg["gd_pct"] is not None
    assert 0.0 < reg["gd_pct"] < 1.0
    # the scale is the frozen mapping applied to that fraction, and it is
    # NONZERO on this fixture (the bug's tell was a uniform scale of 0).
    expected_scale = max(0.0, min(1.25, (reg["gd_pct"] - 0.30) / 0.50))
    assert reg["name_scale"] == pytest.approx(expected_scale)
    assert reg["erp_adj_bps"] == pytest.approx(200.0 * reg["name_scale"], abs=0.01)


def test_v3_hoisted_inversion_anchoring_behavior_unchanged(db_engine):
    """The hoist is a pure move: the inversion-anchoring block still fires off
    the (now hoisted) result — fv_anchored True with the real inversion on the
    GOODCO fixture, exactly as before the hoist."""
    _seed_goodco(db_engine)
    prior = pa.assemble_prior("GOODCO")
    assert prior["ok"] and prior["invertible"]
    assert prior["fv_anchored"] is True

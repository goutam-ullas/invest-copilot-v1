# tests/test_sector_conditioner.py
"""Factor-conditioner #2 — the SECTOR-CYCLE conditioner (3-layer regime stack).

Covers the frozen spec:
  (a) normalize_sector folds vendor variants onto one canonical → one ETF
      (Technology & Information Technology → 'Information Technology' → XLK);
  (b) ext_norm sign: an XLE-below-trend fixture → ext_norm<0 → tilt<0 (un-damp);
      an extended fixture → tilt>0;
  (c) PIT: post-as_of ETF rows excluded; industry overlay OFF when as_of set
      (industry_applied False);
  (d) shrinkage/renorm: missing regime component → tilt from extension alone,
      no crash;
  (e) hook combination: flag-on cheap-sector (tilt −1) with a hot market
      (_t_eff +0.8) → combined_temp < _t_eff → LESS ERP damping than v3;
      extended-sector (tilt +1) → combined_temp clamps up → MORE;
  (f) BOTH-flags-off and SECTOR-off-REGIME-on → prior byte-identical to v3
      (the regression guard);
  (g) an XOM-shaped integration case: cheap sector + high name froth in a
      frothy market → the sector un-damp partially offsets the name damping.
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
from app.engines.expectations import sector_conditioner as sc
from app.engines.expectations import sector_taxonomy as tax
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
    monkeypatch.setattr(sc, "get_engine", lambda: eng)
    monkeypatch.setenv("MACRO_OVERLAY_ENABLED", "0")
    monkeypatch.delenv("XE_REGIME_CONDITIONER_ENABLED", raising=False)
    monkeypatch.delenv("XE_REGIME_ERP_BPS_MAX", raising=False)
    monkeypatch.delenv("XE_SECTOR_CONDITIONER_ENABLED", raising=False)
    monkeypatch.delenv("XE_SECTOR_TILT_WEIGHT", raising=False)
    sc._XSEC_MEDIAN_CACHE.clear()  # module-global cache — avoid cross-test bleed
    return eng


def _seed_ext_panel(conn, ext_by_canonical, end_iso="2021-11-14",
                    base=100.0, n=1100):
    """Seed each canonical sector's ETF flat at `base` with a last-day close of
    base*(1+ext), so its extension-vs-3y-mean ≈ ext. The cross-sectional
    ext_norm needs >=3 sectors to form a median, so ext tests seed a PANEL and
    assert each sector's tilt from its position RELATIVE to the panel median."""
    for canon, ext in ext_by_canonical.items():
        etf = tax.sector_etf(canon)

        def px(i, e=ext):
            return base * (1.0 + e) if i == n - 1 else base
        _etf(conn, etf, end_iso, n, px)


def _etf(conn, symbol, end_iso, n_days, px_fn, region="us"):
    """Daily closes for `n_days` calendar days ENDING at end_iso."""
    end = datetime.fromisoformat(end_iso).replace(tzinfo=timezone.utc)
    for i in range(n_days):
        d = (end - timedelta(days=n_days - 1 - i)).strftime("%Y-%m-%d")
        conn.execute(text(
            "INSERT INTO market_price_daily(symbol,region,ts,close) "
            "VALUES(:s,:r,:t,:p)"
        ), {"s": symbol, "r": region, "t": d, "p": px_fn(i)})


# ---------------------------------------------------------------------------
# (a) — taxonomy: variants collapse to one canonical + one ETF
# ---------------------------------------------------------------------------

def test_normalize_sector_folds_variants_to_one_canonical_and_etf():
    a = tax.normalize_sector("Technology")
    b = tax.normalize_sector("Information Technology")
    assert a == b == "Information Technology"
    assert tax.sector_etf(a) == tax.sector_etf(b) == "XLK"
    # the other fragmented pairs the audit flagged
    assert tax.normalize_sector("Financial Services") == tax.normalize_sector("Financials")
    assert tax.sector_etf("Financial Services") == "XLF"
    assert tax.normalize_sector("Healthcare") == tax.normalize_sector("Health Care")
    assert tax.normalize_sector("Consumer Cyclical") == tax.normalize_sector("Consumer Discretionary")
    assert tax.sector_etf("Consumer Cyclical") == "XLY"
    assert tax.normalize_sector("Consumer Defensive") == tax.normalize_sector("Consumer Staples")
    assert tax.normalize_sector("Basic Materials") == tax.normalize_sector("Materials")
    assert tax.sector_etf("Basic Materials") == "XLB"
    assert tax.normalize_sector("Energy") == "Energy"
    assert tax.sector_etf("Energy") == "XLE"
    # unknown passes through, no ETF
    assert tax.normalize_sector("Widgets") == "Widgets"
    assert tax.sector_etf("Widgets") is None
    # blank → UNKNOWN, no ETF, no crash
    assert tax.normalize_sector(None) == "UNKNOWN"
    assert tax.sector_etf(None) is None


def test_resolve_levels_chain():
    # industry present → industry → sector → market
    lv = tax.resolve_levels("Technology", "Semiconductors")
    assert [x["level"] for x in lv] == ["industry", "sector", "market"]
    assert lv[0]["key"] == "Semiconductors"
    assert lv[1]["key"] == "Information Technology"
    assert lv[2]["key"] is None
    # no industry → sector → market only
    lv2 = tax.resolve_levels("Energy", None)
    assert [x["level"] for x in lv2] == ["sector", "market"]
    assert lv2[0]["key"] == "Energy"


# ---------------------------------------------------------------------------
# (b) — ext_norm sign drives the tilt sign
# ---------------------------------------------------------------------------

def test_cheapest_sector_in_panel_gives_negative_tilt(db_engine):
    # Energy is the LEAST-extended sector in the panel → below the cross-sector
    # median → negative ext → un-damp. (The corrected XOM mechanism: energy was
    # +15% above its OWN 3y mean at 2021-11, but the CHEAPEST sector vs peers.)
    with db_engine.begin() as conn:
        _seed_ext_panel(conn, {"Energy": 0.02, "Information Technology": 0.30,
                               "Financials": 0.25, "Health Care": 0.20})
    with db_engine.connect() as conn:
        st = sc.sector_cycle_tilt(conn, "Energy", as_of="2021-11-15")
    assert st["ok"] is True
    assert st["components"]["ext_norm"] < 0     # below the cross-sector median
    assert st["components"]["regime_fwd_norm"] is None
    assert st["tilt"] < 0            # un-damp (the XOM fix)
    assert st["level_used"] == "sector"


def test_most_extended_sector_in_panel_gives_positive_tilt(db_engine):
    # Energy is the MOST-extended sector in the panel → above the median → damp.
    with db_engine.begin() as conn:
        _seed_ext_panel(conn, {"Energy": 0.40, "Information Technology": 0.02,
                               "Financials": 0.05, "Health Care": 0.10})
    with db_engine.connect() as conn:
        st = sc.sector_cycle_tilt(conn, "Energy", as_of="2021-11-15")
    assert st["ok"] is True
    assert st["components"]["ext_norm"] > 0     # above the cross-sector median
    assert st["tilt"] > 0            # more damping


def test_extension_is_cross_sectional_not_absolute(db_engine):
    # THE key property: a sector ABOVE its own 3y mean can still read NEGATIVE
    # (un-damp) when it is the cheapest vs peers — the fix for "everything is
    # extended at a top". All four sectors are +ext vs their own history, but
    # Energy is the least so → negative cross-sectional ext.
    with db_engine.begin() as conn:
        _seed_ext_panel(conn, {"Energy": 0.10, "Information Technology": 0.50,
                               "Financials": 0.40, "Health Care": 0.35})
    with db_engine.connect() as conn:
        st = sc.sector_cycle_tilt(conn, "Energy", as_of="2021-11-15")
        st_tech = sc.sector_cycle_tilt(conn, "Information Technology", as_of="2021-11-15")
    assert st["components"]["ext_norm"] < 0      # cheapest despite +10% absolute
    assert st_tech["components"]["ext_norm"] > 0  # richest → damp


def test_variant_sector_string_resolves_same_etf(db_engine):
    # passing a vendor variant must resolve the SAME ETF (XLK) as the canonical
    with db_engine.begin() as conn:
        _seed_ext_panel(conn, {"Information Technology": 0.30, "Energy": 0.05,
                               "Financials": 0.10})
    with db_engine.connect() as conn:
        st1 = sc.sector_cycle_tilt(conn, "Technology", as_of="2021-11-15")
        st2 = sc.sector_cycle_tilt(conn, "Information Technology", as_of="2021-11-15")
    assert st1["ok"] and st2["ok"]
    assert st1["components"]["ext_norm"] == st2["components"]["ext_norm"]


# ---------------------------------------------------------------------------
# (c) — PIT correctness
# ---------------------------------------------------------------------------

def test_pit_post_as_of_etf_rows_excluded(db_engine):
    with db_engine.begin() as conn:
        _seed_ext_panel(conn, {"Energy": 0.02, "Information Technology": 0.30,
                               "Financials": 0.25, "Health Care": 0.20})
    with db_engine.connect() as conn:
        before = sc.sector_cycle_tilt(conn, "Energy", as_of="2021-11-15")
    # a post-anchor XLE moonshot must not touch the anchor tilt — clear the
    # cross-sector median cache so the read is genuinely re-exercised (proves
    # the exclusion holds for BOTH own-ext and the cross-sector median).
    with db_engine.begin() as conn:
        conn.execute(text(
            "INSERT INTO market_price_daily(symbol,region,ts,close) "
            "VALUES('XLE','us','2021-12-10',10000.0)"
        ))
    sc._XSEC_MEDIAN_CACHE.clear()
    with db_engine.connect() as conn:
        after = sc.sector_cycle_tilt(conn, "Energy", as_of="2021-11-15")
    assert after["ok"] and before["ok"]
    assert after["tilt"] == before["tilt"]
    assert after["components"] == before["components"]


def test_industry_overlay_off_on_pit_path(db_engine):
    with db_engine.begin() as conn:
        _seed_ext_panel(conn, {"Energy": 0.02, "Information Technology": 0.30,
                               "Financials": 0.25})
        # seed an industry_outlook row that WOULD move the overlay if consulted
        conn.execute(text(
            "INSERT INTO industry_outlook"
            "(as_of_date,industry,cycle_position,demand_growth_3y,"
            " supply_growth_3y,regulatory_pressure,catalysts_json,risks_json,"
            " confidence_score,sources_json) "
            "VALUES('2021-11-01','Oil & Gas','early',0.10,0.01,'low',"
            "'[]','[]',0.9,'[]')"
        ))
    with db_engine.connect() as conn:
        st = sc.sector_cycle_tilt(conn, "Energy", "Oil & Gas", as_of="2021-11-15")
    assert st["ok"] is True
    assert st["industry_applied"] is False
    assert st["components"]["industry_overlay"] == 0.0


def test_industry_overlay_applies_live_only(db_engine):
    # live path (as_of=None) → the overlay fires
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    with db_engine.begin() as conn:
        _etf(conn, "XLE", today, 1100, lambda i: 60.0 if i < 800 else 60.0 - 25.0 * (i - 799) / 300.0)
        conn.execute(text(
            "INSERT INTO industry_outlook"
            "(as_of_date,industry,cycle_position,demand_growth_3y,"
            " supply_growth_3y,regulatory_pressure,catalysts_json,risks_json,"
            " confidence_score,sources_json) "
            "VALUES(:d,'Oil & Gas','early',0.10,0.01,'low',"
            "'[]','[]',0.9,'[]')"
        ), {"d": today})
    with db_engine.connect() as conn:
        st = sc.sector_cycle_tilt(conn, "Energy", "Oil & Gas")  # as_of=None
    assert st["ok"] is True
    assert st["industry_applied"] is True
    assert st["components"]["industry_overlay"] > 0.0  # hot industry → positive
    assert st["components"]["industry_overlay"] <= sc._INDUSTRY_OVERLAY_CAP


# ---------------------------------------------------------------------------
# (d) — shrinkage / renorm + all-missing
# ---------------------------------------------------------------------------

def test_missing_regime_component_tilt_from_extension_alone(db_engine):
    with db_engine.begin() as conn:
        _seed_ext_panel(conn, {"Energy": 0.40, "Information Technology": 0.05,
                               "Financials": 0.10})
    with db_engine.connect() as conn:
        st = sc.sector_cycle_tilt(conn, "Energy", as_of="2021-11-15")
    assert st["ok"] is True
    # only ext present → tilt == ext_norm (weight renormalized to the single
    # present component, no industry overlay on the PIT path)
    assert st["tilt"] == pytest.approx(st["components"]["ext_norm"], abs=1e-4)


def test_all_missing_returns_ok_false(db_engine):
    with db_engine.connect() as conn:
        st = sc.sector_cycle_tilt(conn, "Energy", as_of="2021-11-15")
    assert st["ok"] is False
    assert st.get("reason") == "no_components"


def test_regime_component_negates_favored_sector(db_engine, monkeypatch):
    """A favored sector (HIGH regime forward return) → NEGATIVE regime
    contribution → pulls the tilt DOWN. With no extension present, tilt == the
    negated, min-max-normalized forward-return."""
    monkeypatch.setattr(sc, "_regime_as_of", lambda conn, d, r="us": "late_cycle")

    def _outcomes(regime, dimension=None, region="us"):
        return [
            {"bucket": "Energy", "horizon_months": 12, "fwd_return_mean": 0.20},
            {"bucket": "Technology", "horizon_months": 12, "fwd_return_mean": -0.10},
            {"bucket": "Utilities", "horizon_months": 12, "fwd_return_mean": 0.05},
        ]
    import app.engines.macro_regime_outcomes as mro
    monkeypatch.setattr(mro, "get_regime_outcomes", _outcomes)
    with db_engine.connect() as conn:
        st = sc.sector_cycle_tilt(conn, "Energy", as_of="2021-11-15")
    assert st["ok"] is True
    assert st["components"]["ext_norm"] is None
    # Energy is the highest forward-return bucket → norm +1 → negated → tilt -1
    assert st["components"]["regime_fwd_norm"] == pytest.approx(1.0)
    assert st["tilt"] == pytest.approx(-1.0)


# ---------------------------------------------------------------------------
# invertible-prior fixture (mirrors test_regime_conditioner)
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


def _seed_goodco(eng, sector="Energy"):
    with eng.begin() as conn:
        _seed_min_baserates(conn)
        _facts(conn, "GOODCO", rev_latest=20e9, g=0.15, margin=0.28, shares=1e9)
        _price(conn, "GOODCO", sector, 100.0, 100.0 * 1e9)


def _pin_inversion_gd(monkeypatch, gd_pct):
    monkeypatch.setattr(
        pa.inv, "invert_expectations",
        lambda sym, region="us", conn=None, anchor_date=None, persist=False: {
            "ok": True, "invertible": True, "implied": {},
            "growth_durability_pct": gd_pct})


def _hot_macro_rt(monkeypatch, temperature=0.8):
    """Macro regime stub: hot + extended, damping_temperature == temperature."""
    monkeypatch.setattr(
        rc, "regime_temperature",
        lambda conn, as_of=None, region="us": {
            "ok": True, "temperature": temperature,
            "damping_temperature": temperature, "spec_version": 3,
            "components": {"policy_gap": {"raw": 6.7, "norm": 1.0},
                           "rate_impulse": None,
                           "market_extension": {"raw": 0.3, "norm": 1.0}},
            "as_of": "2026-07-05T00:00:00+00:00"})


def _pin_sector_tilt(monkeypatch, tilt):
    monkeypatch.setattr(
        sc, "sector_cycle_tilt",
        lambda conn, sector, industry=None, as_of=None, region="us": {
            "ok": True, "tilt": tilt, "level_used": "sector",
            "components": {"ext_norm": tilt, "regime_fwd_norm": None,
                           "industry_overlay": 0.0},
            "industry_applied": False, "as_of": "x"})


# ---------------------------------------------------------------------------
# (e) — hook combination
# ---------------------------------------------------------------------------

def test_hook_cheap_sector_undamps_vs_v3(db_engine, monkeypatch):
    """flag-on cheap-sector (tilt −1) + hot market (_t_eff +0.8) →
    combined_temp < _t_eff → LESS ERP damping than v3-only."""
    _seed_goodco(db_engine)
    _pin_inversion_gd(monkeypatch, 0.80)  # v3 name scale = 1.0
    _hot_macro_rt(monkeypatch, 0.8)
    monkeypatch.setenv("XE_REGIME_CONDITIONER_ENABLED", "1")

    # v3-only (sector flag OFF)
    prior_v3 = pa.assemble_prior("GOODCO")
    assert prior_v3["invertible"]

    # sector ON, cheap sector (tilt -1)
    monkeypatch.setenv("XE_SECTOR_CONDITIONER_ENABLED", "1")
    _pin_sector_tilt(monkeypatch, -1.0)
    prior_sec = pa.assemble_prior("GOODCO")
    reg = prior_sec["regime"]
    # combined_temp = clamp(0.8 + 0.5*(-1), -1,1) = 0.3 < 0.8
    assert reg["combined_temp"] == pytest.approx(0.3)
    assert reg["sector"]["tilt"] == -1.0
    # LESS damping → lower ERP adj, lower wacc than v3-only
    assert reg["erp_adj_bps"] < prior_v3["regime"]["erp_adj_bps"]
    assert prior_sec["wacc"] < prior_v3["wacc"]


def test_hook_extended_sector_damps_more_and_clamps(db_engine, monkeypatch):
    """extended-sector (tilt +1) + hot market (_t_eff +0.8) → combined_temp
    clamps to 1.0 → MORE damping than v3-only."""
    _seed_goodco(db_engine)
    _pin_inversion_gd(monkeypatch, 0.80)
    _hot_macro_rt(monkeypatch, 0.8)
    monkeypatch.setenv("XE_REGIME_CONDITIONER_ENABLED", "1")
    prior_v3 = pa.assemble_prior("GOODCO")

    monkeypatch.setenv("XE_SECTOR_CONDITIONER_ENABLED", "1")
    _pin_sector_tilt(monkeypatch, 1.0)
    prior_sec = pa.assemble_prior("GOODCO")
    reg = prior_sec["regime"]
    # 0.8 + 0.5*1 = 1.3 → clamps to 1.0
    assert reg["combined_temp"] == pytest.approx(1.0)
    assert reg["erp_adj_bps"] > prior_v3["regime"]["erp_adj_bps"]
    assert prior_sec["wacc"] > prior_v3["wacc"]


# ---------------------------------------------------------------------------
# (f) — regression guards: byte-identical to v3 when sector flag off
# ---------------------------------------------------------------------------

def test_both_flags_off_no_regime_key(db_engine, monkeypatch):
    _seed_goodco(db_engine)
    called = []
    real = sc.sector_cycle_tilt
    monkeypatch.setattr(sc, "sector_cycle_tilt",
                        lambda *a, **k: called.append(1) or real(*a, **k))
    prior = pa.assemble_prior("GOODCO")
    assert prior["ok"] and prior["invertible"]
    assert "regime" not in prior
    assert called == []  # regime flag off → block never entered


def test_sector_off_regime_on_byte_identical_to_v3(db_engine, monkeypatch):
    """The KEY regression guard: with REGIME on but SECTOR off, the regime dict
    is byte-identical to v3 — the Factor-#2 provenance keys (combined_temp,
    sector) are ABSENT (not null), so a full-dict regression diff won't trip —
    and sector_cycle_tilt is never consulted."""
    _seed_goodco(db_engine)
    _pin_inversion_gd(monkeypatch, 0.80)
    _hot_macro_rt(monkeypatch, 0.8)
    called = []
    real = sc.sector_cycle_tilt
    monkeypatch.setattr(sc, "sector_cycle_tilt",
                        lambda *a, **k: called.append(1) or real(*a, **k))

    monkeypatch.setenv("XE_REGIME_CONDITIONER_ENABLED", "1")
    prior = pa.assemble_prior("GOODCO")
    reg = prior["regime"]
    assert called == []                              # sector never consulted
    assert "sector" not in reg                        # no Factor-#2 provenance
    assert "combined_temp" not in reg                 # byte-identical to v3
    assert reg["damping_temperature"] == 0.8
    # v3 numbers intact: 200 * 0.8 * 1.0 = 160 bps
    assert reg["erp_adj_bps"] == pytest.approx(160.0)
    assert reg["name_scale"] == 1.0


# ---------------------------------------------------------------------------
# (g) — the XOM-shaped integration case
# ---------------------------------------------------------------------------

def test_xom_shaped_cheap_sector_partially_offsets_name_damping(db_engine, monkeypatch):
    """Frothy market (_t_eff +1.0) + a name priced-for-perfection (gd 0.95 →
    name_scale 1.25) would get FULL v3 damping. But the name sits in a
    WASHED-OUT sector (tilt −1): the sector un-damp pulls combined_temp down to
    0.5, so the fair-value damping is materially LESS than v3-only — the XOM fix
    (over-damped +2% implied vs +71% realized)."""
    _seed_goodco(db_engine, sector="Energy")
    _pin_inversion_gd(monkeypatch, 0.95)     # priced for perfection
    _hot_macro_rt(monkeypatch, 1.0)          # frothy market, full damping
    monkeypatch.setenv("XE_REGIME_CONDITIONER_ENABLED", "1")
    prior_v3 = pa.assemble_prior("GOODCO")   # v3-only: FULL name damping
    # 200 * 1.0 * 1.25 = 250 bps
    assert prior_v3["regime"]["erp_adj_bps"] == pytest.approx(250.0)

    monkeypatch.setenv("XE_SECTOR_CONDITIONER_ENABLED", "1")
    _pin_sector_tilt(monkeypatch, -1.0)      # washed-out sector (XLE below trend)
    prior_sec = pa.assemble_prior("GOODCO")
    reg = prior_sec["regime"]
    # combined_temp = clamp(1.0 + 0.5*(-1), -1,1) = 0.5
    assert reg["combined_temp"] == pytest.approx(0.5)
    # 200 * 0.5 * 1.25 = 125 bps — HALF the v3 damping
    assert reg["erp_adj_bps"] == pytest.approx(125.0)
    assert reg["erp_adj_bps"] < prior_v3["regime"]["erp_adj_bps"]
    assert prior_sec["wacc"] < prior_v3["wacc"]  # partially offset, un-damped

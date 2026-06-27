"""Tests for macro_view (Macro Research Desk Phase 0d — the Dawo Macro View).

Strategy: SQLite tmp DB + run_migrations, monkeypatch `get_engine` (both
`app.db.get_engine`, which the substrate read helpers resolve at call-time, AND
the module-level `macro_view.get_engine`), seed small rows in the 0a/0b/0c +
macro_regime + macro_outlook tables, and MOCK `_call_claude` to return a
schema-valid dict (or raise, to exercise the deterministic fallback). No network,
no paid LLM call.

We assert:
  • context assembly pulls from all substrate helpers,
  • the persisted row carries variant_view + favored_exposures,
  • the DETERMINISTIC fallback fires + persists when the mocked LLM raises,
  • idempotent per asof_date,
  • flag-off no-ops the paid call (deterministic view, no _call_claude),
  • get_macro_view returns the latest.
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
import app.engines.macro_view as mv


@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    return eng


def _patch_db(monkeypatch, db_engine):
    # Substrate read helpers do `from ..db import get_engine` at call time → patch
    # app.db.get_engine. macro_view imports get_engine at module top → patch it too.
    import app.db as appdb
    monkeypatch.setattr(appdb, "get_engine", lambda: db_engine)
    monkeypatch.setattr(mv, "get_engine", lambda: db_engine)


def _seed_substrate(db_engine):
    """Seed minimal rows across the substrate tables so the assembler has data
    from every layer (regime + 0a + 0b + 0c + outlook + geopolitics)."""
    with db_engine.connect() as conn:
        # Live regime (macro_regime).
        conn.execute(text("""
            INSERT INTO macro_regime
              (asof_date, regime, recession_prob, expansion_score, rate_trend, active_signals)
            VALUES ('2026-06-01', 'late_cycle', 38.0, 0.4, 'rising',
                    '["curve_inverted", "recession_prob_high"]')
        """))

        # 0a: a couple of regime episodes (duration stats) + a transition + base rates.
        for sd, ed, dur in (("2010-01-01", "2010-12-31", 365),
                            ("2018-01-01", "2018-09-30", 273),
                            ("2022-01-01", "2022-08-31", 243)):
            conn.execute(text("""
                INSERT INTO macro_regime_episodes (region, regime, start_date, end_date, duration_days)
                VALUES ('us', 'late_cycle', :sd, :ed, :dur)
            """), {"sd": sd, "ed": ed, "dur": dur})
        conn.execute(text("""
            INSERT INTO macro_regime_transitions (region, from_regime, to_regime, count, prob)
            VALUES ('us', 'late_cycle', 'recession', 2, 0.66)
        """))
        conn.execute(text("""
            INSERT INTO macro_base_rates
              (region, condition, numerator, denominator, prob, lookback_years)
            VALUES ('us', 'curve_inverted_3m->recession_12m', 8, 10, 0.8, 70.0)
        """))

        # 0b: CAPE (overall) + ERP-by-regime.
        conn.execute(text("""
            INSERT INTO macro_valuation_anchors
              (region, metric, regime, current_value, hist_mean, hist_median,
               hist_p25, hist_p75, percentile_now, lookback_years, sample_n)
            VALUES ('us', 'cape', NULL, 38.0, 17.0, 16.0, 12.0, 22.0, 95.0, 150.0, 1800)
        """))
        conn.execute(text("""
            INSERT INTO macro_valuation_anchors
              (region, metric, regime, current_value, hist_mean, hist_median,
               hist_p25, hist_p75, percentile_now, lookback_years, sample_n)
            VALUES ('us', 'erp', 'late_cycle', 2.5, 3.8, 3.5, 2.0, 5.0, 20.0, 35.0, 120)
        """))

        # 0c: regime-conditional outcomes (12m horizon) — sectors + a factor.
        rows = [
            ("late_cycle", "sector", "Health Care", 12, 0.09, 0.085, 0.12, 9),
            ("late_cycle", "sector", "Consumer Staples", 12, 0.07, 0.065, 0.10, 9),
            ("late_cycle", "sector", "Information Technology", 12, -0.04, -0.05, 0.22, 9),
            ("late_cycle", "sector", "Consumer Discretionary", 12, -0.06, -0.07, 0.24, 9),
            ("late_cycle", "factor", "Mom", 12, 0.03, 0.02, 0.15, 9),
        ]
        for reg, dim, bucket, hz, rmean, rmed, vol, n in rows:
            conn.execute(text("""
                INSERT INTO macro_regime_outcomes
                  (region, regime, dimension, bucket, horizon_months,
                   fwd_return_mean, fwd_return_median, fwd_vol, sample_n)
                VALUES (:r, :reg, :dim, :b, :hz, :rm, :rmed, :vol, :n)
            """), {"r": "us", "reg": reg, "dim": dim, "b": bucket, "hz": hz,
                   "rm": rmean, "rmed": rmed, "vol": vol, "n": n})

        # Forward consensus (macro_outlook) — the thing to form a VARIANT against.
        conn.execute(text("""
            INSERT INTO macro_outlook
              (as_of_date, indicator, horizon, value, central_tendency_low,
               central_tendency_high, source)
            VALUES ('2026-06-01', 'fed_funds_rate', '2026', 3.9, 3.6, 4.1, 'fomc_sep')
        """))
        conn.execute(text("""
            INSERT INTO macro_outlook
              (as_of_date, indicator, horizon, value, central_tendency_low,
               central_tendency_high, source)
            VALUES ('2026-06-01', 'real_gdp_growth', '2026', 1.8, 1.4, 2.2, 'spf')
        """))

        # Geopolitics.
        conn.execute(text("""
            INSERT INTO geopolitics_state (asof_date, stress_score, gpr_index, active_themes)
            VALUES ('2026-06-01', 55, 120.0, '[{"theme": "trade tensions"}]')
        """))
        conn.commit()


_VALID_LLM_RESPONSE = {
    "headline": "Late-cycle and richly priced — the curve is the clock",
    "thesis": (
        "The US backdrop reads late-cycle, a regime that has historically run a "
        "median 273 days. CAPE in the 95th percentile leaves little valuation "
        "cushion."
    ),
    "variant_view": (
        "Against a consensus that prices a soft landing, Dawo weighs the 80% "
        "historical recession base rate given the inverted curve more heavily."
    ),
    "confidence": "med",
    "key_catalysts": ["next CPI print", "Fed June meeting"],
    "key_risks": ["recession base rate elevated", "CAPE in top decile"],
    "favored_exposures": {
        "lean_into": ["Health Care", "Consumer Staples"],
        "avoid": ["Consumer Discretionary", "Information Technology"],
    },
    "positioning_summary": "Up-in-quality, underweight cyclicals.",
}


# ── Context assembly ───────────────────────────────────────────────────


def test_substrate_assembly_pulls_all_layers(db_engine, monkeypatch):
    _patch_db(monkeypatch, db_engine)
    _seed_substrate(db_engine)

    sub = mv._assemble_substrate("us")
    assert sub["regime"] and sub["regime"]["regime"] == "late_cycle"
    assert sub["regime_stats"] and sub["regime_stats"]["n_episodes"] == 3
    assert any("curve_inverted" in b["condition"] for b in sub["base_rates"])
    assert sub["cape"] and sub["cape"]["percentile_now"] == 95.0
    assert sub["erp_regime"] and sub["erp_regime"]["regime"] == "late_cycle"
    assert sub["outcomes"] and len(sub["outcomes"]) == 5
    assert sub["outlook"] and len(sub["outlook"]) == 2
    assert sub["geopolitics"] and sub["geopolitics"]["stress_score"] == 55

    ctx = mv._render_substrate_context(sub)
    # The rendered context surfaces facts from every substrate layer.
    assert "late_cycle" in ctx
    assert "REGIME HISTORY (0a)" in ctx
    assert "CONDITIONAL BASE RATES (0a" in ctx
    assert "CAPE" in ctx and "95%" in ctx
    assert "REGIME OUTCOMES (0c)" in ctx and "Health Care" in ctx
    assert "FORWARD CONSENSUS" in ctx and "fed_funds_rate" in ctx


# ── LLM path: persists variant_view + favored_exposures ────────────────


def test_llm_view_persists_variant_and_exposures(db_engine, monkeypatch):
    _patch_db(monkeypatch, db_engine)
    _seed_substrate(db_engine)
    monkeypatch.setattr(mv, "MACRO_VIEW_ENABLED", True)

    calls = {"n": 0}

    def _fake_call_claude(system, user, schema_hint, model):
        calls["n"] += 1
        # Sanity: the prompt + schema steer toward the variant view.
        assert "variant_view" in schema_hint
        assert "FORWARD CONSENSUS" in user
        return dict(_VALID_LLM_RESPONSE)

    import app.integrations.openai_llm as llm
    monkeypatch.setattr(llm, "_call_claude", _fake_call_claude)
    mv._view_cache.clear()

    res = mv.generate_macro_view(region="us")
    assert res["ok"] is True
    assert res.get("fallback") is not True
    assert calls["n"] == 1
    view = res["view"]
    assert view["variant_view"].startswith("Against a consensus")
    assert view["favored_exposures"]["lean_into"] == ["Health Care", "Consumer Staples"]
    assert view["model_version"] == mv.MACRO_VIEW_MODEL

    # Persisted row carries the signature fields.
    with db_engine.connect() as conn:
        row = conn.execute(text(
            "SELECT regime, variant_view, favored_exposures, model_version "
            "FROM macro_view WHERE region = 'us'"
        )).fetchone()
    assert row is not None
    assert row[0] == "late_cycle"
    assert "consensus" in row[1].lower()
    assert "Health Care" in row[2]


# ── Deterministic fallback fires when the LLM raises ───────────────────


def test_deterministic_fallback_on_llm_error(db_engine, monkeypatch):
    _patch_db(monkeypatch, db_engine)
    _seed_substrate(db_engine)
    monkeypatch.setattr(mv, "MACRO_VIEW_ENABLED", True)

    def _boom(system, user, schema_hint, model):
        raise RuntimeError("anthropic 529 overloaded")

    import app.integrations.openai_llm as llm
    monkeypatch.setattr(llm, "_call_claude", _boom)
    mv._view_cache.clear()

    res = mv.generate_macro_view(region="us")
    assert res["ok"] is True
    assert res["fallback"] is True
    view = res["view"]
    assert view["model_version"] == "deterministic_fallback"
    # The fallback still produces a substrate-grounded view.
    assert "late_cycle" in view["thesis"]
    assert view["variant_view"]  # non-empty
    # favored_exposures grounded in 0c (Health Care ranks top in the seed).
    assert any("Health Care" in s for s in view["favored_exposures"]["lean_into"])

    # And it persisted.
    with db_engine.connect() as conn:
        row = conn.execute(text(
            "SELECT model_version, variant_view FROM macro_view WHERE region = 'us'"
        )).fetchone()
    assert row is not None
    assert row[0] == "deterministic_fallback"


# ── Idempotent per asof_date ───────────────────────────────────────────


def test_idempotent_per_asof_date(db_engine, monkeypatch):
    _patch_db(monkeypatch, db_engine)
    _seed_substrate(db_engine)
    monkeypatch.setattr(mv, "MACRO_VIEW_ENABLED", True)
    import app.integrations.openai_llm as llm
    monkeypatch.setattr(llm, "_call_claude", lambda system, user, schema_hint, model: dict(_VALID_LLM_RESPONSE))

    for _ in range(3):
        mv._view_cache.clear()  # bypass the in-process cache to force a re-author
        res = mv.generate_macro_view(region="us")
        assert res["ok"] is True

    with db_engine.connect() as conn:
        n = conn.execute(text("SELECT COUNT(*) FROM macro_view WHERE region = 'us'")).fetchone()[0]
    assert n == 1  # one row per (region, asof_date), re-run upserts


# ── Flag-off no-ops the paid call (deterministic view, no _call_claude) ─


def test_flag_off_no_paid_call(db_engine, monkeypatch):
    _patch_db(monkeypatch, db_engine)
    _seed_substrate(db_engine)
    monkeypatch.setattr(mv, "MACRO_VIEW_ENABLED", False)

    called = {"n": 0}

    def _should_not_be_called(*a, **k):
        called["n"] += 1
        raise AssertionError("LLM must not be called when the flag is off")

    import app.integrations.openai_llm as llm
    monkeypatch.setattr(llm, "_call_claude", _should_not_be_called)
    mv._view_cache.clear()

    res = mv.generate_macro_view(region="us")
    assert res["ok"] is True
    assert res["fallback"] is True
    assert res["reason"] == "feature_disabled"
    assert called["n"] == 0
    assert res["view"]["model_version"] == "deterministic_fallback"


# ── Read helper returns the latest ─────────────────────────────────────


def test_get_macro_view_returns_latest(db_engine, monkeypatch):
    _patch_db(monkeypatch, db_engine)
    _seed_substrate(db_engine)
    monkeypatch.setattr(mv, "MACRO_VIEW_ENABLED", True)
    import app.integrations.openai_llm as llm
    monkeypatch.setattr(llm, "_call_claude", lambda system, user, schema_hint, model: dict(_VALID_LLM_RESPONSE))
    mv._view_cache.clear()

    assert mv.get_macro_view("us") is None  # nothing persisted yet

    mv.generate_macro_view(region="us")
    got = mv.get_macro_view("us")
    assert got is not None
    assert got["regime"] == "late_cycle"
    assert got["variant_view"]
    assert got["favored_exposures"]["lean_into"] == ["Health Care", "Consumer Staples"]
    assert got["confidence"] == "med"
    assert got["asof_date"]


# ── Empty substrate → still a (degraded) view, never raises ────────────


def test_empty_substrate_degrades_gracefully(db_engine, monkeypatch):
    _patch_db(monkeypatch, db_engine)
    # No seed at all.
    monkeypatch.setattr(mv, "MACRO_VIEW_ENABLED", False)
    mv._view_cache.clear()

    res = mv.generate_macro_view(region="us")
    assert res["ok"] is True  # never raises; deterministic view even with no data
    assert res["view"]["model_version"] == "deterministic_fallback"


# ── Curve-model forward recession probability surfaces in the context ──


def test_curve_forward_recession_line_in_context(db_engine, monkeypatch):
    """When the curve-model forward recession prob is persisted (0a Estrella-
    Mishkin rows), the assembled substrate + rendered context must surface it as a
    clearly-LABELED 12-month-AHEAD percentage, distinct from the nowcast."""
    _patch_db(monkeypatch, db_engine)
    _seed_substrate(db_engine)
    # Seed the curve-model rows the way macro_history persists them.
    with db_engine.connect() as conn:
        conn.execute(text("""
            INSERT INTO macro_base_rates
              (region, condition, numerator, denominator, prob, lookback_years)
            VALUES ('us', 'curve_forward_recession_12m', 18, 150, 0.12, 70.0)
        """))
        conn.execute(text("""
            INSERT INTO macro_base_rates
              (region, condition, numerator, denominator, prob, lookback_years)
            VALUES ('us', 'curve_forward_recession_12m:coef_alpha', 0, 0, -1.2, 70.0)
        """))
        conn.execute(text("""
            INSERT INTO macro_base_rates
              (region, condition, numerator, denominator, prob, lookback_years)
            VALUES ('us', 'curve_forward_recession_12m:coef_beta', 0, 0, -0.85, 70.0)
        """))
        conn.execute(text("""
            INSERT INTO macro_base_rates
              (region, condition, numerator, denominator, prob, lookback_years)
            VALUES ('us', 'curve_forward_recession_12m:in_sample_accuracy', 0, 0, 0.88, 70.0)
        """))
        conn.commit()

    sub = mv._assemble_substrate("us")
    cfr = sub.get("curve_forward_recession")
    assert cfr is not None
    assert cfr["prob"] == pytest.approx(0.12, abs=1e-4)
    assert cfr["beta"] == pytest.approx(-0.85, abs=1e-4)

    ctx = mv._render_substrate_context(sub)
    # The line is present, labeled, and on the 12m-ahead horizon as a percent.
    assert "CURVE-MODEL FORWARD RECESSION PROBABILITY" in ctx
    assert "Estrella-Mishkin" in ctx
    assert "12m-ahead" in ctx
    assert "12%" in ctx  # 0.12 → 12%
    # It is explicitly distinct from the nowcast.
    assert "distinct from the CURRENT nowcast" in ctx


def test_deterministic_view_cites_curve_forward_recession(db_engine, monkeypatch):
    """The deterministic fallback variant_view cites the REAL curve-model forward
    recession probability (not an invented figure) when it is in the substrate."""
    _patch_db(monkeypatch, db_engine)
    _seed_benign_nowcast(db_engine)  # recession_prob = 0.44 (nowcast, percent scale)
    with db_engine.connect() as conn:
        conn.execute(text("""
            INSERT INTO macro_base_rates
              (region, condition, numerator, denominator, prob, lookback_years)
            VALUES ('us', 'curve_forward_recession_12m', 18, 150, 0.12, 70.0)
        """))
        conn.commit()
    monkeypatch.setattr(mv, "MACRO_VIEW_ENABLED", False)
    mv._view_cache.clear()

    res = mv.generate_macro_view(region="us")
    view = res["view"]
    assert view["model_version"] == "deterministic_fallback"
    # Cites the fitted forward number (12%) + names the model, not an invented one.
    assert "12%" in view["variant_view"]
    assert "Estrella-Mishkin" in view["variant_view"]
    # And still contrasts it with the benign current nowcast.
    assert "nowcast" in view["variant_view"].lower()
    # No 100× misread anywhere.
    import json as _json
    assert "44%" not in _json.dumps(view)


# ── Regression: recession-prob NOWCAST scale (percent) vs base rates (fraction) ─


def _seed_benign_nowcast(db_engine):
    """Seed the REAL prod shape: ``recession_prob`` is the NY Fed smoothed
    nowcast stored RAW on a 0–100 PERCENT scale, so ``0.44`` means 0.44% (a
    benign deep-expansion nowcast) — sitting next to base rates that are stored
    as FRACTIONS (0.53 = 53%). The bug was the context/fallback reading 0.44 as
    44%, a 100× error that inverts the story."""
    with db_engine.connect() as conn:
        # Live regime: recession_prob = 0.44 (PERCENT scale → 0.44%, benign).
        conn.execute(text("""
            INSERT INTO macro_regime
              (asof_date, regime, recession_prob, expansion_score, rate_trend, active_signals)
            VALUES ('2026-06-01', 'expansion', 0.44, 0.8, 'flat',
                    '["curve_inverted"]')
        """))
        # Base rate as a FRACTION (0.53 = 53% 12-month-ahead conditional).
        conn.execute(text("""
            INSERT INTO macro_base_rates
              (region, condition, numerator, denominator, prob, lookback_years)
            VALUES ('us', 'curve_inverted_3m->recession_12m', 9, 17, 0.53, 70.0)
        """))
        # An ERP anchor so the variant_view has a second grounded bit.
        conn.execute(text("""
            INSERT INTO macro_valuation_anchors
              (region, metric, regime, current_value, hist_mean, hist_median,
               hist_p25, hist_p75, percentile_now, lookback_years, sample_n)
            VALUES ('us', 'erp', 'expansion', 2.5, 3.8, 3.5, 2.0, 5.0, 20.0, 35.0, 120)
        """))
        conn.commit()


def test_nowcast_scale_context_renders_subone_percent(db_engine, monkeypatch):
    """The assembled context must present the 0.44 NOWCAST as a sub-1% value
    ('0.4%'), NOT as '44' or '44%'. This is the primary scale-misread fix."""
    _patch_db(monkeypatch, db_engine)
    _seed_benign_nowcast(db_engine)

    sub = mv._assemble_substrate("us")
    # The raw classifier value is untouched (0.44, percent scale).
    assert sub["regime"]["recession_prob"] == 0.44

    ctx = mv._render_substrate_context(sub)
    # The nowcast is shown as a sub-1% percent AND the matching fraction.
    assert "0.4%" in ctx
    assert "[P=0.004]" in ctx
    # And it is explicitly labelled a nowcast, distinct from base rates.
    assert "nowcast" in ctx.lower()
    # The 100× misread must NOT appear: no bare "44%" and no "recession-prob 0.44".
    assert "44%" not in ctx
    assert "recession-prob 0.44" not in ctx
    # The base rate is on a DIFFERENT (fraction→percent) scale: 0.53 → 53%.
    assert "53%" in ctx


def test_nowcast_scale_fallback_renders_subone_percent(db_engine, monkeypatch):
    """The deterministic fallback must render the 0.44 nowcast as '0.4%'
    (sub-1%), NEVER '44%'."""
    _patch_db(monkeypatch, db_engine)
    _seed_benign_nowcast(db_engine)
    monkeypatch.setattr(mv, "MACRO_VIEW_ENABLED", False)
    mv._view_cache.clear()

    res = mv.generate_macro_view(region="us")
    assert res["ok"] is True
    view = res["view"]
    assert view["model_version"] == "deterministic_fallback"

    # The thesis renders the nowcast as a sub-1% value, not 44%.
    assert "0.4%" in view["thesis"]
    assert "44%" not in view["thesis"]
    # The whole serialized view must not have a 44% anywhere (no 100× error).
    import json as _json
    blob = _json.dumps(view)
    assert "44%" not in blob
    # benign nowcast (0.44%) is below the 30% threshold → NOT flagged as elevated.
    assert not any("elevated" in r.lower() for r in view["key_risks"])
    # The variant_view contrasts the benign nowcast vs the 12m-ahead base rate.
    assert "53%" in view["variant_view"]
    assert "nowcast" in view["variant_view"].lower()
    # And it does NOT invent a numeric consensus recession probability.
    assert "0.15" not in view["variant_view"]


# ── Composite froth/bubble line surfaces in the rendered context ───────


def test_macro_view_context_includes_froth_line(db_engine, monkeypatch):
    """The substrate read pulls the latest macro_froth row, and the renderer emits
    a labeled 'Froth/bubble score: NN/100 (band)' line the prompt can cite."""
    _patch_db(monkeypatch, db_engine)
    _seed_substrate(db_engine)

    # Seed a froth row (extreme) with a couple of drivers + a deferred dim.
    drivers = [
        {"dimension": "valuation", "score": 97.0, "eff_weight": 0.46,
         "contribution": 44.6, "detail": "CAPE 99th pctile + ERP 95th pctile(inv)"},
        {"dimension": "complacency", "score": 88.0, "eff_weight": 0.39,
         "contribution": 34.6,
         "detail": "VIX 12th pctile (compressed→frothy) + HY_OAS 4th pctile (compressed→frothy)"},
    ]
    components = {
        "valuation": {"available": True, "deferred": False, "score": 97.0},
        "complacency": {"available": True, "deferred": False, "score": 88.0},
        "issuance": {"available": False, "deferred": True, "weight": 0.08},
    }
    import json as _json
    with db_engine.connect() as conn:
        conn.execute(text("""
            INSERT INTO macro_froth (region, asof_date, froth_score, band, drivers, components)
            VALUES ('us', '2026-06-01', 82.0, 'extreme', :d, :c)
        """), {"d": _json.dumps(drivers), "c": _json.dumps(components)})
        conn.commit()

    sub = mv._assemble_substrate("us")
    assert sub["froth"] and sub["froth"]["froth_score"] == 82.0

    ctx = mv._render_substrate_context(sub)
    # The labeled froth line is present with the score + band.
    assert "Froth/bubble score: 82/100 (extreme)" in ctx
    # It names the firing drivers.
    assert "CAPE 99th pctile" in ctx
    # It flags the inversion handling so the LLM reads low VIX/spread correctly.
    assert "inverted" in ctx.lower()
    # It reports the deferred dimension (honest coverage), not a stubbed 50.
    assert "deferred: issuance" in ctx


# ── Regime-conditional tail / crash-risk line surfaces in the context ──


def test_macro_view_context_includes_tail_risk_line(db_engine, monkeypatch):
    """The substrate read pulls the live regime's tail row + the all-history
    worst-case row, and the renderer emits a labeled crash-risk line — the
    regime-conditional left tail (5th pctile + expected shortfall) AND the
    all-history depression-scale max drawdown — the prompt can cite in the risk read."""
    _patch_db(monkeypatch, db_engine)
    _seed_substrate(db_engine)  # live regime = late_cycle

    with db_engine.connect() as conn:
        # This-regime tail row (cape_bucket='all') — moderate left tail.
        conn.execute(text("""
            INSERT INTO macro_tail_risk
              (region, regime, cape_bucket, horizon_months,
               p05_return, p01_return, max_drawdown, expected_shortfall,
               sample_n, lookback_years)
            VALUES ('us', 'late_cycle', 'all', 12,
                    -0.14, -0.22, -0.31, -0.22, 120, 60.0)
        """))
        # All-history depression-scale worst case.
        conn.execute(text("""
            INSERT INTO macro_tail_risk
              (region, regime, cape_bucket, horizon_months,
               p05_return, p01_return, max_drawdown, expected_shortfall,
               sample_n, lookback_years)
            VALUES ('us', 'all_history', 'all', 12,
                    -0.30, -0.48, -0.84, -0.40, 1180, 99.0)
        """))
        conn.commit()

    sub = mv._assemble_substrate("us")
    assert sub["tail_risk"] and sub["tail_risk"]["p05_return"] == pytest.approx(-0.14)
    assert sub["tail_risk_all_history"] and \
        sub["tail_risk_all_history"]["max_drawdown"] == pytest.approx(-0.84)

    ctx = mv._render_substrate_context(sub)
    # The labeled tail section is present.
    assert "TAIL / CRASH RISK" in ctx
    # The regime-conditional left tail renders as a percent (−14% / −22% ES).
    assert "late_cycle" in ctx
    assert "-14.0%" in ctx  # p05 of this regime
    assert "expected shortfall -22.0%" in ctx
    # The all-history depression-scale max drawdown is surfaced + labeled.
    assert "-84.0%" in ctx
    assert "1929" in ctx
    # Framed as a historical READ, not a crash call.
    assert "not a forecast" in ctx.lower() or "never as a crash call" in ctx.lower()

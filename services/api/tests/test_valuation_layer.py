"""L2 — one entry point for every price, and what it refuses to price.

The two things that can go silently wrong here are an anchor mismatch (driver
percentages measured against one DCF, applied to another) and a manufactured
spread (three identical numbers presented as a scenario analysis). Both look
like working output until you compare the figures, so they are tested rather
than inspected.
"""
from __future__ import annotations

import pytest

from app.engines import valuation_layer as VL


# NVDA's live row, 2026-08-30 — the case that motivates the anchor rule: the
# two candidate DCFs differ by 1.8x.
# The model supplies names and directions; NO magnitudes appear here, which is
# the layer contract. The stored `narrative_sensitivity_priced` spans are
# deliberately absent — L2 re-measures them.
CHECKLIST = {
    "narrative_sensitivity": [
        {"name": "datacenter growth FY27", "direction": "up", "maps_to": "base_growth",
         "probability_band": "high"},
        {"name": "cost of capital", "direction": "down", "maps_to": "wacc",
         "probability_band": "medium"},
    ],
    "valuation_by_method": {
        "methods": [{"family": "dcf", "label": "Discounted cash flow",
                     "by_scenario": {"base": 188.04}}],
        "comparison": {"consensus_pt": {"mean": 345.21}},
        "methods_vs_price": {"reading": "below"},
        "disagreement": {"spread_pct": 0.4},
    },
}
SNAP = {"price": 217.55}


@pytest.fixture
def wired(monkeypatch):
    """A conn that answers the one query, with the deterministic baseline stubbed."""
    class _Row(tuple):
        pass

    class _Conn:
        def execute(self, *a, **k):
            class _R:
                def fetchone(self_inner):
                    return (CHECKLIST, SNAP, "2026-08-30 12:00:00", "lead_analyst:v1")
            return _R()

    # Baseline AND spans from one measurement — the shape the tornado returns.
    monkeypatch.setattr(VL, "deterministic_sensitivity",
                        lambda s, c, **k: {
                            "price": 338.87,
                            "basis": "history + computed WACC",
                            "rows": [
                                {"assumption": "base_growth", "delta_up_pct": 12.0,
                                 "delta_down_pct": -9.0, "span_pct": 21.0,
                                 "price_up": 379.5, "price_down": 308.4, "shock_pct": "10%"},
                                {"assumption": "wacc", "delta_up_pct": -18.0,
                                 "delta_down_pct": 22.0, "span_pct": 40.0,
                                 "price_up": 277.9, "price_down": 413.4, "shock_pct": "10%"},
                            ]})
    return _Conn()


def test_cases_anchor_on_the_deterministic_dcf_not_the_published_one(wired):
    # The spans are measured against the deterministic baseline. Anchor them on
    # the agent-parameterised DCF and every case price is wrong by the ratio
    # between the two — 1.8x on this row.
    out = VL.price_symbol("NVDA", conn=wired)
    assert out["ok"] is True
    assert out["cases"]["base_price"] == 338.87
    assert out["anchor"]["cases_anchored_on"] == 338.87
    assert out["anchor"]["published_dcf_base"] == 188.04


def test_the_gap_between_the_two_dcfs_is_STATED(wired):
    # Publishing $338 bull cases beside a $188 DCF without reconciling them
    # reads as a typo. The gap is named and explained.
    out = VL.price_symbol("NVDA", conn=wired)
    a = out["anchor"]
    assert a["anchor_vs_published_dcf_pct"] == pytest.approx(80.2, abs=0.2)
    assert "authored assumptions" in a["why_they_differ"]


def test_cases_are_ordered_and_actually_spread(wired):
    out = VL.price_symbol("NVDA", conn=wired)
    prices = {s["kind"]: s["price"] for s in out["cases"]["scenarios"]}
    assert prices["bear"] < prices["base"] < prices["bull"]
    # bull = 338.87 x 1.12 (the measured up-leg for base_growth);
    # bear = 338.87 x 0.82 (the measured adverse leg for wacc).
    assert prices["bull"] == pytest.approx(379.53, abs=0.05)
    assert prices["bear"] == pytest.approx(277.87, abs=0.05)


def test_every_case_carries_its_distance_from_the_PRICE(wired):
    # Each surface was computing this itself, and differently.
    out = VL.price_symbol("NVDA", conn=wired)
    bull = [s for s in out["cases"]["scenarios"] if s["kind"] == "bull"][0]
    assert bull["vs_spot_pct"] == pytest.approx(74.5, abs=0.2)


def test_no_baseline_means_NO_cases_rather_than_cases_off_spot(monkeypatch, wired):
    # Falling back to spot would silently convert "what it is worth if these
    # drivers land" into "where the price goes".
    monkeypatch.setattr(VL, "deterministic_sensitivity",
                        lambda s, c, **k: {"unavailable": True, "reason": "no_dcf_inputs",
                                           "detail": "No historical data for TSM"})
    out = VL.price_symbol("NVDA", conn=wired)
    assert out["cases"] is None
    assert out["cases_unavailable_reason"] == "no_dcf_inputs"
    assert out["ok"] is True          # the methods still publish


def test_unpriced_drivers_refuse_rather_than_returning_one_number_three_times(monkeypatch, wired):
    # TSM's live shape: eight named drivers, no tornado behind any of them.
    ck = dict(CHECKLIST)
    # A driver whose `maps_to` is not a model input: named, real, and
    # unmeasurable. It must not acquire a magnitude on the way through.
    ck["narrative_sensitivity"] = [
        {"name": "n-2 node pricing", "direction": "up", "maps_to": "customer_mix"},
    ]

    class _Conn:
        def execute(self, *a, **k):
            class _R:
                def fetchone(self_inner):
                    return (ck, SNAP, "2026-08-30 12:00:00", "lead_analyst:v1")
            return _R()

    out = VL.price_symbol("TSM", conn=_Conn())
    assert out["cases"] is None
    assert out["cases_unavailable_reason"] == "no_priced_drivers"


def test_the_engine_prices_whatever_driver_vector_it_is_HANDED(wired):
    # The L4 hand-off. L2 must not depend on the stored row for its drivers,
    # or step 3 has nowhere to plug in.
    handed = [{"name": "handed", "direction": "up", "maps_to": "base_growth",
               "probability_band": "high"}]
    out = VL.price_symbol("NVDA", conn=wired, drivers=handed)
    bull = [s for s in out["cases"]["scenarios"] if s["kind"] == "bull"][0]
    assert bull["drivers"][0]["name"] == "handed"
    # Sized by the ENGINE's span for base_growth (+12%), not by anything the
    # caller handed in — the caller supplied no magnitude and cannot.
    assert bull["price"] == pytest.approx(379.53, abs=0.05)


def test_a_missing_row_is_a_reason_not_an_exception(monkeypatch):
    class _Conn:
        def execute(self, *a, **k):
            class _R:
                def fetchone(self_inner):
                    return None
            return _R()

    out = VL.price_symbol("NOPE", conn=_Conn())
    assert out["ok"] is False and out["reason"] == "no_research_row"


def test_methods_street_and_spread_all_come_from_the_ONE_call(wired):
    # The point of the entry point: a surface should never need a second query
    # to draw section 4.
    out = VL.price_symbol("NVDA", conn=wired)
    assert out["methods"][0]["family"] == "dcf"
    assert out["comparison"]["consensus_pt"]["mean"] == 345.21
    assert out["methods_vs_price"]["reading"] == "below"
    assert out["disagreement"]["spread_pct"] == 0.4


def test_magnitudes_are_RE_MEASURED_not_read_off_the_stored_row(monkeypatch, wired):
    """The defect this module was rebuilt to remove.

    The stored spans were measured against a baseline that no longer exists —
    recomputing today moved GOOGL's from 526 to 309 and AMZN's from 251 to 159.
    A stored span of +99% must therefore not survive into a case price; the
    engine's current +12% must.
    """
    ck = dict(CHECKLIST)
    ck["narrative_sensitivity_priced"] = [
        {"name": "datacenter growth FY27", "direction": "up", "maps_to": "base_growth",
         "probability_band": "high", "impact": {"move_pct": 99.0}},
    ]

    class _Conn:
        def execute(self, *a, **k):
            class _R:
                def fetchone(self_inner):
                    return (ck, SNAP, "2026-08-30 12:00:00", "lead_analyst:v1")
            return _R()

    out = VL.price_symbol("NVDA", conn=_Conn())
    bull = [s for s in out["cases"]["scenarios"] if s["kind"] == "bull"][0]
    assert bull["price"] == pytest.approx(379.53, abs=0.05)   # 338.87 x 1.12
    assert bull["price"] != pytest.approx(674.35, abs=1.0)    # x 1.99


def test_a_suppressed_tornado_produces_no_cases(monkeypatch, wired):
    """When the run zeroed the DCF's weight, sensitivity through it is not
    publishable — the suppression rule is honoured rather than bypassed."""
    monkeypatch.setattr(VL, "deterministic_sensitivity",
                        lambda s, c, **k: {"unavailable": True,
                                           "reason": "dcf_not_trusted_for_this_symbol",
                                           "detail": "Tornado suppressed: DCF is zeroed"})
    out = VL.price_symbol("NVDA", conn=wired)
    assert out["cases"] is None
    assert out["cases_unavailable_reason"] == "dcf_not_trusted_for_this_symbol"


def test_reprice_reports_assumptions_after_model_rails(monkeypatch):
    """A user-entered assumption above the model rail must not echo back as if
    there were no rail. The UI needs the effective value to explain why a
    handle stops moving."""
    seen = {}

    class _Conn:
        pass

    monkeypatch.setattr(VL, "price_symbol",
                        lambda *a, **k: {
                            "ok": True,
                            "spot": 100.0,
                            "baseline": {"price": 100.0},
                            "sensitivity_rows": [],
                        })
    monkeypatch.setattr("app.engines.forward_model._extract_historical",
                        lambda *a, **k: {
                            "rev_cagr_5y": 0.20,
                            "ebitda_margin_latest": 0.50,
                            "ebitda_margin_avg": 0.45,
                        })
    monkeypatch.setattr("app.engines.forward_model._compute_wacc",
                        lambda *a, **k: {"wacc": 0.10})
    monkeypatch.setattr("app.engines.analyst_tools._fetch_market_cap",
                        lambda *a, **k: 1_000_000_000)

    def _project(hist, scenario, consensus, wacc, assumptions=None, **kwargs):
        seen["hist"] = hist
        seen["assumptions"] = assumptions
        seen["wacc"] = wacc
        return {"implied_price": 90.0}

    monkeypatch.setattr("app.engines.forward_model._project_scenario", _project)

    out = VL.reprice_with("NVDA", {"base_growth": 0.45, "margin_y5": 0.75}, conn=_Conn())

    assert out["ok"] is True
    assert out["applied"]["base_growth"] == pytest.approx(0.40)
    assert out["applied"]["margin_y5"] == pytest.approx(0.60)
    assert out["clamped"]["base_growth"]["requested"] == pytest.approx(0.45)
    assert out["clamped"]["margin_y5"]["requested"] == pytest.approx(0.75)
    assert seen["assumptions"] is None
    assert seen["hist"]["rev_cagr_5y"] == pytest.approx(0.45)
    assert seen["hist"]["ebitda_margin_latest"] == pytest.approx(0.75)


def test_the_runs_own_DCF_suppression_reaches_the_tornado(monkeypatch):
    """The tornado refuses to measure sensitivity through a DCF the run zeroed
    or flagged. That refusal only happens if the flags are FORWARDED — drop
    them and L2 silently publishes cases through a model the run distrusts.
    """
    seen = {}

    def _cap(sym, conn, **kw):
        seen.update(kw)
        return None

    ck = dict(CHECKLIST)
    ck["modeling_frame"] = {
        "valuation_method_weights": {"dcf": 0.0},
        "method_limits": [{"method": "dcf", "why": "sparse history"}],
    }

    class _Conn:
        def execute(self, *a, **k):
            class _R:
                def fetchone(self_inner):
                    return (ck, SNAP, "2026-08-30 12:00:00", "lead_analyst:v1")
            return _R()

    monkeypatch.setattr(VL, "deterministic_sensitivity", _cap)
    VL.price_symbol("NVDA", conn=_Conn())
    assert seen.get("method_weights") == {"dcf": 0.0}
    assert seen.get("method_limits") == [{"method": "dcf", "why": "sparse history"}]


def test_the_span_table_is_published_beside_the_cases_not_inside_them(wired):
    """`sensitivity_rows` is what makes a case auditable — "$339 + 12% because a
    10% shock to growth moves the DCF that far". Nesting it inside `baseline`
    buried it under a key that reads like a single number."""
    out = VL.price_symbol("NVDA", conn=wired)
    assert "rows" not in out["baseline"]
    assert [r["assumption"] for r in out["sensitivity_rows"]] == ["base_growth", "wacc"]


def test_the_tornado_key_is_the_one_the_handler_ACTUALLY_returns(monkeypatch):
    """Regression: the reader guessed at `sensitivities` / `ranked` / `rows`.

    The handler returns `sensitivities_ranked`, so every symbol in production
    came back `no_deterministic_baseline` — indistinguishable from the module's
    principled refusal, and wrong. Pin the real shape.
    """
    real = {
        "baseline_price": 338.87,
        "shock_pct": 0.1,
        "sensitivities_ranked": [
            {"assumption": "base_growth", "delta_up_pct": 12.0, "delta_down_pct": -9.0,
             "span_pct": 21.0, "price_up": 379.5, "price_down": 308.4, "shock_pct": "10%"},
        ],
        "confidence_band_pct": 12.0,
        "interpretation": "growth dominates",
        "top_sensitivity": "base_growth",
    }
    monkeypatch.setattr("app.engines.analyst_tools._handle_run_tornado_analysis",
                        lambda p, **kw: real)
    out = VL.deterministic_sensitivity("NVDA", None)
    assert out is not None, "the handler's real payload must not read as a refusal"
    assert out["price"] == 338.87
    assert out["rows"][0]["assumption"] == "base_growth"


def test_the_three_live_refusals_are_told_APART(monkeypatch):
    """AVGO, TSM and MSFT all decline to produce cases, for three different
    reasons: the run zeroed the DCF, the ADR has no history, and the run named
    no drivers. One shared label would present them as the same gap."""
    seen = []

    class _Conn:
        def __init__(self, ck):
            self.ck = ck

        def execute(self, *a, **k):
            class _R:
                def fetchone(inner):
                    return (self.ck, SNAP, "2026-08-30", "lead_analyst:v1")
            return _R()

    # AVGO — the run zeroed the DCF.
    monkeypatch.setattr(VL, "deterministic_sensitivity",
                        lambda s, c, **k: {"unavailable": True,
                                           "reason": "dcf_not_trusted_for_this_symbol",
                                           "detail": "Tornado suppressed"})
    seen.append(VL.price_symbol("AVGO", conn=_Conn(CHECKLIST))["cases_unavailable_reason"])

    # TSM — no history to build a DCF from.
    monkeypatch.setattr(VL, "deterministic_sensitivity",
                        lambda s, c, **k: {"unavailable": True, "reason": "no_dcf_inputs",
                                           "detail": "No historical data for TSM"})
    seen.append(VL.price_symbol("TSM", conn=_Conn(CHECKLIST))["cases_unavailable_reason"])

    # MSFT — a fine DCF, but the run named no drivers to compose.
    monkeypatch.setattr(VL, "deterministic_sensitivity",
                        lambda s, c, **k: {"price": 341.0, "basis": "b", "rows": [
                            {"assumption": "base_growth", "delta_up_pct": 5.0,
                             "delta_down_pct": -5.0, "span_pct": 10.0}]})
    ck = dict(CHECKLIST); ck["narrative_sensitivity"] = []
    seen.append(VL.price_symbol("MSFT", conn=_Conn(ck))["cases_unavailable_reason"])

    assert len(set(seen)) == 3, f"refusals collapsed into {set(seen)}"


def test_L4s_drivers_are_preferred_over_the_stored_row(monkeypatch, wired):
    """Step 3's payoff. The stored row's drivers arrived without the digit
    guard and may carry authored magnitudes; L4's arrived under it. When both
    exist the guarded ones must win, and the payload must say which was used —
    otherwise the layer contract holds in one place and not the other."""
    monkeypatch.setattr(VL, "_case_drivers",
                        lambda s, r, c: [{"name": "from L4", "direction": "up",
                                          "maps_to": "base_growth",
                                          "probability_band": "high"}])
    out = VL.price_symbol("NVDA", conn=wired)
    assert out["drivers_source"] == "case_layer"
    bull = [s for s in out["cases"]["scenarios"] if s["kind"] == "bull"][0]
    assert bull["drivers"][0]["name"] == "from L4"


def test_no_case_for_this_card_falls_back_rather_than_failing(monkeypatch, wired):
    monkeypatch.setattr(VL, "_case_drivers", lambda s, r, c: None)
    out = VL.price_symbol("NVDA", conn=wired)
    assert out["drivers_source"] == "lead_analyst_row"
    assert out["cases"] is not None


def test_pricing_a_symbol_never_triggers_an_LLM_call(monkeypatch, wired):
    """`_case_drivers` reads the cache only. If it ever generates, every
    valuation request becomes a paid call."""
    import app.engines.expectations.case_layer as CL
    seen = {}
    monkeypatch.setattr(CL, "case_for_symbol",
                        lambda s, region="us", conn=None, **kw: seen.update(kw) or {"ok": False})
    VL.price_symbol("NVDA", conn=wired)
    assert seen.get("allow_generate") in (None, False)


def test_use_case_layer_False_skips_the_L4_read_entirely(monkeypatch, wired):
    """The other half of the cycle break. With the flag off, L2 must not touch
    L4 at all — not call it and discard the answer, which still recurses."""
    def _boom(*a, **k):
        raise AssertionError("L4 must not be consulted when the cycle is broken")

    monkeypatch.setattr(VL, "_case_drivers", _boom)
    out = VL.price_symbol("NVDA", conn=wired, use_case_layer=False)
    assert out["ok"] is True
    assert out["drivers_source"] == "lead_analyst_row"


# ---------------------------------------------------------------------------
# The user's own assumptions
# ---------------------------------------------------------------------------

@pytest.fixture
def repriceable(monkeypatch, wired):
    """A symbol whose model responds to assumptions, with the engine's spans
    held fixed."""
    monkeypatch.setattr(VL, "price_symbol",
                        lambda s, region="us", conn=None, **k: {
                            "ok": True, "spot": 217.55,
                            "baseline": {"price": 338.87},
                            "sensitivity_rows": [
                                {"assumption": "base_growth", "delta_up_pct": 12.0,
                                 "delta_down_pct": -9.0, "span_pct": 21.0},
                                {"assumption": "wacc", "delta_up_pct": -18.0,
                                 "delta_down_pct": 22.0, "span_pct": 40.0},
                            ]})
    monkeypatch.setattr("app.engines.forward_model._extract_historical",
                        lambda s, c=None: {"rev_cagr_5y": 0.683, "years_available": 5,
                                           "ebitda_margin_latest": 0.617,
                                           "ebitda_margin_avg": 0.541})
    monkeypatch.setattr("app.engines.analyst_tools._fetch_market_cap", lambda s, c: 4.4e12)
    monkeypatch.setattr("app.engines.forward_model._compute_wacc",
                        lambda s, c, m, **k: {"wacc": 0.093})
    # Price responds to the growth assumption, so a moved handle can be seen.
    monkeypatch.setattr("app.engines.forward_model._project_scenario",
                        lambda h, sc, ca, wacc=None, **k: {
                            "implied_price": 200.0 + 400.0 * float(h.get("rev_cagr_5y") or 0)})
    monkeypatch.setattr("app.engines.expectations.case_layer.case_for_symbol",
                        lambda s, region="us", conn=None, **k: {
                            "ok": True, "drivers": [
                                {"name": "datacenter growth", "direction": "up",
                                 "maps_to": "base_growth", "probability_band": "high"}]})
    return wired


def test_the_users_assumption_moves_the_anchor(repriceable):
    # The moment the analysis becomes theirs.
    out = VL.reprice_with("NVDA", {"base_growth": 0.30}, conn=repriceable)
    assert out["ok"] is True
    assert out["user_anchor"] == pytest.approx(320.0, abs=0.01)   # 200 + 400*0.30
    assert out["applied"] == {"base_growth": 0.30}


def test_BOTH_anchors_are_returned_always(repriceable):
    """A surface must be able to show ours beside theirs.

    Returning only the user's number would let the page silently replace our
    read with theirs, and the disagreement is the informative part.
    """
    out = VL.reprice_with("NVDA", {"base_growth": 0.30}, conn=repriceable)
    assert out["our_anchor"] == 338.87
    assert out["delta_vs_ours_pct"] == pytest.approx(-5.6, abs=0.2)


def test_the_measured_SPANS_stay_ours(repriceable):
    """A user may move an assumption. They may not move how sensitive the model
    is to it — that is measurement, and a handle that changed it would let them
    author a magnitude by the back door."""
    out = VL.reprice_with("NVDA", {"base_growth": 0.30}, conn=repriceable)
    bull = [s for s in out["cases"]["scenarios"] if s["kind"] == "bull"][0]
    # Anchor 320 x the engine's own +12% span for base_growth.
    assert bull["price"] == pytest.approx(358.4, abs=0.1)


def test_only_the_three_real_inputs_are_accepted(repriceable):
    # An arbitrary key must not reach the projection.
    out = VL.reprice_with("NVDA", {"terminal_growth": 0.9, "vibes": 1.0},
                          conn=repriceable)
    assert out["ok"] is False and out["reason"] == "no_overrides"


def test_assumptions_that_break_the_model_are_REFUSED_not_rendered(monkeypatch, repriceable):
    # A negative or zero fair value is not a bear case, it is a broken model,
    # and showing it as a price would be worse than showing nothing.
    monkeypatch.setattr("app.engines.forward_model._project_scenario",
                        lambda h, sc, ca, wacc=None, **k: {"implied_price": -12.0})
    out = VL.reprice_with("NVDA", {"base_growth": -0.9}, conn=repriceable)
    assert out["ok"] is False
    assert out["reason"] == "user_assumptions_break_the_model"


def test_the_result_is_marked_CONDITIONAL_not_a_target(repriceable):
    out = VL.reprice_with("NVDA", {"base_growth": 0.30}, conn=repriceable)
    assert out["is_conditional_not_a_target"] is True


def test_a_clamped_assumption_is_REPORTED_not_silently_swallowed(repriceable):
    """The model caps growth at 40% for the base projection.

    Measured on production: at 45%, 50%, 60% and 80% the anchor returned the
    identical $338.87. The handle was completely inert above the cap, with
    nothing on screen to say why — a control that lies about being connected to
    something. The clamp is now part of the payload so the surface can say what
    happened.
    """
    out = VL.reprice_with("NVDA", {"base_growth": 0.80}, conn=repriceable)
    assert out["ok"] is True
    assert out["clamped"]["base_growth"]["requested"] == 0.80
    assert out["clamped"]["base_growth"]["applied"] == 0.40
    assert out["clamped"]["base_growth"]["limit"] == 0.40


def test_an_assumption_inside_the_range_reports_no_clamp(repriceable):
    out = VL.reprice_with("NVDA", {"base_growth": 0.30}, conn=repriceable)
    assert out["clamped"] is None

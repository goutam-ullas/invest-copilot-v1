"""L4 — the only LLM surface on the read path, and what it is not allowed to do.

The layer contract is that the model supplies mechanism, direction and prose
and the engine supplies every number. Two failures would breach it silently: a
figure the model authored surviving into published prose, and a magnitude the
model attached to a driver being composed downstream as if it had been
measured. Both are tested; neither is visible by reading the output.
"""
from __future__ import annotations

import json

import pytest

from app.engines.expectations import case_layer as CL


PACK = {"required_5y_cagr": "22.1%", "margin_now": "61.7%", "spot": 217.55}
CLAIMS = [{"claim_id": "abc12345", "text": "datacenter revenue grew"}]


def _reply(monkeypatch, payload):
    monkeypatch.setattr(CL, "CASE_LAYER_ENABLED", True)
    monkeypatch.setattr("app.integrations.openai_llm._call_claude",
                        lambda *a, **k: payload)


GOOD = {
    "story": "The argument is whether custom silicon erodes the merchant GPU position.",
    "bear_mechanism": "Hyperscalers move inference to in-house parts as volumes concentrate.",
    "base_mechanism": "Training demand holds while inference splits across vendors.",
    "bull_mechanism": "Networking and systems attach keeps the platform sticky.",
    "street_where_we_differ": "Consensus treats the capex cycle as open-ended.",
    "street_driving_assumption": "the duration of hyperscaler capex",
    "drivers": [
        {"name": "datacenter growth", "direction": "up", "maps_to": "base_growth",
         "mechanism": "capacity additions land", "probability_band": "high"},
        {"name": "in-house silicon", "direction": "down", "maps_to": "base_growth",
         "mechanism": "volume shifts to custom parts", "probability_band": "medium"},
    ],
}


def test_a_clean_case_publishes_every_field(monkeypatch):
    _reply(monkeypatch, GOOD)
    out = CL.generate(PACK, CLAIMS)
    assert out["ok"] is True
    assert out["story"].startswith("The argument")
    assert out["n_priceable_drivers"] == 2


def test_an_INVENTED_figure_is_dropped(monkeypatch):
    # The guard measured a 25% invention rate when first run. A figure that is
    # not in the pack and not in a cited claim is the model authoring one.
    bad = dict(GOOD, bear_mechanism="Revenue falls to 140 billion as volumes move.")
    _reply(monkeypatch, bad)
    out = CL.generate(PACK, CLAIMS)
    assert "bear_mechanism" not in out
    assert "bear_mechanism" in out["dropped_fields"]


def test_one_bad_field_does_not_discard_the_GOOD_ones(monkeypatch):
    # Dropping the whole call for one invented figure throws away work that
    # passed, and makes the layer look far less reliable than it is.
    bad = dict(GOOD, bear_mechanism="Revenue falls to 140 billion.")
    _reply(monkeypatch, bad)
    out = CL.generate(PACK, CLAIMS)
    assert out["ok"] is True
    assert out["story"] and out["bull_mechanism"] and out["street_driving_assumption"]


def test_a_figure_the_ENGINE_published_may_be_restated(monkeypatch):
    # The rule stops the model AUTHORING a number, not referring to ours.
    ok = dict(GOOD, story="The price requires 22.1% a year, which is the argument.")
    _reply(monkeypatch, ok)
    out = CL.generate(PACK, CLAIMS)
    assert "22.1" in out["story"]


def test_a_driver_MAGNITUDE_is_stripped_not_carried(monkeypatch):
    """The failure that would be invisible downstream.

    The composer sizes a driver from `impact.move_pct`. A magnitude the model
    attached, surviving this layer, would be composed into a case price exactly
    as if the tornado had measured it — an authored number wearing an engine's
    clothes.
    """
    bad = dict(GOOD)
    bad["drivers"] = [{"name": "datacenter growth", "direction": "up",
                       "maps_to": "base_growth", "impact": {"move_pct": 40.0}}]
    _reply(monkeypatch, bad)
    out = CL.generate(PACK, CLAIMS)
    d = out["drivers"][0]
    assert "impact" not in d and "move_pct" not in d
    assert d["authored_magnitude_discarded"] is True


def test_a_driver_that_maps_to_nothing_is_KEPT_and_marked(monkeypatch):
    # Real business drivers exist that no model input represents. Dropping them
    # hides them; guessing an input attributes them to one nobody chose.
    bad = dict(GOOD)
    bad["drivers"] = [{"name": "n-2 node pricing", "direction": "up",
                       "maps_to": "customer_mix"}]
    _reply(monkeypatch, bad)
    out = CL.generate(PACK, CLAIMS)
    d = out["drivers"][0]
    assert d["name"] == "n-2 node pricing"
    assert d["maps_to"] is None
    assert d["unpriceable_reason"]
    assert out["n_priceable_drivers"] == 0


def test_a_driver_with_no_direction_cannot_be_composed(monkeypatch):
    # Without a direction it belongs to neither bull nor bear.
    bad = dict(GOOD)
    bad["drivers"] = [{"name": "fx", "maps_to": "base_growth", "direction": "sideways"}]
    _reply(monkeypatch, bad)
    out = CL.generate(PACK, CLAIMS)
    assert out["drivers"][0]["direction"] is None
    assert out["n_priceable_drivers"] == 0


def test_a_call_that_loses_everything_is_a_FAILED_call(monkeypatch):
    _reply(monkeypatch, {"story": "Growth reaches 99 percent.", "drivers": []})
    out = CL.generate(PACK, CLAIMS)
    assert out["ok"] is False and out["reason"] == "everything_rejected"


def test_the_layer_is_OFF_by_default(monkeypatch):
    # It is the only surface on this path that spends money.
    monkeypatch.setattr(CL, "CASE_LAYER_ENABLED", False)
    assert CL.generate(PACK, CLAIMS)["reason"] == "feature_disabled"


def test_a_provider_failure_is_a_reason_not_an_exception(monkeypatch):
    monkeypatch.setattr(CL, "CASE_LAYER_ENABLED", True)

    def _boom(*a, **k):
        raise RuntimeError("credit balance too low")

    monkeypatch.setattr("app.integrations.openai_llm._call_claude", _boom)
    out = CL.generate(PACK, CLAIMS)
    assert out["ok"] is False and out["reason"] == "error"


def test_the_cache_round_trips_and_is_keyed_by_the_CARD(tmp_path, monkeypatch):
    from sqlalchemy import create_engine
    from app.migrations.runner import run_migrations
    eng = create_engine(f"sqlite:///{tmp_path}/t.db")
    run_migrations(engine=eng)

    result = {"ok": True, "story": "s", "drivers": [], "model": "m"}
    with eng.connect() as c:
        assert CL.store("NVDA", "card-1", "kern-1", result, conn=c) is True
        got = CL.fetch_cached("NVDA", "card-1", conn=c)
        assert got["story"] == "s" and got["cached"] is True
        # A different card is a different price, kernel or cohort — a miss, and
        # a miss is what triggers a fresh call.
        assert CL.fetch_cached("NVDA", "card-2", conn=c) is None


def test_claims_actually_REACH_the_generator(monkeypatch):
    """Regression, twice over.

    `fetch_claims` takes no connection. Passing one raises a TypeError that the
    surrounding except swallows, so `claims` silently becomes empty — which
    does not fail, it just makes the digit guard stricter than intended and
    rejects prose citing figures we do hold. The same mistake, in the same
    shape, once emptied the expectations card for every symbol.
    """
    seen = {}
    monkeypatch.setattr(CL, "CASE_LAYER_ENABLED", True)
    monkeypatch.setattr(CL, "build_pack",
                        lambda s, region="us", conn=None: {"card_id": "c1", "spot": 1})
    monkeypatch.setattr(CL, "fetch_cached", lambda *a, **k: None)
    monkeypatch.setattr(CL, "store", lambda *a, **k: True)
    monkeypatch.setattr("app.engines.expectations.claim_typer.fetch_claims",
                        lambda sym, region="us", **k: [{"claim_id": "z9",
                                                       "text": "revenue grew"}])

    def _gen(pack, claims, model=None):
        seen["claims"] = claims
        return {"ok": True, "story": "s", "drivers": []}

    monkeypatch.setattr(CL, "generate", _gen)
    CL.case_for_symbol("NVDA", allow_generate=True)
    assert seen["claims"] == [{"claim_id": "z9", "text": "revenue grew"}], \
        "claims were swallowed on the way to the generator"


def test_a_page_read_can_never_SPEND(monkeypatch):
    """`allow_generate` defaults False. A read that generates turns every page
    load into an LLM call — the cost model the whole layer is built around."""
    monkeypatch.setattr(CL, "CASE_LAYER_ENABLED", True)
    monkeypatch.setattr(CL, "build_pack",
                        lambda s, region="us", conn=None: {"card_id": "c1"})
    monkeypatch.setattr(CL, "fetch_cached", lambda *a, **k: None)
    # Nothing stored at all — otherwise the earlier-card fallback answers and
    # this stops testing the no-spend rule. (Left unmocked it reached the real
    # database and found a case, which is its own hazard.)
    monkeypatch.setattr(CL, "fetch_latest", lambda *a, **k: None)

    def _boom(*a, **k):
        raise AssertionError("a read must not call the model")

    monkeypatch.setattr(CL, "generate", _boom)
    out = CL.case_for_symbol("NVDA")
    assert out["ok"] is False
    assert out["reason"] == "not_generated_for_this_card"


def test_a_cache_hit_costs_nothing(monkeypatch):
    monkeypatch.setattr(CL, "CASE_LAYER_ENABLED", True)
    monkeypatch.setattr(CL, "build_pack",
                        lambda s, region="us", conn=None: {"card_id": "c1"})
    monkeypatch.setattr(CL, "fetch_cached",
                        lambda *a, **k: {"ok": True, "story": "cached", "cached": True})
    monkeypatch.setattr(CL, "generate",
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError("spent")))
    out = CL.case_for_symbol("NVDA", allow_generate=True)
    assert out["story"] == "cached" and out["card_id"] == "c1"


def test_building_the_pack_does_not_RE_ENTER_the_case_layer(monkeypatch):
    """The cycle: L2 reads L4's drivers; L4's pack is built out of L2.

    Left unbroken this recurses until Python's depth limit, and both layers
    catch broadly enough that the RecursionError surfaces as a slow call rather
    than a crash — 327 seconds per symbol on the first live run.
    """
    calls = {"n": 0}
    real = __import__("app.engines.valuation_layer", fromlist=["price_symbol"])

    def _counting(symbol, region="us", *, conn=None, drivers=None, use_case_layer=True):
        calls["n"] += 1
        assert use_case_layer is False, "pack build must not re-enter L4"
        return {"ok": True, "spot": 1.0, "methods": [], "baseline": {"price": 1.0}}

    monkeypatch.setattr(real, "price_symbol", _counting)
    monkeypatch.setattr("app.engines.expectations.expectations_card.build_card",
                        lambda s, region="us", conn=None: {"ok": True, "invertible": False,
                                                           "card_id": "c1"})
    CL.build_pack("NVDA")
    assert calls["n"] == 1


def test_a_magnitude_spelled_in_WORDS_is_caught_too(monkeypatch):
    """Found live, not in review.

    AVGO's first story said the price implied "growth nearly double what the
    company has historically compounded". The digit guard cannot see it, and
    the engine's own figure for that ratio is 1.48x — so the sentence was both
    authored and wrong.
    """
    bad = dict(GOOD, story=("The price demands growth nearly double what the "
                            "company has historically compounded."))
    _reply(monkeypatch, bad)
    out = CL.generate(PACK, CLAIMS)
    assert "story" not in out
    assert "word magnitude" in out["dropped_fields"]["story"]


def test_ordinary_english_is_not_a_magnitude(monkeypatch):
    """The guard must be narrow or it eats the prose it exists to protect.
    These are all normal business language, not restatements of our figures."""
    for phrase in (
        "Management is doubling down on the networking attach.",
        "Double-digit design wins landed this quarter.",
        "Half the industry has moved to the newer node.",
        "A third-party foundry supplies the packaging.",
    ):
        assert CL.word_magnitude(phrase) is None, phrase


def test_the_comparative_forms_are_all_caught(monkeypatch):
    for phrase in (
        "growth nearly double what the company has delivered",
        "margins twice its own historic level",
        "revenue roughly half that of the company",
        "a pace triple their own history",
    ):
        assert CL.word_magnitude(phrase) is not None, phrase


def test_a_READ_does_not_build_the_valuation(monkeypatch):
    """A cache read needs the card_id and nothing else.

    Building the pack for it also runs the DCF and the tornado — about two
    seconds — on every page load that only wants cached prose. Multiply by
    every symbol view and the cheapest path on the page becomes one of the
    most expensive.
    """
    built = {"pack": 0, "card": 0}
    monkeypatch.setattr(CL, "build_pack",
                        lambda *a, **k: built.__setitem__("pack", built["pack"] + 1) or {"card_id": "c1"})
    monkeypatch.setattr("app.engines.expectations.expectations_card.build_card",
                        lambda s, region="us", conn=None: built.__setitem__("card", built["card"] + 1) or {"card_id": "c1"})
    monkeypatch.setattr(CL, "fetch_cached", lambda *a, **k: {"ok": True, "story": "s"})

    CL.case_for_symbol("NVDA")
    assert built == {"pack": 0, "card": 1}


def test_prose_written_for_an_EARLIER_price_is_served_and_FLAGGED(monkeypatch):
    """A price tick expires the card — AAPL's moved within two hours of
    generation. Refusing then is right for numbers and wrong for prose: the
    numbers never come from here, and "hyperscalers bring inference in-house"
    does not stop being true because the stock moved one percent.

    So it is served, and it says so. Serving it unflagged, or serving nothing,
    are the two ways to get this wrong.
    """
    monkeypatch.setattr(CL, "CASE_LAYER_ENABLED", True)
    monkeypatch.setattr(CL, "fetch_cached", lambda *a, **k: None)
    monkeypatch.setattr(CL, "fetch_latest",
                        lambda *a, **k: {"ok": True, "story": "older story",
                                         "_card_id": "old-card",
                                         "created_at": "2026-08-30 20:51:42"})
    out = CL.case_for_symbol("AAPL", card_id="new-card")
    assert out["ok"] is True
    assert out["story"] == "older story"
    assert out["card_moved"] is True
    assert out["written_for_card_id"] == "old-card"


def test_a_current_case_is_NOT_flagged_as_moved(monkeypatch):
    monkeypatch.setattr(CL, "CASE_LAYER_ENABLED", True)
    monkeypatch.setattr(CL, "fetch_cached", lambda *a, **k: {"ok": True, "story": "current"})
    out = CL.case_for_symbol("NVDA", card_id="c1")
    assert out["card_moved"] is False


def test_a_supplied_card_id_skips_the_card_BUILD(monkeypatch):
    """The overlay already has the card. Building it again here was a third of
    the Brief's added latency."""
    built = {"n": 0}
    monkeypatch.setattr(CL, "CASE_LAYER_ENABLED", True)
    monkeypatch.setattr("app.engines.expectations.expectations_card.build_card",
                        lambda *a, **k: built.__setitem__("n", built["n"] + 1) or {"card_id": "x"})
    monkeypatch.setattr(CL, "fetch_cached", lambda *a, **k: {"ok": True, "story": "s"})
    CL.case_for_symbol("NVDA", card_id="given")
    assert built["n"] == 0


def test_suggested_questions_are_SPECIFIC_not_generic():
    """"Learn more" is not an affordance.

    If we cannot name the question we have not understood the symbol well
    enough to have interrupted anyone about it.
    """
    case = {"ok": True, "drivers": [
        {"name": "Datacenter growth", "direction": "up", "maps_to": "base_growth"},
        {"name": "Custom silicon displacement", "direction": "down", "maps_to": "margin_y5"},
    ], "street_driving_assumption": "the discount rate"}
    qs = CL.suggested_questions(case)
    assert len(qs) == 3
    assert any("datacenter growth" in q.lower() for q in qs)
    assert not any("learn more" in q.lower() or q.strip() == "Tell me more" for q in qs)


def test_a_priceable_driver_is_asked_about_FIRST():
    # A question about something the engine can size gets answered with a
    # number rather than an opinion.
    case = {"ok": True, "drivers": [
        {"name": "Regulatory mood", "direction": "down", "maps_to": None},
        {"name": "Datacenter growth", "direction": "up", "maps_to": "base_growth"},
    ]}
    assert "datacenter growth" in CL.suggested_questions(case, limit=1)[0].lower()


def test_an_adverse_driver_is_asked_about_as_a_RISK():
    case = {"ok": True, "drivers": [
        {"name": "Export controls", "direction": "down", "maps_to": "terminal_growth"}]}
    assert CL.suggested_questions(case, limit=1)[0].startswith("What happens if")


def test_no_case_means_no_questions_rather_than_filler():
    assert CL.suggested_questions(None) == []
    assert CL.suggested_questions({"ok": False}) == []

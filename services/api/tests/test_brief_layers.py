"""Step 4 — the Brief's fields repointed onto the layers that own them.

The failure that matters here is not an exception; it is a page that shows the
layer's bull case in one place and the row's in another, or one that silently
keeps the row's numbers and looks identical to one that moved. So the tests are
about WHICH source answered each field, and about saying so.
"""
from __future__ import annotations

import pytest

from app.engines import brief_layers as BL


SHAPED = {
    "target_range": {"target_low": 123.88, "target_base": 188.04,
                     "target_high": 313.44, "expected": 218.40},
    "upside_pct": -0.1356,
    "scenario_detail": {"per_scenario_blended_prices": {"base": 233.48,
                                                        "bear": 149.1,
                                                        "bull": 358.88},
                        "narrative_sensitivity": [{"name": "old driver"}]},
    "narrative": {"thesis": "the row's thesis",
                  "bull_cases": [{"body": "the row's bull case"}]},
}

L2 = {
    "ok": True, "spot": 217.55,
    "methods": [{"family": "dcf", "by_scenario": {"base": 188.04}}],
    "comparison": {"consensus_pt": {"mean": 345.21}},
    "baseline": {"price": 338.87},
    "anchor": {"cases_anchored_on": 338.87},
    "cases": {"basis": "measured spans",
              "scenarios": [{"kind": "bear", "price": 258.0},
                            {"kind": "base", "price": 311.0},
                            {"kind": "bull", "price": 372.0}]},
}

L4 = {
    "ok": True, "card_id": "c1", "story": "The argument is durability.",
    "bull_mechanism": "Inference opens a second wave.",
    "bear_mechanism": "Custom silicon displaces orders.",
    "base_mechanism": "Build-outs continue.",
    "street_where_we_differ": "We part ways on the distribution of risk.",
    "street_driving_assumption": "the discount rate",
    "drivers": [{"name": "new driver", "direction": "up"}],
}


@pytest.fixture(autouse=True)
def _clear_memo():
    """The overlay memoises for a minute. Without clearing, one test's bundle
    answers the next one's call and the suite passes on stale arithmetic."""
    BL._memo.clear()
    yield
    BL._memo.clear()


@pytest.fixture
def wired(monkeypatch):
    monkeypatch.setattr(BL, "BRIEF_LAYERS_ENABLED", True)
    monkeypatch.setattr("app.engines.valuation_layer.price_symbol",
                        lambda s, region="us", conn=None, **k: L2)
    monkeypatch.setattr("app.engines.expectations.case_layer.case_for_symbol",
                        lambda s, region="us", conn=None, **k: L4)


def test_the_headline_prices_come_from_L2_not_the_row(wired):
    # The row's bull/base/bear were authored scenario assumptions — gate 2.9's
    # unstable numbers. These are composed from measured spans.
    out = BL.overlay(dict(SHAPED), "NVDA")
    tr = out["target_range"]
    assert (tr["target_low"], tr["target_base"], tr["target_high"]) == (258.0, 311.0, 372.0)
    assert out["field_sources"]["target_range"] == "L2"


def test_upside_moves_WITH_the_base_it_is_derived_from(wired):
    # Repointing the base and leaving upside_pct behind publishes an upside
    # that belongs to a price no longer on the page.
    out = BL.overlay(dict(SHAPED), "NVDA")
    assert out["upside_pct"] == pytest.approx(311.0 / 217.55 - 1.0, abs=1e-4)


def test_the_scenario_prices_move_TOO_so_the_page_cannot_disagree_with_itself(wired):
    out = BL.overlay(dict(SHAPED), "NVDA")
    assert out["scenario_detail"]["per_scenario_blended_prices"] == {
        "bear": 258.0, "base": 311.0, "bull": 372.0}


def test_the_prose_comes_from_L4(wired):
    out = BL.overlay(dict(SHAPED), "NVDA")
    assert out["narrative"]["thesis"] == "The argument is durability."
    assert out["narrative"]["bull_cases"][0]["body"] == "Inference opens a second wave."
    assert out["field_sources"]["narrative.thesis"] == "L4"


def test_a_refusing_layer_leaves_the_row_alone_AND_SAYS_SO(monkeypatch):
    # AVGO's DCF is zeroed; TSM has no history. Falling back silently is how
    # one page shows measured cases and the next shows authored ones with
    # nothing to tell them apart.
    monkeypatch.setattr(BL, "BRIEF_LAYERS_ENABLED", True)
    monkeypatch.setattr("app.engines.valuation_layer.price_symbol",
                        lambda s, region="us", conn=None, **k: {
                            "ok": True, "cases": None,
                            "cases_unavailable_reason": "dcf_not_trusted_for_this_symbol"})
    monkeypatch.setattr("app.engines.expectations.case_layer.case_for_symbol",
                        lambda s, region="us", conn=None, **k: {
                            "ok": False, "reason": "not_generated_for_this_card"})
    out = BL.overlay(dict(SHAPED), "AVGO")
    assert out["target_range"]["target_base"] == 188.04          # untouched
    assert "dcf_not_trusted" in out["field_sources"]["target_range"]
    assert "not_generated" in out["field_sources"]["narrative.thesis"]


def test_every_repointed_field_records_its_SOURCE(wired):
    # "Is anything still reading the old row?" has to be answerable by query,
    # or step 5 deletes a producer something still depends on.
    out = BL.overlay(dict(SHAPED), "NVDA")
    for f in ("target_range", "upside_pct", "valuation_by_method",
              "narrative.thesis", "narrative.bull_cases",
              "scenario_detail.narrative_sensitivity"):
        assert f in out["field_sources"], f


def test_rendering_a_brief_can_never_SPEND(monkeypatch):
    monkeypatch.setattr(BL, "BRIEF_LAYERS_ENABLED", True)
    monkeypatch.setattr("app.engines.valuation_layer.price_symbol",
                        lambda s, region="us", conn=None, **k: L2)
    seen = {}
    monkeypatch.setattr("app.engines.expectations.case_layer.case_for_symbol",
                        lambda s, region="us", conn=None, **k: seen.update(k) or L4)
    BL.overlay(dict(SHAPED), "NVDA")
    assert seen.get("allow_generate") in (None, False)


def test_a_layer_failure_never_blanks_a_brief(monkeypatch):
    monkeypatch.setattr(BL, "BRIEF_LAYERS_ENABLED", True)

    def _boom(*a, **k):
        raise RuntimeError("database gone")

    monkeypatch.setattr("app.engines.valuation_layer.price_symbol", _boom)
    monkeypatch.setattr("app.engines.expectations.case_layer.case_for_symbol", _boom)
    out = BL.overlay(dict(SHAPED), "NVDA")
    # Everything the row carried is still there, and nothing claims a layer
    # answered. A half-failed layer degrades to the row; it does not blank it.
    assert out["target_range"]["target_base"] == 188.04
    assert out["narrative"]["thesis"] == "the row's thesis"
    assert out["field_sources"]["target_range"].startswith("lead_analyst_row")


def test_the_kill_switch_restores_the_row_exactly(monkeypatch):
    monkeypatch.setattr(BL, "BRIEF_LAYERS_ENABLED", False)
    out = BL.overlay(dict(SHAPED), "NVDA")
    assert out == SHAPED
    assert "field_sources" not in out


def test_a_PARTIAL_case_set_does_not_half_overwrite_the_row(monkeypatch):
    """Two of three cases is not a range.

    Taking whatever arrived would publish a target_range with the layer's bull
    beside the row's bear — two different models, one set of numbers, and
    nothing on the page to say so.
    """
    monkeypatch.setattr(BL, "BRIEF_LAYERS_ENABLED", True)
    monkeypatch.setattr("app.engines.valuation_layer.price_symbol",
                        lambda s, region="us", conn=None, **k: {
                            "ok": True, "spot": 217.55,
                            "cases": {"scenarios": [{"kind": "bull", "price": 372.0},
                                                    {"kind": "base", "price": 311.0}]}})
    monkeypatch.setattr("app.engines.expectations.case_layer.case_for_symbol",
                        lambda s, region="us", conn=None, **k: {"ok": False, "reason": "x"})
    out = BL.overlay(dict(SHAPED), "NVDA")
    tr = out["target_range"]
    assert (tr["target_low"], tr["target_base"], tr["target_high"]) == (123.88, 188.04, 313.44)
    assert out["field_sources"]["target_range"].startswith("lead_analyst_row")


def test_stale_prose_is_labelled_in_field_sources(monkeypatch):
    """A reader auditing the page must be able to see that the story predates
    the price it sits beside."""
    monkeypatch.setattr(BL, "BRIEF_LAYERS_ENABLED", True)
    monkeypatch.setattr("app.engines.valuation_layer.price_symbol",
                        lambda s, region="us", conn=None, **k: L2)
    monkeypatch.setattr("app.engines.expectations.case_layer.case_for_symbol",
                        lambda s, region="us", conn=None, **k: {**L4, "card_moved": True})
    out = BL.overlay(dict(SHAPED), "AAPL")
    assert "earlier price" in out["field_sources"]["narrative.thesis"]
    assert out["layers"]["case"]["card_moved"] is True


def test_the_card_is_built_ONCE_for_the_whole_overlay(monkeypatch):
    built = {"n": 0}
    monkeypatch.setattr(BL, "BRIEF_LAYERS_ENABLED", True)
    monkeypatch.setattr("app.engines.expectations.expectations_card.build_card",
                        lambda *a, **k: built.__setitem__("n", built["n"] + 1) or {"card_id": "c1"})
    monkeypatch.setattr("app.engines.valuation_layer.price_symbol",
                        lambda s, region="us", conn=None, **k: L2)
    seen = {}
    monkeypatch.setattr("app.engines.expectations.case_layer.case_for_symbol",
                        lambda s, region="us", conn=None, **k: seen.update(k) or L4)
    BL.overlay(dict(SHAPED), "NVDA")
    assert built["n"] == 1
    assert seen.get("card_id") == "c1", "the card must be handed down, not rebuilt"


def test_the_memo_serves_a_second_read_without_recomputing(monkeypatch):
    """The overlay doubled a 2.6s request. Both halves are pure functions of
    the card, so the memo caches arithmetic, not a decision."""
    calls = {"n": 0}
    monkeypatch.setattr(BL, "BRIEF_LAYERS_ENABLED", True)

    def _count(sym, region, conn):
        calls["n"] += 1
        return {"card_id": "c1", "val": L2, "case": L4, "computed_at": 0.0}

    monkeypatch.setattr(BL, "_compute_layers", _count)
    a = BL.overlay(dict(SHAPED), "NVDA")
    b = BL.overlay(dict(SHAPED), "NVDA")
    assert calls["n"] == 1
    assert a["target_range"] == b["target_range"]


def test_the_memo_expires(monkeypatch):
    # A cache with no expiry is a stale price with extra steps.
    calls = {"n": 0}
    monkeypatch.setattr(BL, "BRIEF_LAYERS_ENABLED", True)
    monkeypatch.setattr(BL, "LAYER_MEMO_TTL_S", -1.0)
    monkeypatch.setattr(BL, "_compute_layers",
                        lambda *a: calls.__setitem__("n", calls["n"] + 1)
                        or {"card_id": "c1", "val": L2, "case": L4, "computed_at": 0.0})
    BL.overlay(dict(SHAPED), "NVDA")
    BL.overlay(dict(SHAPED), "NVDA")
    assert calls["n"] == 2


def test_a_supplied_connection_is_never_used_across_THREADS(monkeypatch):
    """SQLAlchemy connections are not thread-safe. When a caller hands one in,
    the work stays serial — this is a correctness rule, not a preference."""
    used = []
    monkeypatch.setattr("app.engines.expectations.expectations_card.build_card",
                        lambda *a, **k: {"card_id": "c1"})
    monkeypatch.setattr("app.engines.valuation_layer.price_symbol",
                        lambda s, region="us", conn=None, **k: used.append(("val", conn)) or L2)
    monkeypatch.setattr("app.engines.expectations.case_layer.case_for_symbol",
                        lambda s, region="us", conn=None, **k: used.append(("case", conn)) or L4)
    sentinel = object()
    BL._compute_layers("NVDA", "us", sentinel)
    assert [c for _, c in used] == [sentinel, sentinel]


def test_the_memo_is_BOUNDED(monkeypatch):
    """A latency cache with no bound holds every symbol any user ever opened
    for the life of the process."""
    monkeypatch.setattr(BL, "LAYER_MEMO_TTL_S", 999.0)
    for i in range(600):
        BL._memo_put((f"SYM{i}", "us"), {"val": {}, "case": {}})
    assert len(BL._memo) <= 513


def test_the_CARD_and_the_VALUATION_are_the_pair_that_overlaps(monkeypatch):
    """The first version overlapped the valuation with the case. With the
    card_id handed to it the case read is 0.02s, so that saved 40ms of a 3.5s
    job. The card (1.79s) and the valuation (1.65s) are independent and are the
    pair worth running together; the case then follows and is free.
    """
    order = []
    monkeypatch.setattr("app.engines.expectations.expectations_card.build_card",
                        lambda *a, **k: order.append("card") or {"card_id": "c1"})
    monkeypatch.setattr("app.engines.valuation_layer.price_symbol",
                        lambda s, region="us", conn=None, **k: order.append("val") or L2)
    monkeypatch.setattr("app.engines.expectations.case_layer.case_for_symbol",
                        lambda s, region="us", conn=None, **k: order.append("case") or L4)
    out = BL._compute_layers("NVDA", "us", None)
    assert out["card_id"] == "c1"
    # The case must run AFTER the card, or it cannot be handed the card_id and
    # rebuilds one itself — the cost this whole arrangement removes.
    assert order.index("case") > order.index("card")

"""The narrator explains and cannot compute.

2.7 and 2.9 measured that this model cannot supply a calibrated level here. The
same runs showed it CAN name a mechanism and cite it. So the narration ships and
the judgement does not, and the boundary is enforced mechanically rather than
asked for politely: a digit may appear only if it appears in a claim the
narration cites.

That rule exists because the failure has happened twice already in this
codebase — the agent inventing `magnitude_dollar` until five of eight drivers
carried one figure that tracked the share price, and the narrative composer
opening a thesis on "+46.0% upside" that was a scenario probability.
"""
from __future__ import annotations

import pytest

from app.engines.expectations import expectations_narrator as nr


PACK = {
    "symbol": "T", "sector": "Technology",
    "prior_point": {"implied_5y_cagr": 0.36, "percentiles": {"growth_5y": 0.95}},
    "required_path": [
        {"year": 1, "revenue": 93.1e9, "revenue_growth": 0.457, "ebitda_margin": 0.40},
        {"year": 2, "revenue": 130.5e9, "revenue_growth": 0.402, "ebitda_margin": 0.393},
    ],
}

CLAIMS = [
    {"claim_id": "c1", "polarity": "positive", "horizon": "near",
     "claim_text": "Q3 2026 revenue guided to $29.4B, up 84% YoY"},
    {"claim_id": "c2", "polarity": "negative", "horizon": "medium",
     "claim_text": "Top three customers represent a majority of AI revenue"},
]


# --- the hard rule ---------------------------------------------------------

def test_mechanism_prose_with_no_figures_passes():
    ok, why = nr.validate(
        "The path rests on custom ASIC co-development continuing across "
        "multiple hyperscaler refresh cycles, which is contractually visible "
        "but concentrated in a few buyers.", CLAIMS, ["c1", "c2"])
    assert ok is True and why is None


def test_a_figure_from_a_CITED_claim_is_allowed():
    ok, _ = nr.validate("Guidance points to $29.4B next quarter.", CLAIMS, ["c1"])
    assert ok is True


def test_a_figure_the_narration_invented_is_rejected():
    ok, why = nr.validate("We expect 22% growth and a 51% margin.", CLAIMS, ["c1"])
    assert ok is False and "22" in why


def test_a_figure_from_an_UNCITED_claim_is_rejected():
    """Citing c1 does not license quoting c2's numbers."""
    ok, _ = nr.validate("Revenue guided to $29.4B.", CLAIMS, ["c2"])
    assert ok is False


def test_a_forecast_year_is_rejected_like_any_other_figure():
    ok, why = nr.validate("Revenue should reach $140B by 2030.", CLAIMS, ["c1"])
    assert ok is False


def test_small_counting_words_are_not_treated_as_quantities():
    ok, _ = nr.validate("Two of its 3 largest customers are ramping.", CLAIMS, ["c2"])
    assert ok is True


def test_rounding_of_a_cited_figure_is_tolerated():
    ok, _ = nr.validate("Guidance of $29.40B was reiterated.", CLAIMS, ["c1"])
    assert ok is True


def test_empty_prose_is_rejected():
    assert nr.validate("", CLAIMS, ["c1"])[0] is False
    assert nr.validate("   ", CLAIMS, ["c1"])[0] is False


# --- the contract ----------------------------------------------------------

def test_disabled_by_default():
    assert nr.NARRATOR_ENABLED is False
    assert nr.narrate(PACK, CLAIMS)["reason"] == "feature_disabled"


def test_no_path_means_nothing_to_explain(monkeypatch):
    monkeypatch.setattr(nr, "NARRATOR_ENABLED", True)
    assert nr.narrate({}, CLAIMS)["reason"] == "no_path"


def test_irrelevant_claims_alone_produce_no_narration(monkeypatch):
    """Segment-share descriptors license nothing here either — the same
    relevance gate the sizing uses."""
    monkeypatch.setattr(nr, "NARRATOR_ENABLED", True)
    seg = [{"claim_id": "s", "polarity": "neutral", "horizon": None,
            "claim_text": "Segment Gaming is 4.2% of revenue"}]
    assert nr.narrate(PACK, seg)["reason"] == "no_relevant_claims"


def test_an_invented_figure_is_dropped_not_repaired(monkeypatch):
    monkeypatch.setattr(nr, "NARRATOR_ENABLED", True)

    class _LLM:
        @staticmethod
        def _call_claude(*a, **k):
            return {"why": "Margins should reach 62% by FY30.",
                    "cited_claim_ids": ["c1"]}

    import sys
    monkeypatch.setitem(sys.modules, "app.integrations.openai_llm", _LLM)
    r = nr.narrate(PACK, CLAIMS)
    assert r["ok"] is False and r["reason"].startswith("rejected:")


def test_good_narration_survives(monkeypatch):
    monkeypatch.setattr(nr, "NARRATOR_ENABLED", True)

    class _LLM:
        @staticmethod
        def _call_claude(*a, **k):
            return {"why": "Delivery rests on multi-generation ASIC contracts "
                           "concentrated in a handful of buyers.",
                    "cited_claim_ids": ["c2", "ghost"]}

    import sys
    monkeypatch.setitem(sys.modules, "app.integrations.openai_llm", _LLM)
    r = nr.narrate(PACK, CLAIMS)
    assert r["ok"] is True
    assert r["cited_claim_ids"] == ["c2"]     # the phantom id is dropped
    assert "ASIC" in r["why"]


def test_narrate_never_raises(monkeypatch):
    monkeypatch.setattr(nr, "NARRATOR_ENABLED", True)

    class _Boom:
        @staticmethod
        def _call_claude(*a, **k):
            raise RuntimeError("provider down")

    import sys
    monkeypatch.setitem(sys.modules, "app.integrations.openai_llm", _Boom)
    r = nr.narrate(PACK, CLAIMS)
    assert r["ok"] is False and "provider down" in r["error"]


def test_citations_arriving_as_one_delimited_string_are_parsed():
    """The schema hint is a description, not a type contract. A field documented
    as "the claim_id strings" came back as "id1, id2, id3" on the first live
    call; iterating that yields single characters and the narration was thrown
    away as uncited while seven claims had in fact been cited correctly."""
    assert nr._as_id_list("c1, c2 c3") == ["c1", "c2", "c3"]
    assert nr._as_id_list(["c1", "c2"]) == ["c1", "c2"]
    assert nr._as_id_list(None) == []
    assert nr._as_id_list(123) == []


def test_a_string_citation_survives_end_to_end(monkeypatch):
    monkeypatch.setattr(nr, "NARRATOR_ENABLED", True)

    class _LLM:
        @staticmethod
        def _call_claude(*a, **k):
            return {"why": "Concentrated buyers and multi-generation contracts.",
                    "cited_claim_ids": "c2, c1", "abstained": False}

    import sys
    monkeypatch.setitem(sys.modules, "app.integrations.openai_llm", _LLM)
    r = nr.narrate(PACK, CLAIMS)
    assert r["ok"] is True
    assert set(r["cited_claim_ids"]) == {"c1", "c2"}


def test_a_claim_id_written_inline_is_not_read_as_a_figure():
    """Claim ids are hex, so their leading digits look like numbers: KO's live
    narration was rejected for an "uncited figure '0206409'" that was the front
    of a claim_id. They are stripped from the published text too — an id
    mid-sentence is noise, and the citations travel separately."""
    claims = [{"claim_id": "0206409cddb3dd02208d", "polarity": "positive",
               "horizon": "near", "claim_text": "Pricing power is intact"}]
    prose = "Pricing power carries the path [0206409cddb3dd02208d]."
    assert "0206409" not in nr.strip_claim_ids(prose, claims)
    ok, why = nr.validate(prose, claims, ["0206409cddb3dd02208d"])
    assert ok is True, why


def test_removing_an_inline_id_does_not_leave_its_wrapper_behind():
    """Stripping the id out of "(claim abc123)" left "(claim )", which reads
    worse than the id did — seen on MSFT's live narration."""
    claims = [{"claim_id": "abc12345def6", "claim_text": "x"},
              {"claim_id": "bcd23456efa7", "claim_text": "y"}]
    out = nr.strip_claim_ids(
        "Azure carries it (claim abc12345def6) and Copilot too "
        "(claims bcd23456efa7, abc12345def6) .", claims)
    assert "(claim" not in out
    assert "  " not in out
    assert out.endswith(".")


# ---------------------------------------------------------------------------
# The cache — keyed by the card, so it expires with what it explains
# ---------------------------------------------------------------------------

def _db(tmp_path):
    from sqlalchemy import create_engine
    from app.migrations.runner import run_migrations
    eng = create_engine(f"sqlite:///{tmp_path/'n.db'}")
    run_migrations(engine=eng)
    return eng


def test_a_narration_round_trips_on_its_card(tmp_path):
    eng = _db(tmp_path)
    res = {"ok": True, "why": "Concentrated buyers.", "cited_claim_ids": ["c1"],
           "model": "m"}
    with eng.connect() as c:
        assert nr.store("AVGO", "card-1", "k1", res, conn=c) is True
        got = nr.fetch_cached("AVGO", "card-1", conn=c)
    assert got["why"] == "Concentrated buyers."
    assert got["cited_claim_ids"] == ["c1"]
    assert got["cached"] is True


def test_a_different_card_is_a_cache_MISS(tmp_path):
    """The card digests price, kernel and cohort snapshot, so a moved price is a
    different card and must not serve the old explanation. That is the whole
    reason the key is card_id and not symbol."""
    eng = _db(tmp_path)
    with eng.connect() as c:
        nr.store("AVGO", "card-1", "k1",
                 {"ok": True, "why": "old", "cited_claim_ids": []}, conn=c)
        assert nr.fetch_cached("AVGO", "card-2", conn=c) is None


def test_storing_twice_does_not_raise_or_duplicate(tmp_path):
    eng = _db(tmp_path)
    res = {"ok": True, "why": "x", "cited_claim_ids": []}
    with eng.connect() as c:
        nr.store("AVGO", "card-1", "k1", res, conn=c)
        nr.store("AVGO", "card-1", "k1", res, conn=c)
        from sqlalchemy import text as t
        n = c.execute(t("SELECT count(*) FROM expectations_narration")).scalar()
    assert n == 1


def test_a_failed_narration_is_never_stored(tmp_path):
    eng = _db(tmp_path)
    with eng.connect() as c:
        assert nr.store("AVGO", "card-1", "k1",
                        {"ok": False, "reason": "rejected:uncited figure"}, conn=c) is False


def test_missing_card_id_stores_nothing(tmp_path):
    eng = _db(tmp_path)
    with eng.connect() as c:
        assert nr.store("AVGO", "", "k1", {"ok": True, "why": "x"}, conn=c) is False
        assert nr.fetch_cached("AVGO", "", conn=c) is None


# ---------------------------------------------------------------------------
# One pipeline: analysis and narration are not two things to remember
# ---------------------------------------------------------------------------

def test_the_analysis_pipeline_narrates():
    """A symbol analysed but not narrated is half-analysed and nothing in the
    system knows it. This lived briefly as a standalone backfill script, which
    is the same shape as the failure already in this repo: scenario_triggers
    held zero rows from July because the thing that filled it was not part of
    any pipeline and depended on someone remembering to run it."""
    import inspect
    from app.engines import lead_analyst
    src = inspect.getsource(lead_analyst)
    assert "expectations_narrator" in src, (
        "run_lead_analyst does not narrate — the narration is a separate step "
        "again, and separate steps get forgotten")


def test_the_narration_step_cannot_fail_the_analysis():
    """The analysis has already been paid for by the time this runs."""
    import inspect
    from app.engines import lead_analyst
    src = inspect.getsource(lead_analyst)
    i = src.index("expectations_narrator")
    block = src[i - 400:i + 1800]
    assert "except Exception" in block
    assert "narration step failed" in block


def test_the_pipeline_checks_the_cache_before_spending():
    """A re-analysis whose price, kernel and cohort are unchanged is the same
    card, and must not buy the same sentence twice."""
    import inspect
    from app.engines import lead_analyst
    src = inspect.getsource(lead_analyst)
    i = src.index("expectations_narrator")
    block = src[i:i + 1400]
    assert "fetch_cached" in block
    assert block.index("fetch_cached") < block.index("narrate(")

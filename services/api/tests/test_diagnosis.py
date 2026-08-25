"""The sketch diagnosis — a portfolio someone typed from memory.

Enrichment is mocked with the records production actually returns, so these
test the arithmetic and the phrasing rather than the warehouse.

The phrasing matters as much as the numbers here: this surface tells a
stranger things about their own money before they have any reason to trust
us, so every string has to be a fact or a question, and the perimeter scanner
is asserted directly rather than left to the route.
"""
from __future__ import annotations

import pytest

from app.compliance.perimeter import PerimeterViolation, assert_no_recommendation
from app.engines.diagnosis import diagnose_sketch

ENRICHMENT = {
    "NVDA": {"sector": "Technology", "industry": "Semiconductors", "country": "United States"},
    "MSFT": {"sector": "Technology", "country": "United States"},
    "AAPL": {"sector": "Technology", "country": "United States"},
    "JPM":  {"sector": "Financial Services", "country": "United States"},
    "TSM":  {"sector": "Technology", "country": "Taiwan"},
    "AGG":  {"sector": "Unknown", "expense_ratio": 0.03, "asset_class": "fixed_income",
             "country": "United States"},
    "AGGH": {"sector": "Unknown", "expense_ratio": None, "asset_class": None},
    "GLD":  {"sector": "Unknown", "expense_ratio": 0.4, "asset_class": "alternatives",
             "country": "United States"},
    "SPY":  {"sector": "Unknown", "expense_ratio": 0.09, "asset_class": "equity",
             "country": "United States"},
}
PROFILED = {"NVDA", "MSFT", "AAPL", "JPM", "TSM", "GLD"}


@pytest.fixture(autouse=True)
def wired(monkeypatch):
    monkeypatch.setattr(
        "app.engines.symbol_enrichment.get_enriched_symbols",
        lambda symbols, *a, **k: {s: ENRICHMENT.get(s, {}) for s in symbols},
    )
    monkeypatch.setattr(
        "app.engines.transition.path._profiled_companies",
        lambda syms: {s for s in syms if s in PROFILED},
    )


def sketch(*pairs):
    return diagnose_sketch([{"symbol": s, "weight": w} for s, w in pairs])


# --- the arithmetic ------------------------------------------------------

def test_rough_weights_are_rescaled():
    """People type 30/20/18 or 0.3/0.2/0.18. Both are fine."""
    a = sketch(("NVDA", 30), ("MSFT", 20), ("JPM", 10))
    b = sketch(("NVDA", 0.3), ("MSFT", 0.2), ("JPM", 0.1))
    assert a["concentration"]["largest_weight"] == pytest.approx(0.5)
    assert b["concentration"]["largest_weight"] == pytest.approx(0.5)


def test_a_duplicated_ticker_is_folded_not_listed_twice():
    out = sketch(("NVDA", 20), ("NVDA", 20), ("MSFT", 60))
    assert [h["symbol"] for h in out["holdings"]] == ["MSFT", "NVDA"]
    assert out["concentration"]["largest_weight"] == pytest.approx(0.6)


def test_shares_are_of_the_whole_book_not_the_classified_part():
    """A tenth unplaceable means equity is 90%, not 100%. Dividing by the
    classified subset is a confident overstatement."""
    out = sketch(("NVDA", 45), ("MSFT", 45), ("AGGH", 10))
    assert out["by_asset_class"]["global_equity"] == pytest.approx(0.9)
    assert out["unplaced"]["share"] == pytest.approx(0.1)
    assert "AGGH" in out["unplaced"]["symbols"]


def test_an_unplaceable_holding_is_named_rather_than_dropped():
    out = sketch(("NVDA", 90), ("AGGH", 10))
    assert out["unplaced"]["note"]
    assert out["unplaced"]["symbols"] == ["AGGH"]


# --- what gets said ------------------------------------------------------

def test_the_single_position_leads_over_the_obvious_fact():
    """'All of this is equity' is true of most retail portfolios and points at
    no decision. The 30% single name is the fact worth leading with."""
    out = sketch(("NVDA", 30), ("MSFT", 20), ("AAPL", 18), ("TSM", 12),
                 ("JPM", 10), ("AGG", 10))
    assert out["standouts"][0]["kind"] == "position"
    assert "NVDA" in out["standouts"][0]["fact"]
    assert out["first_question"]["about"] == "NVDA"


def test_the_all_equity_claim_only_fires_when_everything_was_placed():
    """With part of the book unknown we cannot say there is nothing else in it.

    Asserted against `_standouts` rather than the response, because the
    response keeps only the three most specific findings and "all of this is
    equity" is the least specific of the four — so a fully-placed book can
    legitimately not show it. The guard being tested is the placed-share one,
    not the cap.
    """
    from app.engines.diagnosis import _standouts
    rows = [{"symbol": "NVDA", "weight": 0.5}, {"symbol": "MSFT", "weight": 0.5}]
    all_equity = {"global_equity": 1.0}

    placed = _standouts(rows, {}, {}, all_equity, placed_share=1.0)
    assert any(s["kind"] == "asset_class" for s in placed)

    partial = _standouts(rows, {}, {}, {"global_equity": 0.9}, placed_share=0.9)
    assert not any(s["kind"] == "asset_class" for s in partial)


def test_only_the_three_most_specific_findings_survive():
    """Four findings is a homework assignment. The one dropped is the one that
    is true of almost every portfolio."""
    out = sketch(("NVDA", 34), ("MSFT", 33), ("JPM", 33))
    assert len(out["standouts"]) == 3
    assert [s["kind"] for s in out["standouts"]] == ["position", "sector", "country"]


def test_a_diversified_sketch_says_less():
    out = sketch(("SPY", 50), ("AGG", 30), ("GLD", 20))
    kinds = {s["kind"] for s in out["standouts"]}
    assert "asset_class" not in kinds
    assert out["concentration"]["band"] == "over_half"


def test_it_states_what_a_sketch_cannot_reach():
    out = sketch(("NVDA", 50), ("MSFT", 50))
    joined = " ".join(out["cannot_say"]).lower()
    assert "correlation" in joined or "drawdown" in joined
    assert "purchase dates" in joined


# --- refusals ------------------------------------------------------------

def test_one_holding_is_refused_with_a_reason():
    out = diagnose_sketch([{"symbol": "NVDA", "weight": 100}])
    assert out["ok"] is False
    assert out["error"] == "too_few_holdings"


def test_too_many_rows_points_at_importing_instead():
    rows = [{"symbol": f"S{i}", "weight": 1} for i in range(20)]
    out = diagnose_sketch(rows)
    assert out["ok"] is False
    assert out["error"] == "too_many_holdings"
    assert "import" in out["detail"].lower()


def test_junk_never_raises():
    for bad in ([], None, [{"symbol": "", "weight": 0}], [{"weight": "x"}]):
        assert diagnose_sketch(bad)["ok"] is False


# --- the perimeter -------------------------------------------------------

def test_nothing_it_says_crosses_into_advice():
    """The whole surface, scanned. It may state facts and ask questions; it may
    not rank, propose, or tell anyone what to do."""
    for rows in (
        [("NVDA", 60), ("MSFT", 40)],
        [("NVDA", 30), ("MSFT", 20), ("AAPL", 18), ("TSM", 12), ("JPM", 10), ("AGG", 10)],
        [("SPY", 50), ("AGG", 30), ("GLD", 20)],
    ):
        out = sketch(*rows)
        try:
            assert_no_recommendation(out)
        except PerimeterViolation as exc:
            pytest.fail(f"{rows} → {exc}")


def test_the_first_question_is_a_question():
    out = sketch(("NVDA", 40), ("MSFT", 30), ("JPM", 30))
    assert out["first_question"]["question"].endswith("?")

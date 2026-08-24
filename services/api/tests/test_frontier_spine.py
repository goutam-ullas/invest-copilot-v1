"""Tests for the frontier spine and its retail translation.

The spine is served from research artifacts rather than computed here, so
most of what these protect is fidelity: that the served numbers are the
ones the research produced, that a missing artifact is reported rather
than papered over, and that nothing in the serving path acquires a view on
which risk point someone should hold.
"""

from __future__ import annotations

import pytest

from app.compliance.perimeter import assert_no_recommendation
from app.engines.frontier import spine, translation


@pytest.fixture(autouse=True)
def fresh_cache():
    spine._cache = None
    yield
    spine._cache = None


def test_the_spine_loads_every_canonical_risk_point():
    result = spine.get_spine()
    assert result["ok"] is True
    assert [p["point"] for p in result["points"]] == list(spine.RISK_POINTS)


def test_every_point_carries_six_sleeves_summing_to_one():
    for point in spine.get_spine()["points"]:
        assert set(point["sleeves"]) == set(spine.SLEEVES)
        assert sum(point["sleeves"].values()) == pytest.approx(1.0, abs=1e-6)


def test_equity_share_rises_monotonically_across_the_axis():
    """The axis is ordered by risk. If it were not, the ladder would mislead."""
    shares = [p["equity_share"] for p in spine.get_spine()["points"]]
    assert shares == sorted(shares)
    assert shares[0] < 0.2 and shares[-1] > 0.8


def test_both_evidence_layers_are_present_and_kept_apart():
    for point in spine.get_spine()["points"]:
        assert point["deep_history"] is not None
        assert point["modern"] is not None
        # Never merged into a single number: they answer different questions.
        assert "annualised_return" not in point["deep_history"]
        assert "recovery_years_median" not in point["modern"]


def test_the_deep_layer_declares_its_three_asset_proxy():
    """Century history has no gold or commodity series and must say so."""
    spine_result = spine.get_spine()
    assert "GENERIC_THREE_ASSET_PROXY_NOT_SIX_SLEEVE_HISTORY" in (
        spine_result["layers"]["deep"]["disclaimers"]
    )
    for point in spine_result["points"]:
        proxy = point["deep_proxy"]
        assert set(proxy) == set(spine.DEEP_PROXY_ORDER)
        assert sum(proxy.values()) == pytest.approx(1.0, abs=1e-6)


def test_the_two_layers_disagree_about_drawdown_and_that_is_kept():
    """The most instructive thing in the data, and the easiest to smooth away.

    Across sixteen countries and a century, deepest *real* drawdown barely
    moves with the risk point — the worst episodes destroyed bonds and cash
    too. Over the modern era it behaves exactly as intuition says. Both are
    true; averaging them would erase the finding.
    """
    points = {p["point"]: p for p in spine.get_spine()["points"]}
    deep_low = points["R04"]["deep_history"]["deepest_real_drawdown_median"]
    deep_high = points["R16"]["deep_history"]["deepest_real_drawdown_median"]
    modern_low = points["R04"]["modern"]["max_drawdown"]
    modern_high = points["R16"]["modern"]["max_drawdown"]

    # Century: the defensive point is not meaningfully safer.
    assert abs(deep_high - deep_low) < 0.10
    # Modern: it very much is.
    assert modern_low > modern_high + 0.05


def test_named_episodes_are_present_in_both_layers():
    episodes = spine.get_spine()["episodes"]
    deep = {e["key"] for e in episodes["deep"]}
    assert {"STAGFLATION_1973_74", "GFC_2008_09", "DEFLATION_1931"} <= deep
    assert {e["key"] for e in episodes["modern"]} == {"pandemic", "inflation_rate_shock"}


def test_adjacent_regret_covers_every_step_on_the_axis():
    """Nobody chooses between R04 and R16; they decide whether to step one rung."""
    pairs = {(r["from_point"], r["to_point"]) for r in spine.get_spine()["adjacent_regret"]}
    expected = {
        (spine.RISK_POINTS[i], spine.RISK_POINTS[i + 1])
        for i in range(len(spine.RISK_POINTS) - 1)
    }
    assert expected <= pairs


def test_an_unknown_point_is_refused(monkeypatch):
    assert spine.get_point("R99")["error"] == "unknown_risk_point"


def test_missing_artifacts_are_named_not_papered_over(monkeypatch):
    monkeypatch.setattr(spine, "_load_artifact", lambda relative: None)
    result = spine.get_spine(refresh=True)
    assert result["ok"] is False
    assert result["error"] == "artifacts_unavailable"
    assert set(result["missing"]) == {"sleeves", "deep", "modern"}


# --- The retail translation ---------------------------------------------------

@pytest.mark.parametrize(
    "residence,sleeve,expected",
    [
        ("us", "global_equity", "pfic"),
        ("us", "gold", "collectibles_rate"),
        ("us", "broad_commodities", "k1_partnership"),
        ("uk", "global_equity", "reporting_fund_status"),
        ("nl", "global_equity", "priips_availability"),
        ("nl", "broad_commodities", "ucits_structure"),
    ],
)
def test_each_residence_gets_the_friction_that_actually_applies(residence, sleeve, expected):
    point = spine.get_point("R10")["point"]
    result = translation.translate_point(point, residence)
    row = next(r for r in result["sleeves"] if r["sleeve"] == sleeve)
    assert row["friction"]["friction"] == expected


def test_gb_is_treated_as_uk():
    point = spine.get_point("R10")["point"]
    assert translation.translate_point(point, "gb")["residence"] == "uk"


def test_an_unsupported_residence_is_refused_not_defaulted():
    """Applying US capital-gains logic to a German resident would look right."""
    point = spine.get_point("R10")["point"]
    result = translation.translate_point(point, "de")
    assert result["ok"] is False
    assert result["error"] == "residence_not_supported"


def test_no_residence_still_translates_the_sleeves_generically():
    point = spine.get_point("R10")["point"]
    result = translation.translate_point(point, None)
    assert result["ok"] is True
    assert all(row["friction"] is None for row in result["sleeves"])
    assert any("country of residence" in note for note in result["notes"])


def test_translation_names_categories_and_never_an_instrument():
    """A specific fund is a personal recommendation on a specific security."""
    point = spine.get_point("R10")["point"]
    serialised = str(translation.translate_point(point, "us")).upper()
    # A few of the tickers a careless version would reach for.
    for ticker in (" VTI", " VOO", " GLD", " BND", " DBC", " IAU", " SPY"):
        assert ticker not in serialised


def test_zero_weight_sleeves_are_omitted_rather_than_shown_as_zero():
    point = dict(spine.get_point("R10")["point"])
    point["sleeves"] = {**point["sleeves"], "gold": 0.0, "broad_commodities": 0.0}
    result = translation.translate_point(point, "us")
    assert {row["sleeve"] for row in result["sleeves"]}.isdisjoint({"gold", "broad_commodities"})


def test_uk_gets_its_portfolio_wide_pooling_rule():
    summary = translation.residence_summary("uk")
    assert summary["portfolio_wide"]["friction"] == "section_104_pooling"


def test_nl_gets_box_3_as_a_portfolio_wide_rule():
    assert translation.residence_summary("nl")["portfolio_wide"]["friction"] == "box_3"


# --- Perimeter ----------------------------------------------------------------

def test_nothing_in_the_spine_ranks_the_risk_points():
    """No point carries a score, and the order is the axis, not a verdict.

    Searching the payload for the word "rank" is the wrong test: it appears
    in the research's own disclaimer and in the axis note, both of which are
    denials. The property is structural — no scoring field exists, and the
    points come back in canonical order rather than sorted by any outcome.
    """
    result = spine.get_spine()
    forbidden = {"rank", "score", "best", "recommended", "preferred", "grade"}
    for point in result["points"]:
        assert not any(f in key.lower() for key in point for f in forbidden)
    assert [p["point"] for p in result["points"]] == list(spine.RISK_POINTS)
    assert "not a rank" in result["axis_note"]


def test_spine_and_translation_pass_the_advice_perimeter():
    assert_no_recommendation(spine.get_spine())
    assert_no_recommendation(spine.get_point("R10"))
    assert_no_recommendation(
        translation.translate_point(spine.get_point("R10")["point"], "us")
    )

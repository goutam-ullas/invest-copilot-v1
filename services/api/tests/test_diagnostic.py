"""Tests for the cross-border diagnostic and the review register.

Three properties matter more than the arithmetic: that the report never crosses
into advice, that legal clearance gates per corridor rather than globally, and
that an *assumed* review is never presented as a signed one.
"""

from __future__ import annotations

import pytest

from app.compliance import reviews
from app.compliance.perimeter import PerimeterViolation, scan
from app.engines.diagnostic import Holding, assess_obligations, build_report
from app.engines.diagnostic import exposure


def _clear(monkeypatch, key: str, state: str) -> None:
    original = reviews.REGISTER[key]
    monkeypatch.setitem(
        reviews.REGISTER, key, reviews.Review(**{**original.__dict__, "state": state})
    )


@pytest.fixture
def cleared(monkeypatch):
    _clear(monkeypatch, "us_securities", reviews.ASSUMED)
    _clear(monkeypatch, "india_securities", reviews.ASSUMED)


HOLDINGS = [
    Holding("HDFC Top 100", 60_000, "INR", "IN", "equity_fund"),
    Holding("Employer RSUs", 180_000, "USD", "US", "equity", issuer="MegaCorp", is_employer_stock=True),
    Holding("US total market ETF", 140_000, "USD", "US", "equity_fund"),
    Holding("Cash", 20_000, "USD", "US", "cash"),
]


# ------------------------------------------------------- the register


def test_nothing_is_signed_by_default() -> None:
    """The honest default: assuming must be a deliberate act."""
    assert reviews.summary()["all_signed"] is False
    assert set(reviews.summary()["pending"]) == set(reviews.REGISTER)


def test_assumed_is_cleared_but_still_discloses(monkeypatch) -> None:
    """The distinction the whole register exists to preserve."""
    _clear(monkeypatch, "pfic_tax", reviews.ASSUMED)
    review = reviews.get("pfic_tax")
    assert review.is_cleared() is True
    assert "has not been completed" in review.disclosure()


def test_signed_clears_without_a_disclosure(monkeypatch) -> None:
    _clear(monkeypatch, "pfic_tax", reviews.SIGNED)
    assert reviews.get("pfic_tax").disclosure() is None


def test_basis_reports_assumed_as_not_fully_signed(monkeypatch) -> None:
    _clear(monkeypatch, "us_securities", reviews.ASSUMED)
    basis = reviews.basis("us_securities")
    assert basis["fully_signed"] is False
    assert basis["disclosures"]


def test_outstanding_lists_pending_before_assumed(monkeypatch) -> None:
    _clear(monkeypatch, "us_securities", reviews.ASSUMED)
    states = [r.state for r in reviews.outstanding()]
    assert states == sorted(states, key=lambda s: 0 if s == reviews.PENDING else 1)


# ------------------------------------------------------- gating


def test_report_refuses_without_residence_clearance() -> None:
    result = build_report(
        holdings=HOLDINGS, residence_country="us", spending_currency="USD", tax_year=2026
    )
    assert result["ok"] is False
    assert result["error"] == "awaiting_legal_review"
    assert result["review"] == "us_securities"


def test_indian_section_is_withheld_independently(monkeypatch) -> None:
    """Partial availability beats an all-or-nothing refusal."""
    _clear(monkeypatch, "us_securities", reviews.ASSUMED)
    # india_securities left pending
    result = build_report(
        holdings=HOLDINGS, residence_country="us", spending_currency="USD", tax_year=2026
    )
    assert result["ok"] is True
    assert "indian_assets" not in result
    assert result["withheld_sections"][0]["section"] == "indian_assets"
    # The rest of the report is still served.
    assert result["concentration"]["employer_stock_share"] > 0


def test_indian_section_appears_once_cleared(cleared) -> None:
    result = build_report(
        holdings=HOLDINGS, residence_country="us", spending_currency="USD", tax_year=2026
    )
    assert "withheld_sections" not in result
    assert result["indian_assets"]["value"] == 60_000


def test_report_states_whether_its_basis_was_signed(cleared) -> None:
    result = build_report(
        holdings=HOLDINGS, residence_country="us", spending_currency="USD", tax_year=2026
    )
    assert result["basis"]["fully_signed"] is False
    assert result["basis"]["disclosures"]


# ------------------------------------------------------- the perimeter


def test_the_report_contains_no_advice(cleared) -> None:
    """Asserted inside build_report; asserted again here so it cannot regress."""
    result = build_report(
        holdings=HOLDINGS, residence_country="us", spending_currency="USD", tax_year=2026
    )
    assert scan(result) == []


def test_scope_says_plainly_what_this_is_not(cleared) -> None:
    result = build_report(
        holdings=HOLDINGS, residence_country="us", spending_currency="USD", tax_year=2026
    )
    not_list = result["scope"]["what_this_is_not"]
    assert any("recommendation" in item for item in not_list)
    assert any("target allocation" in item for item in not_list)


# ------------------------------------------------------- measurement


def test_currency_exposure_finds_what_is_not_in_the_spending_currency() -> None:
    result = exposure.currency_exposure(HOLDINGS, "USD")
    assert result["total_value"] == 400_000
    assert result["share_in_other_currencies"] == pytest.approx(0.15)


def test_concentration_identifies_employer_stock() -> None:
    result = exposure.concentration(HOLDINGS)
    assert result["largest_issuer"] == "MegaCorp"
    assert result["largest_issuer_share"] == pytest.approx(0.45)
    assert result["employer_stock_share"] == pytest.approx(0.45)


def test_concentration_evidence_is_about_a_class_not_a_prediction() -> None:
    """Same text for anyone in the band — that is what keeps it general."""
    # Largest position ~40% in both cases: same band, so identical wording.
    # (The largest holding drives the band, which is why three legs are needed
    # to land between 25% and 50%.)
    a = exposure.concentration([Holding("A", 40, "USD", "US", "equity", issuer="X"),
                                Holding("B", 30, "USD", "US", "equity", issuer="Y"),
                                Holding("C", 30, "USD", "US", "equity", issuer="Z")])
    b = exposure.concentration([Holding("D", 42, "USD", "US", "equity", issuer="P"),
                                Holding("E", 29, "USD", "US", "equity", issuer="Q"),
                                Holding("F", 29, "USD", "US", "equity", issuer="R")])
    assert 0.25 <= a["largest_issuer_share"] < 0.50
    assert a["class_evidence"] == b["class_evidence"]
    # This is the band carrying the historical drawdown evidence.
    assert "historically" in a["class_evidence"]

    # A different band gets different wording, so the banding is doing work.
    concentrated = exposure.concentration([Holding("G", 90, "USD", "US", "equity", issuer="S"),
                                           Holding("H", 10, "USD", "US", "equity", issuer="T")])
    assert concentrated["class_evidence"] != a["class_evidence"]


def test_cost_names_what_it_cannot_see() -> None:
    result = exposure.all_in_cost(HOLDINGS, {"US total market ETF": 0.0003})
    assert result["annual_cost"] == pytest.approx(42.0)
    assert "Cash" in result["holdings_without_a_known_cost"]
    assert "custody_and_platform_fees" in result["not_included"]


def test_country_exposure_counts_what_sits_outside_residence() -> None:
    result = exposure.country_exposure(HOLDINGS, "US")
    assert result["share_outside_residence"] == pytest.approx(0.15)
    assert result["countries_held"] == 2


# ------------------------------------------------------- obligations


def test_pfic_holder_triggers_form_8621() -> None:
    result = assess_obligations(
        residence_country="us", tax_year=2026, foreign_account_peak_value=60_000,
        foreign_assets_year_end_value=60_000, holds_pfic=True, foreign_tax_paid=0.0,
    )
    codes = {o["code"] for o in result["triggered"]}
    assert {"fbar", "form_8938", "form_8621"} <= codes


def test_untriggered_obligations_are_reported_too() -> None:
    """Knowing what does not apply is part of the answer."""
    result = assess_obligations(
        residence_country="us", tax_year=2026, foreign_account_peak_value=500,
        foreign_assets_year_end_value=500, holds_pfic=False, foreign_tax_paid=0.0,
    )
    assert result["triggered"] == []
    assert {o["code"] for o in result["not_triggered"]} >= {"fbar", "form_8621"}


def test_an_unsupported_year_is_refused_not_extrapolated() -> None:
    result = assess_obligations(
        residence_country="us", tax_year=2019, foreign_account_peak_value=60_000,
        foreign_assets_year_end_value=60_000, holds_pfic=True, foreign_tax_paid=0.0,
    )
    assert result["ok"] is False and result["error"] == "tax_year_not_supported"


def test_an_unsupported_residence_is_refused() -> None:
    result = assess_obligations(
        residence_country="sg", tax_year=2026, foreign_account_peak_value=0,
        foreign_assets_year_end_value=0, holds_pfic=False, foreign_tax_paid=0,
    )
    assert result["ok"] is False and result["error"] == "residence_country_not_supported"


def test_every_obligation_cites_its_source() -> None:
    result = assess_obligations(
        residence_country="us", tax_year=2026, foreign_account_peak_value=60_000,
        foreign_assets_year_end_value=60_000, holds_pfic=True, foreign_tax_paid=100,
    )
    for item in result["triggered"] + result["not_triggered"]:
        assert item["source"]


# ------------------------------------------------------- failure modes


def test_no_holdings_is_refused(cleared) -> None:
    assert build_report(
        holdings=[], residence_country="us", spending_currency="USD", tax_year=2026
    )["error"] == "no_holdings"


def test_a_bad_holding_is_named(cleared) -> None:
    bad = [Holding("Broken", -5, "USD", "US", "equity")]
    result = build_report(
        holdings=bad, residence_country="us", spending_currency="USD", tax_year=2026
    )
    assert result["error"] == "value_must_not_be_negative"
    assert result["holding"] == "Broken"


def test_never_raises(cleared, monkeypatch) -> None:
    monkeypatch.setattr(
        "app.engines.diagnostic.report.exposure.currency_exposure",
        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")),
    )
    result = build_report(
        holdings=HOLDINGS, residence_country="us", spending_currency="USD", tax_year=2026
    )
    assert result["ok"] is False and "boom" in result["error"]


# ------------------------------------------------------- three corridors


def _all_corridors(monkeypatch):
    for key in ("us_securities", "uk_counsel", "nl_counsel", "india_securities"):
        _clear(monkeypatch, key, reviews.ASSUMED)


def test_the_gate_fails_closed_for_every_residence(monkeypatch) -> None:
    """Regression: an absent review must not mean an absent gate.

    An earlier version looked up US only, so UK and NL residents received a full
    personalised report with no clearance check at all.
    """
    for country in ("us", "uk", "nl"):
        result = build_report(
            holdings=HOLDINGS, residence_country=country,
            spending_currency="USD", tax_year=2026,
        )
        assert result["ok"] is False, f"{country} served without clearance"
        assert result["error"] == "awaiting_legal_review"


def test_an_unmapped_residence_is_refused_not_served() -> None:
    result = build_report(
        holdings=HOLDINGS, residence_country="sg",
        spending_currency="USD", tax_year=2026,
    )
    assert result["ok"] is False
    assert result["error"] == "residence_country_not_supported"
    assert set(result["supported"]) == {"us", "uk", "gb", "nl"}


def test_each_corridor_is_gated_by_its_own_counsel(monkeypatch) -> None:
    """Clearing one corridor must not clear the others."""
    _clear(monkeypatch, "uk_counsel", reviews.ASSUMED)
    uk = build_report(holdings=HOLDINGS, residence_country="uk",
                      spending_currency="GBP", tax_year=2026)
    nl = build_report(holdings=HOLDINGS, residence_country="nl",
                      spending_currency="EUR", tax_year=2026)
    assert uk["ok"] is True
    assert nl["ok"] is False and nl["review"] == "nl_counsel"


def test_all_three_corridors_serve_when_cleared(monkeypatch) -> None:
    _all_corridors(monkeypatch)
    for country, currency in (("us", "USD"), ("uk", "GBP"), ("nl", "EUR")):
        result = build_report(
            holdings=HOLDINGS, residence_country=country,
            spending_currency=currency, tax_year=2026,
        )
        assert result["ok"] is True, f"{country} failed"
        assert result["obligations"]["triggered_count"] > 0
        assert result["basis"]["fully_signed"] is False


def test_corridors_produce_different_obligations(monkeypatch) -> None:
    """A UK report that looked like a US one would be worthless."""
    _all_corridors(monkeypatch)
    codes = {}
    for country in ("us", "uk", "nl"):
        result = build_report(
            holdings=HOLDINGS, residence_country=country,
            spending_currency="USD", tax_year=2026, holds_pfic=True,
            holds_non_reporting_offshore_fund=True, disposals_in_year=5000,
        )
        codes[country] = {o["code"] for o in result["obligations"]["triggered"]}
    assert codes["us"] & codes["uk"] == set()
    assert codes["us"] & codes["nl"] == set()
    assert "form_8621" in codes["us"]
    assert "uk_non_reporting_fund" in codes["uk"]
    assert "nl_box3_2028" in codes["nl"]


def test_uk_non_reporting_fund_is_conditional_not_automatic(monkeypatch) -> None:
    """The UK analogue of the PFIC trap only fires when the holding warrants it."""
    _all_corridors(monkeypatch)
    without = build_report(
        holdings=HOLDINGS, residence_country="uk", spending_currency="GBP",
        tax_year=2026, holds_non_reporting_offshore_fund=False,
    )
    codes = {o["code"] for o in without["obligations"]["triggered"]}
    assert "uk_non_reporting_fund" not in codes
    not_codes = {o["code"] for o in without["obligations"]["not_triggered"]}
    assert "uk_non_reporting_fund" in not_codes


def test_gb_is_accepted_as_uk(monkeypatch) -> None:
    _clear(monkeypatch, "uk_counsel", reviews.ASSUMED)
    result = build_report(holdings=HOLDINGS, residence_country="gb",
                          spending_currency="GBP", tax_year=2026)
    assert result["ok"] is True

"""Assemble the cross-border diagnostic.

This is the paid deliverable: everything the client already holds, measured, in
one place, for the first time. It joins the PFIC computation, the reporting
obligations, and the exposure measurements into a single report — and it does
not cross the line into telling anyone what to do with any of it.

Two structural guarantees:

**Clearance is checked per corridor, not globally.** US securities counsel gates
the diagnostic for a US resident; Indian counsel gates any section that touches
Indian holdings. A report can therefore be partially available — the exposure
and residence-country sections served, the Indian-asset section withheld — which
is a more useful and more honest outcome than an all-or-nothing refusal.

**Every report states its own basis.** Which reviews it rests on, whether they
were signed or merely assumed, and the disclosure text that follows. A reader
should never have to wonder whether they are looking at reviewed work.
"""

from __future__ import annotations

import logging

from ...compliance import reviews
from ...compliance.perimeter import assert_no_recommendation
from . import exposure, obligations
from .exposure import Holding

log = logging.getLogger(__name__)

ENGINE_VERSION = "diagnostic_report:v1"

_INDIA_MARKERS = {"IN", "IND", "INDIA"}


def _touches_indian_assets(holdings: list[Holding]) -> bool:
    return any((h.country or "").upper() in _INDIA_MARKERS for h in holdings)


def build_report(
    *,
    holdings: list[Holding],
    residence_country: str,
    spending_currency: str,
    tax_year: int,
    foreign_account_peak_value: float = 0.0,
    foreign_tax_paid: float = 0.0,
    expense_ratios: dict[str, float] | None = None,
    holds_pfic: bool = False,
) -> dict:
    """Produce the diagnostic. Always returns ``{"ok": bool, ...}``; never raises."""
    try:
        if not holdings:
            return {"ok": False, "error": "no_holdings"}
        for holding in holdings:
            problem = holding.validate()
            if problem:
                return {"ok": False, "error": problem, "holding": holding.label}

        residence = (residence_country or "").strip().lower()

        # Corridor clearance. The residence-country side gates the report as a
        # whole; the Indian side gates only the section that touches it.
        residence_review = "us_securities" if residence == "us" else None
        if residence_review and not reviews.is_cleared(residence_review):
            return {
                "ok": False,
                "error": "awaiting_legal_review",
                "review": residence_review,
                "detail": reviews.get(residence_review).disclosure(),
            }

        india_relevant = _touches_indian_assets(holdings)
        india_cleared = reviews.is_cleared("india_securities")
        withheld: list[dict] = []

        total = sum(h.value for h in holdings)
        report: dict = {
            "ok": True,
            "engine_version": ENGINE_VERSION,
            "residence_country": residence.upper(),
            "reporting_currency": spending_currency.upper(),
            "total_value": round(total, 2),
            "holdings_counted": len(holdings),
            "currency_exposure": exposure.currency_exposure(holdings, spending_currency),
            "country_exposure": exposure.country_exposure(holdings, residence_country),
            "concentration": exposure.concentration(holdings),
            "cost": exposure.all_in_cost(holdings, expense_ratios or {}),
        }

        # Reporting obligations.
        foreign_year_end = sum(
            h.value for h in holdings if (h.country or "").upper() != residence.upper()
        )
        assessment = obligations.assess(
            residence_country=residence,
            tax_year=tax_year,
            foreign_account_peak_value=max(foreign_account_peak_value, foreign_year_end),
            foreign_assets_year_end_value=foreign_year_end,
            holds_pfic=holds_pfic,
            foreign_tax_paid=foreign_tax_paid,
        )
        if assessment.get("ok"):
            report["obligations"] = assessment
        else:
            report["obligations_unavailable"] = {
                "error": assessment.get("error"),
                "supported": assessment.get("supported"),
            }

        # The Indian-asset section, gated separately.
        if india_relevant:
            if india_cleared:
                indian = [h for h in holdings if (h.country or "").upper() in _INDIA_MARKERS]
                report["indian_assets"] = {
                    "value": round(sum(h.value for h in indian), 2),
                    "share_of_total": round(sum(h.value for h in indian) / total, 6) if total else 0.0,
                    "holdings": [
                        {"label": h.label, "value": round(h.value, 2), "asset_class": h.asset_class}
                        for h in indian
                    ],
                }
            else:
                withheld.append(
                    {
                        "section": "indian_assets",
                        "review": "india_securities",
                        "detail": reviews.get("india_securities").disclosure(),
                    }
                )

        if withheld:
            report["withheld_sections"] = withheld

        relied_on = [k for k in (residence_review, "india_securities" if india_relevant else None) if k]
        report["basis"] = reviews.basis(*relied_on) if relied_on else {"reviews": {}, "fully_signed": True, "disclosures": []}
        report["scope"] = _SCOPE

        # The report is measurement only; prove it before returning.
        assert_no_recommendation(report)
        return report

    except Exception as exc:
        log.exception("build_report failed: %s", exc)
        return {"ok": False, "error": str(exc)}


_SCOPE: dict = {
    "what_this_is": (
        "A measurement of what you currently hold, across both jurisdictions, "
        "and the reporting obligations a position of this shape ordinarily "
        "triggers."
    ),
    "what_this_is_not": [
        "a recommendation to buy, sell, switch or hold anything",
        "a target allocation or portfolio proposal",
        "a determination that any particular tax form is required in your case",
        "tax return preparation or filing",
        "legal or investment advice",
    ],
    "not_modelled": [
        "state_and_local_tax",
        "net_investment_income_tax",
        "treaty_relief_beyond_headline_foreign_tax_credit",
        "estate_and_gift_exposure",
        "pension_and_retirement_wrapper_treatment",
        "illiquid_and_private_holdings",
        "real_property",
    ],
}

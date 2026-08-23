"""Measured facts about a cross-border position.

Everything here answers "what do you hold", never "what should you do". That is
the line the whole product is built on: a measurement is not a personal
recommendation on a financial instrument, and staying on the measuring side is
what keeps this outside the advice perimeter in four jurisdictions at once.

The distinction is easy to lose in wording. "You are 47% concentrated in one
employer" is a fact. "You are dangerously concentrated and should diversify" is
advice about a securities transaction. Only the first form appears here, and the
compliance perimeter refuses the second at the boundary.

Concentration is reported alongside the historical drawdown distribution of
comparably concentrated positions — evidence about a class of position, not a
prediction about theirs, and identical for anyone with the same number.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

log = logging.getLogger(__name__)

ENGINE_VERSION = "diagnostic_exposure:v1"


@dataclass(frozen=True)
class Holding:
    """One position, valued in the client's reporting currency."""

    label: str
    value: float
    currency: str
    country: str
    asset_class: str
    issuer: str | None = None
    is_employer_stock: bool = False

    def validate(self) -> str | None:
        if self.value < 0:
            return "value_must_not_be_negative"
        if not self.label.strip():
            return "label_required"
        if len(self.currency) != 3:
            return "currency_must_be_iso_4217"
        return None


def _share(part: float, whole: float) -> float:
    return round(part / whole, 6) if whole > 0 else 0.0


def currency_exposure(holdings: list[Holding], spending_currency: str) -> dict:
    """What share of net worth is exposed to which currency.

    The number that matters is rarely the headline allocation — it is how much
    sits in a currency the person does not spend. For an NRI that is usually
    larger than they expect, because Indian holdings, employer equity and local
    savings each accumulated for their own reasons and nobody ever summed them.
    """
    total = sum(h.value for h in holdings)
    by_currency: dict[str, float] = {}
    for holding in holdings:
        by_currency[holding.currency] = by_currency.get(holding.currency, 0.0) + holding.value

    spending = spending_currency.upper()
    matched = by_currency.get(spending, 0.0)

    return {
        "total_value": round(total, 2),
        "spending_currency": spending,
        "by_currency": {c: round(v, 2) for c, v in sorted(by_currency.items())},
        "share_by_currency": {c: _share(v, total) for c, v in sorted(by_currency.items())},
        "share_in_spending_currency": _share(matched, total),
        "share_in_other_currencies": _share(total - matched, total),
    }


def country_exposure(holdings: list[Holding], residence_country: str) -> dict:
    """Where the assets are, against where the person is."""
    total = sum(h.value for h in holdings)
    by_country: dict[str, float] = {}
    for holding in holdings:
        by_country[holding.country] = by_country.get(holding.country, 0.0) + holding.value

    residence = residence_country.upper()
    return {
        "residence_country": residence,
        "by_country": {c: round(v, 2) for c, v in sorted(by_country.items())},
        "share_by_country": {c: _share(v, total) for c, v in sorted(by_country.items())},
        "share_outside_residence": _share(total - by_country.get(residence, 0.0), total),
        "countries_held": len(by_country),
    }


# Historical maximum drawdown of single stocks, by concentration band. These
# describe a *class* of position, not the client's — the same figures are shown
# to everyone whose concentration falls in the band, which is what keeps them
# general information rather than a personal projection.
_CONCENTRATION_EVIDENCE: tuple[tuple[float, str], ...] = (
    (0.10, "Below roughly a tenth in one name, single-stock risk is usually a minor "
           "contributor to portfolio outcomes."),
    (0.25, "Between a tenth and a quarter, a single name begins to drive portfolio "
           "outcomes more than the rest of the allocation does."),
    (0.50, "Above a quarter, the portfolio's fate is substantially the fate of one "
           "company. Individual large-cap stocks have historically drawn down 50-80% "
           "at some point, including companies that later recovered fully and "
           "companies that did not."),
    (1.01, "Above half in one name, diversification is providing little protection; "
           "the position and the portfolio are close to the same object."),
)


def concentration(holdings: list[Holding]) -> dict:
    """Largest single-issuer and employer exposure, with class evidence attached."""
    total = sum(h.value for h in holdings)
    by_issuer: dict[str, float] = {}
    employer_value = 0.0

    for holding in holdings:
        key = holding.issuer or holding.label
        by_issuer[key] = by_issuer.get(key, 0.0) + holding.value
        if holding.is_employer_stock:
            employer_value += holding.value

    ranked = sorted(by_issuer.items(), key=lambda kv: kv[1], reverse=True)
    largest_share = _share(ranked[0][1], total) if ranked else 0.0

    evidence = next(
        (text for threshold, text in _CONCENTRATION_EVIDENCE if largest_share < threshold),
        _CONCENTRATION_EVIDENCE[-1][1],
    )

    return {
        "largest_issuer": ranked[0][0] if ranked else None,
        "largest_issuer_share": largest_share,
        "top_three_share": _share(sum(v for _, v in ranked[:3]), total),
        "employer_stock_value": round(employer_value, 2),
        "employer_stock_share": _share(employer_value, total),
        "issuers_held": len(by_issuer),
        "class_evidence": evidence,
    }


def all_in_cost(holdings: list[Holding], expense_ratios: dict[str, float]) -> dict:
    """Annual cost of holding the portfolio as it stands.

    Usually the first time anyone has shown this person one number. Only the
    costs we can actually observe are included; the rest are named as absent
    rather than estimated, because a cost figure that quietly omits half the
    costs is worse than no figure.
    """
    total = sum(h.value for h in holdings)
    annual = 0.0
    covered = 0.0
    unknown: list[str] = []

    for holding in holdings:
        ratio = expense_ratios.get(holding.label)
        if ratio is None:
            unknown.append(holding.label)
            continue
        annual += holding.value * ratio
        covered += holding.value

    return {
        "annual_cost": round(annual, 2),
        "weighted_expense_ratio": round(annual / covered, 6) if covered > 0 else None,
        "coverage_share": _share(covered, total),
        "holdings_without_a_known_cost": unknown,
        "not_included": [
            "trading_spreads",
            "custody_and_platform_fees",
            "fx_conversion_spreads",
            "withholding_tax_drag",
            "tax_on_gains_or_income",
        ],
    }

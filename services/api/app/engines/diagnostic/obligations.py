"""Reporting obligations triggered by a cross-border position.

This is the part of the diagnostic with the clearest value and the clearest
regulatory footing: it is tax and reporting, not securities advice. Telling
someone that holding foreign accounts above a threshold triggers a filing is a
statement about the rules, not a recommendation about an instrument.

Thresholds are held as data with their source noted, on the same principle as
the PFIC rate tables — a professional should be able to check them without
reading any logic. They are also the thing most likely to go stale, so each
carries the year it applies to and the engine refuses rather than guessing for a
year it does not hold.

Nothing here tells anyone whether to file, how to file, or what to do about an
exposure. It says which obligations a position of this shape triggers, and that
a qualified professional should handle them.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

log = logging.getLogger(__name__)

ENGINE_VERSION = "diagnostic_obligations:v1"

# Year the thresholds below apply to. A request for another year is refused.
SUPPORTED_YEARS = frozenset({2024, 2025, 2026})


@dataclass(frozen=True)
class Obligation:
    code: str
    title: str
    corridor: str
    trigger: str
    threshold_note: str
    source: str


# US obligations for a US-resident holder of foreign assets.
_US: tuple[Obligation, ...] = (
    Obligation(
        code="fbar",
        title="FBAR (FinCEN Form 114)",
        corridor="us",
        trigger="aggregate_foreign_accounts_over_10000_usd_at_any_point",
        threshold_note="Aggregate value of all foreign financial accounts exceeding "
                       "USD 10,000 at any point in the year.",
        source="31 CFR 1010.350; FinCEN Form 114 instructions",
    ),
    Obligation(
        code="form_8938",
        title="Form 8938 (Statement of Specified Foreign Financial Assets)",
        corridor="us",
        trigger="specified_foreign_assets_over_filing_threshold",
        threshold_note="Thresholds vary by filing status and whether the taxpayer "
                       "lives abroad; the lowest is USD 50,000 at year end.",
        source="IRC s.6038D; Form 8938 instructions",
    ),
    Obligation(
        code="form_8621",
        title="Form 8621 (Passive Foreign Investment Company)",
        corridor="us",
        trigger="holds_any_pfic",
        threshold_note="Generally one form per PFIC per year. Indian mutual funds "
                       "are ordinarily PFICs.",
        source="IRC s.1291-1298; Form 8621 instructions",
    ),
    Obligation(
        code="form_1116",
        title="Form 1116 (Foreign Tax Credit)",
        corridor="us",
        trigger="foreign_tax_paid_on_income",
        threshold_note="Relevant where Indian tax has been withheld or paid and a "
                       "credit against US tax may be available.",
        source="IRC s.901; Form 1116 instructions",
    ),
)

# Residence-country obligations.
#
# The UK entry that matters most is the non-reporting offshore fund rule. It is
# the UK's analogue of the PFIC trap and catches the same people for the same
# reason: an Indian mutual fund will almost never have applied for UK reporting
# fund status, so a gain on disposal is an "offshore income gain" taxed at
# income tax rates rather than the lower capital gains rates, with no annual
# exempt amount. Holders discover this at disposal, exactly as US holders
# discover PFIC.
_RESIDENCE: dict[str, tuple[Obligation, ...]] = {
    "nl": (
        Obligation(
            code="nl_box3",
            title="Netherlands Box 3 declaration",
            corridor="nl",
            trigger="holds_investment_assets_as_nl_resident",
            threshold_note="Worldwide investment assets are declarable above the "
                           "tax-free allowance. Assets are reported at their value "
                           "on 1 January of the tax year.",
            source="Wet inkomstenbelasting 2001, hoofdstuk 5",
        ),
        Obligation(
            code="nl_box3_2028",
            title="Box 3 transition to actual return (from 2028)",
            corridor="nl",
            trigger="holds_investment_assets_as_nl_resident",
            threshold_note="From 1 January 2028 the deemed-return basis is replaced "
                           "by tax on actual return. Records sufficient to compute "
                           "real gains, income and costs become necessary in a way "
                           "they are not under the current regime.",
            source="Wet werkelijk rendement box 3 (passed Tweede Kamer 12 Feb 2026; "
                   "Eerste Kamer passage and final parameters outstanding)",
        ),
        Obligation(
            code="nl_foreign_assets",
            title="Foreign assets within the Dutch return",
            corridor="nl",
            trigger="holds_assets_outside_nl",
            threshold_note="Non-Dutch holdings are declared within Box 3; double "
                           "taxation relief may apply under the relevant treaty.",
            source="Belastingdienst guidance on buitenlands vermogen",
        ),
    ),
    "uk": (
        Obligation(
            code="uk_non_reporting_fund",
            title="Non-reporting offshore fund (offshore income gain)",
            corridor="uk",
            trigger="holds_offshore_fund_without_uk_reporting_status",
            threshold_note="A gain on disposing of a fund without UK reporting fund "
                           "status is charged to income tax rather than capital "
                           "gains tax, and the capital gains annual exempt amount "
                           "does not apply. Indian mutual funds rarely hold this "
                           "status.",
            source="Offshore Funds (Tax) Regulations 2009; HMRC IFM12000",
        ),
        Obligation(
            code="uk_sa106",
            title="Self Assessment foreign pages (SA106)",
            corridor="uk",
            trigger="holds_foreign_income_or_gains_as_uk_resident",
            threshold_note="Foreign income and gains are reportable, with foreign "
                           "tax credit relief claimed on the same pages.",
            source="HMRC SA106 notes",
        ),
        Obligation(
            code="uk_sa108",
            title="Self Assessment capital gains pages (SA108)",
            corridor="uk",
            trigger="disposals_above_reporting_threshold",
            threshold_note="Required where chargeable gains exceed the annual exempt "
                           "amount, or where disposal proceeds exceed the reporting "
                           "threshold even if no tax is due.",
            source="HMRC SA108 notes",
        ),
        Obligation(
            code="uk_fig",
            title="Foreign income and gains regime for new arrivals",
            corridor="uk",
            trigger="recently_uk_resident_after_period_abroad",
            threshold_note="The remittance basis was abolished from 6 April 2025 and "
                           "replaced by a four-year regime for qualifying new "
                           "arrivals. Whether it applies depends on the preceding "
                           "years of non-residence.",
            source="Finance Act 2025; HMRC guidance on the FIG regime",
        ),
    ),
}


def assess(
    *,
    residence_country: str,
    tax_year: int,
    foreign_account_peak_value: float,
    foreign_assets_year_end_value: float,
    holds_pfic: bool,
    foreign_tax_paid: float,
    holds_non_reporting_offshore_fund: bool = False,
    recently_arrived: bool = False,
    disposals_in_year: float = 0.0,
) -> dict:
    """Which reporting obligations a position of this shape triggers.

    Always returns ``{"ok": bool, ...}``; never raises. Thresholds are applied
    only for years the table covers — a request outside it is refused rather
    than answered with last year's numbers.
    """
    try:
        if tax_year not in SUPPORTED_YEARS:
            return {
                "ok": False,
                "error": "tax_year_not_supported",
                "supported": sorted(SUPPORTED_YEARS),
                "hint": "Thresholds are held per year; we do not carry them forward.",
            }

        residence = (residence_country or "").strip().lower()
        triggered: list[dict] = []
        not_triggered: list[dict] = []

        def record(obligation: Obligation, fires: bool, because: str) -> None:
            entry = {
                "code": obligation.code,
                "title": obligation.title,
                "corridor": obligation.corridor,
                "threshold_note": obligation.threshold_note,
                "source": obligation.source,
                "because": because,
            }
            (triggered if fires else not_triggered).append(entry)

        # US obligations apply to a US-resident holder.
        if residence == "us":
            fbar, f8938, f8621, f1116 = _US
            record(
                fbar,
                foreign_account_peak_value > 10_000,
                f"Foreign accounts peaked at {foreign_account_peak_value:,.0f} during the year.",
            )
            record(
                f8938,
                foreign_assets_year_end_value >= 50_000,
                f"Specified foreign assets at year end were {foreign_assets_year_end_value:,.0f}. "
                "The applicable threshold depends on filing status and residence abroad.",
            )
            record(f8621, holds_pfic, "One or more holdings are PFICs." if holds_pfic
                   else "No PFIC holdings were identified.")
            record(
                f1116,
                foreign_tax_paid > 0,
                f"Foreign tax of {foreign_tax_paid:,.0f} was recorded as paid or withheld.",
            )

        # Residence-country side. Most entries fire on residence alone; the UK
        # ones that depend on facts about the holdings are keyed individually,
        # because reporting everything as triggered would make the list useless.
        conditional = {
            "uk_non_reporting_fund": (
                holds_non_reporting_offshore_fund,
                "One or more holdings appear to be offshore funds without UK "
                "reporting status."
                if holds_non_reporting_offshore_fund
                else "No non-reporting offshore fund was identified.",
            ),
            "uk_fig": (
                recently_arrived,
                "Recently UK resident after a period abroad."
                if recently_arrived
                else "Not flagged as a recent arrival.",
            ),
            "uk_sa108": (
                disposals_in_year > 0,
                f"Disposals of {disposals_in_year:,.0f} were recorded in the year."
                if disposals_in_year > 0
                else "No disposals were recorded in the year.",
            ),
        }
        for obligation in _RESIDENCE.get(residence, ()):
            fires, because = conditional.get(
                obligation.code,
                (True, f"Resident in {residence.upper()} holding investment assets."),
            )
            record(obligation, fires, because)

        if residence != "us" and residence not in _RESIDENCE:
            return {
                "ok": False,
                "error": "residence_country_not_supported",
                "supported": ["us"] + sorted(_RESIDENCE),
            }

        return {
            "ok": True,
            "engine_version": ENGINE_VERSION,
            "tax_year": tax_year,
            "residence_country": residence.upper(),
            "triggered": triggered,
            "not_triggered": not_triggered,
            "triggered_count": len(triggered),
            "caveat": (
                "This identifies obligations a position of this shape ordinarily "
                "triggers. It is not a determination that any particular form is "
                "required in your case, and it does not prepare or file anything. "
                "A qualified tax professional should confirm and handle these."
            ),
        }
    except Exception as exc:
        log.exception("obligations.assess failed: %s", exc)
        return {"ok": False, "error": str(exc)}

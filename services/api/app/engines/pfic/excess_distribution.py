"""The section 1291 default regime.

What makes this regime punitive is not the rate — it is the deferral fiction.
Gain on disposing of a PFIC is spread evenly across every day it was held; the
slice landing in the current year is ordinary income, and every slice landing in
an earlier year is taxed as though it had been underpaid tax for that year, at
that year's highest ordinary rate, carrying interest from that year's filing
deadline to this one. A holding kept fifteen years therefore pays fifteen
staggered deemed underpayments, the oldest of which has compounded the longest.

Everything here is pure and produces a year-by-year derivation, because the
output has to be checkable line by line by a tax professional and by the person
whose money it concerns. A single total would be unauditable.

**Not modelled** (deliberate, and stated in the result so it cannot be mistaken
for completeness): state and local tax; the net investment income tax; foreign
tax credits for Indian tax paid; the distribution history that determines
whether a *distribution* is an excess distribution at all (this module handles
dispositions); currency conversion; and any QEF or mark-to-market election,
which are handled separately.
"""

from __future__ import annotations

import logging
from datetime import date, timedelta

from . import rates
from .holding_period import Lot, allocate_ratably, split_proceeds_across_lots

log = logging.getLogger(__name__)

ENGINE_VERSION = "pfic_excess_distribution:v1"

# The interest charge runs between filing deadlines, not calendar year ends.
_FILING_MONTH = 4
_FILING_DAY = 15
# IRS daily compounding convention. Flagged for reviewer confirmation.
_DAYS_PER_YEAR = 365.0


def filing_due_date(tax_year: int) -> date:
    """Due date of the return for ``tax_year`` (holiday shifts ignored)."""
    return date(tax_year + 1, _FILING_MONTH, _FILING_DAY)


def _compound_daily(principal: float, start: date, end: date) -> tuple[float, list[dict]]:
    """Compound ``principal`` daily at the quarterly section 6621 rate.

    Walks quarter by quarter rather than day by day, applying
    ``(1 + rate/365) ** days_in_quarter``. Returns the interest accrued and a
    per-quarter trace so the charge can be audited.
    """
    if end <= start or principal <= 0:
        return 0.0, []

    balance = principal
    trace: list[dict] = []
    cursor = start

    while cursor < end:
        year, quarter = rates.quarter_of(cursor)
        quarter_end_month = quarter * 3
        if quarter_end_month == 12:
            next_quarter_start = date(year + 1, 1, 1)
        else:
            next_quarter_start = date(year, quarter_end_month + 1, 1)
        segment_end = min(next_quarter_start, end)

        days = (segment_end - cursor).days
        rate = rates.underpayment_rate(year, quarter)
        if rate is None:
            # coverage_gaps() should have refused before reaching here.
            raise ValueError(f"missing underpayment rate for {year}Q{quarter}")

        opening = balance
        balance *= (1.0 + rate / _DAYS_PER_YEAR) ** days
        trace.append(
            {
                "period": f"{year}Q{quarter}",
                "days": days,
                "annual_rate": rate,
                "opening_balance": round(opening, 2),
                "closing_balance": round(balance, 2),
            }
        )
        cursor = segment_end

    return balance - principal, trace


def compute_disposition(
    lots: list[Lot],
    units_sold: float,
    price_per_unit: float,
    disposition_date: date,
    current_year_marginal_rate: float | None = None,
) -> dict:
    """Section 1291 consequences of disposing of PFIC units.

    Always returns ``{"ok": bool, ...}``; never raises.
    """
    try:
        if not lots:
            return {"ok": False, "error": "no_lots"}
        for lot in lots:
            problem = lot.validate()
            if problem:
                return {"ok": False, "error": problem}
        if units_sold <= 0:
            return {"ok": False, "error": "units_sold_must_be_positive"}
        if price_per_unit < 0:
            return {"ok": False, "error": "price_must_not_be_negative"}

        total_units = sum(lot.units for lot in lots)
        if units_sold > total_units + 1e-9:
            return {"ok": False, "error": "units_sold_exceeds_units_held"}

        earliest = min(lot.acquired for lot in lots)
        if disposition_date <= earliest:
            return {"ok": False, "error": "disposition_not_after_acquisition"}

        # Refuse rather than assume a rate we do not hold.
        gaps = rates.coverage_gaps(earliest, filing_due_date(disposition_date.year))
        if gaps:
            return {
                "ok": False,
                "error": "rate_coverage_gap",
                "missing": gaps[:12],
                "missing_count": len(gaps),
                "hint": "extend app/engines/pfic/rates.py from the governing revenue rulings",
            }

        disposition_year = disposition_date.year
        current_rate = (
            current_year_marginal_rate
            if current_year_marginal_rate is not None
            else rates.top_ordinary_rate(disposition_year)
        )
        if current_rate is None:
            return {"ok": False, "error": "rate_coverage_gap", "missing": [f"top_ordinary_rate:{disposition_year}"]}

        allocation = split_proceeds_across_lots(lots, units_sold, price_per_unit)
        by_year: dict[int, float] = {}
        total_gain = 0.0
        total_proceeds = 0.0
        total_basis = 0.0
        loss_lots = 0

        for lot, units, basis in allocation:
            proceeds = units * price_per_unit
            gain = proceeds - basis
            total_proceeds += proceeds
            total_basis += basis
            if gain <= 0:
                # A loss is not an excess distribution and is not allocated.
                loss_lots += 1
                continue
            total_gain += gain
            for year, amount in allocate_ratably(gain, lot.acquired, disposition_date).items():
                by_year[year] = by_year.get(year, 0.0) + amount

        if total_gain <= 0:
            return {
                "ok": True,
                "engine_version": ENGINE_VERSION,
                "rates_version": rates.RATES_VERSION,
                "review_status": rates.REVIEW_STATUS,
                "total_proceeds": round(total_proceeds, 2),
                "total_basis": round(total_basis, 2),
                "total_gain": round(total_gain, 2),
                "deferred_tax": 0.0,
                "interest_charge": 0.0,
                "current_year_tax": 0.0,
                "total_charge": 0.0,
                "share_of_gain_consumed": None,
                "years": [],
                "note": "No gain: section 1291 allocation does not apply to a loss.",
                "not_modelled": _NOT_MODELLED,
                "sources": rates.sources(),
            }

        disposition_due = filing_due_date(disposition_year)
        years: list[dict] = []
        deferred_tax = 0.0
        interest_total = 0.0
        current_year_tax = 0.0

        for year in sorted(by_year):
            amount = by_year[year]
            if year >= disposition_year:
                # Current-year slice: ordinary income, no interest charge.
                tax = amount * current_rate
                current_year_tax += tax
                years.append(
                    {
                        "year": year,
                        "allocated": round(amount, 2),
                        "treatment": "current_year_ordinary",
                        "rate": current_rate,
                        "tax": round(tax, 2),
                        "interest": 0.0,
                        "interest_trace": [],
                    }
                )
                continue

            year_rate = rates.top_ordinary_rate(year)
            if year_rate is None:
                return {"ok": False, "error": "rate_coverage_gap", "missing": [f"top_ordinary_rate:{year}"]}

            tax = amount * year_rate
            interest, trace = _compound_daily(tax, filing_due_date(year), disposition_due)
            deferred_tax += tax
            interest_total += interest
            years.append(
                {
                    "year": year,
                    "allocated": round(amount, 2),
                    "treatment": "prior_year_deferred",
                    "rate": year_rate,
                    "tax": round(tax, 2),
                    "interest": round(interest, 2),
                    "interest_from": filing_due_date(year).isoformat(),
                    "interest_to": disposition_due.isoformat(),
                    "interest_trace": trace,
                }
            )

        # Publish rounded components, then derive the ratio from those same
        # published numbers. Someone checking the arithmetic by hand off the
        # displayed figures must arrive at the displayed ratio; a ratio taken
        # from unrounded internals would not reproduce, which for an auditable
        # derivation is a defect rather than a rounding detail.
        deferred_tax = round(deferred_tax, 2)
        interest_total = round(interest_total, 2)
        current_year_tax = round(current_year_tax, 2)
        total_gain = round(total_gain, 2)
        total_charge = round(deferred_tax + interest_total + current_year_tax, 2)

        return {
            "ok": True,
            "engine_version": ENGINE_VERSION,
            "rates_version": rates.RATES_VERSION,
            "review_status": rates.REVIEW_STATUS,
            "disposition_date": disposition_date.isoformat(),
            "total_proceeds": round(total_proceeds, 2),
            "total_basis": round(total_basis, 2),
            "total_gain": total_gain,
            "lots_with_losses": loss_lots,
            "deferred_tax": deferred_tax,
            "interest_charge": interest_total,
            "current_year_tax": current_year_tax,
            "total_charge": total_charge,
            "share_of_gain_consumed": round(total_charge / total_gain, 4),
            "years": years,
            "not_modelled": _NOT_MODELLED,
            "sources": rates.sources(),
        }

    except Exception as exc:
        log.exception("compute_disposition failed: %s", exc)
        return {"ok": False, "error": str(exc)}


_NOT_MODELLED: list[str] = [
    "state_and_local_tax",
    "net_investment_income_tax",
    "foreign_tax_credit_for_indian_tax",
    "distribution_history_excess_distribution_test",
    "currency_conversion_inr_usd",
    "qef_election",
    "mark_to_market_election",
    "specific_identification_of_lots",
]

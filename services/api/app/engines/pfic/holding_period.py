"""Lots and the ratable day-by-day allocation that section 1291 turns on.

Two pieces, both pure:

- :class:`Lot` — one acquisition. A SIP is not one holding; it is one lot per
  instalment, each with its own holding period. Treating a five-year SIP as a
  single lot dated at the first instalment would materially overstate the
  interest charge, so lots are the unit throughout.
- :func:`allocate_ratably` — spreads an amount evenly across every day in the
  holding period and sums by calendar year. That per-day spread is what makes
  the regime punitive on long holdings: the earlier the days, the older the
  deemed tax and the longer the interest runs.

**Convention flagged for review:** the holding period is taken as the day after
acquisition through the disposition date inclusive. That follows the ordinary
holding-period rule, but the boundary treatment under section 1291 is exactly
the kind of detail a reviewer should confirm rather than inherit from this
comment.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta


@dataclass(frozen=True)
class Lot:
    """One acquisition of units."""

    acquired: date
    units: float
    cost: float

    def validate(self) -> str | None:
        if self.units <= 0:
            return "units_must_be_positive"
        if self.cost < 0:
            return "cost_must_not_be_negative"
        return None


def holding_period_days(acquired: date, disposed: date) -> int:
    """Days in the holding period; 0 if disposed on or before acquisition."""
    return max(0, (disposed - acquired).days)


def holding_period_bounds(acquired: date, disposed: date) -> tuple[date, date] | None:
    """First and last day of the holding period, or None if it is empty."""
    if holding_period_days(acquired, disposed) <= 0:
        return None
    return acquired + timedelta(days=1), disposed


def allocate_ratably(amount: float, acquired: date, disposed: date) -> dict[int, float]:
    """Spread ``amount`` evenly per day, returning totals by calendar year.

    The result sums to ``amount`` up to floating point. Days are counted per
    year rather than the amount being apportioned by year length, so leap years
    and partial years fall out correctly.
    """
    bounds = holding_period_bounds(acquired, disposed)
    if bounds is None or amount == 0:
        return {}

    first, last = bounds
    total_days = (last - first).days + 1
    per_day = amount / total_days

    by_year: dict[int, float] = {}
    cursor = first
    while cursor <= last:
        year_end = date(cursor.year, 12, 31)
        segment_end = min(year_end, last)
        days = (segment_end - cursor).days + 1
        by_year[cursor.year] = by_year.get(cursor.year, 0.0) + per_day * days
        cursor = segment_end + timedelta(days=1)

    return by_year


def split_proceeds_across_lots(
    lots: list[Lot], units_sold: float, price_per_unit: float
) -> list[tuple[Lot, float, float]]:
    """Apply units sold against lots first-in-first-out.

    Returns (lot, units_from_this_lot, cost_basis_of_those_units). FIFO is the
    default ordering absent a specific identification; a reviewer should
    confirm whether the product should also offer specific identification,
    which changes the answer materially for a long SIP.
    """
    remaining = units_sold
    allocation: list[tuple[Lot, float, float]] = []

    for lot in sorted(lots, key=lambda item: item.acquired):
        if remaining <= 0:
            break
        take = min(lot.units, remaining)
        if take <= 0:
            continue
        unit_cost = lot.cost / lot.units if lot.units else 0.0
        allocation.append((lot, take, unit_cost * take))
        remaining -= take

    return allocation

"""Statutory rate tables for the section 1291 computation.

These are **data, not logic**, and they are deliberately kept in one small file
so a tax professional can verify them without reading any of the algorithm.
Two tables are needed:

1. the highest ordinary income rate in effect for each year, applied to the
   portion of an excess distribution allocated to that year; and
2. the section 6621 underpayment rate, set quarterly and compounded daily, used
   for the interest charge on those prior-year amounts.

**Coverage is deliberately incomplete.** Rather than interpolate, guess, or
carry a stale rate forward, an uncovered period is a hard failure: see
:func:`coverage_gaps`, which the engine calls before computing anything. A
calculator that quietly assumed a rate would be worse than one that refuses,
because the wrong number is indistinguishable from the right one to the person
reading it.

Every entry carries its source in ``_SOURCES``. Filling the remaining quarters
is a bounded, checkable task for the reviewer, and the shape below is the
specification for it.
"""

from __future__ import annotations

from datetime import date

# ---------------------------------------------------------------------------
# Review gate
# ---------------------------------------------------------------------------
# Flipped to "reviewed" only when a qualified US tax professional has signed off
# on BOTH tables and the algorithm in excess_distribution.py, against worked
# examples. The public route refuses to serve results while this is unreviewed.
REVIEW_STATUS = "unreviewed"
REVIEW_SIGNOFF: dict[str, str] = {}

RATES_VERSION = "pfic_rates:v1-provisional"


# ---------------------------------------------------------------------------
# Highest ordinary income rate, individual filers, US federal
# ---------------------------------------------------------------------------
TOP_ORDINARY_RATE_BY_YEAR: dict[int, float] = {
    **{year: 0.396 for year in range(1993, 2001)},
    2001: 0.391,
    2002: 0.386,
    **{year: 0.35 for year in range(2003, 2013)},
    **{year: 0.396 for year in range(2013, 2018)},
    **{year: 0.37 for year in range(2018, 2027)},
}

# ---------------------------------------------------------------------------
# Section 6621 underpayment rate (non-corporate), by (year, quarter)
# ---------------------------------------------------------------------------
# PROVISIONAL AND INCOMPLETE. Only quarters that can be sourced are listed;
# everything else is intentionally absent so coverage_gaps() will refuse.
SECTION_6621_UNDERPAYMENT_BY_QUARTER: dict[tuple[int, int], float] = {
    (2020, 1): 0.05, (2020, 2): 0.05, (2020, 3): 0.03, (2020, 4): 0.03,
    (2021, 1): 0.03, (2021, 2): 0.03, (2021, 3): 0.03, (2021, 4): 0.03,
    (2022, 1): 0.03, (2022, 2): 0.04, (2022, 3): 0.05, (2022, 4): 0.06,
    (2023, 1): 0.07, (2023, 2): 0.07, (2023, 3): 0.07, (2023, 4): 0.08,
    (2024, 1): 0.08, (2024, 2): 0.08, (2024, 3): 0.08, (2024, 4): 0.08,
}

_SOURCES: dict[str, str] = {
    "TOP_ORDINARY_RATE_BY_YEAR": (
        "IRC s.1 as amended; TCJA (2017) set 37% from 2018, made permanent by "
        "the 2025 reconciliation act. REQUIRES REVIEWER CONFIRMATION, "
        "particularly the 2026 entry."
    ),
    "SECTION_6621_UNDERPAYMENT_BY_QUARTER": (
        "IRC s.6621(a)(2): federal short-term rate plus 3 points, announced "
        "quarterly by IRS revenue ruling. Table is PROVISIONAL and covers "
        "2020-2024 only. Reviewer to supply remaining quarters from the "
        "governing revenue rulings."
    ),
}


def is_reviewed() -> bool:
    """True only after a qualified reviewer has signed off."""
    return REVIEW_STATUS == "reviewed"


def top_ordinary_rate(year: int) -> float | None:
    """Highest ordinary rate for ``year``, or None if not covered."""
    return TOP_ORDINARY_RATE_BY_YEAR.get(int(year))


def underpayment_rate(year: int, quarter: int) -> float | None:
    """Section 6621 underpayment rate for a quarter, or None if not covered."""
    return SECTION_6621_UNDERPAYMENT_BY_QUARTER.get((int(year), int(quarter)))


def quarter_of(day: date) -> tuple[int, int]:
    return day.year, (day.month - 1) // 3 + 1


def coverage_gaps(start: date, end: date) -> list[str]:
    """Every rate this period needs and does not have.

    Returned as human-readable strings so the failure names exactly what is
    missing rather than saying "unsupported period".
    """
    gaps: list[str] = []
    if end < start:
        return ["invalid_period"]

    for year in range(start.year, end.year + 1):
        if top_ordinary_rate(year) is None:
            gaps.append(f"top_ordinary_rate:{year}")

    cursor_year, cursor_quarter = quarter_of(start)
    end_year, end_quarter = quarter_of(end)
    while (cursor_year, cursor_quarter) <= (end_year, end_quarter):
        if underpayment_rate(cursor_year, cursor_quarter) is None:
            gaps.append(f"underpayment_rate:{cursor_year}Q{cursor_quarter}")
        cursor_quarter += 1
        if cursor_quarter > 4:
            cursor_year, cursor_quarter = cursor_year + 1, 1

    return gaps


def sources() -> dict[str, str]:
    """Provenance for both tables, surfaced in the result derivation."""
    return dict(_SOURCES)

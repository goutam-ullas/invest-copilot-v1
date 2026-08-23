"""Section 1291 PFIC computation for Indian mutual fund holdings.

The tables in ``rates`` and the algorithm in ``excess_distribution`` are
UNREVIEWED until a qualified US tax professional signs off. Callers that
present results to a person must check ``rates.is_reviewed()`` first.
"""

from __future__ import annotations

from . import rates
from .excess_distribution import ENGINE_VERSION, compute_disposition, filing_due_date
from .holding_period import Lot, allocate_ratably, holding_period_days

__all__ = [
    "ENGINE_VERSION",
    "Lot",
    "allocate_ratably",
    "compute_disposition",
    "filing_due_date",
    "holding_period_days",
    "rates",
]

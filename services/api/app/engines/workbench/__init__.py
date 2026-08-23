"""Backtesting workbench with anti-overfitting rails.

The differentiator is not the backtest — it is that the machinery makes it
harder to fool yourself rather than easier: the hypothesis is sealed before any
result exists, the out-of-sample split is enforced rather than offered, and the
significance bar tightens with every variant of the same idea.
"""

from __future__ import annotations

from .backtest import ENGINE_VERSION, admitted_universe, run_backtest
from .multiplicity import (
    FAMILY_ALPHA,
    describe_penalty,
    expected_false_positives,
    holm_threshold,
    is_exhausted,
    probability_any_false_positive,
)
from .preregistration import (
    count_family_variants,
    family_history,
    family_key,
    preregister,
    record_run,
)

__all__ = [
    "ENGINE_VERSION",
    "FAMILY_ALPHA",
    "admitted_universe",
    "count_family_variants",
    "describe_penalty",
    "expected_false_positives",
    "family_history",
    "family_key",
    "holm_threshold",
    "is_exhausted",
    "preregister",
    "probability_any_false_positive",
    "record_run",
    "run_backtest",
]

"""Benchmarks that differ from the strategy in ONE dimension at a time.

WHY THIS FILE EXISTS
    The suite reports against `BH TQQQ` (74.5% vol), `BH SQQQ`, and the Nasdaq
    index 1x (25% vol), while the book itself runs at ~16% vol. Those references
    differ from the strategy in TWO ways at once -- direction AND risk sizing --
    so the comparison cannot say which one produced the result. It attributes the
    entire volatility reduction to the strategy when vol targeting alone delivers
    most of it.

    That matters here specifically, because the suite's own randomised-direction
    test already says the directional edge is modest: best rule 0.474 against a
    best-of-10 noise ceiling of 0.338, well below the 0.80 headline. And the
    README concedes "Most of the Sharpe comes from" book-level sizing.

    `vol_targeted_long` closes the gap: same instruments, same costs, same
    volatility target, and NO directional signal. Whatever the suite scores above
    it is what the ten rules actually contribute.

SIZE OFF THE INSTRUMENT, NOT THE INDEX
    The first version of this sized exposure off index volatility while trading a
    3x fund, so it landed at ~42% realised vol instead of the 15% target and was
    not a like-for-like benchmark at all. Realised vol must be measured on the
    series actually being held.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

import backtest as B

DEFAULT_TARGET = 0.15
DEFAULT_LOOKBACK = 20


def vol_targeted_long(panel: pd.DataFrame, target: float = DEFAULT_TARGET,
                      lookback: int = DEFAULT_LOOKBACK, cap: float = 1.0) -> pd.Series:
    """Always long TQQQ, exposure = target / realised instrument vol. No signal.

    The null for any claim that the rules add risk-adjusted return.
    """
    rv = panel["r_tqqq"].rolling(lookback).std() * np.sqrt(B.TRADING_DAYS)
    return (target / rv.replace(0, np.nan)).clip(0.0, cap).fillna(0.0)


def vol_targeted_index(panel: pd.DataFrame, target: float = DEFAULT_TARGET,
                       lookback: int = DEFAULT_LOOKBACK) -> pd.Series:
    """Unlevered index at the same vol target — the cheapest way to buy the same
    risk. Reported because a 3x fund has to beat it to justify its financing."""
    rv = panel["r_idx"].rolling(lookback).std() * np.sqrt(B.TRADING_DAYS)
    return (target / rv.replace(0, np.nan)).fillna(0.0)


def rows(panel: pd.DataFrame, rf_d: pd.Series, target: float = DEFAULT_TARGET,
         cost_bps: float | None = None) -> list[dict]:
    """Benchmark rows on the same panel, costs and metric as every strategy."""
    kw = {} if cost_bps is None else {"cost_bps": cost_bps}
    out = []
    # Only the null. run.py already emits BH TQQQ / BH SQQQ / index; duplicating
    # them here would put the same row in the table twice.
    for label, sig in (
        (f"NULL vol-targeted LONG-ONLY @{target:.0%} (no signal)",
         vol_targeted_long(panel, target)),
    ):
        m = B.metrics(B.run(sig, panel, rf_d, **kw), rf_d, label)
        m["kind"] = "benchmark"
        out.append(m)
    return out

# app/evals/price_source.py
"""Which price column a pod may read, and the rule that stops the dividend bug coming back.

`market_price_daily.close` is SPLIT-adjusted only. Every ETF pod built BOTH its signal and its
realized return from it, so every one was dividend-blind: TLT missing 3.44%/yr, HYG 6.31%/yr, with
GLD (no dividend) missing ~0 as the control. `close_tr` is the total-return column that fixes it.

THE ONE RULE: **NULL MUST STAY NULL.** A pod whose instrument has no `close_tr` coverage must
produce NOTHING for that instrument — it must never silently fall back to `close`. A fallback would
reintroduce exactly the defect this column exists to fix, minus the tell: the pod would still run,
still produce a plausible Sharpe, and nobody would know which instruments were dividend-blind.

Refusing is the safe direction here because the failure is LOUD — an uncovered instrument drops out
of the book and the coverage check below says which, rather than quietly contributing a wrong
return.

    from .price_source import TR_SELECT, coverage_report
"""
from __future__ import annotations

import logging

from sqlalchemy import text

log = logging.getLogger(__name__)

# The column every ETF/macro pod must read, and the predicate that enforces the no-fallback rule.
TR_COLUMN = "close_tr"
TR_NOT_NULL = "close_tr IS NOT NULL"


def coverage_report(conn, symbols) -> dict:
    """{symbol: n_rows_with_close_tr} plus the uncovered list. Call this before trusting a backtest:
    a pod silently missing half its sleeve looks like a pod with a different signal. Never raises."""
    out: dict = {"covered": {}, "uncovered": []}
    for s in symbols:
        try:
            n = conn.execute(text(
                f"SELECT COUNT(*) FROM market_price_daily WHERE symbol=:s AND region='us' "
                f"AND {TR_NOT_NULL}"), {"s": s}).scalar() or 0
        except Exception as e:  # noqa: BLE001
            log.warning("coverage_report(%s) failed: %s", s, e)
            n = 0
        if n:
            out["covered"][s] = int(n)
        else:
            out["uncovered"].append(s)
    out["n_covered"] = len(out["covered"])
    out["n_uncovered"] = len(out["uncovered"])
    return out


def assert_covered(conn, symbols, *, who: str) -> None:
    """Log LOUDLY when a pod's instruments lack total-return coverage.

    Deliberately a log rather than a raise: pods must never raise to their caller (house rule). But
    an uncovered instrument silently vanishing from a book is precisely how the dividend bug hid for
    as long as it did, so it gets a WARNING with the symbols named."""
    rep = coverage_report(conn, symbols)
    if rep["uncovered"]:
        log.warning("%s: NO close_tr coverage for %s — these instruments will be ABSENT from the "
                    "book rather than dividend-blind. Backfill them (scripts/backfill_close_tr.py) "
                    "before quoting any figure from this pod.", who, rep["uncovered"])

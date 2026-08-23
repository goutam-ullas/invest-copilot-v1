# app/engines/excess_vol.py
"""Per-name sigma of EXCESS daily returns — the band's volatility source.

WHY EXCESS AND NOT TOTAL
    The scorer measures a name against a benchmark (`analyst_calibration` scores
    `excess_return_*`). A band sized on TOTAL volatility would be too wide: it
    includes the market moves the excess return has already removed. Sizing the
    band on the volatility of the same series the scorer uses is the only
    internally consistent choice.

WHY NOT THE EXISTING idio_vol COLUMNS
    `forecast_distributions.idio_vol_daily` is populated on 13 of 204 rows and
    `forecast_ledger.idio_vol_at_publish` on 64 of 5,659. Joined to the XE
    universe that is **11% coverage** — a band computable for one name in nine is
    not a band. Price history gives 98/98. Measured 2026-08-22; if those columns
    ever fill in, they are the better source (genuinely idiosyncratic rather than
    benchmark-relative) and this should defer to them.

CALIBRATION CHECK, worth keeping
    Median annualised excess sigma over the XE universe implies a 3-month band of
    roughly ±11–13%. Measured independently from 1,659 realised outcomes, the band
    that captures 50% of |excess 3m moves| is **±11.2%**. Two different routes,
    same answer — which is a reason to trust both.
"""
from __future__ import annotations

import logging
import os
import statistics

from sqlalchemy import text

log = logging.getLogger(__name__)

EXCESS_VOL_VERSION = "excess-vol:v1"
BENCHMARK = os.getenv("EXCESS_VOL_BENCHMARK", "SPY")
LOOKBACK_DAYS = int(os.getenv("EXCESS_VOL_LOOKBACK_DAYS", "400"))
MIN_OBS = int(os.getenv("EXCESS_VOL_MIN_OBS", "60"))


def _closes(conn, symbol: str, anchor: str | None) -> dict:
    """Daily closes, PIT-filtered when an anchor is supplied.

    DIALECT NOTE: deliberately avoids `ts::date`, `now()` and `CAST(:x AS interval)`
    — all Postgres-only. The cutoff is computed in Python and passed as a plain
    string so the same query runs on SQLite. The first version used the PG forms;
    every SQLite test then threw, returned {}, and the tests expecting None passed
    for entirely the wrong reason while the ones expecting a value failed. A test
    suite that exercises an exception path is not exercising the module.
    """
    from datetime import date, datetime, timedelta

    if anchor:
        try:
            ref = datetime.fromisoformat(str(anchor)[:10]).date()
        except ValueError:
            ref = date.today()
    else:
        ref = date.today()
    lo = (ref - timedelta(days=LOOKBACK_DAYS)).isoformat()
    hi = ref.isoformat()
    try:
        rows = conn.execute(text(
            "SELECT ts, close FROM market_price_daily "
            "WHERE upper(symbol) = upper(:s) AND close > 0 "
            "  AND ts >= :lo AND ts <= :hi "
            "ORDER BY ts"
        ), {"s": symbol, "lo": lo, "hi": hi + " 23:59:59"}).fetchall()
    except Exception as e:
        log.warning("excess_vol: closes(%s) failed: %s", symbol, e)
        return {}
    out = {}
    for ts, close in rows:
        d = str(ts)[:10]
        out[d] = float(close)
    return out


def excess_daily_sigma(conn, symbol: str, *, anchor: str | None = None,
                       benchmark: str | None = None) -> float | None:
    """Sigma of daily (name return − benchmark return).

    Returns None when there is not enough overlapping history. A band that cannot
    be computed must be ABSENT — defaulting one would score a name against a
    number nobody chose, and `verdict_band` is built to accept None.
    """
    bench = (benchmark or BENCHMARK)
    px = _closes(conn, symbol, anchor)
    bx = _closes(conn, bench, anchor)
    if len(px) < MIN_OBS + 1 or len(bx) < MIN_OBS + 1:
        return None
    pd_, bd_ = sorted(px), sorted(bx)
    bret = {bd_[i]: bx[bd_[i]] / bx[bd_[i - 1]] - 1.0 for i in range(1, len(bd_))}
    ex = [(px[pd_[i]] / px[pd_[i - 1]] - 1.0) - bret[pd_[i]]
          for i in range(1, len(pd_)) if pd_[i] in bret]
    if len(ex) < MIN_OBS:
        return None
    try:
        return statistics.stdev(ex)
    except statistics.StatisticsError:
        return None


def describe() -> dict:
    return {"version": EXCESS_VOL_VERSION, "benchmark": BENCHMARK,
            "lookback_days": LOOKBACK_DAYS, "min_obs": MIN_OBS,
            "basis": "stdev of daily (name return - benchmark return)"}

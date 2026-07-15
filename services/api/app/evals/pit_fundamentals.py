# app/evals/pit_fundamentals.py
"""Point-in-time fundamentals — the leak-free replacement for build_pack's
structured evidence.

build_pack's growth/margin/quality fields were verified NON-PIT (identical across
as_of dates → they leak the future). This assembler computes the same family of
features strictly from `company_facts` rows that were FILED on or before the
anchor, reusing the already-PIT `_fact_series` helper (WHERE filed <= :anchor).

Every feature is a ratio/growth derived from the filed FY series, so as the anchor
moves forward and newer 10-Ks become visible, the features change — which the
`leak_audit` function asserts programmatically (a feature that does NOT change
across a multi-year anchor gap is flagged as a suspected leak, the exact failure
mode that inflated the comparative check to a bogus 0.56 within-sector IC).
"""
from __future__ import annotations

import logging
import math
from datetime import timedelta
from statistics import pstdev
from typing import Any

from sqlalchemy import bindparam, text

from ..engines.expectations import common
from .v4_fundamental_anchor_validation import (
    _fact_series,
    REVENUE_CONCEPTS,
    OPERATING_INCOME_CONCEPTS,
    DA_CONCEPTS,
    SHARES_CONCEPTS,
)

log = logging.getLogger(__name__)

# The features this assembler produces (used by leak_audit and callers).
FEATURE_KEYS = (
    "revenue_growth_1y", "revenue_cagr", "revenue_growth_std",
    "operating_margin_latest", "operating_margin_trend",
    "ebitda_margin_latest", "share_growth_annual",
)


def _round(x: float | None, n: int = 4) -> float | None:
    return round(x, n) if isinstance(x, (int, float)) and math.isfinite(x) else None


def pit_fundamentals(conn, *, symbol: str, anchor: str) -> dict[str, Any] | None:
    """As-of-anchor growth/margin/quality features (filed <= anchor). None if thin."""
    rev = _fact_series(conn, symbol=symbol, concepts=REVENUE_CONCEPTS, anchor=anchor)
    if len(rev) < 2:
        return None
    periods = [p for p, _ in rev]           # DESC by period_end
    rvals = [float(v) for _, v in rev]
    latest_rev = rvals[0]
    if latest_rev <= 0:
        return None

    rev_growth_1y = (rvals[0] / rvals[1] - 1.0) if rvals[1] > 0 else None
    span = len(rvals) - 1
    rev_cagr = ((rvals[0] / rvals[-1]) ** (1.0 / span) - 1.0) if rvals[-1] > 0 and span > 0 else None
    yoy = [rvals[i] / rvals[i + 1] - 1.0 for i in range(len(rvals) - 1) if rvals[i + 1] > 0]
    rev_growth_std = pstdev(yoy) if len(yoy) >= 2 else None

    oi = {p: float(v) for p, v in _fact_series(
        conn, symbol=symbol, concepts=OPERATING_INCOME_CONCEPTS, anchor=anchor)}
    da = {p: float(v) for p, v in _fact_series(
        conn, symbol=symbol, concepts=DA_CONCEPTS, anchor=anchor)}
    rev_by_period = {p: v for p, v in zip(periods, rvals)}

    op_margin_series = [(p, oi[p] / rev_by_period[p])
                        for p in periods
                        if p in oi and rev_by_period.get(p, 0) > 0]
    op_margin_latest = op_margin_series[0][1] if op_margin_series else None
    op_margin_trend = ((op_margin_series[0][1] - op_margin_series[-1][1])
                       if len(op_margin_series) >= 2 else None)

    ebitda_margin_latest = None
    if periods[0] in oi:
        ebitda_latest = oi[periods[0]] + abs(da.get(periods[0], 0.0))
        ebitda_margin_latest = ebitda_latest / latest_rev

    sh = _fact_series(conn, symbol=symbol, concepts=SHARES_CONCEPTS, anchor=anchor)
    share_growth_annual = None
    if len(sh) >= 2:
        s_new, s_old = float(sh[0][1]), float(sh[-1][1])
        yrs = len(sh) - 1
        if s_new > 0 and s_old > 0 and yrs > 0:
            share_growth_annual = (s_new / s_old) ** (1.0 / yrs) - 1.0  # + = dilution

    out = {
        "symbol": symbol.upper(),
        "anchor": str(anchor)[:10],
        "latest_period": periods[0],
        "n_fy_periods": len(rvals),
        "revenue_growth_1y": _round(rev_growth_1y),
        "revenue_cagr": _round(rev_cagr),
        "revenue_growth_std": _round(rev_growth_std),
        "operating_margin_latest": _round(op_margin_latest),
        "operating_margin_trend": _round(op_margin_trend),
        "ebitda_margin_latest": _round(ebitda_margin_latest),
        "share_growth_annual": _round(share_growth_annual),
    }
    return out


def leak_audit(conn, *, symbols: list[str], anchors: list[str]) -> dict[str, Any]:
    """Flag features that do NOT change across the anchor span (suspected leak).

    A genuinely PIT feature must move as newer filings become visible. If a
    feature is identical at the earliest and latest anchor for most symbols, it is
    almost certainly using latest-available (leaked) data.
    """
    lo, hi = min(anchors), max(anchors)
    per_symbol = []
    identical_counts = {k: 0 for k in FEATURE_KEYS}
    compared_counts = {k: 0 for k in FEATURE_KEYS}
    for sym in symbols:
        a = pit_fundamentals(conn, symbol=sym, anchor=lo)
        b = pit_fundamentals(conn, symbol=sym, anchor=hi)
        if not a or not b:
            continue
        row = {"symbol": sym, "latest_period_lo": a["latest_period"],
               "latest_period_hi": b["latest_period"], "identical": [], "changed": []}
        for k in FEATURE_KEYS:
            av, bv = a.get(k), b.get(k)
            if av is None and bv is None:
                continue
            compared_counts[k] += 1
            if av == bv:
                identical_counts[k] += 1
                row["identical"].append(k)
            else:
                row["changed"].append(k)
        per_symbol.append(row)
    # a feature is "suspected leak" if identical for a majority of comparable symbols
    verdict = {}
    for k in FEATURE_KEYS:
        n = compared_counts[k]
        ident = identical_counts[k]
        verdict[k] = {
            "compared": n, "identical": ident,
            "pct_identical": (ident / n) if n else None,
            "suspected_leak": (n > 0 and ident / n > 0.5),
        }
    any_leak = any(v["suspected_leak"] for v in verdict.values())
    return {
        "ok": True, "lo": lo, "hi": hi, "n_symbols": len(per_symbol),
        "pit_clean": not any_leak,
        "feature_verdict": verdict,
        "per_symbol": per_symbol,
    }


# --------------------------------------------------------------------------- #
# General PIT evaluation context (any anchor, any horizon)                     #
# --------------------------------------------------------------------------- #
def _price_asof(conn, symbol: str, region: str, day) -> float | None:
    r = conn.execute(text(
        "SELECT close FROM market_price_daily WHERE symbol=:s AND region=:r "
        "AND ts<=:d AND close IS NOT NULL ORDER BY ts DESC LIMIT 1"
    ), {"s": symbol.upper(), "r": region, "d": day}).fetchone()
    return float(r[0]) if r and r[0] is not None else None


def _sector_map(conn, symbols: list[str]) -> dict[str, str]:
    if not symbols:
        return {}
    stmt = text("SELECT symbol, sector FROM company_profiles WHERE UPPER(symbol) IN :s"
                ).bindparams(bindparam("s", expanding=True))
    rows = conn.execute(stmt, {"s": [x.upper() for x in symbols]}).fetchall()
    return {str(r[0]).upper(): (r[1] or "UNKNOWN") for r in rows}


def pit_context(conn, *, symbols: list[str], anchors: list[str],
                horizons: list[int], region: str = "us") -> dict[tuple[str, str], dict[str, Any]]:
    """Anchor/horizon-agnostic eval context computed from prices + profiles.

    Returns {(symbol, anchor): {spot, sector, realized_<h>d ...}} using
    market_price_daily (PIT) and company_profiles.sector (stable membership, not
    a leak). realized_<h>d is None when the anchor+h date is not yet resolved
    (beyond the latest available price), so unresolved horizons are simply
    dropped downstream rather than truncated. Replaces the SOTA-panel-only
    xe_iter_context so research can use new anchors and 90/270d horizons.
    """
    mx = conn.execute(text(
        "SELECT MAX(ts) FROM market_price_daily WHERE region=:r"), {"r": region}).scalar()
    latest = common._to_dt(str(mx)[:10]) if mx else None
    sect = _sector_map(conn, symbols)
    out: dict[tuple[str, str], dict[str, Any]] = {}
    for sym in symbols:
        for anchor in anchors:
            a = common._to_dt(anchor)
            if a is None:
                continue
            spot = _price_asof(conn, sym, region, a)
            if not spot or spot <= 0:
                continue
            meta: dict[str, Any] = {"spot": spot, "sector": sect.get(sym.upper(), "UNKNOWN")}
            for h in horizons:
                fut_day = a + timedelta(days=int(h))
                if latest is not None and fut_day > latest:
                    meta[f"realized_{int(h)}d"] = None       # not yet resolved
                    continue
                fut = _price_asof(conn, sym, region, fut_day)
                meta[f"realized_{int(h)}d"] = (fut / spot - 1.0) if fut else None
            out[(sym.upper(), str(anchor)[:10])] = meta
    return out

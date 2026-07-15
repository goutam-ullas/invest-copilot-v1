# app/evals/quant_signals.py
"""L1 — deterministic, point-in-time signal substrate (zero LLM).

Per (symbol, anchor) we compute a set of independent, mechanical features and
cross-sectionally z-score each one WITHIN the anchor (and, as a variant, within
(anchor, sector)). Every feature is strictly as-of-anchor:

  * technical   — price-only, from `market_price_daily` (close <= anchor). These
                  are inherently PIT because they read a price series that ends at
                  the anchor; they trivially change as the anchor moves.
  * fundamental — growth/quality via `pit_fundamentals` (company_facts filed <=
                  anchor). These pass the `leak_audit` "does it move with as_of?"
                  probe; anything flagged as a suspected leak is dropped upstream.
  * value       — earnings yield from PIT net income (filed <= anchor) over a PIT
                  market cap (as-of price x as-of shares). PIT by construction.

Directions are normalized so a HIGHER z is always more bullish (e.g. low-vol and
buybacks are sign-flipped). The output is a feature matrix
{(symbol, anchor): {feature: z}} that L2 (`quant_base`) combines into one signal.

No fitting happens here — this is a pure feature layer. Deterministic. No LLM.
"""
from __future__ import annotations

import logging
import math
from datetime import timedelta
from typing import Any

from sqlalchemy import text

from ..engines.expectations import common
from . import pit_fundamentals as pf
from .v4_fundamental_anchor_validation import _fact_series, SHARES_CONCEPTS

log = logging.getLogger(__name__)

# Net-income concepts for the PIT earnings-yield value feature.
NET_INCOME_CONCEPTS = ("NetIncomeLoss", "ProfitLoss")

# Feature direction map: +1 => raw already "higher is more bullish";
# -1 => sign-flip so higher z is bullish (low vol good, dilution bad).
FEATURE_SIGN: dict[str, int] = {
    # technical / flow
    "mom_12_1": +1,          # 12-1 price momentum
    "trend_6m": +1,          # 6-month trend
    "trend_3m": +1,          # 3-month trend
    "low_vol": +1,           # already stored as -volatility (low-vol anomaly)
    # fundamental growth
    "revenue_growth_1y": +1,
    "revenue_cagr": +1,
    # fundamental quality
    "operating_margin_latest": +1,
    "operating_margin_trend": +1,
    "ebitda_margin_latest": +1,
    "buyback": +1,           # stored as -share_growth_annual (buyback => bullish)
    # value
    "earnings_yield": +1,
}

TECHNICAL_FEATURES = ("mom_12_1", "trend_6m", "trend_3m", "low_vol")
FUNDAMENTAL_FEATURES = (
    "revenue_growth_1y", "revenue_cagr", "operating_margin_latest",
    "operating_margin_trend", "ebitda_margin_latest", "buyback",
)
VALUE_FEATURES = ("earnings_yield",)
ALL_FEATURES = TECHNICAL_FEATURES + FUNDAMENTAL_FEATURES + VALUE_FEATURES


# --------------------------------------------------------------------------- #
# Price series (loaded once per symbol, technicals computed in-memory)         #
# --------------------------------------------------------------------------- #
def load_price_series(conn, symbol: str, region: str = "us") -> list[tuple[Any, float]]:
    """Full daily close series ascending: [(date, close), ...]. One query/symbol."""
    rows = conn.execute(text(
        "SELECT ts, close FROM market_price_daily "
        "WHERE symbol=:s AND region=:r AND close IS NOT NULL ORDER BY ts"
    ), {"s": symbol.upper(), "r": region}).fetchall()
    out: list[tuple[Any, float]] = []
    for ts, close in rows:
        d = common._to_dt(str(ts)[:10])
        if d is not None and close is not None:
            out.append((d, float(close)))
    return out


def _asof(series: list[tuple[Any, float]], target) -> float | None:
    """Last close on or before `target` (series ascending by date)."""
    px = None
    for d, c in series:
        if d <= target:
            px = c
        else:
            break
    return px


def _ret(series, a, days_back: int) -> float | None:
    p_now = _asof(series, a)
    p_then = _asof(series, a - timedelta(days=days_back))
    if not p_now or not p_then or p_then <= 0:
        return None
    return p_now / p_then - 1.0


def _trailing_vol(series, a, window_days: int = 180) -> float | None:
    lo = a - timedelta(days=window_days + 30)
    hi = a - timedelta(days=1)
    closes = [c for d, c in series if lo <= d <= hi and c > 0]
    if len(closes) < 20:
        return None
    rets = [closes[i] / closes[i - 1] - 1.0 for i in range(1, len(closes)) if closes[i - 1] > 0]
    if len(rets) < 10:
        return None
    m = sum(rets) / len(rets)
    return math.sqrt(sum((x - m) ** 2 for x in rets) / len(rets))


def technical_features(series: list[tuple[Any, float]], anchor: str) -> dict[str, float | None]:
    """PIT price-only features for one (symbol, anchor). Pure over `series`."""
    a = common._to_dt(anchor)
    if a is None or not series:
        return {k: None for k in TECHNICAL_FEATURES}
    vol = _trailing_vol(series, a)
    return {
        "mom_12_1": _ret2(series, a, recent=30, old=365),
        "trend_6m": _ret(series, a, 180),
        "trend_3m": _ret(series, a, 90),
        "low_vol": (-vol if vol is not None else None),   # low-vol anomaly
    }


def _ret2(series, a, *, recent: int, old: int) -> float | None:
    """12-1 style momentum: price ~`recent`d ago over price ~`old`d ago."""
    p_recent = _asof(series, a - timedelta(days=recent))
    p_old = _asof(series, a - timedelta(days=old))
    if not p_recent or not p_old or p_old <= 0:
        return None
    return p_recent / p_old - 1.0


# --------------------------------------------------------------------------- #
# Fundamental + value features                                                 #
# --------------------------------------------------------------------------- #
def fundamental_features(conn, symbol: str, anchor: str) -> dict[str, float | None]:
    """PIT growth/quality via pit_fundamentals (company_facts filed <= anchor)."""
    fnd = pf.pit_fundamentals(conn, symbol=symbol, anchor=anchor)
    if not fnd:
        return {k: None for k in FUNDAMENTAL_FEATURES}
    sg = fnd.get("share_growth_annual")
    return {
        "revenue_growth_1y": fnd.get("revenue_growth_1y"),
        "revenue_cagr": fnd.get("revenue_cagr"),
        "operating_margin_latest": fnd.get("operating_margin_latest"),
        "operating_margin_trend": fnd.get("operating_margin_trend"),
        "ebitda_margin_latest": fnd.get("ebitda_margin_latest"),
        "buyback": (-sg if sg is not None else None),   # buyback (neg dilution) is bullish
    }


def _pit_shares(conn, symbol: str, anchor: str) -> float | None:
    """As-of shares outstanding with the large-cap scaling guard (units drift)."""
    sh = _fact_series(conn, symbol=symbol, concepts=SHARES_CONCEPTS, anchor=anchor)
    if not sh:
        return None
    shares = float(sh[0][1])
    if shares <= 0:
        return None
    if 0 < shares < 1_000_000:      # reported in millions despite unit="shares"
        shares *= 1_000_000.0
    if shares > 50e9:
        shares /= 1000.0
    return shares


def earnings_yield(conn, symbol: str, anchor: str, spot: float | None) -> float | None:
    """PIT earnings yield = net income (filed <= anchor) / (spot x as-of shares)."""
    if not spot or spot <= 0:
        return None
    ni = _fact_series(conn, symbol=symbol, concepts=NET_INCOME_CONCEPTS, anchor=anchor)
    if not ni:
        return None
    net_income = float(ni[0][1])
    shares = _pit_shares(conn, symbol, anchor)
    if not shares or shares <= 0:
        return None
    mkt_cap = spot * shares
    if mkt_cap <= 0:
        return None
    return net_income / mkt_cap


# --------------------------------------------------------------------------- #
# Cross-sectional z-scoring                                                    #
# --------------------------------------------------------------------------- #
def _zscore(cells: list[dict[str, Any]], feat: str, out_key: str,
            group_keys: tuple[str, ...]) -> None:
    """Cross-sectional z of `cells[i]['raw'][feat]` within `group_keys` groups.

    Direction-normalized via FEATURE_SIGN. Writes cells[i]['z'][out_key]
    (None when the value is missing or the group is too thin to standardize).
    """
    groups: dict[tuple, list[dict[str, Any]]] = {}
    for c in cells:
        groups.setdefault(tuple(c[k] for k in group_keys), []).append(c)
    sign = FEATURE_SIGN.get(feat, 1)
    for grp in groups.values():
        vals = [c["raw"].get(feat) for c in grp]
        present = [v for v in vals if v is not None and math.isfinite(v)]
        if len(present) < 3:
            for c in grp:
                c.setdefault("z", {})[out_key] = None
            continue
        m = sum(present) / len(present)
        sd = math.sqrt(sum((v - m) ** 2 for v in present) / len(present)) or 1.0
        for c in grp:
            v = c["raw"].get(feat)
            c.setdefault("z", {})[out_key] = (sign * (v - m) / sd) if (
                v is not None and math.isfinite(v)) else None


def build_cells(conn, *, symbols: list[str], anchors: list[str],
                region: str, context: dict[tuple[str, str], dict[str, Any]]
                ) -> list[dict[str, Any]]:
    """Assemble raw feature cells for every (symbol, anchor) present in context."""
    cells: list[dict[str, Any]] = []
    for sym in symbols:
        series = load_price_series(conn, sym, region)
        for anc in anchors:
            meta = context.get((sym.upper(), str(anc)[:10]))
            if not meta:
                continue
            raw: dict[str, float | None] = {}
            raw.update(technical_features(series, anc))
            raw.update(fundamental_features(conn, sym, anc))
            raw["earnings_yield"] = earnings_yield(conn, sym, anc, meta.get("spot"))
            cells.append({
                "symbol": sym.upper(), "anchor": str(anc)[:10],
                "sector": meta.get("sector") or "UNKNOWN",
                "raw": raw, "meta": meta,
            })
    return cells


def zscore_cells(cells: list[dict[str, Any]]) -> None:
    """Add z['<feat>'] (within-anchor) and z['<feat>__sn'] (within anchor,sector)."""
    for feat in ALL_FEATURES:
        _zscore(cells, feat, feat, group_keys=("anchor",))
        _zscore(cells, feat, feat + "__sn", group_keys=("anchor", "sector"))


def feature_matrix(conn, *, symbols: list[str], anchors: list[str], region: str,
                   context: dict[tuple[str, str], dict[str, Any]],
                   sector_neutral: bool = False
                   ) -> dict[tuple[str, str], dict[str, float]]:
    """{(symbol, anchor): {feature: z}} — the L1 substrate L2 consumes.

    sector_neutral=True uses the within-(anchor,sector) z variant.
    """
    cells = build_cells(conn, symbols=symbols, anchors=anchors, region=region, context=context)
    zscore_cells(cells)
    suffix = "__sn" if sector_neutral else ""
    out: dict[tuple[str, str], dict[str, float]] = {}
    for c in cells:
        row: dict[str, float] = {}
        for feat in ALL_FEATURES:
            z = c["z"].get(feat + suffix)
            if z is not None and math.isfinite(z):
                row[feat] = float(z)
        out[(c["symbol"], c["anchor"])] = row
    return out

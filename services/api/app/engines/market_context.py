"""
Portfolio-relevant market context engine.

Detects market moves that matter to the user's holdings. Generates max 2 insights/day.
Trigger types:
  - sector_move: Major sector ETF move (>2% day) affecting held sectors
  - unusual_volume: Unusual volume on a held stock (>2x avg)
  - rate_change: Interest rate / bond yield shift affecting portfolio
  - sector_headwind: Sector underperforming market by >1.5% (bearish signal)
  - sector_tailwind: Sector outperforming market by >1.5% (bullish signal)
"""
from __future__ import annotations

import logging
import os
from datetime import datetime, timezone

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

MARKET_CONTEXT_ENABLED = os.getenv("MARKET_CONTEXT_ENABLED", "1").lower() in ("1", "true", "yes")
MARKET_CONTEXT_MAX_ITEMS = int(os.getenv("MARKET_CONTEXT_MAX_ITEMS", "2"))

# Sector ETF proxies
SECTOR_ETF_MAP = {
    "Technology": "XLK",
    "Healthcare": "XLV",
    "Financial Services": "XLF",
    "Consumer Cyclical": "XLY",
    "Consumer Defensive": "XLP",
    "Energy": "XLE",
    "Industrials": "XLI",
    "Basic Materials": "XLB",
    "Real Estate": "XLRE",
    "Utilities": "XLU",
    "Communication Services": "XLC",
}

# Thresholds
_SECTOR_MOVE_PCT = 2.0        # sector ETF absolute daily move
_SECTOR_RELATIVE_PCT = 1.5    # sector vs SPY relative move
_UNUSUAL_VOLUME_MULT = 2.0    # volume vs 20-day avg
_RATE_CHANGE_BPS = 10         # basis points


def compute_market_context(user_id: str) -> dict:
    """
    Generate portfolio-relevant market context insights.
    Returns {"ok": True, "insights": [...], "count": int}. Never raises.
    """
    if not MARKET_CONTEXT_ENABLED:
        return {"ok": True, "insights": [], "count": 0, "reason": "feature_disabled"}

    try:
        eng = get_engine()
        held_sectors = _get_user_sectors(eng, user_id)
        held_symbols = _get_user_symbols(eng, user_id)

        insights: list[dict] = []

        # 1. Sector moves & relative performance
        sector_insights = _check_sector_moves(eng, held_sectors)
        insights.extend(sector_insights)

        # 2. Unusual volume on held stocks
        volume_insights = _check_unusual_volume(eng, held_symbols)
        insights.extend(volume_insights)

        # Limit to max items
        insights = insights[:MARKET_CONTEXT_MAX_ITEMS]

        return {"ok": True, "insights": insights, "count": len(insights)}

    except Exception as e:
        log.exception("compute_market_context failed: %s", e)
        return {"ok": False, "error": str(e), "insights": [], "count": 0}


def _get_user_sectors(eng, user_id: str) -> dict[str, float]:
    """Get user's portfolio sector weights. Returns {sector: weight_pct}."""
    try:
        with eng.connect() as conn:
            pos_rows = conn.execute(text("""
                SELECT symbol, qty, mkt_value
                FROM portfolio_positions
                WHERE (user_id = :uid OR user_id IS NULL)
                  AND COALESCE(qty, 0) > 0
            """), {"uid": user_id}).mappings().all()

        if not pos_rows:
            return {}

        syms = [str(r["symbol"]).upper().strip() for r in pos_rows if r.get("symbol")]
        from .symbol_enrichment import get_enriched_symbols
        enriched = get_enriched_symbols(syms)

        sector_value: dict[str, float] = {}
        for r in pos_rows:
            sym = str(r["symbol"]).upper().strip()
            enr = enriched.get(sym, {})
            sector = enr.get("sector")
            if not sector:
                continue
            # Use mkt_value if available, else qty * enriched price
            mv = float(r.get("mkt_value") or 0)
            if mv <= 0:
                price = enr.get("price")
                qty = float(r.get("qty") or 0)
                mv = qty * float(price) if price and qty > 0 else 0
            if mv > 0:
                sector_value[sector] = sector_value.get(sector, 0) + mv

        total = sum(sector_value.values())
        if total <= 0:
            return {}
        return {
            s: round(v / total * 100, 1) for s, v in sector_value.items()
        }
    except Exception as e:
        log.debug("_get_user_sectors failed: %s", e)
        return {}


def _get_user_symbols(eng, user_id: str) -> list[str]:
    """Get user's held symbols."""
    try:
        with eng.connect() as conn:
            rows = conn.execute(text("""
                SELECT DISTINCT symbol FROM portfolio_positions
                WHERE (user_id = :uid OR user_id IS NULL)
                  AND COALESCE(qty, 0) > 0
            """), {"uid": user_id}).all()
        return [str(r[0]).upper() for r in rows if r[0]]
    except Exception as e:
        log.debug("_get_user_symbols failed: %s", e)
        return []


def _check_sector_moves(eng, held_sectors: dict[str, float]) -> list[dict]:
    """Check for significant sector ETF moves relevant to portfolio."""
    if not held_sectors:
        return []

    insights: list[dict] = []
    try:
        # Get latest daily returns for sector ETFs and SPY
        etf_symbols = list(set(
            [SECTOR_ETF_MAP[s] for s in held_sectors if s in SECTOR_ETF_MAP] + ["SPY"]
        ))

        with eng.connect() as conn:
            ph = ", ".join(f":s{i}" for i in range(len(etf_symbols)))
            params = {f"s{i}": s for i, s in enumerate(etf_symbols)}

            rows = conn.execute(text(f"""
                SELECT symbol, close, ts,
                       LAG(close) OVER (PARTITION BY symbol ORDER BY ts) as prev_close
                FROM market_price_daily
                WHERE symbol IN ({ph})
                  AND region = 'us'
                ORDER BY symbol, ts DESC
            """), params).mappings().all()

        # Build latest return per symbol
        returns: dict[str, float] = {}
        seen: set[str] = set()
        for r in rows:
            sym = str(r["symbol"])
            if sym in seen:
                continue
            prev = r.get("prev_close")
            close = r.get("close")
            if prev and close and float(prev) > 0:
                returns[sym] = (float(close) - float(prev)) / float(prev) * 100
                seen.add(sym)

        spy_return = returns.get("SPY", 0.0)

        for sector, weight in held_sectors.items():
            etf = SECTOR_ETF_MAP.get(sector)
            if not etf or etf not in returns:
                continue

            etf_return = returns[etf]
            relative = etf_return - spy_return

            # Significant absolute sector move
            if abs(etf_return) >= _SECTOR_MOVE_PCT:
                direction = "up" if etf_return > 0 else "down"
                action = None
                if weight > 15:
                    action = (
                        "Monitor for entry opportunity"
                        if direction == "down"
                        else "Consider trimming if overweight"
                    )
                insights.append({
                    "type": "market_context",
                    "subtype": "sector_move",
                    "symbol": etf,
                    "headline": f"{sector} ({etf}) {direction} {abs(etf_return):.1f}% today",
                    "detail": f"You have {weight:.0f}% exposure to {sector}.",
                    "action": action,
                    "urgency": "normal",
                })

            # Sector headwind/tailwind (relative to market)
            elif relative <= -_SECTOR_RELATIVE_PCT:
                insights.append({
                    "type": "market_context",
                    "subtype": "sector_headwind",
                    "symbol": etf,
                    "headline": f"{sector} underperforming market by {abs(relative):.1f}%",
                    "detail": f"{etf} {etf_return:+.1f}% vs SPY {spy_return:+.1f}%. You have {weight:.0f}% in {sector}.",
                    "action": None,
                    "urgency": "normal",
                })
            elif relative >= _SECTOR_RELATIVE_PCT:
                insights.append({
                    "type": "market_context",
                    "subtype": "sector_tailwind",
                    "symbol": etf,
                    "headline": f"{sector} outperforming market by {abs(relative):.1f}%",
                    "detail": f"{etf} {etf_return:+.1f}% vs SPY {spy_return:+.1f}%. You have {weight:.0f}% in {sector}.",
                    "action": None,
                    "urgency": "normal",
                })

    except Exception as e:
        log.debug("_check_sector_moves failed: %s", e)

    return insights


def _check_unusual_volume(eng, held_symbols: list[str]) -> list[dict]:
    """Check for unusual volume on held stocks."""
    if not held_symbols:
        return []

    insights: list[dict] = []
    try:
        # For each symbol, compare today's volume vs 20-day avg
        for sym in held_symbols[:20]:  # cap to avoid excessive queries
            try:
                with eng.connect() as conn:
                    rows = conn.execute(text("""
                        SELECT volume, ts FROM market_price_daily
                        WHERE symbol = :sym AND region = 'us'
                        ORDER BY ts DESC
                        LIMIT 21
                    """), {"sym": sym}).mappings().all()

                if len(rows) < 5:
                    continue

                latest_vol = float(rows[0].get("volume", 0))
                avg_vol = sum(float(r.get("volume", 0)) for r in rows[1:21]) / min(len(rows) - 1, 20)

                if avg_vol > 0 and latest_vol / avg_vol >= _UNUSUAL_VOLUME_MULT:
                    mult = latest_vol / avg_vol
                    insights.append({
                        "type": "market_context",
                        "subtype": "unusual_volume",
                        "symbol": sym,
                        "headline": f"{sym} volume {mult:.1f}x average today",
                        "detail": "Unusual trading activity detected. This could signal news or institutional activity.",
                        "action": "Check for news or events that may be driving volume.",
                        "urgency": "normal",
                    })
            except Exception:
                continue

    except Exception as e:
        log.debug("_check_unusual_volume failed: %s", e)

    return insights

"""Fund flow tracking engine — proxy sector flows from ETF dollar volume.

Uses 11 GICS sector ETFs (XLK, XLF, etc.) from ``market_price_daily`` to
compute a flow_score per sector: 5-day average dollar volume change vs a
20-day baseline. Positive score → inflow, negative → outflow.

Ships behind ``FUND_FLOW_ENABLED=0`` — validate on a full daily-price backfill
before enabling.
"""
from __future__ import annotations

import logging
import os
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

FUND_FLOW_ENABLED = os.getenv("FUND_FLOW_ENABLED", "0").lower() in ("1", "true", "yes")
# The 11 sector ETFs aren't in the per-symbol coverage universe, so nothing
# else keeps their prices fresh. Self-feed them at refresh time so flow scores
# run on current dollar volume (off by default in tests; on in prod).
FUND_FLOW_REFRESH_PRICES = os.getenv("FUND_FLOW_REFRESH_PRICES", "1").lower() in ("1", "true", "yes")

SECTOR_ETFS: dict[str, str] = {
    "Technology": "XLK",
    "Financials": "XLF",
    "Energy": "XLE",
    "Health Care": "XLV",
    "Industrials": "XLI",
    "Consumer Staples": "XLP",
    "Utilities": "XLU",
    "Real Estate": "XLRE",
    "Communication Services": "XLC",
    "Materials": "XLB",
    "Consumer Discretionary": "XLY",
}


def run_fund_flow_refresh(region: str = "us") -> dict:
    """Compute and persist fund-flow signals for all 11 GICS sectors."""
    if not FUND_FLOW_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}

    try:
        eng = get_engine()
        if FUND_FLOW_REFRESH_PRICES:
            _refresh_etf_prices(region)
        computed = 0
        errors = 0
        scores: list[tuple[str, float]] = []

        for sector, etf in SECTOR_ETFS.items():
            try:
                result = _compute_sector_flow(eng, sector, etf, region)
                if result:
                    scores.append((sector, result["flow_score"]))
                    computed += 1
                else:
                    errors += 1
            except Exception as e:
                log.warning("fund_flow(%s/%s) failed: %s", sector, etf, e)
                errors += 1

        scores.sort(key=lambda x: x[1], reverse=True)
        rank_map = {s: i + 1 for i, (s, _) in enumerate(scores)}

        asof = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        with eng.begin() as conn:
            for sector, etf in SECTOR_ETFS.items():
                if sector in rank_map:
                    _persist_flow(conn, sector, region, asof, rank_map.get(sector))

        return {"ok": True, "count": computed, "errors": errors}
    except Exception as e:
        log.exception("run_fund_flow_refresh failed: %s", e)
        return {"ok": False, "error": str(e)}


def _refresh_etf_prices(region: str = "us") -> int:
    """Best-effort: pull fresh daily OHLCV for the 11 sector ETFs.

    They aren't in the coverage universe, so without this their stored prices
    go stale (or never ingest) and flow scores compute on old data. Forces a
    provider fetch per ETF; `_upsert_history_rows` writes close+volume (+OHLC
    from polygon). Never raises — a failed fetch just leaves the prior rows.
    """
    refreshed = 0
    try:
        from ..data.market_data import sync_daily_history
    except Exception as e:
        log.debug("fund_flow: market_data import failed: %s", e)
        return 0
    for etf in SECTOR_ETFS.values():
        try:
            res = sync_daily_history(etf, lookback_days=60, region=region, force_refresh=True)
            if res.get("ok") and not res.get("from_store"):
                refreshed += 1
        except Exception as e:
            log.debug("fund_flow ETF price refresh(%s) failed: %s", etf, e)
    log.info("fund_flow: refreshed %d/%d sector ETF price series", refreshed, len(SECTOR_ETFS))
    return refreshed


def _compute_sector_flow(eng, sector: str, etf: str, region: str) -> dict | None:
    """Compute flow score for a single sector ETF."""
    with eng.connect() as conn:
        rows = conn.execute(text("""
            SELECT close, volume
            FROM market_price_daily
            WHERE symbol = :sym AND region = :reg
            ORDER BY ts DESC LIMIT 25
        """), {"sym": etf, "reg": region}).fetchall()

    if not rows or len(rows) < 20:
        return None

    rows = list(reversed(rows))
    dollar_vols = [
        float(r[0]) * float(r[1])
        for r in rows
        if r[0] is not None and r[1] is not None
    ]

    if len(dollar_vols) < 20:
        return None

    dv_5d = sum(dollar_vols[-5:]) / 5.0
    dv_20d = sum(dollar_vols[-20:]) / 20.0

    if dv_20d <= 0:
        return None

    flow_score = round(((dv_5d / dv_20d) - 1.0) * 100, 2)

    if len(dollar_vols) >= 10:
        dv_10d = sum(dollar_vols[-10:-5]) / 5.0
        # Undefined (not a huge spurious number) when the prior window is empty,
        # mirroring the dv_20d<=0 bail used for flow_score above.
        flow_acceleration = round(((dv_5d / dv_10d) - 1.0) * 100, 2) if dv_10d > 0 else None
    else:
        flow_acceleration = 0.0

    if flow_score > 5:
        flow_direction = "inflow"
    elif flow_score < -5:
        flow_direction = "outflow"
    else:
        flow_direction = "neutral"

    _cache_key = f"{sector}:{region}"
    _FLOW_CACHE[_cache_key] = {
        "sector": sector,
        "flow_score": flow_score,
        "flow_direction": flow_direction,
        "dollar_volume_5d": round(dv_5d, 0),
        "dollar_volume_20d": round(dv_20d, 0),
        "flow_acceleration": flow_acceleration,
    }

    return _FLOW_CACHE[_cache_key]


_FLOW_CACHE: dict[str, dict] = {}


def _persist_flow(conn, sector: str, region: str, asof: str, rank: int | None) -> None:
    """Upsert a single flow row."""
    cached = _FLOW_CACHE.get(f"{sector}:{region}")
    if not cached:
        return

    params = {
        "sector": sector,
        "region": region,
        "asof": asof,
        "score": cached["flow_score"],
        "direction": cached["flow_direction"],
        "dv5": cached["dollar_volume_5d"],
        "dv20": cached["dollar_volume_20d"],
        "accel": cached["flow_acceleration"],
        "rank": rank,
    }

    if conn.engine.dialect.name == "sqlite":
        conn.execute(text("""
            INSERT OR REPLACE INTO fund_flow_signals
              (sector, region, asof_date, flow_score, flow_direction,
               dollar_volume_5d, dollar_volume_20d, flow_acceleration, sector_rotation_rank)
            VALUES (:sector, :region, :asof, :score, :direction,
                    :dv5, :dv20, :accel, :rank)
        """), params)
    else:
        conn.execute(text("""
            INSERT INTO fund_flow_signals
              (sector, region, asof_date, flow_score, flow_direction,
               dollar_volume_5d, dollar_volume_20d, flow_acceleration, sector_rotation_rank)
            VALUES (:sector, :region, :asof, :score, :direction,
                    :dv5, :dv20, :accel, :rank)
            ON CONFLICT (sector, asof_date) DO UPDATE
            SET flow_score = :score, flow_direction = :direction,
                dollar_volume_5d = :dv5, dollar_volume_20d = :dv20,
                flow_acceleration = :accel, sector_rotation_rank = :rank
        """), params)


def get_sector_flows(region: str = "us") -> list[dict] | None:
    """Read the most recent fund flow snapshot for all sectors."""
    try:
        eng = get_engine()
        with eng.connect() as conn:
            rows = conn.execute(text("""
                SELECT sector, flow_score, flow_direction, dollar_volume_5d,
                       dollar_volume_20d, flow_acceleration, sector_rotation_rank, asof_date
                FROM fund_flow_signals
                WHERE region = :reg
                  AND asof_date = (SELECT MAX(asof_date) FROM fund_flow_signals WHERE region = :reg)
                ORDER BY sector_rotation_rank ASC NULLS LAST
            """), {"reg": region}).fetchall()

        if not rows:
            return None

        return [
            {
                "sector": r[0],
                "flow_score": r[1],
                "flow_direction": r[2],
                "dollar_volume_5d": r[3],
                "dollar_volume_20d": r[4],
                "flow_acceleration": r[5],
                "sector_rotation_rank": r[6],
                "asof_date": r[7],
            }
            for r in rows
        ]
    except Exception as e:
        log.warning("get_sector_flows failed: %s", e)
        return None


def get_sector_flow(sector: str, region: str = "us") -> dict | None:
    """Read flow signal for a single sector."""
    flows = get_sector_flows(region)
    if not flows:
        return None
    for f in flows:
        if f["sector"].lower() == sector.lower():
            return f
    return None

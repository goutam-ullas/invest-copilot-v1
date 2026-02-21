from __future__ import annotations

import math
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text

from ..core.config import settings
from ..core.user_scope import normalize_user_id
from ..db import get_engine
from ..migrations import has_table
from .research_factory_store import loads_json, normalize_region, normalize_symbol, safe_float, table_has_column


def _parse_ts(value: Any) -> datetime | None:
    if not value:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    except Exception:
        return None


def _freshness_hours(value: Any) -> float | None:
    ts = _parse_ts(value)
    if not ts:
        return None
    return max(0.0, (datetime.now(timezone.utc) - ts).total_seconds() / 3600.0)


def _vol_from_prices(prices: list[float]) -> tuple[float | None, float | None]:
    if len(prices) < 8:
        return None, None
    rets: list[float] = []
    for i in range(1, len(prices)):
        p0 = prices[i - 1]
        p1 = prices[i]
        if p0 <= 0 or p1 <= 0:
            continue
        rets.append((p1 / p0) - 1.0)
    if len(rets) < 6:
        return None, None
    mean = sum(rets) / len(rets)
    var = sum((r - mean) ** 2 for r in rets) / max(1, len(rets) - 1)
    daily_vol = math.sqrt(max(0.0, var))
    ann_vol = daily_vol * math.sqrt(252.0)

    peak = prices[0]
    max_dd = 0.0
    for p in prices:
        peak = max(peak, p)
        if peak > 0:
            dd = (peak - p) / peak
            max_dd = max(max_dd, dd)
    return ann_vol, max_dd


def run_shared_risk_analyst(
    *,
    symbol: str,
    region: str | None = None,
    user_id: str | None = None,
) -> dict[str, Any]:
    sym = normalize_symbol(symbol)
    reg = normalize_region(region)
    uid = normalize_user_id(user_id or settings.DEFAULT_USER_ID)

    analyst_row: dict[str, Any] | None = None
    if has_table("analyst_rankings"):
        has_region = table_has_column("analyst_rankings", "region")
        has_user = table_has_column("analyst_rankings", "user_id")
        sql = """
            SELECT run_ts, analyst_view, conviction, checklist_json, price_snapshot
            FROM analyst_rankings
            WHERE symbol = :symbol
        """
        params: dict[str, Any] = {"symbol": sym}
        if has_region:
            sql += " AND region = :region"
            params["region"] = reg
        if has_user:
            sql += " AND user_id = :user_id"
            params["user_id"] = uid
        sql += " ORDER BY run_ts DESC, rank ASC LIMIT 1"
        with get_engine().connect() as conn:
            row = conn.execute(text(sql), params).mappings().first()
        analyst_row = dict(row) if row else None

    prices: list[float] = []
    avg_volume = None
    if has_table("market_price_daily"):
        with get_engine().connect() as conn:
            rows = conn.execute(
                text(
                    """
                    SELECT close, volume
                    FROM market_price_daily
                    WHERE symbol=:symbol AND region=:region
                    ORDER BY ts DESC
                    LIMIT 90
                    """
                ),
                {"symbol": sym, "region": reg},
            ).mappings().all()
        if rows:
            prices = [float(r.get("close")) for r in reversed(rows) if safe_float(r.get("close")) is not None]
            vols = [float(r.get("volume")) for r in rows if safe_float(r.get("volume")) is not None]
            if vols:
                avg_volume = sum(vols) / len(vols)

    ann_vol, max_dd = _vol_from_prices(prices)

    checklist = loads_json((analyst_row or {}).get("checklist_json"), default={})
    red_flags = checklist.get("red_flags") if isinstance(checklist.get("red_flags"), list) else []
    price_sanity = str(checklist.get("price_sanity") or "unknown")

    conviction = safe_float((analyst_row or {}).get("conviction"), 50.0) or 50.0
    risk_score = 45.0
    if ann_vol is not None:
        risk_score += min(30.0, ann_vol * 40.0)
    if max_dd is not None:
        risk_score += min(20.0, max_dd * 50.0)
    risk_score += min(10.0, len(red_flags) * 2.0)
    if price_sanity != "ok":
        risk_score += 8.0
    if conviction < 45:
        risk_score += 4.0
    risk_score = max(0.0, min(100.0, risk_score))

    fragility = "high" if risk_score >= 75 else ("medium" if risk_score >= 50 else "low")
    liquidity_bucket = "unknown"
    if avg_volume is not None:
        if avg_volume >= 5_000_000:
            liquidity_bucket = "high"
        elif avg_volume >= 1_000_000:
            liquidity_bucket = "medium"
        else:
            liquidity_bucket = "low"

    asof_ts = (analyst_row or {}).get("run_ts")
    freshness = _freshness_hours(asof_ts)

    evidence_refs = [{"source_id": "market_price_daily", "source_kind": "market_data"}]
    if analyst_row:
        evidence_refs.append({"source_id": "analyst_rankings", "source_kind": "internal_packet"})

    claims = [
        {
            "claim_type": "fragility",
            "claim_text": f"{sym} fragility is assessed as {fragility} with risk score {round(risk_score, 1)}.",
            "confidence": 0.66,
            "evidence_refs": evidence_refs[:2],
        },
        {
            "claim_type": "volatility",
            "claim_text": (
                f"{sym} annualized realized volatility is {round((ann_vol or 0.0) * 100.0, 1)}% and max drawdown is {round((max_dd or 0.0) * 100.0, 1)}%."
                if ann_vol is not None and max_dd is not None
                else f"Insufficient price history to estimate robust realized volatility for {sym}."
            ),
            "confidence": 0.68 if ann_vol is not None else 0.35,
            "evidence_refs": evidence_refs[:1],
        },
    ]

    return {
        "symbol": sym,
        "region": reg,
        "asof_ts": asof_ts,
        "risk_score": safe_float(risk_score),
        "fragility": fragility,
        "liquidity_bucket": liquidity_bucket,
        "annualized_volatility": ann_vol,
        "max_drawdown": max_dd,
        "avg_volume": avg_volume,
        "red_flags": [str(x)[:200] for x in red_flags[:10]],
        "freshness_hours": freshness,
        "summary": f"Risk score {round(risk_score, 1)} ({fragility} fragility, {liquidity_bucket} liquidity).",
        "evidence_refs": evidence_refs,
        "claims": claims,
    }

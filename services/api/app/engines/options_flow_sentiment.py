# app/engines/options_flow_sentiment.py
"""Options-flow sentiment scoring — a graded, persisted, refreshable signal.

Turns the already-ingested Polygon options data (via the existing, cache-backed
`market_data.fetch_options_flow_signal`) into a per-symbol bullish↔bearish score
(-100..+100) + 5-band label + confidence, persisted like forensic/insider
signals. v1 blends put/call VOLUME ratio (0.40) + net unusual-PREMIUM direction
(0.60); IV-skew is a deferred follow-up. US-equity only.

Engine contract: returns {"ok": bool, ...} / dict|None, never raises.
"""
from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timezone

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

OPTIONS_FLOW_SENTIMENT_ENABLED = os.getenv("OPTIONS_FLOW_SENTIMENT_ENABLED", "1").lower() in ("1", "true", "yes")
_MIN_FLOW_USD = 500_000.0


def _clamp(v: float, lo: float = -1.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, v))


def _label_for(score: int) -> str:
    if score >= 25:
        return "bullish_flow"
    if score >= 10:
        return "bullish_moderate"
    if score <= -25:
        return "bearish_flow"
    if score <= -10:
        return "bearish_moderate"
    return "neutral"


def _compute(symbol: str, region: str = "us") -> dict:
    """Aggregate the options-flow snapshot into a graded sentiment score.
    Always returns a dict (data_quality='insufficient' + neutral on thin data)."""
    neutral = {
        "score": 0.0, "label": "neutral", "confidence": 0.0, "put_call_volume_ratio": None,
        "net_premium_score": 0.0, "call_prem_usd": 0.0, "put_prem_usd": 0.0,
        "unusual_contract_count": 0, "data_quality": "insufficient",
    }
    try:
        from ..data.market_data import fetch_options_flow_signal
        of = fetch_options_flow_signal(symbol, region=region)
    except Exception as e:
        log.warning("options_flow_sentiment fetch failed for %s: %s", symbol, e)
        return neutral
    if not isinstance(of, dict):
        return neutral

    call_prem = float(of.get("call_unusual_prem_usd") or 0.0)
    put_prem = float(of.get("put_unusual_prem_usd") or 0.0)
    pcr = of.get("put_call_volume_ratio")
    unusual = int(of.get("unusual_contract_count") or 0)
    total_prem = call_prem + put_prem

    if pcr is None and total_prem <= 0:
        return neutral  # no usable flow

    # Component 1 — put/call VOLUME ratio (0.40). pcr=1 → 0; 0.5 → +1; 1.5 → -1.
    pcr_score = _clamp((1.0 - float(pcr)) * 2.0) if pcr is not None else 0.0
    # Component 2 — net unusual PREMIUM direction (0.60). Already in [-1,+1].
    prem_score = _clamp((call_prem - put_prem) / (total_prem + 1.0)) if total_prem > 0 else 0.0

    composite = 0.40 * pcr_score + 0.60 * prem_score
    score = round(100.0 * composite)

    confidence = 0.40
    if total_prem >= _MIN_FLOW_USD:
        confidence += 0.20
    confidence += 0.20 * abs(composite)
    if unusual >= 5:
        confidence += 0.10
    confidence = min(round(confidence, 2), 0.85)

    return {
        "score": float(score),
        "label": _label_for(score),
        "confidence": confidence,
        "put_call_volume_ratio": (round(float(pcr), 2) if pcr is not None else None),
        "net_premium_score": round(prem_score, 3),
        "call_prem_usd": round(call_prem),
        "put_prem_usd": round(put_prem),
        "unusual_contract_count": unusual,
        "data_quality": "ok",
    }


def _upsert(conn, symbol: str, region: str, run_ts: str, c: dict) -> None:
    conn.execute(text("""
        INSERT INTO options_flow_sentiment_scores
            (symbol, region, run_ts, score, label, confidence, put_call_volume_ratio,
             net_premium_score, call_prem_usd, put_prem_usd, unusual_contract_count,
             components_json, data_quality)
        VALUES
            (:sym, :reg, :ts, :score, :label, :conf, :pcr, :nps, :cp, :pp, :uc, :cj, :dq)
    """), {
        "sym": symbol, "reg": region, "ts": run_ts, "score": c["score"], "label": c["label"],
        "conf": c["confidence"], "pcr": c["put_call_volume_ratio"], "nps": c["net_premium_score"],
        "cp": c["call_prem_usd"], "pp": c["put_prem_usd"], "uc": c["unusual_contract_count"],
        "cj": json.dumps(c), "dq": c["data_quality"],
    })


def run_options_flow_sentiment_signals(symbols: list[str], region: str = "us") -> dict:
    """Batch: compute + persist a sentiment row per symbol. Never raises."""
    if not OPTIONS_FLOW_SENTIMENT_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}
    reg = (region or "us").lower()
    if reg not in ("us", ""):
        return {"ok": True, "count": 0, "reason": "region_not_supported"}
    if not symbols:
        return {"ok": True, "count": 0}
    count, errors = 0, 0
    try:
        eng = get_engine()
        run_ts = datetime.now(timezone.utc).isoformat()
        with eng.connect() as conn:
            for sym in symbols:
                s = (sym or "").strip().upper()
                if not s:
                    continue
                try:
                    c = _compute(s, reg or "us")
                    _upsert(conn, s, reg or "us", run_ts, c)
                    count += 1
                except Exception as e:
                    errors += 1
                    log.warning("options_flow_sentiment(%s) failed: %s", s, e)
            conn.commit()
        return {"ok": True, "count": count, "errors": errors}
    except Exception as e:
        log.exception("run_options_flow_sentiment_signals failed: %s", e)
        return {"ok": False, "error": str(e)}


def fetch_options_flow_sentiment_signal(symbol: str, *, region: str | None = None) -> dict | None:
    """Latest persisted sentiment row for a symbol, or None. Never raises."""
    sym = (symbol or "").strip().upper()
    if not sym:
        return None
    reg = (region or "us").lower()
    try:
        eng = get_engine()
        with eng.connect() as conn:
            row = conn.execute(text("""
                SELECT score, label, confidence, put_call_volume_ratio, net_premium_score,
                       call_prem_usd, put_prem_usd, unusual_contract_count, data_quality, run_ts
                FROM options_flow_sentiment_scores
                WHERE symbol = :s AND region = :r
                ORDER BY run_ts DESC LIMIT 1
            """), {"s": sym, "r": reg if reg in ("us", "") else "us"}).mappings().first()
        return dict(row) if row else None
    except Exception as e:
        log.warning("fetch_options_flow_sentiment_signal(%s) failed: %s", sym, e)
        return None

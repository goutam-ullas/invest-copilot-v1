"""News-flow momentum — a price-independent sentiment/intensity signal.

The *trajectory* of material news for a symbol (e.g. accelerating negative
regulatory coverage) is information the price series and the per-event materiality
flags don't capture on their own. This engine summarizes, over rolling windows,
how much material news is flowing, whether the rate is accelerating or fading,
and the net Polygon-insights sentiment — for the LA's ## NEWS FLOW briefing block
and the cross_signal_analysis tool.

Deterministic. Reads classified news + Polygon metadata only (no new
persistence, no LLM/API cost). Per-symbol read returns dict | None; never raises.
"""
from __future__ import annotations

import json
import logging
import os
from datetime import date, timedelta

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

NEWS_MOMENTUM_ENABLED = os.getenv("NEWS_MOMENTUM_ENABLED", "0").lower() in ("1", "true", "yes")
_SEV_RANK = {"low": 0, "medium": 1, "high": 2, "severe": 3}
# 30d rate must exceed 90d-baseline rate by this factor to read "accelerating".
_ACCEL_FACTOR = float(os.getenv("NEWS_MOMENTUM_ACCEL_FACTOR", "1.5"))
_NOTABLE_MIN_SEV = "high"


def get_news_momentum(symbol: str, conn=None, windows=(30, 90)) -> dict | None:
    """News-flow summary for `symbol`. Returns
    {windows: {d: {n, by_severity}}, trend, net_sentiment_pct, sentiment_counts,
     notable: [{date, severity, headline}]} or None when there's no material
    news in the longest window. Never raises."""
    sym = (symbol or "").strip().upper()
    if not sym:
        return None
    own = conn is None
    try:
        eng = get_engine() if own else None
        c = eng.connect() if own else conn
        try:
            long_w = max(windows)
            cutoff = (date.today() - timedelta(days=int(long_w))).isoformat()
            rows = c.execute(text("""
                SELECT a.published_at, a.polygon_metadata, e.severity, a.headline
                FROM news_event_symbol_link l
                JOIN news_events e ON e.article_id = l.article_id
                JOIN news_articles_raw a ON a.id = l.article_id
                WHERE l.symbol = :s
                  AND l.relevance = 'direct'
                  AND e.is_material = 1
                  AND a.published_at >= :cutoff
                ORDER BY a.published_at DESC
            """), {"s": sym, "cutoff": cutoff}).fetchall()
        finally:
            if own:
                c.close()
    except Exception as e:
        log.debug("get_news_momentum(%s) failed: %s", sym, e)
        return None

    if not rows:
        return None

    today = date.today()
    win_counts = {w: {"n": 0, "by_severity": {}} for w in windows}
    sent_counts = {"positive": 0, "negative": 0, "neutral": 0}
    from .news_sources._textutil import strip_html
    notable: list[dict] = []
    for r in rows:
        pub, meta, sev, headline = r[0], r[1], (r[2] or "low"), strip_html(r[3])
        try:
            d = date.fromisoformat(str(pub)[:10])
        except Exception:
            continue
        age = (today - d).days
        for w in windows:
            if age <= w:
                win_counts[w]["n"] += 1
                bs = win_counts[w]["by_severity"]
                bs[sev] = bs.get(sev, 0) + 1
        # sentiment over the longest window (all rows qualify)
        try:
            md = json.loads(meta) if isinstance(meta, str) else (meta or {})
            for ins in (md.get("insights") or []):
                if isinstance(ins, dict) and (ins.get("ticker") or "").upper() == sym:
                    s = (ins.get("sentiment") or "").lower()
                    if s in sent_counts:
                        sent_counts[s] += 1
                    break
        except Exception:
            pass
        if _SEV_RANK.get(sev, 0) >= _SEV_RANK[_NOTABLE_MIN_SEV] and len(notable) < 4:
            notable.append({"date": str(pub)[:10], "severity": sev,
                            "headline": (headline or "")[:140]})

    # trend: short-window per-day rate vs long-window baseline rate
    short_w, long_w = min(windows), max(windows)
    short_rate = win_counts[short_w]["n"] / max(short_w, 1)
    long_rate = win_counts[long_w]["n"] / max(long_w, 1)
    if long_rate <= 0:
        trend = "steady"
    elif short_rate >= long_rate * _ACCEL_FACTOR:
        trend = "accelerating"
    elif short_rate <= long_rate / _ACCEL_FACTOR:
        trend = "fading"
    else:
        trend = "steady"

    total_sent = sum(sent_counts.values())
    net_sentiment_pct = (
        round((sent_counts["positive"] - sent_counts["negative"]) / total_sent * 100, 0)
        if total_sent else None
    )

    return {
        "windows": win_counts,
        "trend": trend,
        "net_sentiment_pct": net_sentiment_pct,
        "sentiment_counts": sent_counts,
        "notable": notable,
    }

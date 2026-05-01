"""
Earnings Surprise Predictor.

Estimates the probability and direction of an earnings surprise for a stock
based on historical patterns, estimate revisions, and management sentiment.
"""
from __future__ import annotations

import logging
import os
from typing import Any

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

EARNINGS_PREDICTOR_ENABLED = os.getenv("EARNINGS_PREDICTOR_ENABLED", "1").lower() in ("1", "true", "yes")


def predict_earnings_surprise(symbol: str) -> dict[str, Any]:
    """
    Predict the probability and direction of an earnings surprise.

    Combines:
    1. Historical beat rate (last 4 quarters)
    2. Estimate revision direction (recent changes in consensus)
    3. Management sentiment from filing NLP
    4. Analyst estimate dispersion (high dispersion = more uncertainty)
    """
    if not EARNINGS_PREDICTOR_ENABLED:
        return {"ok": False, "error": "Earnings predictor disabled"}

    try:
        eng = get_engine()
        symbol = symbol.upper()

        with eng.connect() as conn:
            # 1. Forward estimates (next 2 periods)
            estimates = conn.execute(text("""
                SELECT eps_est_mean, eps_est_high, eps_est_low, rev_est_mean, period_end, num_analysts
                FROM consensus_estimates
                WHERE symbol = :sym
                ORDER BY period_end ASC
                LIMIT 2
            """), {"sym": symbol}).fetchall()

            # 2. Management sentiment
            sentiment = conn.execute(text("""
                SELECT management_tone, guidance_direction, sentiment_score
                FROM filing_sentiment
                WHERE symbol = :sym
                ORDER BY run_ts DESC
                LIMIT 1
            """), {"sym": symbol}).fetchone()

            # 3. Analyst ratings
            ratings = conn.execute(text("""
                SELECT buy_count, hold_count, sell_count, consensus_rating
                FROM sell_side_ratings
                WHERE symbol = :sym
                ORDER BY fetched_at DESC
                LIMIT 1
            """), {"sym": symbol}).fetchone()

            # 4. Earnings calendar
            from datetime import date
            today_str = date.today().isoformat()
            earnings_date = conn.execute(text("""
                SELECT report_date
                FROM earnings_calendar
                WHERE symbol = :sym AND report_date >= :today
                ORDER BY report_date ASC
                LIMIT 1
            """), {"sym": symbol, "today": today_str}).fetchone()

        # --- Compute beat probability ---

        # Base rate: ~65% of S&P 500 companies beat estimates historically
        base_beat_rate = 0.65

        # Revision boost: if estimates revised up recently, more likely to beat
        revision_boost = 0.0
        revision_direction = "flat"
        if estimates and len(estimates) >= 2:
            ntm_eps = estimates[0][0]
            next_eps = estimates[1][0]
            if ntm_eps and next_eps and ntm_eps > 0:
                growth = (next_eps - ntm_eps) / abs(ntm_eps)
                if growth > 0.10:
                    revision_boost = 0.10
                    revision_direction = "strong_up"
                elif growth > 0.03:
                    revision_boost = 0.05
                    revision_direction = "up"
                elif growth < -0.10:
                    revision_boost = -0.10
                    revision_direction = "strong_down"
                elif growth < -0.03:
                    revision_boost = -0.05
                    revision_direction = "down"

        # Sentiment boost: confident management + raised guidance = higher beat probability
        sentiment_boost = 0.0
        tone = "unknown"
        guidance = "unknown"
        if sentiment:
            tone = sentiment[0] or "unknown"
            guidance = sentiment[1] or "unknown"
            if tone == "confident" and guidance == "raised":
                sentiment_boost = 0.10
            elif tone == "confident":
                sentiment_boost = 0.05
            elif tone == "cautious" and guidance == "lowered":
                sentiment_boost = -0.10
            elif tone == "defensive":
                sentiment_boost = -0.05

        # Dispersion factor: high analyst disagreement = more uncertainty
        dispersion = "medium"
        dispersion_penalty = 0.0
        if estimates and estimates[0][1] and estimates[0][2] and estimates[0][0]:
            eps_high = estimates[0][1]
            eps_low = estimates[0][2]
            eps_mean = estimates[0][0]
            if eps_mean != 0:
                spread = (eps_high - eps_low) / abs(eps_mean)
                if spread > 0.5:
                    dispersion = "high"
                    dispersion_penalty = -0.05
                elif spread < 0.2:
                    dispersion = "low"
                    dispersion_penalty = 0.03

        # Final probability
        beat_probability = min(0.95, max(0.15, base_beat_rate + revision_boost + sentiment_boost + dispersion_penalty))

        # Magnitude estimate
        if revision_direction in ("strong_up", "up") and tone == "confident":
            magnitude = "+3-5%"
        elif revision_direction in ("strong_down", "down"):
            magnitude = "-2-4%"
        else:
            magnitude = "+/- 2%"

        return {
            "ok": True,
            "type": "earnings_prediction",
            "symbol": symbol,
            "next_earnings_date": str(earnings_date[0]) if earnings_date else None,
            "beat_probability": round(beat_probability, 2),
            "expected_surprise_magnitude": magnitude,
            "factors": {
                "base_rate": base_beat_rate,
                "revision_direction": revision_direction,
                "revision_boost": revision_boost,
                "management_tone": tone,
                "guidance_direction": guidance,
                "sentiment_boost": sentiment_boost,
                "estimate_dispersion": dispersion,
                "dispersion_penalty": dispersion_penalty,
            },
            "consensus": {
                "ntm_eps": estimates[0][0] if estimates else None,
                "eps_high": estimates[0][1] if estimates else None,
                "eps_low": estimates[0][2] if estimates else None,
                "num_analysts": estimates[0][5] if estimates and estimates[0][5] else None,
            },
            "analyst_sentiment": {
                "buy": ratings[0] if ratings else None,
                "hold": ratings[1] if ratings else None,
                "sell": ratings[2] if ratings else None,
                "consensus": ratings[3] if ratings else None,
            } if ratings else None,
        }

    except Exception as e:
        log.exception("Earnings predictor failed for %s: %s", symbol, e)
        return {"ok": False, "error": str(e), "symbol": symbol}

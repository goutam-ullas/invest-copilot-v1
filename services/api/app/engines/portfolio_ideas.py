"""Portfolio-Aware Idea Scoring — find BUY ideas that improve THIS portfolio.

Takes the existing screener output + portfolio xray gaps and re-ranks
candidates by portfolio-fit score. A stock that fills a missing sector,
adds diversification, and has high conviction scores higher than a stock
the user is already overweight in.

Also provides `rerank_ideas_for_user()` which takes raw ideas from
`get_ideas_today()` and re-ranks them by a blend of conviction,
methodology alignment, and portfolio fit — so a growth investor sees
different opportunities than a value investor.
"""
from __future__ import annotations

import logging
import os
from typing import Any

from sqlalchemy import text

from ..db import get_engine
from ..core.user_scope import normalize_user_id
from .portfolio_xray import GICS_SECTORS

log = logging.getLogger(__name__)

PORTFOLIO_IDEAS_ENABLED = os.getenv("PORTFOLIO_IDEAS_ENABLED", "1").lower() in ("1", "true", "yes")
PORTFOLIO_IDEAS_LIMIT = int(os.getenv("PORTFOLIO_IDEAS_LIMIT", "5"))
METHODOLOGY_IDEAS_ENABLED = os.getenv("METHODOLOGY_IDEAS_ENABLED", "1").lower() in ("1", "true", "yes")

# Scoring weights for portfolio fit
W_SECTOR_GAP = 30      # fills a missing sector
W_UNDERWEIGHT = 20      # adds to underweight sector
W_LOW_CORRELATION = 20  # low correlation with existing holdings
W_CONVICTION = 0.3      # per conviction point (0-100)
W_UPSIDE = 50           # bonus for high upside


def generate_portfolio_ideas(
    user_id: str,
    region: str = "us",
    limit: int | None = None,
) -> dict[str, Any]:
    """Generate BUY ideas that would improve this user's portfolio.

    Returns {"ok": bool, "ideas": [...], "gaps_addressed": [...]}
    """
    if not PORTFOLIO_IDEAS_ENABLED:
        return {"ok": True, "ideas": [], "skipped": True}

    limit = limit or PORTFOLIO_IDEAS_LIMIT

    try:
        # 1. Get portfolio composition
        holdings = _get_user_holdings(user_id)
        if not holdings:
            # No portfolio — fall back to generic ideas
            return _generic_ideas(region, limit)

        held_symbols = {h["symbol"] for h in holdings}
        held_sectors = {}
        for h in holdings:
            sec = h.get("sector", "Unknown")
            held_sectors[sec] = held_sectors.get(sec, 0) + h.get("weight", 0)

        # 2. Identify sector gaps
        missing_sectors = list(GICS_SECTORS - set(held_sectors.keys()))
        underweight_sectors = [s for s, w in held_sectors.items() if w < 0.05]

        # 3. Get POSITIVE-rated candidates not already held
        candidates = _get_positive_candidates(region, held_symbols)

        # 4. Score each by portfolio fit
        for c in candidates:
            fit = 0.0
            reasons = []

            # Sector gap fill
            c_sector = c.get("sector", "")
            if c_sector in missing_sectors:
                fit += W_SECTOR_GAP
                reasons.append(f"Fills missing {c_sector} exposure")
            elif c_sector in underweight_sectors:
                fit += W_UNDERWEIGHT
                reasons.append(f"Adds to underweight {c_sector}")

            # Conviction bonus
            conviction = c.get("conviction", 50)
            fit += conviction * W_CONVICTION

            # Upside bonus
            upside = c.get("upside_pct")
            if upside and upside > 0.05:
                fit += min(upside * 100, W_UPSIDE)
                reasons.append(f"+{upside:.0%} upside")

            if not reasons:
                reasons.append("Strong fundamentals")

            c["portfolio_fit_score"] = round(fit, 1)
            c["fit_reasons"] = reasons

        # 5. Sort by portfolio fit and return top N
        candidates.sort(key=lambda x: x.get("portfolio_fit_score", 0), reverse=True)
        top_ideas = candidates[:limit]

        return {
            "ok": True,
            "ideas": top_ideas,
            "gaps_addressed": missing_sectors[:3],
            "held_sectors": held_sectors,
            "total_candidates": len(candidates),
        }
    except Exception as e:
        log.exception("generate_portfolio_ideas failed: %s", e)
        return {"ok": False, "error": str(e), "ideas": []}


def _get_user_holdings(user_id: str) -> list[dict[str, Any]]:
    """Get user holdings with weights and sector info."""
    try:
        eng = get_engine()
        with eng.connect() as conn:
            # user_id may be UUID in Postgres — use IS NULL fallback for non-UUID values
            try:
                import uuid as _uuid
                _uuid.UUID(str(user_id))
                _uid_clause = "(p.user_id = :uid OR p.user_id IS NULL)"
            except (ValueError, AttributeError):
                _uid_clause = "p.user_id IS NULL"

            rows = conn.execute(text(f"""
                SELECT p.symbol, p.mkt_value,
                       COALESCE(s.sector, 'Unknown') as sector
                FROM portfolio_positions p
                LEFT JOIN screen_results s ON s.symbol = p.symbol AND s.region = 'us'
                WHERE {_uid_clause} AND p.symbol IS NOT NULL
            """), {"uid": user_id}).fetchall()

            if not rows:
                return []

            total = sum(float(r[1] or 0) for r in rows)
            if total <= 0:
                return [{"symbol": r[0], "weight": 0, "sector": r[2]} for r in rows]

            return [
                {
                    "symbol": r[0],
                    "weight": float(r[1] or 0) / total,
                    "mkt_value": float(r[1] or 0),
                    "sector": r[2],
                }
                for r in rows
            ]
    except Exception as e:
        log.warning("_get_user_holdings failed: %s", e)
        return []


def _get_positive_candidates(region: str, exclude_symbols: set[str]) -> list[dict[str, Any]]:
    """Get POSITIVE-rated symbols from analyst_rankings not in user's portfolio."""
    try:
        eng = get_engine()
        with eng.connect() as conn:
            # Get latest run_ts
            latest = conn.execute(text(
                "SELECT MAX(run_ts) FROM analyst_rankings"
            )).fetchone()
            if not latest or not latest[0]:
                return []

            rows = conn.execute(text("""
                SELECT a.symbol, a.analyst_view, a.conviction, a.upside_pct,
                       COALESCE(s.sector, 'Unknown') as sector,
                       s.market_cap
                FROM analyst_rankings a
                LEFT JOIN screen_results s ON s.symbol = a.symbol AND s.region = :region
                WHERE a.analyst_view = 'POSITIVE'
                  AND a.run_ts = :rt
                ORDER BY a.conviction DESC, a.upside_pct DESC NULLS LAST
                LIMIT 50
            """), {"region": region, "rt": latest[0]}).fetchall()

            return [
                {
                    "symbol": r[0],
                    "view": r[1],
                    "conviction": r[2],
                    "upside_pct": float(r[3]) if r[3] is not None else None,
                    "sector": r[4],
                    "market_cap": float(r[5]) if r[5] is not None else None,
                }
                for r in rows
                if r[0] not in exclude_symbols
            ]
    except Exception as e:
        log.warning("_get_positive_candidates failed: %s", e)
        return []


def _generic_ideas(region: str, limit: int) -> dict[str, Any]:
    """Fallback: return top POSITIVE ideas without portfolio awareness."""
    try:
        eng = get_engine()
        with eng.connect() as conn:
            latest = conn.execute(text(
                "SELECT MAX(run_ts) FROM analyst_rankings"
            )).fetchone()
            if not latest or not latest[0]:
                return {"ok": True, "ideas": []}

            rows = conn.execute(text("""
                SELECT symbol, analyst_view, conviction, upside_pct
                FROM analyst_rankings
                WHERE analyst_view = 'POSITIVE' AND run_ts = :rt
                ORDER BY conviction DESC
                LIMIT :lim
            """), {"rt": latest[0], "lim": limit}).fetchall()

            return {
                "ok": True,
                "ideas": [
                    {
                        "symbol": r[0],
                        "view": r[1],
                        "conviction": r[2],
                        "upside_pct": float(r[3]) if r[3] is not None else None,
                        "portfolio_fit_score": 0,
                        "fit_reasons": ["Top-rated by analyst"],
                    }
                    for r in rows
                ],
            }
    except Exception as e:
        log.warning("_generic_ideas failed: %s", e)
        return {"ok": False, "error": str(e), "ideas": []}


# ---------------------------------------------------------------------------
# Methodology-personalized reranking for ideas feed
# ---------------------------------------------------------------------------

def rerank_ideas_for_user(
    ideas: list[dict[str, Any]],
    user_id: str,
    region: str = "us",
) -> list[dict[str, Any]]:
    """Re-rank raw ideas by conviction + methodology alignment + portfolio fit.

    Scoring formula:
        final = 0.50 × conviction_norm + 0.25 × methodology_norm + 0.25 × fit_norm

    Graceful degradation:
    - No IPS → methodology = "balanced" (equal weights, minimal reranking)
    - No portfolio → fit component skipped (conviction + methodology only)
    - No screen_scores for a symbol → methodology_score = 0.5 (neutral)

    Mutates and returns the same list (with added fields: fit_tags,
    personalization_score, methodology).
    """
    if not ideas or not METHODOLOGY_IDEAS_ENABLED:
        return ideas

    uid = normalize_user_id(user_id)

    # 1. Resolve methodology + weights
    methodology, weights = _get_methodology_weights(uid, region)

    # 2. Load screener factor scores for idea symbols
    symbols = [i.get("symbol", "") for i in ideas if i.get("symbol")]
    factor_scores = _load_factor_scores(symbols, region)

    # 3. Load portfolio context (held sectors + missing sectors)
    holdings = _get_user_holdings(uid)
    held_symbols = {h["symbol"] for h in holdings} if holdings else set()
    held_sectors: dict[str, float] = {}
    for h in holdings or []:
        sec = h.get("sector", "Unknown")
        held_sectors[sec] = held_sectors.get(sec, 0) + h.get("weight", 0)
    missing_sectors = list(GICS_SECTORS - set(held_sectors.keys()))
    underweight_sectors = [s for s, w in held_sectors.items() if w < 0.05]
    has_portfolio = len(holdings) > 0

    # 4. Score each idea
    max_fit_raw = float(W_SECTOR_GAP + W_UPSIDE)  # theoretical max for normalization
    for idea in ideas:
        sym = idea.get("symbol", "")
        conviction = float(idea.get("conviction") or 50)
        conviction_norm = conviction / 100.0

        # Methodology score: apply user weights to screener factors
        factors = factor_scores.get(sym)
        if factors:
            meth_raw = (
                weights.get("w_growth", 0.2) * factors.get("score_growth", 0)
                + weights.get("w_value", 0.2) * factors.get("score_value", 0)
                + weights.get("w_quality", 0.2) * factors.get("score_quality", 0)
                + weights.get("w_mom", 0.2) * factors.get("score_momentum", 0)
                - weights.get("w_risk", 0.2) * factors.get("score_risk", 0)
            )
            # Screener scores are 0-100, weighted sum range roughly -20..+80
            # Normalize to 0-1 using empirical bounds
            methodology_norm = max(0.0, min(1.0, (meth_raw + 20) / 100.0))
        else:
            methodology_norm = 0.5  # neutral when no data

        # Portfolio fit score
        fit_raw = 0.0
        fit_tags: list[str] = []
        idea_sector = idea.get("sector", "")
        upside = idea.get("upside_pct")

        if has_portfolio:
            if idea_sector in missing_sectors:
                fit_raw += W_SECTOR_GAP
                fit_tags.append(f"Fills {idea_sector} gap")
            elif idea_sector in underweight_sectors:
                fit_raw += W_UNDERWEIGHT
                fit_tags.append("Underweight sector")

        if upside and float(upside) > 0.05:
            upside_bonus = min(float(upside) * 100, W_UPSIDE)
            fit_raw += upside_bonus
            fit_tags.append(f"+{float(upside) * 100:.0f}% upside")

        fit_norm = fit_raw / max_fit_raw if max_fit_raw > 0 else 0.0

        # Methodology alignment tag
        if methodology != "balanced" and methodology_norm >= 0.6:
            fit_tags.append(f"Fits {methodology} style")

        # Blend
        if has_portfolio:
            final = 0.50 * conviction_norm + 0.25 * methodology_norm + 0.25 * fit_norm
        else:
            # No portfolio: 60% conviction, 40% methodology
            final = 0.60 * conviction_norm + 0.40 * methodology_norm

        idea["personalization_score"] = round(final, 4)
        idea["fit_tags"] = fit_tags
        idea["methodology"] = methodology

    # 5. Re-sort by personalization_score DESC
    ideas.sort(key=lambda x: x.get("personalization_score", 0), reverse=True)
    return ideas


def _get_methodology_weights(user_id: str, region: str) -> tuple[str, dict[str, float]]:
    """Resolve methodology and return (methodology_name, weights_dict)."""
    try:
        from .user_rankings import _resolve_user_methodology
        from .analyst_agent import _SCREENER_METHODOLOGY_WEIGHTS
        methodology = _resolve_user_methodology(user_id, region)
        weights = _SCREENER_METHODOLOGY_WEIGHTS.get(
            methodology, _SCREENER_METHODOLOGY_WEIGHTS["balanced"]
        )
        return methodology, weights
    except Exception as e:
        log.warning("_get_methodology_weights failed: %s", e)
        return "balanced", {"w_growth": 0.2, "w_value": 0.2, "w_quality": 0.2, "w_mom": 0.2, "w_risk": 0.2}


def _load_factor_scores(symbols: list[str], region: str) -> dict[str, dict[str, float]]:
    """Load latest screener factor scores for given symbols.

    Returns {symbol: {score_growth, score_value, score_quality, score_momentum, score_risk}}.
    """
    if not symbols:
        return {}
    try:
        eng = get_engine()
        with eng.connect() as conn:
            placeholders = ", ".join(f":s{i}" for i in range(len(symbols)))
            params: dict[str, Any] = {f"s{i}": s for i, s in enumerate(symbols)}
            params["region"] = region
            rows = conn.execute(text(f"""
                SELECT symbol, score_growth, score_value, score_quality,
                       score_momentum, score_risk
                FROM screen_scores
                WHERE run_ts = (SELECT MAX(run_ts) FROM screen_scores WHERE region = :region)
                  AND region = :region
                  AND symbol IN ({placeholders})
            """), params).fetchall()
            return {
                r[0]: {
                    "score_growth": float(r[1] or 0),
                    "score_value": float(r[2] or 0),
                    "score_quality": float(r[3] or 0),
                    "score_momentum": float(r[4] or 0),
                    "score_risk": float(r[5] or 0),
                }
                for r in rows
            }
    except Exception as e:
        log.warning("_load_factor_scores failed: %s", e)
        return {}

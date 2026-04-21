"""Unified Opportunities Engine — Lead Analyst is the only source.

Surfaces symbols whose latest fresh Lead Analyst verdict is POSITIVE.
Quant `universe_scores` is no longer a candidate source (pre-launch
simplification 2026-04-17 — was surfacing symbols whose LA verdict
contradicted the quant view, leading to mislabeled buckets like BMY
NEUTRAL → "high_conviction").

Strict policy:
  - candidate must have analyst_research row with view='POSITIVE'
  - row's model_version must equal 'lead_analyst:v1'
  - row's run_ts must be within LEAD_ANALYST_OPPORTUNITY_LOOKBACK_DAYS
"""
from __future__ import annotations

import json as _json
import logging
import os
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy import text

from ..core.user_scope import normalize_user_id
from ..db import get_engine

log = logging.getLogger(__name__)

# ── Tunables ─────────────────────────────────────────────────────────────────

OPPORTUNITIES_ENABLED = os.getenv("OPPORTUNITIES_ENABLED", "1").lower() in ("1", "true", "yes")
# Tighter than the global IDEAS_LOOKBACK_DAYS (14) — opportunities should
# reflect today's verdicts, not last week's.
LEAD_ANALYST_OPPORTUNITY_LOOKBACK_DAYS = int(os.getenv(
    "LEAD_ANALYST_OPPORTUNITY_LOOKBACK_DAYS", "7"))

# Scoring weights (must sum to 1.0)
W_CONVICTION = 0.35
W_UPSIDE = 0.20
W_FIT = 0.15
W_METHODOLOGY = 0.15
W_DEPTH = 0.10
W_RECENCY = 0.05

DISCLOSURE_TEXT = (
    "AI-generated analysis for informational purposes only. "
    "Not financial advice. Always do your own research."
)


# ── Helpers ──────────────────────────────────────────────────────────────────

def _json_safe(obj: Any) -> Any:
    if isinstance(obj, Decimal):
        return float(obj)
    if isinstance(obj, datetime):
        return obj.isoformat()
    if isinstance(obj, dict):
        return {k: _json_safe(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_json_safe(v) for v in obj]
    return obj


def _clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))


def _as_dict(v: Any) -> dict:
    if isinstance(v, dict):
        return v
    if isinstance(v, str):
        try:
            d = _json.loads(v)
            return d if isinstance(d, dict) else {}
        except Exception:
            return {}
    return {}


# ── Portfolio context ────────────────────────────────────────────────────────

def _load_portfolio_context(user_id: str) -> dict[str, Any]:
    """Load holdings + gap analysis. Returns empty context if no portfolio."""
    try:
        from .coverage_slots import diagnose_portfolio_gaps
        gaps = diagnose_portfolio_gaps(user_id, region="us")
    except Exception as e:
        log.warning("opportunities: gap diagnosis failed: %s", e)
        gaps = {"missing_sectors": [], "underweight_sectors": [], "concentration_hhi": 0, "held_symbols": []}

    held_set = set(gaps.get("held_symbols", []))

    # Build sector weights from holdings
    held_sectors: dict[str, float] = {}
    try:
        eng = get_engine()
        with eng.connect() as conn:
            # Try with screen_results JOIN for sector info, fall back to positions-only
            try:
                rows = conn.execute(text("""
                    SELECT p.symbol, p.mkt_value, COALESCE(s.sector, 'Unknown') as sector
                    FROM portfolio_positions p
                    LEFT JOIN screen_results s ON s.symbol = p.symbol AND s.region = 'us'
                    WHERE (p.user_id = :uid OR p.user_id IS NULL) AND p.symbol IS NOT NULL
                """), {"uid": user_id}).fetchall()
            except Exception:
                rows = conn.execute(text("""
                    SELECT symbol, mkt_value, 'Unknown' as sector
                    FROM portfolio_positions
                    WHERE (user_id = :uid OR user_id IS NULL) AND symbol IS NOT NULL
                """), {"uid": user_id}).fetchall()
            total = sum(float(r[1] or 0) for r in rows)
            if total > 0:
                for r in rows:
                    sec = r[2] or "Unknown"
                    held_sectors[sec] = held_sectors.get(sec, 0) + float(r[1] or 0) / total
                    held_set.add(r[0])  # ensure held symbols are captured
    except Exception as e:
        log.warning("opportunities: holdings load failed: %s", e)

    return {
        "held_symbols": held_set,
        "held_sectors": held_sectors,
        "missing_sectors": gaps.get("missing_sectors", []),
        "underweight_sectors": gaps.get("underweight_sectors", []),
        "concentration_hhi": gaps.get("concentration_hhi", 0),
        "has_portfolio": len(held_set) > 0,
    }


# ── Methodology alignment ───────────────────────────────────────────────────

def _load_methodology_context(user_id: str, symbols: list[str], region: str) -> tuple[str, dict[str, float]]:
    """Returns (methodology_name, {symbol: alignment_score 0-1})."""
    methodology = "balanced"
    weights = {"w_growth": 0.2, "w_value": 0.2, "w_quality": 0.2, "w_mom": 0.2, "w_risk": 0.2}
    try:
        from .user_rankings import _resolve_user_methodology
        from .analyst_agent import _SCREENER_METHODOLOGY_WEIGHTS
        methodology = _resolve_user_methodology(user_id, region)
        weights = _SCREENER_METHODOLOGY_WEIGHTS.get(methodology, weights)
    except Exception:
        pass

    # Load factor scores
    factor_scores: dict[str, dict[str, float]] = {}
    if symbols:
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
                      AND region = :region AND symbol IN ({placeholders})
                """), params).fetchall()
                for r in rows:
                    factor_scores[r[0]] = {
                        "score_growth": float(r[1] or 0), "score_value": float(r[2] or 0),
                        "score_quality": float(r[3] or 0), "score_momentum": float(r[4] or 0),
                        "score_risk": float(r[5] or 0),
                    }
        except Exception:
            pass

    # Compute alignment per symbol
    alignment: dict[str, float] = {}
    for sym in symbols:
        f = factor_scores.get(sym)
        if f:
            raw = (
                weights.get("w_growth", 0.2) * f["score_growth"]
                + weights.get("w_value", 0.2) * f["score_value"]
                + weights.get("w_quality", 0.2) * f["score_quality"]
                + weights.get("w_mom", 0.2) * f["score_momentum"]
                - weights.get("w_risk", 0.2) * f["score_risk"]
            )
            alignment[sym] = _clamp((raw + 20) / 100.0, 0.0, 1.0)
        else:
            alignment[sym] = 0.5  # neutral when no data
    return methodology, alignment


# ── Sector/industry lookup for symbols missing metadata ─────────────────────

def _batch_lookup_sectors(eng: Any, symbols: list[str], region: str) -> dict[str, dict]:
    """Lookup sector, industry, upside_pct from universe_scores or screener tables."""
    if not symbols:
        return {}
    result: dict[str, dict] = {}
    try:
        with eng.connect() as conn:
            is_pg = conn.engine.dialect.name != "sqlite"
            if is_pg:
                rows = conn.execute(text("""
                    SELECT DISTINCT ON (symbol) symbol, sector, industry, upside_pct
                    FROM universe_scores
                    WHERE symbol = ANY(:syms) AND region = :region
                    ORDER BY symbol, run_ts DESC
                """), {"syms": symbols, "region": region}).fetchall()
            else:
                ph = ", ".join(f":s{i}" for i in range(len(symbols)))
                params: dict[str, Any] = {f"s{i}": s for i, s in enumerate(symbols)}
                params["region"] = region
                rows = conn.execute(text(f"""
                    SELECT symbol, sector, industry, upside_pct
                    FROM universe_scores
                    WHERE symbol IN ({ph}) AND region = :region
                    GROUP BY symbol
                """), params).fetchall()
            for r in rows:
                result[r[0]] = {
                    "sector": r[1],
                    "industry": r[2],
                    "upside_pct": float(r[3]) if r[3] is not None else None,
                }

            # Fallback: try user_screener_rankings for any still missing
            missing = [s for s in symbols if s not in result]
            if missing:
                if is_pg:
                    rows2 = conn.execute(text("""
                        SELECT DISTINCT ON (symbol) symbol, sector
                        FROM user_screener_rankings
                        WHERE symbol = ANY(:syms)
                        ORDER BY symbol, run_ts DESC
                    """), {"syms": missing}).fetchall()
                else:
                    ph2 = ", ".join(f":m{i}" for i in range(len(missing)))
                    params2 = {f"m{i}": s for i, s in enumerate(missing)}
                    rows2 = conn.execute(text(f"""
                        SELECT symbol, sector FROM user_screener_rankings
                        WHERE symbol IN ({ph2}) GROUP BY symbol
                    """), params2).fetchall()
                for r in rows2:
                    if r[0] not in result:
                        result[r[0]] = {"sector": r[1], "industry": None, "upside_pct": None}
    except Exception as e:
        log.warning("_batch_lookup_sectors failed: %s", e)
    return result


# ── Deep pool (LLM-analyzed symbols) ────────────────────────────────────────

def _load_deep_pool(user_id: str, region: str) -> list[dict[str, Any]]:
    """Load POSITIVE symbols from analyst_research directly.

    Queries analyst_research without requiring analyst_rankings JOIN,
    since batch adversarial runs populate research but not rankings.
    Uses _build_idea_payload() to transform rows into rich idea format.
    """
    try:
        from .analyst import _build_idea_payload, _json_safe as analyst_json_safe

        eng = get_engine()
        with eng.connect() as conn:
            # Get latest run_ts to anchor the lookback window
            latest = conn.execute(text(
                "SELECT MAX(run_ts) FROM analyst_research "
                "WHERE user_id = :uid AND region = :region"
            ), {"uid": user_id, "region": region}).fetchone()

            if not latest or not latest[0]:
                # Fallback: try "default" user
                if user_id != "default":
                    latest = conn.execute(text(
                        "SELECT MAX(run_ts) FROM analyst_research "
                        "WHERE user_id = 'default' AND region = :region"
                    ), {"region": region}).fetchone()
                    if latest and latest[0]:
                        user_id = "default"
                    else:
                        return []
                else:
                    return []

            cutoff = datetime.now(timezone.utc) - timedelta(
                days=LEAD_ANALYST_OPPORTUNITY_LOOKBACK_DAYS)

            # Strict: only fresh Lead Analyst POSITIVE verdicts surface as
            # opportunities. model_version is the canonical 'lead_analyst:v1'
            # (legacy 'analyst.py:v5' and older 'lead_analyst:v2' rows are
            # excluded). DISTINCT ON is PG-specific; use ROW_NUMBER() for
            # SQLite compatibility (test fixtures use SQLite).
            #
            # Phase 7.22:
            # F3 — pick latest-per-symbol FIRST, THEN filter view='POSITIVE'.
            #   Previously `WHERE view='POSITIVE'` was inside the DISTINCT ON
            #   inner SELECT, which meant a symbol could surface via an OLDER
            #   POSITIVE row even after a NEWER LA run had downgraded it
            #   (observed: BMY surfacing as POSITIVE when latest verdict is
            #   NEUTRAL). The inversion enforces "latest verdict must be
            #   POSITIVE" — no stale-verdict leakage.
            # F4 — require a usable target. Rows with view=POSITIVE but no
            #   upside_pct AND no target_range.target_base render as
            #   "Dawo has not published a price target" on the UI. Filter
            #   them out so every surfaced opp has an actionable number.
            # Phase 7.22/F7: also exclude rows whose `thesis` starts with a
            # known LLM-error pattern (Phase 7.22/F6 blocks future persistence
            # but 417 historical rows still exist with these placeholder
            # theses). These rows can have view=POSITIVE from the fallback
            # default but no real analysis. Pattern-match on the thesis
            # preamble — case-insensitive because prod has both sanitized
            # and un-sanitized versions.
            _THESIS_EXCLUDE_CLAUSE = """
                AND thesis NOT ILIKE 'analysis temporarily unavailable%'
                AND thesis NOT ILIKE 'adjudication unavailable%'
                AND thesis NOT ILIKE 'analysis failed:%'
                AND thesis NOT ILIKE 'bull analysis unavailable%'
                AND thesis NOT ILIKE 'bear analysis unavailable%'
            """
            # SQLite doesn't support ILIKE; use LIKE with lower(thesis).
            _THESIS_EXCLUDE_CLAUSE_SQLITE = """
                AND lower(thesis) NOT LIKE 'analysis temporarily unavailable%'
                AND lower(thesis) NOT LIKE 'adjudication unavailable%'
                AND lower(thesis) NOT LIKE 'analysis failed:%'
                AND lower(thesis) NOT LIKE 'bull analysis unavailable%'
                AND lower(thesis) NOT LIKE 'bear analysis unavailable%'
            """
            is_sqlite = conn.engine.dialect.name == "sqlite"
            if is_sqlite:
                sql = f"""
                    SELECT * FROM (
                        SELECT *,
                               ROW_NUMBER() OVER (PARTITION BY symbol ORDER BY run_ts DESC) AS _rn
                        FROM analyst_research
                        WHERE run_ts >= :cutoff
                          AND user_id = :uid AND region = :region
                          AND model_version = 'lead_analyst:v1'
                          AND thesis IS NOT NULL AND thesis != ''
                          {_THESIS_EXCLUDE_CLAUSE_SQLITE}
                    ) sub
                    WHERE _rn = 1
                      AND view = 'POSITIVE'
                      AND (
                        upside_pct IS NOT NULL
                        OR json_extract(target_range, '$.target_base') IS NOT NULL
                      )
                    ORDER BY conviction DESC
                    LIMIT 200
                """
            else:
                sql = f"""
                    SELECT * FROM (
                        SELECT DISTINCT ON (symbol) *
                        FROM analyst_research
                        WHERE run_ts >= :cutoff
                          AND user_id = :uid AND region = :region
                          AND model_version = 'lead_analyst:v1'
                          AND thesis IS NOT NULL AND thesis != ''
                          {_THESIS_EXCLUDE_CLAUSE}
                        ORDER BY symbol, run_ts DESC
                    ) latest
                    WHERE view = 'POSITIVE'
                      AND (
                        upside_pct IS NOT NULL
                        OR (target_range ->> 'target_base') IS NOT NULL
                      )
                    ORDER BY conviction DESC NULLS LAST
                    LIMIT 200
                """
            rows = conn.execute(text(sql), {
                "cutoff": cutoff, "uid": user_id, "region": region,
            }).mappings().all()

        # Enrich with sector/industry from universe_scores or user_screener_rankings
        deep_syms = [dict(r)["symbol"] for r in rows]
        sector_map = _batch_lookup_sectors(eng, deep_syms, region)

        ideas = []
        for r in rows:
            row = dict(r)
            sym = row.get("symbol", "")
            # Parse checklist_json if it's a string
            ck = row.get("checklist_json")
            if isinstance(ck, str):
                try:
                    row["checklist_json"] = _json.loads(ck)
                except Exception:
                    row["checklist_json"] = {}
            # Parse other JSON fields that _build_idea_payload expects
            for jf in ("price_snapshot", "target_range"):
                val = row.get(jf)
                if isinstance(val, str):
                    try:
                        row[jf] = _json.loads(val)
                    except Exception:
                        pass
            # Inject sector from universe_scores if missing
            if not row.get("sector") and sym in sector_map:
                row["sector"] = sector_map[sym].get("sector")
                row["industry"] = sector_map[sym].get("industry")

            idea = _build_idea_payload(row)
            # Carry over sector/industry to the idea
            if not idea.get("sector") and sym in sector_map:
                idea["sector"] = sector_map[sym].get("sector")
                idea["industry"] = sector_map[sym].get("industry")
            # Backfill upside_pct from universe_scores if research didn't set it
            if idea.get("upside_pct") is None and sym in sector_map:
                idea["upside_pct"] = sector_map[sym].get("upside_pct")

            idea["_source"] = "analyst_pipeline"
            idea["_data_depth"] = "deep"
            ideas.append(idea)

        log.info("opportunities: deep pool loaded %d POSITIVE symbols (cutoff=%s)", len(ideas), cutoff)
        return ideas
    except Exception as e:
        log.warning("opportunities: deep pool failed: %s", e)
        return []


# ── Wide pool (quant-scored universe) ────────────────────────────────────────

def _load_wide_pool(region: str) -> list[dict[str, Any]]:
    """Load top POSITIVE symbols from universe_scores."""
    try:
        eng = get_engine()
        with eng.connect() as conn:
            # Check table exists
            try:
                conn.execute(text("SELECT 1 FROM universe_scores LIMIT 1"))
            except Exception:
                return []

            rows = conn.execute(text("""
                SELECT symbol, sector, industry, score_composite, market_cap,
                       upside_pct, conviction, view, pe_fwd, fcf_yield,
                       growth_rate, vol_1y, run_ts
                FROM universe_scores
                WHERE view = 'POSITIVE' AND region = :region
                  AND run_ts = (SELECT MAX(run_ts) FROM universe_scores WHERE region = :region)
                ORDER BY score_composite DESC
                LIMIT :lim
            """), {"region": region, "lim": WIDE_POOL_LIMIT}).mappings().all()

            candidates = []
            for r in rows:
                candidates.append({
                    "symbol": r["symbol"],
                    "sector": r.get("sector"),
                    "industry": r.get("industry"),
                    "market_cap": float(r["market_cap"]) if r.get("market_cap") else None,
                    "conviction": float(r["conviction"]) if r.get("conviction") else 50,
                    "upside_pct": float(r["upside_pct"]) if r.get("upside_pct") else None,
                    "view": r.get("view", "POSITIVE"),
                    "summary": None,
                    "why_now": None,
                    "pe_fwd": float(r["pe_fwd"]) if r.get("pe_fwd") else None,
                    "fcf_yield": float(r["fcf_yield"]) if r.get("fcf_yield") else None,
                    "growth_rate": float(r["growth_rate"]) if r.get("growth_rate") else None,
                    "last_updated": r["run_ts"].isoformat() if hasattr(r.get("run_ts"), "isoformat") else str(r.get("run_ts") or ""),
                    "_source": "universe_scorer",
                    "_data_depth": "quant",
                })
            return candidates
    except Exception as e:
        log.warning("opportunities: wide pool failed: %s", e)
        return []


# ── Enrichment for quant-only symbols ────────────────────────────────────────

def _enrich_quant_candidates(candidates: dict[str, dict], eng: Any) -> None:
    """Add sell-side, forensic, insider data to quant-only candidates in-place."""
    quant_syms = [sym for sym, c in candidates.items() if c.get("data_depth") == "quant"]
    if not quant_syms:
        return
    try:
        with eng.connect() as conn:
            is_pg = conn.engine.dialect.name != "sqlite"

            # Sell-side ratings
            if is_pg:
                rows = conn.execute(text("""
                    SELECT DISTINCT ON (symbol) symbol,
                           buy_count, hold_count, sell_count, consensus_rating
                    FROM sell_side_ratings WHERE symbol = ANY(:syms)
                    ORDER BY symbol, fetched_at DESC
                """), {"syms": quant_syms}).fetchall()
            else:
                ph = ", ".join(f":s{i}" for i in range(len(quant_syms)))
                params = {f"s{i}": s for i, s in enumerate(quant_syms)}
                rows = conn.execute(text(f"""
                    SELECT symbol, buy_count, hold_count, sell_count, consensus_rating
                    FROM sell_side_ratings WHERE symbol IN ({ph})
                    GROUP BY symbol
                """), params).fetchall()
            for r in rows:
                sym = r[0]
                if sym in candidates:
                    candidates[sym]["sell_side_consensus"] = {
                        "buy_count": r[1], "hold_count": r[2],
                        "sell_count": r[3], "consensus_rating": float(r[4]) if r[4] else None,
                    }
                    if candidates[sym]["data_depth"] == "quant":
                        candidates[sym]["data_depth"] = "enriched"

            # Forensic flags
            if is_pg:
                rows = conn.execute(text("""
                    SELECT DISTINCT ON (symbol) symbol, piotroski_f, beneish_m
                    FROM forensic_signals WHERE symbol = ANY(:syms)
                    ORDER BY symbol, run_ts DESC
                """), {"syms": quant_syms}).fetchall()
            else:
                rows = conn.execute(text(f"""
                    SELECT symbol, piotroski_f, beneish_m
                    FROM forensic_signals WHERE symbol IN ({ph})
                    GROUP BY symbol
                """), params).fetchall()
            for r in rows:
                sym = r[0]
                if sym in candidates:
                    flags = []
                    if r[1] is not None and r[1] >= 7:
                        flags.append(f"Piotroski F-score: {r[1]}")
                    if r[2] is not None and r[2] < -2.22:
                        flags.append("Beneish: low manipulation risk")
                    if flags:
                        candidates[sym]["forensic_flags"] = flags
                        if candidates[sym]["data_depth"] == "quant":
                            candidates[sym]["data_depth"] = "enriched"

            # Short interest (for contrarian channel)
            if is_pg:
                rows = conn.execute(text("""
                    SELECT DISTINCT ON (symbol) symbol, short_interest_pct
                    FROM insider_signals WHERE symbol = ANY(:syms) AND short_interest_pct IS NOT NULL
                    ORDER BY symbol, run_ts DESC
                """), {"syms": quant_syms}).fetchall()
            else:
                rows = conn.execute(text(f"""
                    SELECT symbol, short_interest_pct
                    FROM insider_signals WHERE symbol IN ({ph}) AND short_interest_pct IS NOT NULL
                    GROUP BY symbol
                """), params).fetchall()
            for r in rows:
                sym = r[0]
                if sym in candidates:
                    candidates[sym]["_short_interest_pct"] = float(r[1]) if r[1] else 0

    except Exception as e:
        log.warning("opportunities: enrichment failed: %s", e)


# ── Scoring ──────────────────────────────────────────────────────────────────

def _score_opportunity(
    c: dict[str, Any],
    portfolio: dict[str, Any],
    methodology_alignment: dict[str, float],
) -> float:
    """Score a single opportunity candidate. Returns 0-100."""
    sym = c.get("symbol", "")

    # Conviction norm (0-1)
    conviction = float(c.get("conviction") or 50)
    conviction_norm = conviction / 100.0

    # Upside norm (0-1): 50% upside = 1.0
    upside = float(c.get("upside_pct") or 0)
    upside_norm = _clamp(upside * 2.0, 0.0, 1.0)

    # Portfolio fit norm (0-1) — BONUS, not filter
    fit = 0.0
    sector = c.get("sector", "")
    held = sym in portfolio.get("held_symbols", set())
    if not held:
        fit += 0.15  # baseline: any new position has diversification value
        if sector in portfolio.get("missing_sectors", []):
            fit += 0.40
        elif sector in portfolio.get("underweight_sectors", []):
            fit += 0.25
        if portfolio.get("concentration_hhi", 0) > 1500 and sector not in portfolio.get("held_sectors", {}):
            fit += 0.20
    fit_norm = _clamp(fit, 0.0, 1.0)

    # Methodology alignment (0-1)
    meth_norm = methodology_alignment.get(sym, 0.5)

    # Data depth bonus (0-1)
    depth = c.get("data_depth", "quant")
    depth_bonus = 1.0 if depth == "deep" else (0.5 if depth == "enriched" else 0.0)

    # Recency bonus (0-1)
    recency = 0.5  # default
    updated = c.get("last_updated")
    if updated:
        try:
            if isinstance(updated, str):
                from dateutil.parser import parse as _parse_dt
                dt = _parse_dt(updated)
            else:
                dt = updated
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            days_old = (datetime.now(timezone.utc) - dt).total_seconds() / 86400
            recency = _clamp(1.0 - days_old / 14.0, 0.0, 1.0)
        except Exception:
            pass

    score = (
        W_CONVICTION * conviction_norm
        + W_UPSIDE * upside_norm
        + W_FIT * fit_norm
        + W_METHODOLOGY * meth_norm
        + W_DEPTH * depth_bonus
        + W_RECENCY * recency
    ) * 100.0

    return round(_clamp(score, 0, 100), 1)


# ── Channel assignment ───────────────────────────────────────────────────────

def _assign_channel(c: dict[str, Any], portfolio: dict[str, Any]) -> tuple[str, str]:
    """Assign a Lead-Analyst-blessed POSITIVE candidate to a channel.

    Every candidate reaching this function has view='POSITIVE' and a fresh
    lead_analyst:v1 row, so the depth/source check from the old impl is
    unnecessary. Order matters: we test in priority of bucket appeal.
    """
    conviction = float(c.get("conviction") or 0)
    prob_bull = c.get("probability_bull")
    debate_used = c.get("debate_used", False)
    fit_score = c.get("portfolio_fit_score", 0)
    short_int = float(c.get("_short_interest_pct") or 0)

    # Extract momentum from signals if available
    signals = c.get("signals") or {}
    momentum_label = ""
    if isinstance(signals, dict):
        mom = signals.get("price_momentum_signal")
        if isinstance(mom, dict):
            momentum_label = str(mom.get("label", ""))
        elif isinstance(mom, str):
            momentum_label = mom

    # 1. HIGH CONVICTION — Lead Analyst conviction >= 65
    if conviction >= 65:
        if debate_used and prob_bull and float(prob_bull) >= 0.60:
            return ("high_conviction",
                    f"Strong scorecard ({float(prob_bull):.0%} bull), conviction {conviction:.0f}")
        return ("high_conviction", f"Lead Analyst conviction {conviction:.0f}")

    # 2. CONTRARIAN — POSITIVE despite bearish market signals
    if conviction >= 55 and (short_int > 8.0 or momentum_label in ("weak", "negative", "deteriorating")):
        parts = []
        if short_int > 8.0:
            parts.append(f"{short_int:.0f}% short interest")
        if momentum_label in ("weak", "negative", "deteriorating"):
            parts.append("negative momentum")
        return ("contrarian", f"POSITIVE despite {', '.join(parts)}")

    # 3. PORTFOLIO FIT — fills allocation gap
    if fit_score >= 40:
        tags = c.get("portfolio_tags", [])
        return ("portfolio_fit", tags[0] if tags else "Improves diversification")

    # 4. MOMENTUM — strong technical signals
    if momentum_label in ("strong", "positive", "improving"):
        return ("momentum", f"Strong momentum, conviction {conviction:.0f}")

    # 5. Default: low-conviction LA POSITIVE that doesn't fit a sharper bucket
    tags = c.get("portfolio_tags", [])
    return ("portfolio_fit", tags[0] if tags else "Diversification benefit")


# ── Portfolio tags ───────────────────────────────────────────────────────────

def _compute_portfolio_tags(c: dict[str, Any], portfolio: dict[str, Any]) -> list[str]:
    tags: list[str] = []
    sector = c.get("sector", "")
    held_sectors = portfolio.get("held_sectors", {})

    if sector in portfolio.get("missing_sectors", []):
        tags.append(f"Fills {sector} gap")
    elif sector in portfolio.get("underweight_sectors", []):
        tags.append(f"Strengthens underweight {sector}")
    elif held_sectors.get(sector, 0) > 0.20:
        pct = held_sectors[sector]
        tags.append(f"Strong conviction despite {pct:.0%} {sector} weight")

    if portfolio.get("concentration_hhi", 0) > 1500 and sector not in held_sectors:
        tags.append("Reduces portfolio concentration")

    return tags


# ── Main entry point ─────────────────────────────────────────────────────────

def get_unified_opportunities(
    user_id: str,
    region: str = "us",
    limit: int = 20,
) -> dict[str, Any]:
    """Unified opportunities: merge deep + wide pools, score, categorize, return."""
    if not OPPORTUNITIES_ENABLED:
        return {"ok": True, "opportunities": [], "skipped": True}

    uid = normalize_user_id(user_id)

    # 1. Single source: fresh Lead Analyst POSITIVE verdicts.
    #    Pre-2026-04-17 also merged a quant `wide_pool` from universe_scores
    #    which surfaced symbols whose LA verdict contradicted the quant view
    #    (BMY NEUTRAL → "high_conviction" via fallback rule). Removed.
    deep_ideas = _load_deep_pool(uid, region)

    candidates: dict[str, dict[str, Any]] = {}
    for idea in deep_ideas:
        sym = idea.get("symbol")
        if sym:
            idea["data_depth"] = "deep"
            idea["source"] = "lead_analyst"
            candidates[sym] = idea

    if not candidates:
        return {"ok": True, "opportunities": [],
                "meta": {"deep_analyzed_count": 0,
                         "reason": "no_lead_analyst_positive"}}

    # 2b. Tag ETFs with asset_type so frontend can distinguish
    try:
        etf_syms = set(candidates.keys())
        eng = get_engine()
        with eng.connect() as conn:
            etf_rows = conn.execute(text(
                "SELECT symbol, asset_class FROM etf_reference "
                "WHERE symbol = ANY(:syms)"
            ), {"syms": list(etf_syms)}).fetchall()
        etf_map = {r[0]: r[1] for r in etf_rows}
        for sym, cls in etf_map.items():
            if sym in candidates:
                at = "equity_etf" if cls == "Equity" else "bond_etf" if cls in ("Bond", "Fixed Income") else "cash_etf" if cls == "Money Market" else "alternative"
                candidates[sym]["asset_type"] = at
    except Exception as e:
        log.debug("opportunities: etf tagging failed (non-fatal): %s", e)

    # 3. Load portfolio context
    portfolio = _load_portfolio_context(uid)

    # 4. Load methodology alignment (Lead Analyst candidates already have
    #    sell-side/forensic/insider data baked in by run_analyst_latest's
    #    enrichment pipeline — no extra enrichment step needed).
    all_syms = list(candidates.keys())
    methodology, alignment = _load_methodology_context(uid, all_syms, region)

    # 6. Score, tag, and categorize
    held_set = portfolio.get("held_symbols", set())
    for sym, c in candidates.items():
        c["held"] = sym in held_set
        c["portfolio_tags"] = _compute_portfolio_tags(c, portfolio)
        c["portfolio_fit_score"] = round(
            _score_fit_component(c, portfolio) * 100, 1
        )
        c["methodology_alignment"] = round(alignment.get(sym, 0.5), 3)
        c["methodology"] = methodology
        c["opportunity_score"] = _score_opportunity(c, portfolio, alignment)
        channel, reason = _assign_channel(c, portfolio)
        c["channel"] = channel
        c["channel_reason"] = reason

    # 7. Sort by opportunity_score DESC, exclude held, take top N
    ranked = sorted(
        [c for c in candidates.values() if not c.get("held")],
        key=lambda x: x.get("opportunity_score", 0),
        reverse=True,
    )[:limit]

    # 8. Build channel index
    channels: dict[str, list[str]] = {}
    for c in ranked:
        ch = c.get("channel", "momentum")
        channels.setdefault(ch, []).append(c.get("symbol", ""))

    # 9. Clean internal fields before returning
    for c in ranked:
        for k in ("_source", "_data_depth", "_short_interest_pct"):
            c.pop(k, None)

    return _json_safe({
        "ok": True,
        "opportunities": ranked,
        "channels": channels,
        "meta": {
            "deep_analyzed_count": len(candidates),
            "user_methodology": methodology,
            "has_portfolio": portfolio.get("has_portfolio", False),
        },
        "disclosure": DISCLOSURE_TEXT,
    })


def get_compact_opportunities_for_context(
    user_id: str | None = None,
    region: str = "us",
    limit: int = 5,
) -> list[dict[str, Any]]:
    """Return a slim list of top opportunities suitable for LLM context injection.

    Strips heavy fields (bull/bear cases, probability distributions, evidence)
    and keeps only what the LLM needs to reference opportunities in conversation.
    """
    _KEEP = {
        "symbol", "sector", "asset_type", "held",
        "opportunity_score", "channel", "channel_reason",
        "conviction", "upside_pct", "summary", "why_now",
        "portfolio_fit_score", "portfolio_tags",
    }
    try:
        result = get_unified_opportunities(
            user_id=user_id, region=region, limit=max(1, min(limit, 10)),
        )
        if not result.get("ok") or not result.get("opportunities"):
            return []
        return [
            {k: v for k, v in opp.items() if k in _KEEP and v is not None}
            for opp in result["opportunities"][:limit]
        ]
    except Exception as exc:
        log.warning("get_compact_opportunities_for_context failed: %s", exc)
        return []


def _score_fit_component(c: dict[str, Any], portfolio: dict[str, Any]) -> float:
    """Portfolio fit as 0-1 value for display. Same logic as in _score_opportunity."""
    fit = 0.0
    sector = c.get("sector", "")
    held = c.get("held", False)
    if not held:
        fit += 0.15
        if sector in portfolio.get("missing_sectors", []):
            fit += 0.40
        elif sector in portfolio.get("underweight_sectors", []):
            fit += 0.25
        if portfolio.get("concentration_hhi", 0) > 1500 and sector not in portfolio.get("held_sectors", {}):
            fit += 0.20
    return _clamp(fit, 0.0, 1.0)

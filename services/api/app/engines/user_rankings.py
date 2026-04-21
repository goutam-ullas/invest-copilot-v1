# app/engines/user_rankings.py
"""
Per-user screener re-ranking engine.

Re-weights global screener factor scores (screen_scores) using the user's IPS-derived
methodology weights to produce a personalized ranked list stored in user_screener_rankings.
The advisor and analyst use get_user_analysis_symbols() to pull the user's top symbols
instead of the global top-50.
"""
from __future__ import annotations

import logging
import os
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text

from ..db import get_engine
from ..core.config import settings
from ..core.user_scope import normalize_user_id

log = logging.getLogger(__name__)

USER_RANKINGS_ENABLED = os.getenv("USER_RANKINGS_ENABLED", "1").lower() in ("1", "true", "yes")

_VALID_METHODOLOGIES = {"balanced", "growth", "value", "quality", "momentum", "defensive"}


# ---------------------------------------------------------------------------
# IPS → methodology mapping
# ---------------------------------------------------------------------------

def _ips_to_methodology(
    risk_profile: Any,
    horizon_years: int | None,
    goals_json: Any,
) -> str:
    """Map user investment policy statement fields to a screener methodology preset.

    `goals_json` may be a Python dict (from psycopg2 auto-parsing JSONB
    columns) or a str (from other callers). `risk_profile` may be a
    dict if the caller mis-resolves a JSON cell. Normalize both defensively
    into lowercase strings before the keyword-match step.
    """
    import json as _json

    # Normalize risk_profile → str
    if isinstance(risk_profile, (dict, list)):
        risk_profile = _json.dumps(risk_profile)
    risk = (str(risk_profile) if risk_profile is not None else "").lower().strip()

    # Normalize goals_json → str. JSONB columns arrive as dict; stringify
    # via json.dumps so keyword scans ("growth", "retire", ...) still work
    # against the serialized JSON text.
    if isinstance(goals_json, (dict, list)):
        goals_json = _json.dumps(goals_json)
    goals = (str(goals_json) if goals_json is not None else "").lower()

    # Risk-based rules (highest priority)
    if risk in ("conservative", "low"):
        return "defensive"
    if risk in ("aggressive", "high"):
        if horizon_years is not None and horizon_years <= 3:
            return "momentum"
        return "growth"
    if risk in ("moderate", "balanced", "medium"):
        return "balanced"

    # Horizon-based rules (when risk not set)
    if horizon_years is not None:
        if horizon_years >= 10:
            return "quality"
        if horizon_years <= 2:
            return "momentum"

    # Goal keyword rules
    if any(kw in goals for kw in ("income", "dividend", "retire", "retirement")):
        return "defensive"
    if any(kw in goals for kw in ("growth", "appreciation")):
        return "growth"
    if any(kw in goals for kw in ("value", "undervalued")):
        return "value"

    return "balanced"


# ---------------------------------------------------------------------------
# Methodology resolution
# ---------------------------------------------------------------------------

def _resolve_user_methodology(user_id: str, region: str) -> str:
    """
    Return the screener methodology for a user.

    Priority:
    1. Explicit screener_methodology set in analyst_user_profiles
    2. Derived from user_investment_policy (risk_profile, horizon_years, goals_json)
    3. Default: "balanced"
    """
    try:
        eng = get_engine()
        with eng.connect() as conn:
            # 1. Explicit profile row
            row = conn.execute(
                text(
                    "SELECT screener_methodology FROM analyst_user_profiles "
                    "WHERE user_id = :uid AND region = :reg LIMIT 1"
                ),
                {"uid": user_id, "reg": region},
            ).fetchone()
            if row and row[0] and row[0] in _VALID_METHODOLOGIES:
                return row[0]

            # 2. User investment policy
            ips = conn.execute(
                text(
                    "SELECT risk_profile, horizon_years, goals_json "
                    "FROM user_investment_policy WHERE user_id = :uid LIMIT 1"
                ),
                {"uid": user_id},
            ).fetchone()
            if ips:
                return _ips_to_methodology(
                    risk_profile=ips[0],
                    horizon_years=ips[1],
                    goals_json=ips[2],
                )
    except Exception as e:
        log.warning("_resolve_user_methodology(%s) failed: %s", user_id, e)
    return "balanced"


# ---------------------------------------------------------------------------
# Core compute
# ---------------------------------------------------------------------------

def compute_user_rankings(user_id: str, region: str = "us", top_n: int = 200) -> dict:
    """
    Re-weight global screen_scores with the user's methodology weights and persist to
    user_screener_rankings. Appends active_coverage symbols not already in the list.

    Returns {"ok": bool, "count": int, "methodology": str}.
    """
    if not USER_RANKINGS_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}

    uid = normalize_user_id(user_id)
    try:
        from .analyst_agent import _SCREENER_METHODOLOGY_WEIGHTS
        methodology = _resolve_user_methodology(uid, region)
        weights = _SCREENER_METHODOLOGY_WEIGHTS.get(methodology, _SCREENER_METHODOLOGY_WEIGHTS["balanced"])
        w_growth = weights.get("w_growth", 0.20)
        w_value = weights.get("w_value", 0.20)
        w_quality = weights.get("w_quality", 0.20)
        w_mom = weights.get("w_mom", 0.20)
        w_risk = weights.get("w_risk", 0.20)

        now_ts = datetime.now(timezone.utc).isoformat()
        eng = get_engine()
        with eng.connect() as conn:
            # Load per-symbol factor scores from the latest screener run
            rows = conn.execute(
                text(
                    "SELECT symbol, rank, score_growth, score_value, score_quality, "
                    "score_momentum, score_risk FROM screen_scores "
                    "WHERE run_ts = (SELECT MAX(run_ts) FROM screen_scores WHERE region = :region) "
                    "AND region = :region"
                ),
                {"region": region},
            ).fetchall()

            # Compute per-user weighted score
            scored: list[dict[str, Any]] = []
            for r in rows:
                sym = str(r[0] or "").upper().strip()
                if not sym:
                    continue
                g = float(r[2] or 0.0)
                v = float(r[3] or 0.0)
                q = float(r[4] or 0.0)
                m = float(r[5] or 0.0)
                rk = float(r[6] or 0.0)
                user_score = w_growth * g + w_value * v + w_quality * q + w_mom * m - w_risk * rk
                scored.append({
                    "symbol": sym,
                    "global_rank": r[1],
                    "score_growth": g,
                    "score_value": v,
                    "score_quality": q,
                    "score_momentum": m,
                    "score_risk": rk,
                    "user_score": user_score,
                })

            # Sort descending by user_score and assign user_rank
            scored.sort(key=lambda x: x["user_score"], reverse=True)
            for i, item in enumerate(scored):
                item["user_rank"] = i + 1

            # Append active_coverage symbols not already in the scored list
            from .coverage_manager import get_symbols as _get_cov_syms
            cov_syms = _get_cov_syms(uid, region, tier="active_coverage")
            scored_syms = {s["symbol"] for s in scored}
            rank_offset = len(scored) + 1
            for sym in cov_syms:
                sym = sym.upper().strip()
                if sym and sym not in scored_syms:
                    scored.append({
                        "symbol": sym,
                        "global_rank": None,
                        "score_growth": None,
                        "score_value": None,
                        "score_quality": None,
                        "score_momentum": None,
                        "score_risk": None,
                        "user_score": None,
                        "user_rank": rank_offset,
                    })
                    rank_offset += 1

            # Persist — DELETE + INSERT batch
            conn.execute(
                text("DELETE FROM user_screener_rankings WHERE user_id = :uid AND region = :region"),
                {"uid": uid, "region": region},
            )
            for item in scored[:top_n]:
                conn.execute(
                    text("""
                        INSERT INTO user_screener_rankings
                        (user_id, region, symbol, run_ts, methodology,
                         user_score, user_rank, global_rank,
                         w_growth, w_value, w_quality, w_mom, w_risk,
                         score_growth, score_value, score_quality, score_momentum, score_risk)
                        VALUES
                        (:uid, :region, :symbol, :run_ts, :methodology,
                         :user_score, :user_rank, :global_rank,
                         :w_growth, :w_value, :w_quality, :w_mom, :w_risk,
                         :score_growth, :score_value, :score_quality, :score_momentum, :score_risk)
                    """),
                    {
                        "uid": uid,
                        "region": region,
                        "symbol": item["symbol"],
                        "run_ts": now_ts,
                        "methodology": methodology,
                        "user_score": item["user_score"],
                        "user_rank": item["user_rank"],
                        "global_rank": item.get("global_rank"),
                        "w_growth": w_growth,
                        "w_value": w_value,
                        "w_quality": w_quality,
                        "w_mom": w_mom,
                        "w_risk": w_risk,
                        "score_growth": item.get("score_growth"),
                        "score_value": item.get("score_value"),
                        "score_quality": item.get("score_quality"),
                        "score_momentum": item.get("score_momentum"),
                        "score_risk": item.get("score_risk"),
                    },
                )
            conn.commit()

        return {"ok": True, "count": min(len(scored), top_n), "methodology": methodology}
    except Exception as e:
        log.exception("compute_user_rankings(%s) failed: %s", user_id, e)
        return {"ok": False, "error": str(e)}


def refresh_all_users_rankings(region: str = "us") -> dict:
    """Refresh rankings for every user known to the system."""
    try:
        eng = get_engine()
        with eng.connect() as conn:
            uid_rows = conn.execute(
                text("""
                    SELECT DISTINCT user_id FROM analyst_user_profiles
                    WHERE user_id IS NOT NULL AND user_id != ''
                    UNION
                    SELECT DISTINCT user_id FROM user_investment_policy
                    WHERE user_id IS NOT NULL AND user_id != ''
                    UNION
                    SELECT DISTINCT user_id FROM coverage_universe
                    WHERE user_id IS NOT NULL AND user_id != '' AND removed_at IS NULL
                """)
            ).fetchall()
        user_ids = [str(r[0]) for r in uid_rows if r[0]]
    except Exception as e:
        log.exception("refresh_all_users_rankings failed collecting users: %s", e)
        return {"ok": False, "error": str(e)}

    if not user_ids:
        return {"ok": True, "users": 0, "errors": 0}

    errors = 0
    for uid in user_ids:
        result = compute_user_rankings(uid, region)
        if not result.get("ok"):
            errors += 1
    return {"ok": True, "users": len(user_ids), "errors": errors}


# ---------------------------------------------------------------------------
# Symbol list for advisor / analyst
# ---------------------------------------------------------------------------

def get_user_analysis_symbols(user_id: str, region: str = "us", top_n: int = 50) -> list[str]:
    """
    Return the user's personalized symbol shortlist.

    Order: active_coverage symbols first (always included), then user_screener_rankings
    by user_rank. Deduplicates. Falls back to global screen_results top-N if no
    user_screener_rankings rows exist yet.
    """
    uid = normalize_user_id(user_id)
    try:
        from .coverage_manager import get_symbols as _get_cov_syms
        cov_syms = [s.upper() for s in _get_cov_syms(uid, region, tier="active_coverage")]

        eng = get_engine()
        with eng.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT symbol FROM user_screener_rankings "
                    "WHERE user_id = :uid AND region = :region "
                    "ORDER BY user_rank ASC LIMIT :n"
                ),
                {"uid": uid, "region": region, "n": top_n},
            ).fetchall()

        ranked = [str(r[0]).upper() for r in rows if r[0]]

        # Merge: coverage first, then ranked
        seen: set[str] = set()
        result: list[str] = []
        for sym in cov_syms + ranked:
            if sym not in seen:
                seen.add(sym)
                result.append(sym)

        if result:
            return result[:top_n]

        # Fallback: global screen_results top-N
        with eng.connect() as conn:
            fb_rows = conn.execute(
                text(
                    "SELECT symbol FROM screen_results "
                    "WHERE region = :region ORDER BY rank ASC LIMIT :n"
                ),
                {"region": region, "n": top_n},
            ).fetchall()
        return [str(r[0]).upper() for r in fb_rows if r[0]]

    except Exception as e:
        log.warning("get_user_analysis_symbols(%s) failed: %s", user_id, e)
        return []


def get_user_ranked_list(user_id: str, region: str = "us", top_n: int = 100) -> list[dict]:
    """Return the full ranked list with all score columns for display / API response."""
    uid = normalize_user_id(user_id)
    try:
        eng = get_engine()
        with eng.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT user_id, region, symbol, run_ts, methodology, "
                    "user_score, user_rank, global_rank, "
                    "w_growth, w_value, w_quality, w_mom, w_risk, "
                    "score_growth, score_value, score_quality, score_momentum, score_risk "
                    "FROM user_screener_rankings "
                    "WHERE user_id = :uid AND region = :region "
                    "ORDER BY user_rank ASC LIMIT :n"
                ),
                {"uid": uid, "region": region, "n": top_n},
            ).mappings().all()
        return [dict(r) for r in rows]
    except Exception as e:
        log.warning("get_user_ranked_list(%s) failed: %s", user_id, e)
        return []

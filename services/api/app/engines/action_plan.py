"""Unified Portfolio Action Plan — the core product output.

Orchestrates existing engines into one coherent answer:
  1. Diagnose portfolio (xray + risk + factor exposure)
  2. Classify holdings (TRIM / HOLD / ADD)
  3. Generate portfolio-aware BUY ideas
  4. Quantify expected impact

This is what a professional fund manager does: analyze → diagnose → act.
"""
from __future__ import annotations

import logging
import os
from typing import Any

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

ACTION_PLAN_ENABLED = os.getenv("ACTION_PLAN_ENABLED", "1").lower() in ("1", "true", "yes")
CONCENTRATION_TRIM_THRESHOLD = float(os.getenv("ACTION_PLAN_TRIM_CONCENTRATION", "0.15"))
MAX_TRIM_ACTIONS = int(os.getenv("ACTION_PLAN_MAX_TRIMS", "5"))
MAX_ADD_ACTIONS = int(os.getenv("ACTION_PLAN_MAX_ADDS", "3"))
MAX_HOLD_DISPLAY = int(os.getenv("ACTION_PLAN_MAX_HOLDS", "5"))


def generate_action_plan(
    user_id: str,
    account_id: str | None = None,
    region: str = "us",
) -> dict[str, Any]:
    """Generate a unified portfolio action plan.

    Returns:
    {
        "ok": bool,
        "diagnosis": { concentration, sector_gaps, risk_flags, portfolio_var },
        "actions": { "trim": [...], "add": [...], "hold": [...] },
        "impact": { current_hhi, gaps_filled },
    }
    """
    if not ACTION_PLAN_ENABLED:
        return {"ok": True, "skipped": True, "reason": "action_plan_disabled"}

    try:
        # === STEP 1: DIAGNOSE ===
        diagnosis = _diagnose_portfolio(user_id, account_id, region)
        if not diagnosis.get("holdings"):
            return {"ok": True, "diagnosis": {}, "actions": {"trim": [], "add": [], "hold": []},
                    "impact": {}, "message": "No portfolio holdings found"}

        holdings = diagnosis["holdings"]
        held_symbols = {h["symbol"] for h in holdings}

        # === STEP 2: CLASSIFY HOLDINGS (TRIM / HOLD) ===
        trims = []
        holds = []
        rankings = _get_latest_rankings(held_symbols)

        for h in holdings:
            symbol = h["symbol"]
            weight = h.get("weight", 0)
            ranking = rankings.get(symbol)
            reasons = []

            # Trim triggers
            if ranking and ranking.get("analyst_view") == "NEGATIVE":
                upside = ranking.get("upside_pct")
                reasons.append(f"Negative outlook" + (f" ({upside:+.0%})" if upside else ""))
            if weight > CONCENTRATION_TRIM_THRESHOLD:
                reasons.append(f"Over-concentrated ({weight:.0%} of portfolio)")
            if _has_forensic_flag(symbol):
                reasons.append("Forensic quality concern")

            if reasons:
                trims.append({
                    "symbol": symbol,
                    "action": "TRIM",
                    "reasons": reasons,
                    "current_weight": round(weight * 100, 1),
                    "conviction": ranking.get("conviction") if ranking else None,
                    "urgency": "high" if len(reasons) >= 2 else "medium",
                })
            else:
                # Hold — no negative signals
                conviction = ranking.get("conviction", 50) if ranking else 50
                view = ranking.get("analyst_view", "NEUTRAL") if ranking else "NEUTRAL"
                holds.append({
                    "symbol": symbol,
                    "action": "HOLD",
                    "view": view,
                    "conviction": conviction,
                    "current_weight": round(weight * 100, 1),
                })

        # Sort trims by urgency + weight
        trims.sort(key=lambda x: (0 if x["urgency"] == "high" else 1, -x["current_weight"]))
        trims = trims[:MAX_TRIM_ACTIONS]

        # Sort holds by conviction (highest first)
        holds.sort(key=lambda x: -(x.get("conviction") or 0))
        holds = holds[:MAX_HOLD_DISPLAY]

        # === STEP 3: GENERATE ADD IDEAS ===
        try:
            from .portfolio_ideas import generate_portfolio_ideas
            ideas_result = generate_portfolio_ideas(user_id, region=region, limit=MAX_ADD_ACTIONS)
            adds = [
                {
                    "symbol": i["symbol"],
                    "action": "ADD",
                    "reasons": i.get("fit_reasons", ["Strong fundamentals"]),
                    "sector": i.get("sector"),
                    "conviction": i.get("conviction"),
                    "upside_pct": i.get("upside_pct"),
                    "portfolio_fit_score": i.get("portfolio_fit_score", 0),
                }
                for i in ideas_result.get("ideas", [])
            ]
            gaps_addressed = ideas_result.get("gaps_addressed", [])
        except Exception as e:
            log.warning("action_plan: portfolio ideas failed: %s", e)
            adds = []
            gaps_addressed = []

        # === STEP 4: IMPACT SUMMARY ===
        impact = {
            "current_hhi": diagnosis.get("concentration_hhi"),
            "sector_gaps": diagnosis.get("missing_sectors", []),
            "gaps_filled": gaps_addressed,
            "trim_count": len(trims),
            "add_count": len(adds),
            "hold_count": len(holds),
            "total_positions": len(holdings),
        }

        return {
            "ok": True,
            "diagnosis": {
                "total_value": diagnosis.get("total_value"),
                "position_count": len(holdings),
                "concentration_hhi": diagnosis.get("concentration_hhi"),
                "top_holding": diagnosis.get("top_holding"),
                "top_sector": diagnosis.get("top_sector"),
                "missing_sectors": diagnosis.get("missing_sectors", []),
                "portfolio_var": diagnosis.get("portfolio_var"),
                "risk_flags": diagnosis.get("risk_flags", []),
            },
            "actions": {
                "trim": trims,
                "add": adds,
                "hold": holds,
            },
            "impact": impact,
        }
    except Exception as e:
        log.exception("generate_action_plan failed: %s", e)
        return {"ok": False, "error": str(e)}


def _diagnose_portfolio(user_id: str, account_id: str | None, region: str) -> dict[str, Any]:
    """Quick portfolio diagnosis using existing data."""
    try:
        eng = get_engine()
        with eng.connect() as conn:
            # Holdings with market value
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
                LEFT JOIN screen_results s ON s.symbol = p.symbol AND s.region = :region
                WHERE {_uid_clause} AND p.symbol IS NOT NULL
            """), {"uid": user_id, "region": region}).fetchall()

            if not rows:
                return {"holdings": []}

            total = sum(float(r[1] or 0) for r in rows)
            holdings = []
            sector_weights = {}
            for r in rows:
                val = float(r[1] or 0)
                weight = val / total if total > 0 else 0
                holdings.append({
                    "symbol": r[0],
                    "mkt_value": val,
                    "weight": weight,
                    "sector": r[2],
                })
                sec = r[2]
                sector_weights[sec] = sector_weights.get(sec, 0) + weight

            # Concentration HHI — prefer look-through (ETF decomposition)
            weights = [h["weight"] for h in holdings]
            raw_hhi = round(sum(w * w for w in weights) * 10000)
            try:
                from .portfolio_xray import get_effective_hhi as _get_eff_hhi
                hhi = _get_eff_hhi(user_id) or raw_hhi
            except Exception:
                hhi = raw_hhi

            # Top holding
            holdings.sort(key=lambda x: -x["weight"])
            top = holdings[0] if holdings else {}

            # Top sector
            top_sector = max(sector_weights.items(), key=lambda x: x[1]) if sector_weights else ("Unknown", 0)

            # Missing sectors
            all_sectors = {
                "Technology", "Healthcare", "Financials", "Consumer Discretionary",
                "Communication Services", "Industrials", "Consumer Staples",
                "Energy", "Utilities", "Real Estate", "Materials",
            }
            missing = sorted(all_sectors - set(sector_weights.keys()))

            # Risk flags
            risk_flags = []
            if hhi > 2500:
                risk_flags.append("Highly concentrated portfolio")
            if top.get("weight", 0) > 0.25:
                risk_flags.append(f"{top['symbol']} is {top['weight']:.0%} of portfolio")
            if top_sector[1] > 0.50:
                risk_flags.append(f"{top_sector[0]} is {top_sector[1]:.0%} of portfolio")
            if len(missing) >= 5:
                risk_flags.append(f"Missing {len(missing)} of 11 sectors")

            # Portfolio VaR — skip in action plan to keep response fast.
            # Users can access VaR via the dedicated risk-analytics endpoint.
            portfolio_var = None

            return {
                "holdings": holdings,
                "total_value": total,
                "concentration_hhi": hhi,
                "top_holding": {"symbol": top.get("symbol"), "weight": round(top.get("weight", 0) * 100, 1)},
                "top_sector": {"sector": top_sector[0], "weight": round(top_sector[1] * 100, 1)},
                "missing_sectors": missing,
                "sector_weights": sector_weights,
                "portfolio_var": portfolio_var,
                "risk_flags": risk_flags,
            }
    except Exception as e:
        log.warning("_diagnose_portfolio failed: %s", e)
        return {"holdings": []}


def _get_latest_rankings(symbols: set[str]) -> dict[str, dict[str, Any]]:
    """Get latest analyst ranking for each symbol."""
    if not symbols:
        return {}
    try:
        eng = get_engine()
        with eng.connect() as conn:
            # Get latest run_ts
            latest = conn.execute(text(
                "SELECT MAX(run_ts) FROM analyst_rankings"
            )).fetchone()
            if not latest or not latest[0]:
                return {}

            placeholders = ", ".join(f":s{i}" for i in range(len(symbols)))
            params = {f"s{i}": s for i, s in enumerate(symbols)}
            params["rt"] = latest[0]

            rows = conn.execute(text(f"""
                SELECT symbol, analyst_view, conviction, upside_pct
                FROM analyst_rankings
                WHERE run_ts = :rt AND symbol IN ({placeholders})
            """), params).fetchall()

            return {
                r[0]: {
                    "analyst_view": r[1],
                    "conviction": r[2],
                    "upside_pct": float(r[3]) if r[3] is not None else None,
                }
                for r in rows
            }
    except Exception as e:
        log.warning("_get_latest_rankings failed: %s", e)
        return {}


def _has_forensic_flag(symbol: str) -> bool:
    """Check if symbol has concerning forensic signals."""
    try:
        eng = get_engine()
        with eng.connect() as conn:
            row = conn.execute(text("""
                SELECT beneish_flag, piotroski_f FROM forensic_signals
                WHERE symbol = :s ORDER BY run_ts DESC LIMIT 1
            """), {"s": symbol}).fetchone()
            if not row:
                return False
            # Flag if Beneish says "likely manipulator" or Piotroski < 3
            beneish_flag = str(row[0] or "").lower()
            piotroski = row[1]
            return beneish_flag == "likely_manipulator" or (piotroski is not None and piotroski < 3)
    except Exception:
        return False

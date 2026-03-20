"""
Portfolio Review — structured 3-question portfolio intelligence.

Synthesizes existing portfolio data (X-Ray, metrics, enriched holdings, forensic
signals) into a prioritized review with attention items and action recommendations.
No LLM calls — pure data logic.
"""
from __future__ import annotations

import logging
import os
from datetime import datetime, timezone

from sqlalchemy import text

from ..db import get_engine
from ..core.config import settings

log = logging.getLogger(__name__)

PORTFOLIO_REVIEW_ENABLED = os.getenv("PORTFOLIO_REVIEW_ENABLED", "1").lower() in ("1", "true", "yes")

# Thresholds for attention items
_CONCENTRATION_HIGH_PCT = 20.0
_CONCENTRATION_MEDIUM_PCT = 15.0
_CONCENTRATION_LOW_PCT = 10.0
_SECTOR_HIGH_PCT = 50.0
_SECTOR_MEDIUM_PCT = 40.0
_LOW_DIVERSIFICATION_COUNT = 8
_LOW_DIVIDEND_YIELD_PCT = 0.5
_OVERLAP_HIGH_PCT = 70.0
_HIDDEN_CONCENTRATION_HIGH_PCT = 8.0

# Limits
_MAX_ATTENTION_ITEMS = 7
_MAX_ACTIONS = 5


def _safe_float(v, default: float = 0.0) -> float:
    if v is None:
        return default
    try:
        f = float(v)
        return f if f == f else default  # NaN check
    except (ValueError, TypeError):
        return default


def generate_portfolio_review(
    user_id: str,
    account_id: str | None = None,
    region: str = "us",
) -> dict:
    """
    Generate a structured portfolio review with attention items and actions.
    Returns {"ok": True, "review": {...}} on success.
    Never raises.
    """
    if not PORTFOLIO_REVIEW_ENABLED:
        return {"ok": True, "review": None, "reason": "feature_disabled"}

    uid = (user_id or "").strip()
    if not uid:
        return {"ok": True, "review": None, "reason": "no_user_id"}

    try:
        # --- Gather data from existing engines ---
        xray_data = _get_xray_data(uid, account_id, region)
        metrics_data = _get_metrics_data(uid, account_id, region)
        holdings_data = _get_enriched_holdings(uid, region, account_id)
        forensic_data = _get_forensic_signals(uid, holdings_data)
        overlap_data = _get_overlap_data(uid, account_id)

        if not holdings_data:
            return {
                "ok": True,
                "review": {
                    "generated_at": datetime.now(timezone.utc).isoformat(),
                    "summary": {
                        "total_value": 0,
                        "account_count": 0,
                        "position_count": 0,
                        "top_holdings": [],
                        "sector_concentration": [],
                    },
                    "attention_items": [],
                    "actions": [],
                    "all_clear_count": 0,
                    "overall_status": "all_clear",
                },
            }

        # --- Build summary ---
        total_value = metrics_data.get("total_value", 0.0)
        # Fallback: compute total_value from enriched holdings if metrics returned 0
        if total_value <= 0 and holdings_data:
            total_value = sum(_safe_float(h.get("mkt_value")) for h in holdings_data)
        account_count = _count_accounts(uid)
        position_count = len(holdings_data)

        top_holdings = _build_top_holdings(holdings_data, total_value)
        sector_concentration = _build_sector_concentration(xray_data)

        summary = {
            "total_value": round(total_value, 2),
            "account_count": account_count,
            "position_count": position_count,
            "top_holdings": top_holdings[:5],
            "sector_concentration": sector_concentration,
        }

        # --- Detect attention items ---
        attention_items = _detect_attention_items(
            holdings_data, xray_data, forensic_data, total_value,
            overlap_data=overlap_data,
        )
        # Sort by severity: high > medium > low
        severity_order = {"high": 0, "medium": 1, "low": 2}
        attention_items.sort(key=lambda x: severity_order.get(x["severity"], 3))
        attention_items = attention_items[:_MAX_ATTENTION_ITEMS]

        # --- Generate actions ---
        actions = _generate_actions(attention_items, holdings_data, total_value)
        actions = actions[:_MAX_ACTIONS]

        # --- Determine overall status ---
        flagged_symbols = {
            item.get("symbol")
            for item in attention_items
            if item.get("symbol")
        }
        all_clear_count = position_count - len(flagged_symbols)

        if any(item["severity"] == "high" for item in attention_items):
            overall_status = "attention_needed"
        elif attention_items:
            overall_status = "optimizations_available"
        else:
            overall_status = "all_clear"

        review = {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "summary": summary,
            "attention_items": attention_items,
            "actions": actions,
            "all_clear_count": max(0, all_clear_count),
            "overall_status": overall_status,
        }

        return {"ok": True, "review": review}

    except Exception as e:
        log.exception("generate_portfolio_review failed: %s", e)
        return {"ok": False, "error": str(e)}


# ---------------------------------------------------------------------------
# Data gathering helpers
# ---------------------------------------------------------------------------

def _get_xray_data(user_id: str, account_id: str | None, region: str) -> dict:
    """Get X-Ray data. Returns empty dict on failure."""
    try:
        from .portfolio_xray import compute_portfolio_xray
        result = compute_portfolio_xray(user_id=user_id, account_id=account_id, region=region)
        if result.get("ok") and result.get("xray"):
            return result["xray"]
    except Exception as e:
        log.warning("portfolio_review: xray fetch failed: %s", e)
    return {}


def _get_metrics_data(user_id: str, account_id: str | None, region: str) -> dict:
    """Get metrics data. Returns empty dict on failure."""
    try:
        from .portfolio_metrics import compute_portfolio_metrics
        result = compute_portfolio_metrics(
            window="year",
            account_id=account_id,
            region=region,
            user_id=user_id,
        )
        if result.get("ok"):
            return result
    except Exception as e:
        log.warning("portfolio_review: metrics fetch failed: %s", e)
    return {}


def _get_enriched_holdings(user_id: str, region: str, account_id: str | None) -> list[dict]:
    """Get enriched holdings. Returns empty list on failure."""
    try:
        from .portfolio_rebalance import enrich_holdings
        return enrich_holdings(user_id, region, account_id)
    except Exception as e:
        log.warning("portfolio_review: enriched holdings fetch failed: %s", e)
    return []


def _get_forensic_signals(user_id: str, holdings: list[dict]) -> dict[str, dict]:
    """Batch-load forensic signals for held symbols. Returns {symbol: {beneish_flag, piotroski_f, ...}}."""
    if not holdings:
        return {}
    syms = [str(h.get("symbol") or "").upper().strip() for h in holdings if h.get("symbol")]
    if not syms:
        return {}
    try:
        eng = get_engine()
        ph = ", ".join(f":s{i}" for i in range(len(syms)))
        params = {f"s{i}": s for i, s in enumerate(syms)}
        with eng.connect() as conn:
            rows = conn.execute(
                text(f"""
                    SELECT symbol, beneish_flag, piotroski_f, interpretation
                    FROM forensic_signals
                    WHERE symbol IN ({ph})
                    ORDER BY symbol, run_ts DESC NULLS LAST
                """),
                params,
            ).mappings().all()
        result: dict[str, dict] = {}
        for r in rows:
            sym = str(r["symbol"] or "").upper()
            if sym and sym not in result:
                result[sym] = dict(r)
        return result
    except Exception as e:
        log.debug("portfolio_review: forensic signals fetch failed: %s", e)
        return {}


def _get_overlap_data(user_id: str, account_id: str | None) -> dict:
    """Get overlap/look-through data. Returns empty dict on failure."""
    try:
        from .portfolio_overlap import compute_portfolio_overlap
        result = compute_portfolio_overlap(user_id=user_id, account_id=account_id)
        if result.get("ok") and result.get("overlap"):
            return result["overlap"]
    except Exception as e:
        log.warning("portfolio_review: overlap fetch failed: %s", e)
    return {}


def _count_accounts(user_id: str) -> int:
    """Count distinct accounts for user."""
    try:
        eng = get_engine()
        with eng.connect() as conn:
            row = conn.execute(
                text("""
                    SELECT COUNT(DISTINCT account_id)
                    FROM portfolio_positions
                    WHERE (user_id = :uid OR user_id IS NULL)
                      AND COALESCE(qty, 0) <> 0
                """),
                {"uid": user_id},
            ).scalar()
        return int(row or 0)
    except Exception:
        return 0


# ---------------------------------------------------------------------------
# Summary builders
# ---------------------------------------------------------------------------

def _build_top_holdings(holdings: list[dict], total_value: float) -> list[dict]:
    """Build top holdings list sorted by weight."""
    result = []
    for h in holdings:
        weight = _safe_float(h.get("current_weight"))
        value = _safe_float(h.get("mkt_value"))
        result.append({
            "symbol": str(h.get("symbol") or ""),
            "weight_pct": round(weight, 1),
            "value": round(value, 2),
        })
    result.sort(key=lambda x: x["weight_pct"], reverse=True)
    return result


def _build_sector_concentration(xray_data: dict) -> list[dict]:
    """Build sector concentration from X-Ray data."""
    sector_weights = xray_data.get("sector_weights", [])
    return [
        {"sector": sw["sector"], "weight_pct": sw["weight"]}
        for sw in sector_weights
        if sw.get("sector") != "Unknown"
    ]


# ---------------------------------------------------------------------------
# Attention item detection
# ---------------------------------------------------------------------------

def _detect_attention_items(
    holdings: list[dict],
    xray_data: dict,
    forensic_data: dict[str, dict],
    total_value: float,
    overlap_data: dict | None = None,
) -> list[dict]:
    """Detect attention-worthy items from portfolio data."""
    items: list[dict] = []

    # Sort holdings by weight descending
    sorted_holdings = sorted(
        holdings,
        key=lambda h: _safe_float(h.get("current_weight")),
        reverse=True,
    )

    # --- 1. Single-position concentration ---
    for i, h in enumerate(sorted_holdings):
        sym = str(h.get("symbol") or "")
        weight = _safe_float(h.get("current_weight"))
        if weight > _CONCENTRATION_HIGH_PCT:
            impact_30_drop = round(total_value * weight / 100.0 * 0.30, 2)
            items.append({
                "severity": "high",
                "type": "concentration",
                "title": f"{sym} is {weight:.0f}% of your portfolio",
                "explanation": (
                    f"That's a big bet on one company. If {sym} drops 30%, "
                    f"your portfolio loses ~{weight * 0.30:.1f}% (${impact_30_drop:,.0f})."
                ),
                "symbol": sym,
                "data": {
                    "weight_pct": round(weight, 1),
                    "impact_if_drop_30": -impact_30_drop,
                },
            })
        elif weight > _CONCENTRATION_MEDIUM_PCT:
            items.append({
                "severity": "medium",
                "type": "concentration",
                "title": f"{sym} is {weight:.0f}% of your portfolio",
                "explanation": (
                    f"A {weight:.0f}% position is notable. Consider whether this "
                    f"concentration is intentional."
                ),
                "symbol": sym,
                "data": {"weight_pct": round(weight, 1)},
            })
        elif weight > _CONCENTRATION_LOW_PCT and i == 0:
            # Only flag >10% if it's the largest position
            items.append({
                "severity": "low",
                "type": "concentration",
                "title": f"{sym} is your largest position at {weight:.0f}%",
                "explanation": (
                    f"Your largest holding is {weight:.0f}% of the portfolio. "
                    f"This is within normal range but worth monitoring."
                ),
                "symbol": sym,
                "data": {"weight_pct": round(weight, 1)},
            })

    # --- 2. Sector concentration ---
    sector_weights = xray_data.get("sector_weights", [])
    for sw in sector_weights:
        sector = sw.get("sector", "Unknown")
        weight = _safe_float(sw.get("weight"))
        if sector == "Unknown":
            continue
        if weight > _SECTOR_HIGH_PCT:
            items.append({
                "severity": "high",
                "type": "concentration",
                "title": f"{sector} is {weight:.0f}% of your portfolio",
                "explanation": (
                    f"Over half your portfolio is in {sector}. A sector-wide "
                    f"downturn could hit hard."
                ),
                "symbol": None,
                "data": {"sector": sector, "weight_pct": round(weight, 1)},
            })
        elif weight > _SECTOR_MEDIUM_PCT:
            items.append({
                "severity": "medium",
                "type": "concentration",
                "title": f"{sector} is {weight:.0f}% of your portfolio",
                "explanation": (
                    f"Heavy tilt toward {sector}. Consider diversifying "
                    f"across sectors."
                ),
                "symbol": None,
                "data": {"sector": sector, "weight_pct": round(weight, 1)},
            })

    # --- 3. Low diversification ---
    position_count = len(holdings)
    if position_count < _LOW_DIVERSIFICATION_COUNT and position_count > 0:
        items.append({
            "severity": "medium",
            "type": "concentration",
            "title": f"Only {position_count} positions in portfolio",
            "explanation": (
                f"Fewer than {_LOW_DIVERSIFICATION_COUNT} positions increases "
                f"idiosyncratic risk. Consider adding more holdings."
            ),
            "symbol": None,
            "data": {"position_count": position_count},
        })

    # --- 4. Forensic flags ---
    for h in sorted_holdings:
        sym = str(h.get("symbol") or "").upper().strip()
        fs = forensic_data.get(sym)
        if not fs:
            continue
        beneish_flag = bool(fs.get("beneish_flag"))
        piotroski_f = fs.get("piotroski_f")
        piotroski_low = (
            isinstance(piotroski_f, (int, float))
            and _safe_float(piotroski_f) < 4
        )
        if beneish_flag or piotroski_low:
            detail_parts = []
            if beneish_flag:
                detail_parts.append("Beneish M-Score flags possible earnings manipulation")
            if piotroski_low:
                detail_parts.append(f"Piotroski F-Score is {int(_safe_float(piotroski_f))}/9 (weak fundamentals)")
            items.append({
                "severity": "medium",
                "type": "forensic",
                "title": f"{sym} has forensic quality flags",
                "explanation": ". ".join(detail_parts) + ".",
                "symbol": sym,
                "data": {
                    "beneish_flag": beneish_flag,
                    "piotroski_f": _safe_float(piotroski_f) if piotroski_f is not None else None,
                },
            })

    # --- 5. Low income ---
    income = xray_data.get("income", {})
    div_yield = income.get("div_yield")
    if div_yield is not None and div_yield < _LOW_DIVIDEND_YIELD_PCT and position_count > 0:
        items.append({
            "severity": "low",
            "type": "drift",
            "title": f"Portfolio dividend yield is {div_yield:.1f}%",
            "explanation": (
                f"Very low income generation. If you need income, "
                f"consider adding dividend-paying stocks."
            ),
            "symbol": None,
            "data": {"div_yield": div_yield},
        })

    # --- 6. ETF overlap / hidden concentration ---
    if overlap_data:
        # Pairwise overlap > 70%
        for pair in overlap_data.get("pairwise", []):
            overlap_pct = _safe_float(pair.get("overlap_pct"))
            if overlap_pct >= _OVERLAP_HIGH_PCT:
                fa = pair.get("fund_a", "")
                fb = pair.get("fund_b", "")
                items.append({
                    "severity": "medium",
                    "type": "overlap",
                    "title": f"{fa} + {fb} overlap {overlap_pct:.0f}%",
                    "explanation": (
                        f"{fa} and {fb} share {pair.get('shared_holdings', 0)} "
                        f"holdings. You're paying for diversification you don't have."
                    ),
                    "symbol": None,
                    "data": {
                        "fund_a": fa,
                        "fund_b": fb,
                        "overlap_pct": overlap_pct,
                        "shared_holdings": pair.get("shared_holdings", 0),
                    },
                })

        # Hidden concentration > 8% effective weight
        for hc in overlap_data.get("hidden_concentration", []):
            ew = _safe_float(hc.get("effective_weight_pct"))
            if ew >= _HIDDEN_CONCENTRATION_HIGH_PCT:
                sym = hc.get("symbol", "")
                source_names = [
                    s.get("fund", "") for s in hc.get("sources", [])
                ]
                sources_str = ", ".join(source_names[:3])
                if len(source_names) > 3:
                    sources_str += f" +{len(source_names) - 3} more"
                items.append({
                    "severity": "high",
                    "type": "hidden_concentration",
                    "title": f"{sym} is {ew:.1f}% of your portfolio (hidden)",
                    "explanation": (
                        f"{sym} is {ew:.1f}% of your portfolio through "
                        f"{sources_str}."
                    ),
                    "symbol": sym,
                    "data": {
                        "effective_weight_pct": ew,
                        "sources": hc.get("sources", []),
                    },
                })

    return items


# ---------------------------------------------------------------------------
# Action generation
# ---------------------------------------------------------------------------

def _generate_actions(
    attention_items: list[dict],
    holdings: list[dict],
    total_value: float,
) -> list[dict]:
    """Generate actionable recommendations from attention items."""
    actions: list[dict] = []
    priority = 0

    # Build holdings lookup
    holdings_map = {
        str(h.get("symbol") or "").upper(): h
        for h in holdings
    }

    for item in attention_items:
        if item["severity"] != "high":
            continue

        priority += 1
        item_type = item.get("type", "")
        symbol = item.get("symbol")

        if item_type == "concentration" and symbol:
            # Single-stock concentration -> trim action
            weight = _safe_float(item.get("data", {}).get("weight_pct"))
            target_weight = min(12.5, weight / 2.0)
            trim_value = round(total_value * (weight - target_weight) / 100.0, 2)
            h = holdings_map.get(symbol.upper(), {})

            # Estimate tax impact from lot data
            tax_note = _estimate_tax_impact(symbol, h, trim_value, total_value, weight, target_weight)

            actions.append({
                "priority": priority,
                "action": "trim",
                "symbol": symbol,
                "description": (
                    f"Trim {symbol} to {target_weight:.0f}-{target_weight + 2.5:.0f}% "
                    f"(${trim_value:,.0f} to redeploy). "
                    f"This reduces your single-stock risk significantly."
                ),
                "tradeoff": f"You give up upside if {symbol} keeps running.",
                "estimated_tax_impact": tax_note,
                "current_weight_pct": round(weight, 1),
                "target_weight_pct": round(target_weight, 1),
            })

        elif item_type == "concentration" and not symbol:
            # Sector concentration -> rebalance action
            sector = item.get("data", {}).get("sector", "")
            weight = _safe_float(item.get("data", {}).get("weight_pct"))
            actions.append({
                "priority": priority,
                "action": "rebalance",
                "symbol": None,
                "description": (
                    f"Reduce {sector} exposure from {weight:.0f}% toward 30-35%. "
                    f"Redeploy into underrepresented sectors."
                ),
                "tradeoff": (
                    f"If {sector} outperforms, you'll trail a concentrated portfolio."
                ),
                "estimated_tax_impact": "Varies by position — review individual lots.",
                "current_weight_pct": round(weight, 1),
                "target_weight_pct": 30.0,
            })

        elif item_type == "forensic" and symbol:
            # Forensic flag -> investigate action
            actions.append({
                "priority": priority,
                "action": "investigate",
                "symbol": symbol,
                "description": (
                    f"Review {symbol} — forensic signals indicate potential quality concerns. "
                    f"Check recent filings before next earnings."
                ),
                "tradeoff": "Selling prematurely may miss a recovery if flags are benign.",
                "estimated_tax_impact": None,
                "current_weight_pct": _safe_float(
                    holdings_map.get(symbol.upper(), {}).get("current_weight")
                ),
                "target_weight_pct": None,
            })

        elif item_type == "overlap":
            # High pairwise overlap -> consolidate action
            fa = item.get("data", {}).get("fund_a", "")
            fb = item.get("data", {}).get("fund_b", "")
            actions.append({
                "priority": priority,
                "action": "consolidate",
                "symbol": None,
                "description": (
                    f"Consider consolidating {fa} and {fb} into one. "
                    f"Performance difference is minimal but you'll simplify "
                    f"and reduce fees."
                ),
                "tradeoff": "Slight tracking differences between the two funds.",
                "estimated_tax_impact": "Review cost basis before selling.",
                "current_weight_pct": None,
                "target_weight_pct": None,
            })

        elif item_type == "hidden_concentration" and symbol:
            # Hidden concentration -> reduce exposure action
            ew = _safe_float(item.get("data", {}).get("effective_weight_pct"))
            actions.append({
                "priority": priority,
                "action": "reduce_exposure",
                "symbol": symbol,
                "description": (
                    f"Your effective {symbol} exposure is {ew:.1f}% across "
                    f"multiple holdings. Consider trimming your direct "
                    f"position or switching to a less concentrated ETF."
                ),
                "tradeoff": f"Reduces upside if {symbol} outperforms.",
                "estimated_tax_impact": "Review cost basis before selling.",
                "current_weight_pct": round(ew, 1),
                "target_weight_pct": None,
            })

    return actions


def _estimate_tax_impact(
    symbol: str,
    holding: dict,
    trim_value: float,
    total_value: float,
    current_weight: float,
    target_weight: float,
) -> str | float | None:
    """Estimate tax impact of trimming a position."""
    avg_cost = _safe_float(holding.get("avg_cost"))
    mkt_price = _safe_float(holding.get("mkt_price"))

    if avg_cost > 0 and mkt_price > 0:
        # Approximate gain percentage
        gain_pct = (mkt_price - avg_cost) / avg_cost
        if gain_pct > 0:
            estimated_gain = round(trim_value * gain_pct / (1 + gain_pct), 2)
            # Approximate tax at 20% (LTCG rate)
            estimated_tax = round(estimated_gain * 0.20, 2)
            return estimated_tax
        else:
            return 0.0  # Loss, no tax owed
    return "Tax impact unknown — no cost basis data."

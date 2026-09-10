"""
Portfolio Review — structured 3-question portfolio intelligence.

Synthesizes existing portfolio data (X-Ray, metrics, enriched holdings, forensic
signals) into a prioritized review with attention items and scenarios stated as figures (research-only: no instruction, no recommendation).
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
_DRIFT_HIGH_PP = 5.0
_DRIFT_MEDIUM_PP = 3.0

# Limits
_MAX_ATTENTION_ITEMS = 10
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

        # Prefer look-through data for concentration metrics
        lt = xray_data.get("concentration", {}).get("look_through", {})
        effective_top = lt.get("effective_top_holdings", [])
        effective_hhi = lt.get("effective_hhi")

        summary = {
            "total_value": round(total_value, 2),
            "account_count": account_count,
            "position_count": position_count,
            "top_holdings": top_holdings[:5],
            "effective_top_holdings": effective_top[:5] if effective_top else None,
            "effective_hhi": effective_hhi,
            "sector_concentration": sector_concentration,
        }

        # --- Stock-comp / unvested-RSU exposure (additive; no-op without grants) ---
        grant_exposure = None
        try:
            from .equity_grants import compute_grant_exposure
            grant_exposure = compute_grant_exposure(uid, holdings_data, total_value)
        except Exception as _ge:
            log.warning("compute_grant_exposure failed for %s: %s", uid, _ge)

        # --- Detect attention items ---
        attention_items = _detect_attention_items(
            holdings_data, xray_data, forensic_data, total_value,
            overlap_data=overlap_data,
            grant_exposure=grant_exposure,
        )
        # --- Add allocation drift items ---
        try:
            from .allocation_targets import compute_drift
            drift_result = compute_drift(uid, account_id)
            if drift_result.get("ok"):
                for d in drift_result.get("drifts", []):
                    if d["status"] == "significantly_drifted":
                        attention_items.append({
                            "type": "allocation_drift",
                            "title": f"{d['target_key']} drifted {d['drift_pp']:+.1f}pp from target",
                            "detail": f"Target: {d['target_pct']:.0f}%, Current: {d['current_pct']:.0f}%",
                            "severity": "high" if abs(d["drift_pp"]) >= 10 else "medium",
                            "symbol": None,
                            "urgency": "monitor" if abs(d["drift_pp"]) < 10 else "act_now",
                        })
                    elif d["status"] == "drifted":
                        attention_items.append({
                            "type": "allocation_drift",
                            "title": f"{d['target_key']} slightly drifted from target ({d['drift_pp']:+.1f}pp)",
                            "detail": f"Target: {d['target_pct']:.0f}%, Current: {d['current_pct']:.0f}%",
                            "severity": "low",
                            "symbol": None,
                            "urgency": "monitor",
                        })
        except Exception as e:
            log.debug("allocation drift check skipped: %s", e)

        # Sort by severity: high > medium > low
        severity_order = {"high": 0, "medium": 1, "low": 2}
        attention_items.sort(key=lambda x: (
            severity_order.get(x["severity"], 3),
            -(x.get("data", {}).get("weight_pct", 0) or 0),
            x.get("symbol") or "",
        ))
        attention_items = attention_items[:_MAX_ATTENTION_ITEMS]

        # --- Generate actions (contribution-first, then sell-oriented) ---
        contribution_actions = _generate_contribution_actions(
            attention_items, holdings_data, total_value, xray_data,
        )
        sell_actions = _generate_actions(attention_items, holdings_data, total_value, user_id=user_id)
        # Merge: contribution actions first, then sell actions, then leave-as-is
        actions = contribution_actions
        next_priority = len(actions) + 1
        for sa in sell_actions:
            sa["priority"] = next_priority
            next_priority += 1
            actions.append(sa)
        # Add leave-as-is actions for medium items not already actioned
        leave_actions = _generate_leave_as_is_actions(
            attention_items, actions, next_priority,
        )
        actions.extend(leave_actions)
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

        # --- Generate strategic insights ---
        strategic_insights = _generate_strategic_insights(
            holdings_data, xray_data, overlap_data, total_value,
        )

        review = {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "summary": summary,
            "attention_items": attention_items,
            "actions": actions,
            "strategic_insights": strategic_insights,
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
    grant_exposure: dict | None = None,
) -> list[dict]:
    """Detect attention-worthy items from portfolio data."""
    items: list[dict] = []
    # Always-defined so the goal-alignment section (below) is safe even when the
    # asset-class block that normally seeds these is skipped (e.g. an empty or
    # ETF-less portfolio) — previously raised UnboundLocalError on that path.
    goal_rows_all: list[dict] = []
    shortest_horizon = 99

    # Sort holdings by weight descending
    sorted_holdings = sorted(
        holdings,
        key=lambda h: _safe_float(h.get("current_weight")),
        reverse=True,
    )

    # Build set of ETF symbols — ETFs from etf_reference have lowercase
    # asset_class like "equity", "fixed_income"; stocks default to "Equities".
    _etf_syms = {
        str(h.get("symbol") or "").upper().strip()
        for h in holdings
        if h.get("asset_class", "Equities") != "Equities"
    }

    # --- 1. Single-position concentration ---
    for i, h in enumerate(sorted_holdings):
        sym = str(h.get("symbol") or "")
        weight = _safe_float(h.get("current_weight"))
        # Skip ETFs — they are diversified funds, not single-stock risk
        if sym.upper().strip() in _etf_syms:
            continue
        if weight > _CONCENTRATION_HIGH_PCT:
            impact_30_drop = round(total_value * weight / 100.0 * 0.30, 2)
            target_w = min(12.5, weight / 2.0)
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
                "if_act": (
                    f"At {target_w:.0f}% instead of {weight:.0f}%, a 30% fall in the name would cost "
                    f"{target_w * 0.30:.1f}% of the portfolio rather than {weight * 0.30:.1f}%."
                ),
                "if_ignore": (
                    f"If {sym} drops 30%, your portfolio loses ~${impact_30_drop:,.0f}."
                ),
                "assumptions": "Uses current portfolio weights; assumes no other changes.",
                "uncertainty": "low",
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
                "if_act": f"At 10% instead of {weight:.0f}%, a 30% fall in {sym} would cost about 3% of the portfolio rather than {weight * 0.30:.0f}%.",
                "if_ignore": f"If intentional, no action needed. Risk stays concentrated in {sym}.",
                "assumptions": "Assumes equal risk contribution is preferred.",
                "uncertainty": "low",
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
                "if_act": "Within the range most portfolios sit in; nothing here changes the arithmetic.",
                "if_ignore": "Continue monitoring. Position is within acceptable bounds.",
                "assumptions": "General diversification guidelines; your risk tolerance may differ.",
                "uncertainty": "low",
            })

    # --- 1b. Stock-comp / unvested-RSU concentration ---
    # The broker reports only vested-and-held shares; a tech worker's UNVESTED
    # RSUs make their true single-name concentration materially higher. Flag
    # when including unvested equity pushes true weight past the medium band AND
    # meaningfully above the broker number (so we only surface it when it
    # changes the picture). Data from equity_grants.compute_grant_exposure.
    if grant_exposure and isinstance(grant_exposure.get("by_symbol"), dict):
        from .equity_grants import (
            GRANT_CONCENTRATION_FLAG_PCT,
            GRANT_CONCENTRATION_MIN_DELTA_PCT,
        )
        for sym, gx in grant_exposure["by_symbol"].items():
            true_w = _safe_float(gx.get("true_weight"))
            broker_w = _safe_float(gx.get("broker_weight"))
            unvested_val = _safe_float(gx.get("unvested_value"))
            if unvested_val <= 0:
                continue
            if true_w >= GRANT_CONCENTRATION_FLAG_PCT and (true_w - broker_w) >= GRANT_CONCENTRATION_MIN_DELTA_PCT:
                severity = "high" if true_w >= _CONCENTRATION_HIGH_PCT else "medium"
                items.append({
                    "severity": severity,
                    "type": "stock_comp_concentration",
                    "title": f"{sym} is {true_w:.0f}% of your wealth once unvested RSUs are counted",
                    "explanation": (
                        f"Your broker shows {sym} at {broker_w:.0f}%, but you have "
                        f"~${unvested_val:,.0f} of unvested {sym} equity still to vest. "
                        f"Counting it, your real exposure to {sym} is {true_w:.0f}% — "
                        f"a single-company bet that includes your paycheck."
                    ),
                    "symbol": sym,
                    "data": {
                        "broker_weight_pct": round(broker_w, 1),
                        "true_weight_pct": round(true_w, 1),
                        "unvested_value": round(unvested_val, 2),
                    },
                    "if_act": (
                        "Each vesting adds to the same name your salary already depends on; "
                        "the all-in figure above counts what is still vesting."
                    ),
                    "if_ignore": (
                        f"A downturn at {sym} would hit your portfolio and your future vesting "
                        f"at the same time."
                    ),
                    "assumptions": "Counts unvested RSU/ESPP shares at the current price; excludes options.",
                    "uncertainty": "low",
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
                "if_act": f"A 30% {sector} drawdown costs about {weight * 0.30:.0f}% of the portfolio at this weight; at 30% of the portfolio it would cost 9%.",
                "if_ignore": f"A {sector}-specific correction (e.g., regulation, rate shifts) could draw down most of your portfolio.",
                "assumptions": "Sectors behave independently enough that diversification reduces volatility.",
                "uncertainty": "medium",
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
                "if_act": f"Each ten points moved out of {sector} takes about three points off what a 30% sector fall would cost.",
                "if_ignore": f"If you have a thesis on {sector}, staying concentrated may be intentional.",
                "assumptions": "General diversification guidelines.",
                "uncertainty": "low",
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
            "if_act": f"With {position_count} positions, one name is about {100 / max(position_count, 1):.0f}% of the whole; at ten positions it would be about 10%.",
            "if_ignore": f"Any single-stock event has an outsized effect on your {position_count}-position portfolio.",
            "assumptions": "More positions generally reduce idiosyncratic risk, assuming low correlation.",
            "uncertainty": "low",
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
                "if_act": f"The flags are in {sym}'s own filings; the read on the name shows which statements they rest on and what the next print would settle.",
                "if_ignore": f"If the flag is a false positive, no action needed. If real, the stock may face restatement or decline.",
                "assumptions": "Forensic models are statistical screens, not certainties. False positives occur.",
                "uncertainty": "medium",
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
            "if_act": "Income from the portfolio comes from its yield; at this yield, most of any cash need would come from sales.",
            "if_ignore": "If you're focused on growth and don't need income, this is fine.",
            "assumptions": "Only relevant if you want portfolio income. Growth investors may prefer low yield.",
            "uncertainty": "low",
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
                    "if_act": f"The two funds hold largely the same names; the difference is their expense ratios and tracking, both shown here.",
                    "if_ignore": f"You're effectively holding one fund with two tickers. No real diversification benefit.",
                    "assumptions": "Overlap based on top holdings; actual overlap may be slightly higher or lower.",
                    "uncertainty": "low",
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
                    "if_act": f"Part of the {sym} exposure sits inside funds; the direct position and the fund weights are the two parts of the figure.",
                    "if_ignore": f"If {sym} drops significantly, the impact is larger than your direct position suggests ({ew:.1f}% total exposure).",
                    "assumptions": "ETF constituent weights are approximate; actual weights change daily.",
                    "uncertainty": "medium",
                })

    # --- 7. Drift from target allocation ---
    for h in sorted_holdings:
        sym = str(h.get("symbol") or "").upper().strip()
        delta = h.get("delta_weight")
        target = h.get("analyst_target_weight")
        if delta is None or target is None:
            continue
        target_f = _safe_float(target)
        if target_f <= 0:
            continue
        abs_delta = abs(_safe_float(delta))
        if abs_delta < _DRIFT_MEDIUM_PP:
            continue
        current_w = _safe_float(h.get("current_weight"))
        severity = "high" if abs_delta > _DRIFT_HIGH_PP else "medium"
        direction = "overweight" if _safe_float(delta) < 0 else "underweight"
        items.append({
            "severity": severity,
            "type": "drift",
            "title": f"{sym} has drifted {abs_delta:.1f}pp from target ({direction})",
            "explanation": (
                f"{sym} is at {current_w:.1f}% vs your target of {target_f:.1f}%. "
                f"This {abs_delta:.1f}pp drift may warrant rebalancing."
            ),
            "symbol": sym,
            "data": {
                "current_weight_pct": round(current_w, 1),
                "target_weight_pct": round(target_f, 1),
                "drift_pp": round(abs_delta, 1),
                "direction": direction,
            },
            "if_act": (
                f"The target you wrote was {target_f:.1f}%; the drift is the gap between that and today's weight."
            ),
            "if_ignore": (
                f"{sym} stays away from the target you wrote; the policy is the place that target is changed."
            ),
            "assumptions": "Assumes your target weight still reflects your thesis. Update targets if your view changed.",
            "uncertainty": "low",
        })

    # --- 8. Asset class imbalance ---
    equity_pct = 0.0
    bond_pct = 0.0
    asset_class_weights = xray_data.get("asset_class_weights", [])
    if asset_class_weights:
        for acw in asset_class_weights:
            cls = acw.get("asset_class", "")
            w = _safe_float(acw.get("weight_pct"))
            if cls == "Equities":
                equity_pct = w
            elif cls == "Fixed Income":
                bond_pct = w

        # Check user goals for horizon context
        shortest_horizon = 99
        goal_rows_all: list[dict] = []
        try:
            eng = get_engine()
            with eng.connect() as conn:
                _gr = conn.execute(
                    text("""
                        SELECT goal_type, timeline_years, target_amount
                        FROM user_goals
                        WHERE user_id = :uid AND (archived = false OR archived IS NULL)
                        ORDER BY timeline_years ASC
                    """),
                    {"uid": holdings[0].get("user_id", "") if holdings else ""},
                ).mappings().all()
                goal_rows_all = [dict(r) for r in _gr]
            for gr in goal_rows_all:
                tl = _safe_float(gr.get("timeline_years"))
                if 0 < tl < shortest_horizon:
                    shortest_horizon = int(tl)
        except Exception:
            pass

        if equity_pct > 90 and shortest_horizon < 7:
            items.append({
                "severity": "medium",
                "type": "asset_class_imbalance",
                "title": f"Portfolio is {equity_pct:.0f}% equities with a <{shortest_horizon}yr goal",
                "explanation": (
                    f"Your portfolio is nearly all equities, but you have a goal within "
                    f"{shortest_horizon} years. Fixed income can reduce volatility as you approach your target."
                ),
                "symbol": None,
                "data": {
                    "equity_pct": round(equity_pct, 1),
                    "bond_pct": round(bond_pct, 1),
                    "shortest_horizon_yrs": shortest_horizon,
                },
                "if_act": (
                    f"With the goal this close, a mix with 10-20% in bonds has historically fallen less in the year "
                    f"before it is needed; the lab shows the figure for your own mix."
                ),
                "if_ignore": (
                    f"If your goal date is flexible, staying equity-heavy maximizes expected returns "
                    f"but with higher volatility."
                ),
                "assumptions": "Based on general asset allocation guidelines. Your risk tolerance may differ.",
                "uncertainty": "medium",
            })
        elif equity_pct > 90:
            # No short-term goal, but still flag 100% equities
            items.append({
                "severity": "low",
                "type": "asset_class_imbalance",
                "title": f"Portfolio is {equity_pct:.0f}% equities",
                "explanation": (
                    "Your portfolio has no fixed income or cash buffer. "
                    "A small bond allocation can reduce drawdowns during market stress."
                ),
                "symbol": None,
                "data": {
                    "equity_pct": round(equity_pct, 1),
                    "bond_pct": round(bond_pct, 1),
                },
                "if_act": "Historically, a mix with 10-15% in bonds has run with 15-20% less volatility than an all-equity one; the lab measures your own mix over the window the data covers.",
                "if_ignore": "If you're a long-term growth investor, 100% equities may be appropriate.",
                "assumptions": "General diversification principles. Your situation may warrant a different allocation.",
                "uncertainty": "low",
            })

        if bond_pct > 50 and shortest_horizon > 15:
            items.append({
                "severity": "medium",
                "type": "asset_class_imbalance",
                "title": f"Portfolio is {bond_pct:.0f}% fixed income with a 15+ year horizon",
                "explanation": (
                    f"With a {shortest_horizon}+ year horizon, a {bond_pct:.0f}% bond allocation "
                    f"may be too conservative. Equities historically outperform over long periods."
                ),
                "symbol": None,
                "data": {
                    "equity_pct": round(equity_pct, 1),
                    "bond_pct": round(bond_pct, 1),
                    "shortest_horizon_yrs": shortest_horizon,
                },
                "if_act": (
                    f"Over a horizon this long, mixes with 20-30% more in equities have historically grown more "
                    f"and fallen further in drawdowns; the lab shows both."
                ),
                "if_ignore": (
                    f"Conservative allocation is fine if you prioritize capital preservation "
                    f"over growth."
                ),
                "assumptions": "Historical equity premium of ~5% over bonds. Past performance doesn't guarantee future results.",
                "uncertainty": "medium",
            })

    # --- 9. Heavy ETF tilt ---
    etf_weight_total = sum(
        _safe_float(h.get("current_weight"))
        for h in holdings
        if str(h.get("symbol") or "").upper().strip() in _etf_syms
    )
    stock_count = sum(
        1 for h in holdings
        if str(h.get("symbol") or "").upper().strip() not in _etf_syms
    )
    if etf_weight_total > 70 and stock_count > 0:
        items.append({
            "severity": "low",
            "type": "portfolio_construction",
            "title": f"{etf_weight_total:.0f}% of portfolio is in ETFs",
            "explanation": (
                f"Your portfolio is {etf_weight_total:.0f}% ETFs and "
                f"{100 - etf_weight_total:.0f}% individual stocks. "
                f"ETFs provide diversification but check for overlap and redundancy."
            ),
            "symbol": None,
            "data": {
                "etf_weight_pct": round(etf_weight_total, 1),
                "etf_count": len(_etf_syms),
                "stock_count": stock_count,
            },
            "if_act": "Where funds overlap, the same exposure is carrying more than one expense ratio; the overlap figures are above.",
            "if_ignore": "If your ETFs are complementary (e.g., US + international + income), this is fine.",
            "assumptions": "ETF-heavy portfolios are generally well-diversified but can have hidden overlap.",
            "uncertainty": "low",
        })

    # --- 10. Dividend concentration ---
    high_yield_weight = 0.0
    high_yield_names: list[str] = []
    for h in holdings:
        dy = _safe_float(h.get("div_yield"))
        # screen_results stores div_yield as fraction (0.035 = 3.5%)
        # etf_reference stores dividend_yield as percentage (7.5 = 7.5%)
        if 0 < dy < 1:
            dy = dy * 100  # convert fraction to percentage
        if dy <= 0:
            dy = _safe_float(h.get("dividend_yield"))
            # dividend_yield from etf_reference is already in percentage
        if dy > 3.0:
            w = _safe_float(h.get("current_weight"))
            high_yield_weight += w
            high_yield_names.append(str(h.get("symbol") or ""))
    if high_yield_weight > 40:
        items.append({
            "severity": "low",
            "type": "income_concentration",
            "title": f"{high_yield_weight:.0f}% of portfolio in high-yield positions",
            "explanation": (
                f"Holdings like {', '.join(high_yield_names[:3])} tilt heavily toward income. "
                f"High-yield strategies can underperform in rising-rate or growth-led markets."
            ),
            "symbol": None,
            "data": {
                "high_yield_weight_pct": round(high_yield_weight, 1),
                "high_yield_symbols": high_yield_names[:5],
            },
            "if_act": "The portfolio's yield and its expected growth are the two figures this weight trades between.",
            "if_ignore": "If you're near retirement or need income, this allocation may be appropriate.",
            "assumptions": "High yield is defined as >3% dividend yield. Suitable for income-focused investors.",
            "uncertainty": "low",
        })

    # --- 11. Single-stock + ETF double exposure ---
    # If user holds a stock directly AND via ETFs, flag the combined exposure.
    # Skip entirely if portfolio has no ETFs — no ETF overlap is possible.
    if _etf_syms:
        look_through = xray_data.get("concentration", {}).get("look_through", {})
        effective_top = look_through.get("effective_top_holdings", [])
        direct_syms = {
            str(h.get("symbol") or "").upper().strip()
            for h in holdings
            if str(h.get("symbol") or "").upper().strip() not in _etf_syms
        }
        for eth in effective_top:
            esym = str(eth.get("symbol") or "").upper().strip()
            ew = _safe_float(eth.get("weight_pct"))
            if esym in direct_syms and ew > 5.0:
                # Check if this stock also appears in ETFs
                direct_w = 0.0
                for h in holdings:
                    if str(h.get("symbol") or "").upper().strip() == esym:
                        direct_w = _safe_float(h.get("current_weight"))
                        break
                etf_w = ew - direct_w
                if etf_w > 1.0:  # meaningful ETF exposure
                    items.append({
                        "severity": "medium",
                        "type": "double_exposure",
                        "title": f"{esym}: {direct_w:.0f}% direct + {etf_w:.1f}% via ETFs = {ew:.1f}% total",
                        "explanation": (
                            f"You hold {esym} directly ({direct_w:.0f}%) and also through your ETFs "
                            f"(~{etf_w:.1f}% effective). Your true exposure is {ew:.1f}%."
                        ),
                        "symbol": esym,
                        "data": {
                            "direct_weight_pct": round(direct_w, 1),
                            "etf_weight_pct": round(etf_w, 1),
                            "total_effective_pct": round(ew, 1),
                        },
                        "if_act": f"The direct {esym} position and the fund exposure add to {ew:.1f}%; a target for the name has to count both.",
                        "if_ignore": f"Your true {esym} exposure is {ew:.1f}%, not the {direct_w:.0f}% shown in your holdings.",
                        "assumptions": "ETF constituent weights are approximate based on top-10 holdings.",
                        "uncertainty": "medium",
                    })

    # --- 12. Goal-alignment items ---
    # Use goals queried in section 8 (goal_rows_all, shortest_horizon)
    for gr in goal_rows_all:
        gtype = str(gr.get("goal_type") or "").lower()
        risk_tol = str(gr.get("risk_tolerance") or "moderate").lower()

        # Growth goal + conservative portfolio
        if gtype == "growth" and equity_pct < 60:
            items.append({
                "severity": "medium",
                "type": "goal_alignment",
                "item_type": "goal_alignment",
                "title": "Portfolio is conservative for your growth goal",
                "explanation": (
                    f"Your growth objective suggests higher equity allocation, "
                    f"but your portfolio is only {equity_pct:.0f}% equities. "
                    f"Consider increasing equity exposure to align with your growth timeline."
                ),
                "symbol": None,
                "if_act": "Over long horizons, mixes with 70-80% in equities have grown more, and fallen further in drawdowns; the lab shows both for your own mix.",
                "if_ignore": "If you've reduced equities intentionally due to market conditions, this may be appropriate.",
                "assumptions": "Based on historical equity returns over 10+ year horizons.",
                "uncertainty": "medium",
            })
            break  # One goal-alignment item per goal type

        # Income goal + low yield
        if gtype == "income":
            portfolio_yield = sum(
                _safe_float(h.get("div_yield")) or _safe_float(h.get("dividend_yield"))
                for h in holdings
            ) / max(len(holdings), 1)
            # Normalize: if avg looks like fraction, convert
            if 0 < portfolio_yield < 1:
                portfolio_yield *= 100
            if portfolio_yield < 2.0:
                items.append({
                    "severity": "medium",
                    "type": "goal_alignment",
                    "item_type": "goal_alignment",
                    "title": "Portfolio yield is low for your income goal",
                    "explanation": (
                        f"Your income objective targets steady dividends, but your portfolio's "
                        f"average yield is ~{portfolio_yield:.1f}%. Consider adding higher-yield "
                        f"positions (dividend ETFs, REITs, or dividend aristocrats)."
                    ),
                    "symbol": None,
                    "if_act": "Portfolio yield is the weighted yield of what is held; the figure and what it would be at other weights are in the lab.",
                    "if_ignore": "If you prioritize total return over dividends, current allocation may be fine.",
                    "assumptions": "Income goal assumes dividend income is a priority.",
                    "uncertainty": "low",
                })
                break

        # Preservation goal + high volatility
        if gtype == "preservation" and equity_pct > 70:
            items.append({
                "severity": "medium",
                "type": "goal_alignment",
                "item_type": "goal_alignment",
                "title": "High equity exposure for a preservation goal",
                "explanation": (
                    f"Your preservation objective prioritizes capital safety, but your portfolio "
                    f"is {equity_pct:.0f}% equities. Consider shifting toward bonds and lower-volatility positions."
                ),
                "symbol": None,
                "if_act": "Historically, mixes with 30-40% in bonds have fallen roughly half as far in equity drawdowns; the lab measures your own mix.",
                "if_ignore": "If your timeline is long and you can stomach volatility, current allocation may work.",
                "assumptions": "Preservation goals typically target <50% equity allocation.",
                "uncertainty": "medium",
            })
            break

    # --- 13. Opportunity items ---
    # Expense optimization
    expense_ratios: list[tuple[str, float]] = []
    for h in holdings:
        er = _safe_float(h.get("expense_ratio"))
        sym = str(h.get("symbol") or "")
        if er > 0 and sym:
            expense_ratios.append((sym, er))
    if expense_ratios:
        high_cost = [(s, er) for s, er in expense_ratios if er > 0.50]
        if high_cost:
            worst = max(high_cost, key=lambda x: x[1])
            items.append({
                "severity": "low",
                "type": "expense_optimization",
                "item_type": "opportunity",
                "title": f"Expense ratio opportunity: {worst[0]} at {worst[1]:.2f}%",
                "explanation": (
                    f"{worst[0]} has an expense ratio of {worst[1]:.2f}%. "
                    f"Lower-cost alternatives may be available that track similar indices."
                ),
                "symbol": worst[0],
                "if_act": f"The expense-ratio difference against the cheapest comparable fund is the fee figure here, per year.",
                "if_ignore": f"If {worst[0]}'s strategy justifies the cost, the fee may be worth it.",
                "assumptions": "Compares expense ratios only. Strategy differences may justify higher fees.",
                "uncertainty": "low",
            })

    # Missing growth sectors for growth-oriented goals
    missing_sectors = xray_data.get("missing_sectors", [])
    growth_sectors_missing = [s for s in missing_sectors if s in ("Technology", "Communication Services", "Healthcare")]
    if growth_sectors_missing and any(
        str(gr.get("goal_type") or "").lower() in ("growth", "retirement")
        for gr in goal_rows_all
    ):
        items.append({
            "severity": "low",
            "type": "missing_growth_sectors",
            "item_type": "opportunity",
            "title": f"No exposure to {', '.join(growth_sectors_missing[:2])}",
            "explanation": (
                f"Your growth-oriented goal could benefit from exposure to "
                f"{', '.join(growth_sectors_missing[:3])}. These sectors have historically "
                f"driven above-market returns."
            ),
            "symbol": None,
            "if_act": "These sectors are absent from the portfolio; their weight in the index is the comparison figure.",
            "if_ignore": "If you prefer to avoid these sectors, no action needed.",
            "assumptions": "Past sector performance doesn't guarantee future results.",
            "uncertainty": "medium",
        })

    # --- Assign urgency to all items ---
    for item in items:
        item["urgency"] = _assign_urgency(item)
        # Default item_type for backward compatibility
        if "item_type" not in item:
            item["item_type"] = "risk"

    return items


def _assign_urgency(item: dict) -> str:
    """
    Assign urgency level based on severity and type.
    Returns 'act_now', 'monitor', or 'when_convenient'.
    """
    severity = item.get("severity", "low")
    item_type = item.get("type", "")

    if severity == "high":
        # Forensic flags and hidden concentration are urgent
        if item_type in ("forensic", "hidden_concentration"):
            return "act_now"
        # Extreme concentration (>25%) is urgent
        if item_type == "concentration":
            weight = _safe_float(item.get("data", {}).get("weight_pct"))
            if weight > 25:
                return "act_now"
        # High drift and high sector concentration should be monitored
        return "monitor"

    if severity == "medium":
        return "monitor"

    return "when_convenient"


# ---------------------------------------------------------------------------
# Contribution-first action generation
# ---------------------------------------------------------------------------

def _generate_contribution_actions(
    attention_items: list[dict],
    holdings: list[dict],
    total_value: float,
    xray_data: dict,
) -> list[dict]:
    """
    Generate buy-oriented actions that address attention items via new contributions
    rather than selling. These run BEFORE sell actions — contribution fixes are
    preferred over sell fixes per the product philosophy.
    """
    actions: list[dict] = []
    priority = 0
    addressed_types: set[str] = set()  # Avoid duplicate action types

    for item in attention_items:
        if item["severity"] not in ("high", "medium"):
            continue

        item_type = item.get("type", "")
        symbol = item.get("symbol")

        # --- Single-stock concentration: dilute by adding broad exposure ---
        if item_type == "concentration" and symbol and "stock_conc" not in addressed_types:
            weight = _safe_float(item.get("data", {}).get("weight_pct"))
            if weight > _CONCENTRATION_HIGH_PCT:
                priority += 1
                addressed_types.add("stock_conc")
                actions.append({
                    "priority": priority,
                    "action": "contribute",
                    "action_category": "contribution",
                    "symbol": None,
                    "description": (
                        f"If new money went to a broad index fund rather than to {symbol}, "
                        f"its {weight:.0f}% weight would fall with each contribution and nothing would be sold."
                    ),
                    "tradeoff": (
                        f"Slower than a sale, with no taxable gain realised."
                    ),
                    "if_act": f"Each $1K added to a broad index reduces {symbol}'s effective weight without selling.",
                    "if_ignore": f"{symbol} remains {weight:.0f}% of your portfolio — high single-stock risk.",
                    "assumptions": "Assumes you have new money to invest periodically.",
                    "estimated_tax_impact": "None — buying, not selling.",
                    "current_weight_pct": round(weight, 1),
                    "target_weight_pct": None,
                })
            elif weight > _CONCENTRATION_MEDIUM_PCT:
                priority += 1
                addressed_types.add("stock_conc")
                actions.append({
                    "priority": priority,
                    "action": "contribute",
                    "action_category": "contribution",
                    "symbol": None,
                    "description": (
                        f"{symbol} at {weight:.0f}% is near the weight where a single name starts to set the portfolio's risk. "
                        f"Contributions to broad-market funds would lower it without a sale."
                    ),
                    "tradeoff": (
                        f"Nothing here is time-critical; the figure moves slowly either way."
                    ),
                    "if_act": f"New contributions to diversified funds reduce {symbol}'s relative weight without selling.",
                    "if_ignore": f"{symbol} stays at {weight:.0f}% — monitor for further drift toward 20%.",
                    "assumptions": "Assumes you make periodic contributions to your portfolio.",
                    "estimated_tax_impact": "None — buying, not selling.",
                    "current_weight_pct": round(weight, 1),
                    "target_weight_pct": None,
                })

        # --- Sector overweight: add underweight sectors ---
        elif item_type == "concentration" and not symbol and "sector_conc" not in addressed_types:
            sector = item.get("data", {}).get("sector", "")
            weight = _safe_float(item.get("data", {}).get("weight_pct"))
            if weight > _SECTOR_MEDIUM_PCT:
                # Find underweight sectors
                all_sectors = xray_data.get("sector_weights", [])
                under_sectors = [
                    s["sector"] for s in all_sectors
                    if _safe_float(s.get("weight")) < 10.0 and s.get("sector") != "Unknown"
                ]
                target_sector = under_sectors[0] if under_sectors else "underrepresented sectors"
                priority += 1
                addressed_types.add("sector_conc")
                actions.append({
                    "priority": priority,
                    "action": "add_position",
                    "action_category": "contribution",
                    "symbol": None,
                    "description": (
                        f"If new money went to {target_sector}, the {weight:.0f}% {sector} tilt would narrow "
                        f"without a sale."
                    ),
                    "tradeoff": (
                        f"If {sector} continues to outperform, diversification may reduce returns."
                    ),
                    "if_act": f"Gradually reduces {sector} concentration without selling existing positions.",
                    "if_ignore": f"Portfolio remains heavily tilted to {sector} ({weight:.0f}%).",
                    "assumptions": "Sector diversification reduces volatility; individual sector performance varies.",
                    "estimated_tax_impact": "None — buying, not selling.",
                    "current_weight_pct": round(weight, 1),
                    "target_weight_pct": None,
                })

        # --- Low diversification: add new positions ---
        elif item_type == "concentration" and not symbol:
            pos_count = item.get("data", {}).get("position_count")
            if pos_count and pos_count < _LOW_DIVERSIFICATION_COUNT and "low_div" not in addressed_types:
                priority += 1
                addressed_types.add("low_div")
                missing = xray_data.get("missing_sectors", [])
                suggestion = f"in {missing[0]}" if missing else "in sectors you don't own yet"
                actions.append({
                    "priority": priority,
                    "action": "add_position",
                    "action_category": "contribution",
                    "symbol": None,
                    "description": (
                        f"A {pos_count}-position portfolio; positions {suggestion} are what it does not hold."
                    ),
                    "tradeoff": "More positions means more to monitor. Keep it manageable (10-20 positions).",
                    "if_act": "Reduces the impact of any single stock on your total portfolio.",
                    "if_ignore": f"A {pos_count}-position portfolio has high idiosyncratic risk.",
                    "assumptions": "Adding uncorrelated positions reduces overall portfolio volatility.",
                    "estimated_tax_impact": "None — buying, not selling.",
                    "current_weight_pct": None,
                    "target_weight_pct": None,
                })

        # --- ETF overlap: redirect DCA ---
        elif item_type == "overlap" and "overlap" not in addressed_types:
            fa = item.get("data", {}).get("fund_a", "")
            fb = item.get("data", {}).get("fund_b", "")
            priority += 1
            addressed_types.add("overlap")
            actions.append({
                "priority": priority,
                "action": "redirect_contribution",
                "action_category": "contribution",
                "symbol": None,
                "description": (
                    f"Contributions into both {fa} and {fb} buy the same names twice; "
                    f"a non-overlapping fund would be the alternative destination."
                ),
                "tradeoff": f"Slightly different tracking between {fa} and {fb}.",
                "if_act": "Future contributions build real diversification instead of duplicate exposure.",
                "if_ignore": "New money continues to compound the overlap problem.",
                "assumptions": f"Assumes you have recurring contributions into {fa} and/or {fb}.",
                "estimated_tax_impact": "None — redirecting future buys, not selling.",
                "current_weight_pct": None,
                "target_weight_pct": None,
            })

        # Forensic flags cannot be fixed by buying — skip for contribution actions

    return actions


# ---------------------------------------------------------------------------
# Sell-oriented action generation (fallback after contribution actions)
# ---------------------------------------------------------------------------

def _generate_actions(
    attention_items: list[dict],
    holdings: list[dict],
    total_value: float,
    user_id: str | None = None,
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
            tax_note = _estimate_tax_impact(symbol, h, trim_value, total_value, weight, target_weight, user_id=user_id)

            actions.append({
                "priority": priority,
                "action": "trim",
                "action_category": "sell",
                "symbol": symbol,
                "description": (
                    f"If {symbol} were {target_weight:.0f}-{target_weight + 2.5:.0f}% instead of {weight:.0f}%, "
                    f"${trim_value:,.0f} would move, and a 30% fall in the name would cost about "
                    f"{target_weight * 0.30:.0f}% of the portfolio instead of {weight * 0.30:.0f}%."
                ),
                "tradeoff": f"You give up upside if {symbol} keeps running.",
                "if_act": f"The tax on the move, lot by lot, is in the Plan tab; that figure is what decides it.",
                "if_ignore": f"Concentration risk remains at {weight:.0f}%.",
                "assumptions": "Assumes you can redeploy proceeds into diversified holdings.",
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
                "action_category": "sell",
                "symbol": None,
                "description": (
                    f"If {sector} were 30-35% instead of {weight:.0f}%, a 30% sector fall would cost about 10% of the portfolio "
                    f"instead of {weight * 0.30:.0f}%."
                ),
                "tradeoff": (
                    f"If {sector} outperforms, you'll trail a concentrated portfolio."
                ),
                "if_act": f"The sector's weight is the figure; each ten points moved out takes about three points off a 30% fall.",
                "if_ignore": f"{sector} remains {weight:.0f}% of your portfolio.",
                "assumptions": "Sector diversification reduces volatility over time.",
                "estimated_tax_impact": "Varies by position — review individual lots.",
                "current_weight_pct": round(weight, 1),
                "target_weight_pct": 30.0,
            })

        elif item_type == "forensic" and symbol:
            # Forensic flag -> investigate action
            actions.append({
                "priority": priority,
                "action": "investigate",
                "action_category": "review",
                "symbol": symbol,
                "description": (
                    f"{symbol} carries forensic flags from its own filings; the read on the name shows the statements "
                    f"they rest on and what the next print would settle."
                ),
                "tradeoff": "Selling prematurely may miss a recovery if flags are benign.",
                "if_act": f"If the flags are real, the next filing is where it shows first.",
                "if_ignore": f"If the flag is real, you may be holding a declining asset.",
                "assumptions": "Forensic models flag statistical anomalies, not certainties.",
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
                "action_category": "sell",
                "symbol": None,
                "description": (
                    f"{fa} and {fb} hold largely the same names; the difference between them is "
                    f"their expense ratios and tracking, shown here."
                ),
                "tradeoff": "Slight tracking differences between the two funds.",
                "if_act": "One fund fewer to hold, and one expense ratio instead of two on the same names.",
                "if_ignore": "No real harm, just unnecessary complexity and slightly higher costs.",
                "assumptions": "Assumes both funds track similar indices.",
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
                "action_category": "sell",
                "symbol": symbol,
                "description": (
                    f"Effective {symbol} exposure is {ew:.1f}% once the funds are counted; "
                    f"the direct position and the fund weights are the two parts of that figure."
                ),
                "tradeoff": f"Reduces upside if {symbol} outperforms.",
                "if_act": f"A 30% fall in {symbol} would cost about {ew * 0.30:.1f}% of the portfolio at this effective exposure.",
                "if_ignore": f"If {symbol} drops, the impact is larger than your direct position shows.",
                "assumptions": "ETF constituent weights are approximate and change daily.",
                "estimated_tax_impact": "Review cost basis before selling.",
                "current_weight_pct": round(ew, 1),
                "target_weight_pct": None,
            })

    return actions


def _generate_leave_as_is_actions(
    attention_items: list[dict],
    existing_actions: list[dict],
    start_priority: int,
) -> list[dict]:
    """
    Generate 'leave as is' actions for medium-severity items with urgency=monitor
    that don't already have an action. Capped at 2.
    """
    actioned_symbols = {a.get("symbol") for a in existing_actions if a.get("symbol")}
    actioned_types = {a.get("action") for a in existing_actions}
    actions: list[dict] = []
    priority = start_priority

    for item in attention_items:
        if len(actions) >= 2:
            break
        if item["severity"] != "medium":
            continue
        if item.get("urgency") != "monitor":
            continue
        sym = item.get("symbol")
        # Skip if this symbol already has an action
        if sym and sym in actioned_symbols:
            continue

        weight = _safe_float(item.get("data", {}).get("weight_pct"))
        item_type = item.get("type", "")

        if item_type == "concentration" and sym and weight > 0:
            threshold = _CONCENTRATION_HIGH_PCT
            description = (
                f"{sym} at {weight:.0f}% — elevated but not critical. "
                f"No action needed unless it crosses {threshold:.0f}%."
            )
        elif item_type == "drift" and sym:
            drift = _safe_float(item.get("data", {}).get("drift_pp"))
            description = (
                f"{sym} has drifted {drift:.1f}pp from target. "
                f"Monitor but no rebalance needed yet."
            )
        elif item_type == "overlap":
            fa = item.get("data", {}).get("fund_a", "")
            fb = item.get("data", {}).get("fund_b", "")
            description = (
                f"{fa}/{fb} overlap is notable but not extreme. "
                f"No consolidation needed right now."
            )
        elif item_type == "forensic" and sym:
            description = (
                f"{sym} has forensic flags worth watching. "
                f"Review at next earnings but no immediate action required."
            )
        else:
            description = f"{item.get('title', 'Item')} — monitor only, no action needed now."

        priority += 1
        actions.append({
            "priority": priority,
            "action": "leave_as_is",
            "action_category": "hold",
            "symbol": sym,
            "description": description,
            "tradeoff": "Doing nothing preserves your current allocation and avoids transaction costs.",
            "if_act": "Within the range that changes nothing in the arithmetic.",
            "if_ignore": "Continue monitoring. Escalate if conditions change.",
            "assumptions": "Current conditions remain stable.",
            "estimated_tax_impact": None,
            "current_weight_pct": round(weight, 1) if weight > 0 else None,
            "target_weight_pct": None,
        })

    return actions


# ---------------------------------------------------------------------------
# Strategic insights — portfolio-level intelligence
# ---------------------------------------------------------------------------

_MAJOR_SECTORS = [
    "Technology", "Healthcare", "Financial Services", "Consumer Cyclical",
    "Communication Services", "Industrials", "Consumer Defensive",
    "Energy", "Utilities", "Real Estate", "Basic Materials",
]


def _generate_strategic_insights(
    holdings: list[dict],
    xray_data: dict,
    overlap_data: dict | None,
    total_value: float,
) -> list[dict]:
    """
    Generate portfolio-level strategic insights about construction, overlap,
    and goal alignment. Returns a list of insight dicts.
    Separate from attention items (which are risk flags) — these are
    informational observations about portfolio strategy.
    """
    insights: list[dict] = []

    # Build ETF set
    _etf_syms = {
        str(h.get("symbol") or "").upper().strip()
        for h in holdings
        if h.get("asset_class", "Equities") != "Equities"
    }
    direct_syms = {
        str(h.get("symbol") or "").upper().strip()
        for h in holdings
        if str(h.get("symbol") or "").upper().strip() not in _etf_syms
    }

    # --- 1. Income vs Growth assessment ---
    income_weight = 0.0
    growth_weight = 0.0
    income_names: list[str] = []
    growth_names: list[str] = []
    for h in holdings:
        sym = str(h.get("symbol") or "").upper().strip()
        # Normalize div_yield: screen_results stores as fraction, etf_reference as percentage
        dy_sr = _safe_float(h.get("div_yield"))
        if 0 < dy_sr < 1:
            dy_sr = dy_sr * 100
        dy_etf = _safe_float(h.get("dividend_yield"))  # already percentage
        dy = max(dy_sr, dy_etf)
        w = _safe_float(h.get("current_weight"))
        if dy > 3.0:
            income_weight += w
            income_names.append(sym)
        elif dy <= 1.0:
            growth_weight += w
            growth_names.append(sym)

    if income_weight > 30 and growth_weight > 30:
        insights.append({
            "type": "income_growth_balance",
            "title": "Balanced income + growth approach",
            "explanation": (
                f"Your portfolio blends income ({income_weight:.0f}% in "
                f"{', '.join(income_names[:3])}) with growth "
                f"({growth_weight:.0f}% in {', '.join(growth_names[:3])}). "
                f"This provides cash flow while maintaining upside potential."
            ),
            "suggestion": (
                "Review whether this split matches your current needs. "
                "If you're years from retirement, you may want to tilt more toward growth. "
                "If you need current income, the income allocation could be increased."
            ),
        })
    elif income_weight > 50:
        insights.append({
            "type": "income_heavy",
            "title": "Income-focused portfolio",
            "explanation": (
                f"{income_weight:.0f}% of your portfolio is in high-yield positions "
                f"({', '.join(income_names[:4])}). This prioritizes cash flow over capital appreciation."
            ),
            "suggestion": (
                "This makes sense near or in retirement. If you have a long time horizon, "
                "consider shifting some income positions to growth-oriented holdings for "
                "better total return potential."
            ),
        })
    elif growth_weight > 70:
        insights.append({
            "type": "growth_heavy",
            "title": "Growth-oriented portfolio",
            "explanation": (
                f"{growth_weight:.0f}% of your portfolio is in low/no-yield growth positions. "
                f"This maximizes capital appreciation potential but generates little income."
            ),
            "suggestion": (
                "Appropriate for long-term investors who don't need current income. "
                "As you approach retirement, gradually adding income positions can "
                "provide a cash flow cushion."
            ),
        })

    # --- 2. ETF redundancy / overlap insight ---
    if overlap_data:
        pairwise = overlap_data.get("pairwise", [])
        high_overlap_pairs = [
            p for p in pairwise
            if _safe_float(p.get("overlap_pct")) > 50
        ]
        if high_overlap_pairs:
            pair_strs = [
                f"{p.get('fund_a', '')} & {p.get('fund_b', '')} ({_safe_float(p.get('overlap_pct')):.0f}%)"
                for p in high_overlap_pairs[:3]
            ]
            insights.append({
                "type": "etf_redundancy",
                "title": "ETF overlap detected",
                "explanation": (
                    f"These ETF pairs have significant overlap: {'; '.join(pair_strs)}. "
                    f"You may be paying multiple expense ratios for essentially the same exposure."
                ),
                "suggestion": (
                    "Consider consolidating overlapping ETFs into a single fund. "
                    "This simplifies your portfolio and reduces total expense ratio drag."
                ),
            })

    # --- 3. Single-stock + ETF double exposure insight ---
    look_through = xray_data.get("concentration", {}).get("look_through", {})
    effective_top = look_through.get("effective_top_holdings", [])
    double_exposed: list[str] = []
    for eth in effective_top:
        esym = str(eth.get("symbol") or "").upper().strip()
        if esym in direct_syms:
            double_exposed.append(esym)
    if double_exposed:
        insights.append({
            "type": "double_exposure",
            "title": f"Direct + ETF exposure: {', '.join(double_exposed[:4])}",
            "explanation": (
                f"You hold {', '.join(double_exposed[:4])} both directly and through your ETFs. "
                f"Your true exposure to these stocks is higher than your direct positions suggest."
            ),
            "suggestion": (
                "This isn't necessarily bad — it means you have high conviction in these names. "
                "But be aware of the effective concentration. If you want to reduce, "
                "trim the direct position rather than the ETF."
            ),
        })

    # --- 4. Missing sector exposure ---
    sector_weights = xray_data.get("sector_weights", [])
    present_sectors = {
        sw["sector"]
        for sw in sector_weights
        if _safe_float(sw.get("weight")) > 1.0 and sw.get("sector") != "Unknown"
    }
    missing_sectors = [s for s in _MAJOR_SECTORS if s not in present_sectors]
    if len(missing_sectors) >= 2:
        insights.append({
            "type": "missing_sectors",
            "title": f"No exposure to {len(missing_sectors)} sectors",
            "explanation": (
                f"Your portfolio has no meaningful exposure to: "
                f"{', '.join(missing_sectors[:5])}. "
                f"This means sector-specific rallies in these areas won't benefit you."
            ),
            "suggestion": (
                "Consider adding sector ETFs or individual stocks in missing sectors "
                "to improve diversification. Even small allocations (2-5%) can help."
            ),
        })

    # --- 5. Expense ratio optimization ---
    etf_expenses: list[tuple[str, float]] = []
    for h in holdings:
        sym = str(h.get("symbol") or "").upper().strip()
        er = _safe_float(h.get("expense_ratio"))
        if sym in _etf_syms and er > 0:
            etf_expenses.append((sym, er))
    if etf_expenses:
        expensive = [(s, e) for s, e in etf_expenses if e > 0.20]
        cheap = [(s, e) for s, e in etf_expenses if e <= 0.10]
        if expensive and cheap:
            total_etf_value = sum(
                _safe_float(h.get("mkt_value"))
                for h in holdings
                if str(h.get("symbol") or "").upper().strip() in _etf_syms
            )
            avg_er = sum(e for _, e in etf_expenses) / len(etf_expenses)
            annual_fees = total_etf_value * avg_er / 100.0
            insights.append({
                "type": "expense_optimization",
                "title": "ETF expense ratio spread",
                "explanation": (
                    f"Your ETFs range from {min(e for _, e in etf_expenses):.2f}% "
                    f"({min(etf_expenses, key=lambda x: x[1])[0]}) to "
                    f"{max(e for _, e in etf_expenses):.2f}% "
                    f"({max(etf_expenses, key=lambda x: x[1])[0]}). "
                    f"Estimated annual ETF fees: ~${annual_fees:,.0f}."
                ),
                "suggestion": (
                    "Higher expense ratios may be justified for specialized strategies "
                    "(e.g., covered call income). Review whether cheaper alternatives "
                    "exist for your broad-market ETFs."
                ),
            })

    # --- 6. International diversification ---
    intl_weight = 0.0
    intl_names: list[str] = []
    for h in holdings:
        sym = str(h.get("symbol") or "").upper().strip()
        sector = str(h.get("sector") or "").strip()
        # VXUS, VEA, EFA, IXUS, etc. are international ETFs
        if sym in ("VXUS", "VEA", "EFA", "IXUS", "VWO", "IEMG", "ACWX", "EEM"):
            w = _safe_float(h.get("current_weight"))
            intl_weight += w
            intl_names.append(sym)
    us_weight = 100.0 - intl_weight
    if intl_weight > 0 and intl_weight < 20 and len(holdings) > 3:
        insights.append({
            "type": "international_allocation",
            "title": f"Light international exposure ({intl_weight:.0f}%)",
            "explanation": (
                f"Only {intl_weight:.0f}% of your portfolio is in international markets "
                f"({', '.join(intl_names)}). Global equities represent ~40% of world market cap."
            ),
            "suggestion": (
                "Consider increasing international allocation to 15-30% for better "
                "geographic diversification. This reduces US-specific risk factors."
            ),
        })
    elif intl_weight == 0 and len(holdings) > 3:
        insights.append({
            "type": "international_allocation",
            "title": "No international exposure",
            "explanation": (
                "Your portfolio is 100% US-focused. International markets represent "
                "~40% of world market cap and can provide diversification benefits."
            ),
            "suggestion": (
                "Adding 15-25% in a broad international ETF (e.g., VXUS, IXUS) "
                "diversifies across geographies and currencies."
            ),
        })

    return insights


def _estimate_tax_impact(
    symbol: str,
    holding: dict,
    trim_value: float,
    total_value: float,
    current_weight: float,
    target_weight: float,
    user_id: str | None = None,
    account_id: str = "MAIN",
) -> str | float | dict | None:
    """Estimate tax impact of trimming a position.

    When user_id is provided and lot data exists, returns a detailed dict
    with short/long term breakdown. Otherwise falls back to simple estimate.
    Now account-type aware: returns $0 for tax-advantaged accounts.
    """
    # Account-type aware: skip tax for tax-advantaged accounts
    if user_id:
        try:
            from ..db import get_engine as _get_engine
            from .account_type_utils import get_account_type, get_tax_classification, is_tax_advantaged, ACCOUNT_TYPE_LABELS
            from .tax_engine import get_tax_config
            eng = _get_engine()
            with eng.connect() as conn:
                acct_type = get_account_type(user_id, account_id, conn)
            cfg = get_tax_config(user_id)
            residence = cfg.get("tax_residence", "US")
            citizenship = cfg.get("citizenship", "US")
            cls = get_tax_classification(acct_type, residence, citizenship)
            label = ACCOUNT_TYPE_LABELS.get(acct_type, acct_type)

            if cls in ("tax_deferred", "tax_free"):
                return {
                    "total_tax": 0.0,
                    "tax_classification": cls,
                    "note": f"No tax impact — {label} is a {cls.replace('_', '-')} account.",
                }
            if cls == "foreign_retirement":
                return {
                    "total_tax": 0.0,
                    "tax_classification": cls,
                    "note": f"Foreign retirement account ({label}) — complex cross-border rules. Consult a tax professional.",
                }
        except Exception as e:
            log.debug("account-type check for tax impact failed: %s", e)

    # Try lot-aware tax engine first
    if user_id:
        try:
            from .tax_engine import TAX_ENGINE_ENABLED, compute_unrealized_gains, get_tax_config
            if TAX_ENGINE_ENABLED:
                ug = compute_unrealized_gains(user_id)
                if ug.get("ok") and ug.get("positions"):
                    sym_lots = [p for p in ug["positions"] if p["symbol"] == symbol]
                    if sym_lots:
                        cfg = get_tax_config(user_id)
                        stcg_rate = cfg.get("stcg_rate") or (cfg.get("federal_bracket") or 0.24)
                        state_rate = cfg.get("state_rate") or 0
                        ltcg_rate = cfg.get("ltcg_rate") or 0.15

                        mkt_price = _safe_float(holding.get("mkt_price"))
                        qty_to_sell = trim_value / mkt_price if mkt_price > 0 else 0
                        st_gain, lt_gain, remaining = 0.0, 0.0, qty_to_sell

                        # FIFO order: sell oldest lots first
                        for lot in sorted(sym_lots, key=lambda l: l["buy_date"]):
                            if remaining <= 0:
                                break
                            use_qty = min(lot["qty"], remaining)
                            gain = use_qty * lot["gain_per_share"]
                            if lot["term"] == "short":
                                st_gain += gain
                            else:
                                lt_gain += gain
                            remaining -= use_qty

                        st_tax = max(0, st_gain) * (stcg_rate + state_rate)
                        lt_tax = max(0, lt_gain) * (ltcg_rate + state_rate)
                        total_tax = round(st_tax + lt_tax, 2)

                        # Check if any lots are close to long-term threshold
                        approaching = [l for l in sym_lots if l["term"] == "short" and l["days_to_long_term"] <= 90]
                        note = None
                        if approaching and st_gain > 0:
                            days = min(l["days_to_long_term"] for l in approaching)
                            savings = round(st_gain * (stcg_rate - ltcg_rate), 2)
                            if savings > 10:
                                note = f"Wait {days}d for LTCG treatment — save ~${savings:.0f}"

                        return {
                            "total_tax": total_tax,
                            "short_term_gain": round(st_gain, 2),
                            "long_term_gain": round(lt_gain, 2),
                            "short_term_tax": round(st_tax, 2),
                            "long_term_tax": round(lt_tax, 2),
                            "note": note,
                        }
        except Exception as e:
            log.debug("lot-aware tax estimate failed for %s: %s", symbol, e)

    # Fallback: simple estimate
    avg_cost = _safe_float(holding.get("avg_cost"))
    mkt_price = _safe_float(holding.get("mkt_price"))

    if avg_cost > 0 and mkt_price > 0:
        gain_pct = (mkt_price - avg_cost) / avg_cost
        if gain_pct > 0:
            estimated_gain = round(trim_value * gain_pct / (1 + gain_pct), 2)
            estimated_tax = round(estimated_gain * 0.20, 2)
            return estimated_tax
        else:
            return 0.0
    return "Tax impact unknown — no cost basis data."

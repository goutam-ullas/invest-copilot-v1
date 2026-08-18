# app/engines/etf_verdict_engine.py
"""ETF Verdict Engine — generate verdicts (POSITIVE/NEUTRAL/NEGATIVE) for ETFs.

Equity ETFs: LLM-powered thesis (Haiku — cheap + fast).
Bond / Cash / Alternative ETFs: Rule-based deterministic verdicts.

Persists to both etf_analysis (verdict columns) and analyst_research
(unified research cards alongside stocks).
"""
from __future__ import annotations

import json
import logging
import math
import os
import re
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

# ── Feature gate ─────────────────────────────────────────────────────────────
ETF_VERDICT_ENABLED = os.getenv("ETF_VERDICT_ENABLED", "1").lower() in ("1", "true", "yes")

# LLM model for equity ETF verdicts — Haiku is cheap + fast, sufficient for
# generating a 2-4 sentence thesis from structured metrics.
ETF_VERDICT_MODEL = os.getenv("ETF_VERDICT_MODEL", "claude-haiku-4-5")

# Risk-free rate for cash ETF scoring
RISK_FREE_RATE = float(os.getenv("ETF_VERDICT_RISK_FREE_RATE", "0.045"))


# ── Sanitizers (lightweight local versions) ──────────────────────────────────

def _sanitize_text(s: str | None) -> str | None:
    if s is None:
        return None
    # Remove null bytes that PostgreSQL rejects
    return s.replace("\x00", "")


def _json_safe(obj: Any) -> Any:
    if obj is None:
        return None
    if isinstance(obj, float):
        if math.isnan(obj) or math.isinf(obj):
            return None
        return obj
    if isinstance(obj, dict):
        return {k: _json_safe(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_json_safe(v) for v in obj]
    return obj


def _safe_float(v: Any) -> float | None:
    try:
        if v is None:
            return None
        f = float(v)
        if math.isnan(f) or math.isinf(f):
            return None
        return f
    except (TypeError, ValueError):
        return None


# ── Public API ───────────────────────────────────────────────────────────────

def run_etf_verdict(
    symbol: str, region: str = "us", *, persist_outputs: bool = True,
) -> dict:
    """Generate a verdict for an ETF. Always returns {"ok": bool, ...}. Never raises."""
    if not ETF_VERDICT_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}

    try:
        from .etf_analysis_engine import fetch_etf_analysis, run_etf_analysis

        sym = symbol.upper()

        # Ensure etf_analysis exists
        analysis = fetch_etf_analysis(sym, region)
        if not analysis and not persist_outputs:
            return {
                "ok": False,
                "symbol": sym,
                "error": "evaluation_requires_existing_etf_analysis",
                "persistence_mode": "evaluation_only",
            }
        if not analysis:
            log.info("run_etf_verdict(%s): no analysis, running etf_analysis first", sym)
            run_result = run_etf_analysis(sym, region)
            if not run_result.get("ok"):
                return {"ok": False, "error": f"etf_analysis failed: {run_result.get('error')}"}
            analysis = fetch_etf_analysis(sym, region)
            if not analysis:
                return {"ok": False, "error": "no_etf_analysis_after_run"}

        asset_class = (analysis.get("asset_class") or "equity").lower().strip()

        # Branch: LLM for equity ETFs, rule-based for everything else
        if asset_class in ("equity", "equities"):
            verdict_data = _equity_etf_verdict(sym, analysis)
        else:
            verdict_data = _rule_based_verdict(sym, asset_class, analysis)

        if persist_outputs:
            # Persist verdict to etf_analysis table and unified research cards.
            eng = get_engine()
            with eng.connect() as conn:
                _persist_verdict_to_etf_analysis(
                    conn, sym, region,
                    verdict=verdict_data["verdict"],
                    thesis=verdict_data["thesis"],
                    conviction=verdict_data["conviction"],
                )
                conn.commit()
            _write_to_analyst_research(sym, region, verdict_data, analysis)

        log.info(
            "run_etf_verdict(%s): %s conviction=%d model=%s",
            sym, verdict_data["verdict"], verdict_data["conviction"],
            verdict_data.get("model_version", "rule"),
        )

        return {
            "ok": True,
            "symbol": sym,
            "verdict": verdict_data["verdict"],
            "thesis": verdict_data["thesis"],
            "risks": verdict_data.get("risks", ""),
            "conviction": verdict_data["conviction"],
            "model_version": verdict_data.get("model_version", "etf_verdict_rule_v1"),
            "persistence_mode": "write" if persist_outputs else "evaluation_only",
        }

    except Exception as e:
        log.exception("run_etf_verdict(%s) failed: %s", symbol, e)
        return {"ok": False, "error": str(e)}


# ── Equity ETF: LLM path ────────────────────────────────────────────────────

def _equity_etf_verdict(symbol: str, data: dict) -> dict:
    """Generate LLM verdict for equity ETFs. Falls back to rule-based on failure."""
    try:
        from ..integrations.openai_llm import call_openai_json

        system = (
            "You are an ETF analyst at a buy-side firm. Given structured metrics for "
            "an equity ETF, produce a concise investment verdict.\n\n"
            "Rules:\n"
            "- verdict: POSITIVE, NEUTRAL, or NEGATIVE\n"
            "- thesis: 2-4 sentences summarizing the investment case with specific numbers\n"
            "- risks: 1-2 sentences on key risks\n"
            "- conviction: 1-100 integer (higher = stronger signal)\n"
            "- key_strengths: 2-3 bullet points\n"
            "- key_concerns: 1-3 bullet points\n"
            "- Always mention expense ratio, performance, and diversification\n"
            "- Be specific: use actual numbers from the data, not vague qualifiers\n"
        )

        # Build context from analysis data
        context = _build_equity_context(symbol, data)

        schema_hint = {
            "type": "object",
            "properties": {
                "verdict": {"type": "string", "enum": ["POSITIVE", "NEUTRAL", "NEGATIVE"]},
                "thesis": {"type": "string"},
                "risks": {"type": "string"},
                "conviction": {"type": "integer", "minimum": 1, "maximum": 100},
                "key_strengths": {"type": "array", "items": {"type": "string"}},
                "key_concerns": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["verdict", "thesis", "risks", "conviction"],
        }

        result = call_openai_json(system, context, schema_hint, use_case="etf_verdict", model=ETF_VERDICT_MODEL)

        verdict = result.get("verdict", "NEUTRAL").upper()
        if verdict not in ("POSITIVE", "NEUTRAL", "NEGATIVE"):
            verdict = "NEUTRAL"

        conviction = max(1, min(100, int(result.get("conviction", 50))))

        return {
            "verdict": verdict,
            "thesis": str(result.get("thesis") or ""),
            "risks": str(result.get("risks") or ""),
            "conviction": conviction,
            "key_strengths": result.get("key_strengths", []),
            "key_concerns": result.get("key_concerns", []),
            "model_version": "etf_verdict_v1",
        }

    except Exception as e:
        log.warning("LLM verdict failed for %s, falling back to rule-based: %s", symbol, e)
        return _rule_based_verdict(symbol, "equity", data)


def _build_equity_context(symbol: str, data: dict) -> str:
    """Build structured context string for LLM from ETF analysis data."""
    parts = [f"ETF: {symbol}"]

    category = data.get("category") or data.get("asset_class") or "equity"
    parts.append(f"Category: {category}")

    expense = data.get("expense_ratio")
    cat_avg = data.get("expense_ratio_category_avg")
    if expense is not None:
        exp_str = f"Expense ratio: {expense*100:.2f}%"
        if cat_avg:
            exp_str += f" (category avg: {cat_avg*100:.2f}%)"
        parts.append(exp_str)

    aum = data.get("aum")
    if aum:
        parts.append(f"AUM: ${aum/1e9:.1f}B" if aum >= 1e9 else f"AUM: ${aum/1e6:.0f}M")

    div_yield = data.get("dividend_yield")
    if div_yield:
        parts.append(f"Dividend yield: {div_yield*100:.2f}%")

    # Holdings metrics
    hcount = data.get("holdings_count")
    t10w = data.get("top10_weight")
    hhi = data.get("holdings_hhi")
    if hcount:
        parts.append(f"Holdings count: {hcount}")
    if t10w:
        parts.append(f"Top 10 weight: {t10w:.1f}%")
    if hhi:
        parts.append(f"Holdings HHI: {hhi:.0f}")

    # Top holdings
    top_holdings = data.get("top_holdings_json")
    if isinstance(top_holdings, str):
        try:
            top_holdings = json.loads(top_holdings)
        except Exception:
            top_holdings = None
    if top_holdings and isinstance(top_holdings, list):
        names = []
        for h in top_holdings[:10]:
            if isinstance(h, dict):
                s = h.get("symbol") or h.get("asset") or ""
                w = h.get("weight_pct") or h.get("weight") or h.get("weightPercentage") or 0
                if s:
                    names.append(f"{s} ({float(w):.1f}%)")
            elif isinstance(h, str):
                names.append(h)
        if names:
            parts.append(f"Top holdings: {', '.join(names)}")

    # Sector allocation
    sector_weights = data.get("sector_weights_json")
    if isinstance(sector_weights, str):
        try:
            sector_weights = json.loads(sector_weights)
        except Exception:
            sector_weights = None
    if sector_weights and isinstance(sector_weights, (list, dict)):
        if isinstance(sector_weights, list):
            sectors = []
            for s in sector_weights[:6]:
                if isinstance(s, dict):
                    name = s.get("sector") or s.get("name") or ""
                    wt = s.get("weightPercentage") or s.get("weight") or s.get("weight_pct") or 0
                    if name:
                        sectors.append(f"{name}: {float(wt):.1f}%")
            if sectors:
                parts.append(f"Sector allocation: {', '.join(sectors)}")

    # Performance
    for key, label in [
        ("return_1m", "1M return"), ("return_3m", "3M return"),
        ("return_1y", "1Y return"), ("return_3y_ann", "3Y ann. return"),
    ]:
        val = _safe_float(data.get(key))
        if val is not None:
            parts.append(f"{label}: {val*100:.1f}%")

    sharpe = _safe_float(data.get("sharpe_ratio"))
    if sharpe is not None:
        parts.append(f"Sharpe ratio (1Y): {sharpe:.2f}")

    vol = _safe_float(data.get("volatility_1y"))
    if vol is not None:
        parts.append(f"Volatility (1Y): {vol*100:.1f}%")

    mdd = _safe_float(data.get("max_drawdown_1y"))
    if mdd is not None:
        parts.append(f"Max drawdown (1Y): {mdd*100:.1f}%")

    te = _safe_float(data.get("tracking_error"))
    if te is not None:
        parts.append(f"Tracking error: {te*100:.2f}%")

    # Constituent quality
    aq = _safe_float(data.get("avg_quality_score"))
    ag = _safe_float(data.get("avg_growth_score"))
    av = _safe_float(data.get("avg_value_score"))
    am = _safe_float(data.get("avg_momentum_score"))
    pct = _safe_float(data.get("pct_holdings_scored"))
    quality_parts = []
    if aq is not None:
        quality_parts.append(f"quality={aq:.1f}")
    if ag is not None:
        quality_parts.append(f"growth={ag:.1f}")
    if av is not None:
        quality_parts.append(f"value={av:.1f}")
    if am is not None:
        quality_parts.append(f"momentum={am:.1f}")
    if quality_parts:
        suffix = f" ({pct*100:.0f}% of holdings scored)" if pct else ""
        parts.append(f"Constituent scores: {', '.join(quality_parts)}{suffix}")

    # ETF composite score & rating
    score = data.get("etf_score")
    rating = data.get("etf_rating")
    if score is not None:
        parts.append(f"ETF composite score: {score}/100, rating: {rating or 'N/A'}")

    # Flags
    flags = data.get("flags_json")
    if isinstance(flags, str):
        try:
            flags = json.loads(flags)
        except Exception:
            flags = None
    if flags and isinstance(flags, list):
        parts.append(f"Flags: {', '.join(str(f) for f in flags)}")

    return "\n".join(parts)


# ── Rule-based path (bond / cash / alt) ──────────────────────────────────────

def _rule_based_verdict(symbol: str, asset_class: str, data: dict) -> dict:
    """Generate deterministic verdict for non-equity ETFs."""
    if asset_class == "fixed_income":
        return _bond_etf_verdict(symbol, data)
    elif asset_class == "cash":
        return _cash_etf_verdict(symbol, data)
    else:
        # alternatives or unknown
        return _alt_etf_verdict(symbol, data)


def _bond_etf_verdict(symbol: str, data: dict) -> dict:
    """Rule-based verdict for bond ETFs based on duration, credit, yield, expense."""
    signals: list[int] = []  # +1 = positive, -1 = negative
    thesis_parts: list[str] = []
    risk_parts: list[str] = []

    # Duration risk
    duration = _safe_float(data.get("effective_duration"))
    if duration is not None:
        if duration < 3:
            signals.append(1)
            thesis_parts.append(f"Short duration ({duration:.1f}y) limits interest rate risk")
        elif duration > 7:
            signals.append(-1)
            risk_parts.append(f"Long duration ({duration:.1f}y) increases interest rate sensitivity")
        else:
            thesis_parts.append(f"Intermediate duration ({duration:.1f}y)")

    # Credit quality
    credit = data.get("credit_quality")
    if credit:
        _score_map = {"AAA": 2, "AA": 1, "A": 1, "BBB": 0, "BB": -1, "B": -2}
        # Take first matching prefix
        cq_score = 0
        for prefix, sc in _score_map.items():
            if str(credit).upper().startswith(prefix):
                cq_score = sc
                break
        if cq_score > 0:
            signals.append(1)
            thesis_parts.append(f"Investment-grade credit quality ({credit})")
        elif cq_score < 0:
            signals.append(-1)
            risk_parts.append(f"Below investment-grade credit ({credit})")

    # Yield spread
    spread = _safe_float(data.get("yield_spread_bps"))
    if spread is not None:
        if spread > 100:
            signals.append(1)
            thesis_parts.append(f"Attractive yield spread of {spread:.0f}bps over treasuries")
        elif spread < 20:
            thesis_parts.append(f"Thin yield spread ({spread:.0f}bps)")

    # YTM
    ytm = _safe_float(data.get("yield_to_maturity"))
    if ytm is not None:
        thesis_parts.append(f"yield-to-maturity {ytm*100:.1f}%")

    # Expense efficiency
    expense = _safe_float(data.get("expense_ratio"))
    cat_avg = _safe_float(data.get("expense_ratio_category_avg")) or 0.0015
    if expense is not None:
        if expense <= cat_avg:
            signals.append(1)
            thesis_parts.append(f"Low expense ratio ({expense*100:.2f}% vs {cat_avg*100:.2f}% category avg)")
        else:
            signals.append(-1)
            risk_parts.append(f"Above-average expense ratio ({expense*100:.2f}%)")

    # Bond risk narrative (pre-computed)
    narrative = data.get("bond_risk_narrative")
    if narrative:
        risk_parts.append(str(narrative))

    net_signal = sum(signals)
    if net_signal >= 2:
        verdict = "POSITIVE"
    elif net_signal <= -1:
        verdict = "NEGATIVE"
    else:
        verdict = "NEUTRAL"

    conviction = min(75, max(20, 40 + abs(net_signal) * 12))

    thesis = f"{symbol} provides fixed-income exposure"
    if thesis_parts:
        thesis += f" with {'; '.join(thesis_parts[:4])}."
    else:
        thesis += "."

    risks = "; ".join(risk_parts[:3]) if risk_parts else "Standard fixed-income risks apply."

    return {
        "verdict": verdict,
        "thesis": thesis,
        "risks": risks,
        "conviction": conviction,
        "key_strengths": [p for p in thesis_parts[:3]],
        "key_concerns": [p for p in risk_parts[:3]],
        "model_version": "etf_verdict_rule_v1",
    }


def _cash_etf_verdict(symbol: str, data: dict) -> dict:
    """Rule-based verdict for cash/money-market ETFs. Always low conviction."""
    expense = _safe_float(data.get("expense_ratio"))
    cat_avg = _safe_float(data.get("expense_ratio_category_avg")) or 0.001
    div_yield = _safe_float(data.get("dividend_yield"))

    signals: list[int] = []
    thesis_parts: list[str] = []
    risk_parts: list[str] = []

    if expense is not None:
        if expense <= cat_avg:
            signals.append(1)
            thesis_parts.append(f"low expense ratio ({expense*100:.2f}%)")
        else:
            signals.append(-1)
            risk_parts.append(f"above-average expense ({expense*100:.2f}% vs {cat_avg*100:.2f}% category avg)")

    if div_yield is not None:
        if div_yield >= RISK_FREE_RATE * 0.9:
            signals.append(1)
            thesis_parts.append(f"competitive yield ({div_yield*100:.2f}%)")
        else:
            thesis_parts.append(f"yield {div_yield*100:.2f}%")

    net = sum(signals)
    verdict = "POSITIVE" if net >= 1 else "NEUTRAL"
    conviction = min(40, max(15, 25 + abs(net) * 8))

    thesis = f"{symbol} serves as a cash-equivalent parking vehicle"
    if thesis_parts:
        thesis += f" with {', '.join(thesis_parts)}."
    else:
        thesis += "."
    thesis += " Suitable for liquidity reserves and short-term cash management."

    risks = "; ".join(risk_parts) if risk_parts else "Minimal risk; returns may trail inflation in rising-rate environments."

    return {
        "verdict": verdict,
        "thesis": thesis,
        "risks": risks,
        "conviction": conviction,
        "key_strengths": thesis_parts[:2],
        "key_concerns": risk_parts[:2],
        "model_version": "etf_verdict_rule_v1",
    }


def _alt_etf_verdict(symbol: str, data: dict) -> dict:
    """Rule-based verdict for alternative ETFs (commodities, crypto, etc.)."""
    signals: list[int] = []
    thesis_parts: list[str] = []
    risk_parts: list[str] = []

    # Expense
    expense = _safe_float(data.get("expense_ratio"))
    cat_avg = _safe_float(data.get("expense_ratio_category_avg")) or 0.004
    if expense is not None:
        if expense <= cat_avg:
            signals.append(1)
            thesis_parts.append(f"competitive expense ratio ({expense*100:.2f}%)")
        elif expense > cat_avg * 1.5:
            signals.append(-1)
            risk_parts.append(f"high expense ratio ({expense*100:.2f}%)")

    # Performance
    ret_1y = _safe_float(data.get("return_1y"))
    if ret_1y is not None:
        if ret_1y > 0.10:
            signals.append(1)
            thesis_parts.append(f"strong 1Y return ({ret_1y*100:.1f}%)")
        elif ret_1y < -0.10:
            signals.append(-1)
            risk_parts.append(f"weak 1Y return ({ret_1y*100:.1f}%)")

    sharpe = _safe_float(data.get("sharpe_ratio"))
    if sharpe is not None:
        if sharpe > 0.5:
            signals.append(1)
        elif sharpe < -0.2:
            signals.append(-1)
            risk_parts.append(f"poor risk-adjusted returns (Sharpe {sharpe:.2f})")

    # AUM liquidity
    aum = _safe_float(data.get("aum"))
    if aum is not None:
        if aum >= 1e9:
            signals.append(1)
            thesis_parts.append(f"large, liquid fund (${aum/1e9:.1f}B AUM)")
        elif aum < 1e8:
            signals.append(-1)
            risk_parts.append(f"small fund size (${aum/1e6:.0f}M AUM) — liquidity risk")

    net = sum(signals)
    if net >= 2:
        verdict = "POSITIVE"
    elif net <= -1:
        verdict = "NEGATIVE"
    else:
        verdict = "NEUTRAL"

    conviction = min(60, max(20, 35 + abs(net) * 10))

    category = data.get("category") or "alternative"
    thesis = f"{symbol} provides {category} exposure"
    if thesis_parts:
        thesis += f" with {'; '.join(thesis_parts[:3])}."
    else:
        thesis += "."

    risks = "; ".join(risk_parts[:3]) if risk_parts else "Alternative assets carry higher volatility and may lack transparency."

    return {
        "verdict": verdict,
        "thesis": thesis,
        "risks": risks,
        "conviction": conviction,
        "key_strengths": thesis_parts[:3],
        "key_concerns": risk_parts[:3],
        "model_version": "etf_verdict_rule_v1",
    }


# ── Persistence helpers ──────────────────────────────────────────────────────

def _persist_verdict_to_etf_analysis(
    conn, symbol: str, region: str, verdict: str, thesis: str, conviction: int
) -> None:
    """Update the latest etf_analysis row with verdict columns."""
    try:
        conn.execute(text("""
            UPDATE etf_analysis
            SET verdict = :verdict,
                verdict_thesis = :thesis,
                verdict_conviction = :conviction
            WHERE id = (
                SELECT id FROM etf_analysis
                WHERE symbol = :sym AND region = :reg
                ORDER BY run_ts DESC LIMIT 1
            )
        """), {
            "verdict": verdict,
            "thesis": _sanitize_text(thesis),
            "conviction": conviction,
            "sym": symbol,
            "reg": region,
        })
    except Exception as e:
        log.warning("_persist_verdict_to_etf_analysis(%s) failed: %s", symbol, e)


def _write_to_analyst_research(
    symbol: str, region: str, verdict_data: dict, analysis_data: dict
) -> None:
    """Write ETF verdict to analyst_research table for unified research cards."""
    try:
        from .analyst_modules.persistence import write_research

        now = datetime.now(timezone.utc)

        # Build price snapshot from ETF analysis data
        price_snapshot = _json_safe({
            "return_1m": analysis_data.get("return_1m"),
            "return_3m": analysis_data.get("return_3m"),
            "return_1y": analysis_data.get("return_1y"),
            "return_3y_ann": analysis_data.get("return_3y_ann"),
            "sharpe_ratio": analysis_data.get("sharpe_ratio"),
            "volatility_1y": analysis_data.get("volatility_1y"),
            "max_drawdown_1y": analysis_data.get("max_drawdown_1y"),
            "expense_ratio": analysis_data.get("expense_ratio"),
            "aum": analysis_data.get("aum"),
            "dividend_yield": analysis_data.get("dividend_yield"),
            "etf_score": analysis_data.get("etf_score"),
            "etf_rating": analysis_data.get("etf_rating"),
            "asset_class": analysis_data.get("asset_class"),
        })

        # Build checklist from ETF metrics
        checklist = _json_safe({
            "asset_type": "etf",
            "asset_class": analysis_data.get("asset_class"),
            "category": analysis_data.get("category"),
            "expense_ratio": analysis_data.get("expense_ratio"),
            "holdings_count": analysis_data.get("holdings_count"),
            "top10_weight": analysis_data.get("top10_weight"),
            "holdings_hhi": analysis_data.get("holdings_hhi"),
            "etf_score": analysis_data.get("etf_score"),
            "etf_rating": analysis_data.get("etf_rating"),
            "key_strengths": verdict_data.get("key_strengths", []),
            "key_concerns": verdict_data.get("key_concerns", []),
        })

        # Map verdict to analyst view
        view = verdict_data["verdict"]  # POSITIVE / NEUTRAL / NEGATIVE

        write_research(
            run_ts=now,
            screener_run_ts=now,
            symbol=symbol,
            region=region,
            # user_id="default" matches lead_analyst.persist_verdict so the
            # research read path's `user_id IN (scope_user, 'default')`
            # filter catches these rows. Passing None previously wrote
            # user_id=NULL which the equality filter silently skipped —
            # ETFs were stuck on "Deep analysis running" indefinitely.
            user_id="default",
            view=view,
            conviction=verdict_data["conviction"],
            score=_safe_float(analysis_data.get("etf_score")),
            thesis=verdict_data.get("thesis", ""),
            risks=verdict_data.get("risks", ""),
            checklist_json=checklist or {},
            evidence_ids=[],
            price_snapshot=price_snapshot,
            target_range=None,
            upside_pct=None,
            why_now=None,
            sources_used="etf_analysis",
            model_version=verdict_data.get("model_version", "etf_verdict_v1"),
            insight=None,
            sanitize_pg_text=_sanitize_text,
            sanitize_obj=_json_safe,
            json_safe=_json_safe,
            safe_float=_safe_float,
        )
    except Exception as e:
        log.warning("_write_to_analyst_research(%s) failed: %s", symbol, e)

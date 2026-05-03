"""Sector strategy engine (Phase 4 of the top-down stack).

For each of the 11 GICS sectors:
  1. Compute a deterministic `macro_fit_score` from the latest
     `macro_outlook` rows (curve steepness, fed_funds level, recession
     prob, real GDP YoY).
  2. Compute a deterministic `cycle_fit_score` from the dominant cycle
     position implied by the macro snapshot (early/mid/late expansion,
     recession, recovery).
  3. Compute a deterministic `industry_aggregate_score` from the latest
     `industry_outlook` rows whose `industry` rolls up to that sector,
     averaging demand_growth_3y, regulatory_pressure, and confidence.
  4. Blend into `composite_score` ∈ [-1, +1]; map to recommendation enum.
  5. Make ONE Haiku call per sector for the "market_implied_view" +
     "priced_in_summary" narrative. Strict tool-use schema enforced.
  6. Persist via idempotent upsert on (as_of_date, sector) PK.

Disabled by default; activate with `SECTOR_STRATEGY_ENABLED=1`.
Hard cost ceiling: ~$10-20/quarter (11 sectors × ~$1-2 each).
"""
from __future__ import annotations

import json
import logging
import math
import os
import time
import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text

log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

SECTOR_STRATEGY_ENABLED = os.getenv("SECTOR_STRATEGY_ENABLED", "0").lower() in (
    "1", "true", "yes",
)
SECTOR_STRATEGY_HAIKU_MODEL = os.getenv(
    "SECTOR_STRATEGY_HAIKU_MODEL", "claude-haiku-4-5-20251001"
)
SECTOR_STRATEGY_QUARTERLY_BUDGET_USD = float(
    os.getenv("SECTOR_STRATEGY_QUARTERLY_BUDGET_USD", "30")
)
SECTOR_STRATEGY_HAIKU_CACHE_ENABLED = os.getenv(
    "SECTOR_STRATEGY_HAIKU_CACHE_ENABLED", "1"
).lower() in ("1", "true", "yes")

# Haiku 4.5 pricing per 1M tokens.
_PRICE_INPUT = 1.00
_PRICE_OUTPUT = 5.00
_PRICE_CACHE_READ = 0.10
_PRICE_CACHE_CREATE = 1.25


# ---------------------------------------------------------------------------
# GICS taxonomy
# ---------------------------------------------------------------------------

GICS_SECTORS = (
    "Energy",
    "Materials",
    "Industrials",
    "Consumer Discretionary",
    "Consumer Staples",
    "Health Care",
    "Financials",
    "Information Technology",
    "Communication Services",
    "Utilities",
    "Real Estate",
)

# Coarse industry-group → sector rollup. The keys mirror the canonical
# names used in `industry_outlook.industry`. Misses fall back to None
# (no contribution to industry_aggregate_score).
_INDUSTRY_TO_SECTOR: dict[str, str] = {
    "Energy": "Energy",
    "Materials": "Materials",
    "Capital Goods": "Industrials",
    "Commercial & Professional Services": "Industrials",
    "Transportation": "Industrials",
    "Automobiles & Components": "Consumer Discretionary",
    "Consumer Durables & Apparel": "Consumer Discretionary",
    "Consumer Services": "Consumer Discretionary",
    "Retailing": "Consumer Discretionary",
    "Food & Staples Retailing": "Consumer Staples",
    "Food, Beverage & Tobacco": "Consumer Staples",
    "Household & Personal Products": "Consumer Staples",
    "Health Care Equipment & Services": "Health Care",
    "Pharmaceuticals, Biotechnology & Life Sciences": "Health Care",
    "Banks": "Financials",
    "Diversified Financials": "Financials",
    "Insurance": "Financials",
    "Software & Services": "Information Technology",
    "Technology Hardware & Equipment": "Information Technology",
    "Semiconductors & Semiconductor Equipment": "Information Technology",
    "Telecommunication Services": "Communication Services",
    "Media & Entertainment": "Communication Services",
    "Utilities": "Utilities",
    "Real Estate": "Real Estate",
}


# ---------------------------------------------------------------------------
# Macro snapshot helpers
# ---------------------------------------------------------------------------

def _load_macro_snapshot(conn) -> dict[str, Any]:
    """Pull the latest macro_outlook rows we need for sector scoring."""
    # Defensive: clear any pre-aborted tx state so this read can run.
    try:
        conn.rollback()
    except Exception:
        pass
    try:
        with conn.begin_nested():
            rows = conn.execute(text("""
                SELECT indicator, horizon, value, central_tendency_low, central_tendency_high,
                       source, as_of_date
                FROM macro_outlook
                WHERE indicator IN ('real_gdp_yoy', 'cpi_yoy', 'fed_funds', 'ust_10y',
                                    'ust_3m', 'unemployment', 'recession_prob_12m',
                                    'composite_leading_idx')
                ORDER BY as_of_date DESC
            """)).fetchall()
    except Exception as e:
        log.debug("sector_strategy macro snapshot failed: %s", e)
        return {}

    latest: dict[str, dict[str, Any]] = {}
    for r in rows:
        ind = r[0]
        if ind in latest:
            continue
        latest[ind] = {
            "indicator": ind,
            "horizon": r[1],
            "value": float(r[2]) if r[2] is not None else None,
            "low": float(r[3]) if r[3] is not None else None,
            "high": float(r[4]) if r[4] is not None else None,
            "source": r[5],
            "as_of_date": r[6],
        }
    return latest


def _curve_steepness(snap: dict[str, Any]) -> float | None:
    """10Y - 3M spread in percentage points. Returns None when missing."""
    t10 = (snap.get("ust_10y") or {}).get("value")
    t3m = (snap.get("ust_3m") or {}).get("value")
    if t10 is None or t3m is None:
        return None
    return float(t10) - float(t3m)


def _classify_cycle(snap: dict[str, Any]) -> str:
    """Coarse cycle classifier from the macro snapshot.

    Rules (cheap heuristics that match how strategists actually talk):
    - recession_prob_12m >= 0.5         → recession
    - composite_leading_idx > 0 AND     → early_expansion / recovery
      unemployment elevated > 5
    - real_gdp_yoy >= 2.5 AND fed_funds >= 4 → late_expansion
    - else mid_expansion (default)
    """
    rec_prob = (snap.get("recession_prob_12m") or {}).get("value")
    if rec_prob is not None and rec_prob >= 0.5:
        return "recession"

    cli = (snap.get("composite_leading_idx") or {}).get("value")
    unemp = (snap.get("unemployment") or {}).get("value")
    if cli is not None and cli > 0 and unemp is not None and unemp > 5.0:
        return "recovery"

    gdp = (snap.get("real_gdp_yoy") or {}).get("value")
    funds = (snap.get("fed_funds") or {}).get("value")
    if gdp is not None and funds is not None and gdp >= 2.5 and funds >= 4.0:
        return "late_expansion"

    return "mid_expansion"


# ---------------------------------------------------------------------------
# Deterministic scoring
# ---------------------------------------------------------------------------

def _compute_macro_fit(sector: str, snap: dict[str, Any]) -> float:
    """Score how well a sector fits the current macro regime ∈ [-1, +1].

    Deliberately simple and defensible — five linear levers per sector
    aggregated to a clamped score. The Haiku narrative carries the
    explanation; this number anchors the recommendation.
    """
    funds = (snap.get("fed_funds") or {}).get("value")
    cpi = (snap.get("cpi_yoy") or {}).get("value")
    rec_prob = (snap.get("recession_prob_12m") or {}).get("value")
    gdp = (snap.get("real_gdp_yoy") or {}).get("value")
    curve = _curve_steepness(snap)

    score = 0.0

    if sector == "Financials":
        # Steeper curve = higher net interest margin
        if curve is not None:
            score += _clip((curve - 0.5) / 1.5, -0.4, 0.4)
        # High fed_funds also helps net interest income
        if funds is not None:
            score += _clip((funds - 3.5) / 4.0, -0.2, 0.3)
    elif sector == "Real Estate":
        # Rate-sensitive — high fed_funds hurts
        if funds is not None:
            score += _clip((4.0 - funds) / 4.0, -0.4, 0.4)
    elif sector == "Utilities":
        # Defensive + rate-sensitive
        if funds is not None:
            score += _clip((4.0 - funds) / 4.0, -0.3, 0.3)
        if rec_prob is not None:
            score += _clip(rec_prob - 0.3, -0.2, 0.4)
    elif sector == "Energy":
        # Inflation hedge
        if cpi is not None:
            score += _clip((cpi - 2.5) / 3.0, -0.3, 0.4)
        if gdp is not None:
            score += _clip((gdp - 1.5) / 3.0, -0.2, 0.3)
    elif sector == "Materials":
        if gdp is not None:
            score += _clip((gdp - 2.0) / 3.0, -0.3, 0.4)
        if cpi is not None:
            score += _clip((cpi - 2.5) / 3.0, -0.2, 0.2)
    elif sector == "Information Technology":
        # Long-duration → hurt by high rates
        if funds is not None:
            score += _clip((4.0 - funds) / 4.0, -0.4, 0.3)
        if gdp is not None:
            score += _clip((gdp - 1.5) / 3.0, -0.1, 0.3)
    elif sector == "Communication Services":
        if funds is not None:
            score += _clip((4.0 - funds) / 4.0, -0.3, 0.2)
    elif sector == "Consumer Discretionary":
        if rec_prob is not None:
            score += _clip(0.3 - rec_prob, -0.4, 0.4)
        if unemp := (snap.get("unemployment") or {}).get("value"):
            score += _clip((4.5 - unemp) / 2.0, -0.3, 0.3)
    elif sector == "Consumer Staples":
        if rec_prob is not None:
            score += _clip(rec_prob - 0.2, -0.2, 0.4)
    elif sector == "Health Care":
        if rec_prob is not None:
            score += _clip(rec_prob - 0.2, -0.1, 0.3)
    elif sector == "Industrials":
        if gdp is not None:
            score += _clip((gdp - 2.0) / 3.0, -0.3, 0.4)
        if curve is not None:
            score += _clip((curve - 0.5) / 1.5, -0.2, 0.2)

    return _clip(score, -1.0, 1.0)


def _compute_cycle_fit(sector: str, cycle: str) -> float:
    """Score how well a sector fits the current cycle position ∈ [-1, +1]."""
    # Standard sell-side cycle playbook.
    # +1 = strong overweight bias; -1 = strong underweight bias.
    table: dict[str, dict[str, float]] = {
        "early_expansion": {
            "Information Technology": 0.6, "Consumer Discretionary": 0.6,
            "Industrials": 0.4, "Financials": 0.5, "Real Estate": 0.4,
            "Materials": 0.2, "Energy": 0.0, "Communication Services": 0.3,
            "Health Care": -0.2, "Consumer Staples": -0.4, "Utilities": -0.4,
        },
        "mid_expansion": {
            "Information Technology": 0.4, "Industrials": 0.4,
            "Consumer Discretionary": 0.3, "Communication Services": 0.3,
            "Financials": 0.2, "Materials": 0.2, "Energy": 0.0,
            "Real Estate": 0.0, "Health Care": 0.0, "Consumer Staples": -0.1,
            "Utilities": -0.2,
        },
        "late_expansion": {
            "Energy": 0.6, "Materials": 0.5, "Industrials": 0.3,
            "Financials": 0.2, "Health Care": 0.1, "Consumer Staples": 0.0,
            "Utilities": 0.0, "Real Estate": -0.2,
            "Information Technology": -0.3, "Consumer Discretionary": -0.3,
            "Communication Services": -0.2,
        },
        "recession": {
            "Consumer Staples": 0.6, "Health Care": 0.6, "Utilities": 0.5,
            "Communication Services": 0.1, "Information Technology": 0.0,
            "Energy": -0.2, "Materials": -0.4, "Financials": -0.4,
            "Industrials": -0.4, "Consumer Discretionary": -0.6,
            "Real Estate": -0.5,
        },
        "recovery": {
            "Consumer Discretionary": 0.6, "Financials": 0.5,
            "Industrials": 0.5, "Materials": 0.4, "Real Estate": 0.4,
            "Information Technology": 0.4, "Energy": 0.2,
            "Communication Services": 0.2, "Health Care": -0.1,
            "Consumer Staples": -0.3, "Utilities": -0.3,
        },
    }
    return _clip(table.get(cycle, {}).get(sector, 0.0), -1.0, 1.0)


def _compute_industry_aggregate(
    sector: str,
    industry_rows: list[dict[str, Any]],
) -> tuple[float, dict[str, Any]]:
    """Average demand_growth_3y / regulatory_pressure / confidence across
    industries that roll up to `sector`. Returns (score, breakdown).

    Score components (each clamped, then averaged):
    - growth_term:   (demand_growth_3y - 0.035) * 5
    - reg_term:      maps low=+0.15, medium=0, high=-0.2, severe=-0.4
    - confidence_weight: linearly scales toward 0 when low.
    """
    matched = [
        r for r in industry_rows
        if _INDUSTRY_TO_SECTOR.get(r.get("industry") or "") == sector
        and r.get("demand_growth_3y") is not None
    ]
    if not matched:
        return 0.0, {"matched_count": 0, "industries": []}

    reg_pts = {"low": 0.15, "medium": 0.0, "high": -0.2, "severe": -0.4}
    breakdown: list[dict[str, Any]] = []
    weighted_sum = 0.0
    weight_total = 0.0
    for r in matched:
        dg3y = float(r["demand_growth_3y"])
        conf = float(r.get("confidence_score") or 0.5)
        reg = reg_pts.get((r.get("regulatory_pressure") or "medium").lower(), 0.0)
        growth_term = _clip((dg3y - 0.035) * 5.0, -0.6, 0.6)
        score = _clip(growth_term + reg, -1.0, 1.0)
        weight = max(0.1, conf)
        weighted_sum += score * weight
        weight_total += weight
        breakdown.append({
            "industry": r["industry"],
            "demand_growth_3y": dg3y,
            "regulatory_pressure": r.get("regulatory_pressure"),
            "confidence_score": conf,
            "industry_score": round(score, 3),
        })

    score = weighted_sum / weight_total if weight_total else 0.0
    return _clip(score, -1.0, 1.0), {
        "matched_count": len(matched),
        "industries": breakdown,
    }


def _blend_composite(macro_fit: float, cycle_fit: float, industry_agg: float) -> float:
    """Weighted blend → composite_score ∈ [-1, +1].

    Weights: macro 0.30, cycle 0.30, industry 0.40. Industry gets the
    largest slice because Phase 2 is the one piece of evidence that's
    company-grounded; macro + cycle are regime-only.
    """
    return _clip(0.30 * macro_fit + 0.30 * cycle_fit + 0.40 * industry_agg, -1.0, 1.0)


def _recommendation_from_score(score: float) -> str:
    if score >= 0.30:
        return "overweight"
    if score <= -0.30:
        return "underweight"
    return "neutral"


# ---------------------------------------------------------------------------
# Industry rollup loader
# ---------------------------------------------------------------------------

def _load_latest_industry_rows(conn) -> list[dict[str, Any]]:
    """Latest `industry_outlook` row per industry."""
    try:
        with conn.begin_nested():
            rows = conn.execute(text("""
                SELECT io.industry, io.demand_growth_3y, io.regulatory_pressure,
                       io.confidence_score, io.cycle_position, io.as_of_date
                FROM industry_outlook io
                JOIN (
                  SELECT industry, MAX(as_of_date) AS max_dt
                  FROM industry_outlook
                  GROUP BY industry
                ) latest ON latest.industry = io.industry AND latest.max_dt = io.as_of_date
            """)).fetchall()
    except Exception as e:
        log.debug("sector_strategy industry rows failed: %s", e)
        return []
    return [
        {
            "industry": r[0],
            "demand_growth_3y": float(r[1]) if r[1] is not None else None,
            "regulatory_pressure": r[2],
            "confidence_score": float(r[3]) if r[3] is not None else None,
            "cycle_position": r[4],
            "as_of_date": r[5],
        }
        for r in rows
    ]


# ---------------------------------------------------------------------------
# Haiku narrative call
# ---------------------------------------------------------------------------

_SYSTEM_PROMPT = """You are a senior sector strategist.

Given:
  - A GICS sector name
  - Latest deterministic scores (macro_fit, cycle_fit, industry_aggregate, composite, recommendation)
  - The macro snapshot (real GDP YoY, CPI YoY, fed funds, 10Y/3M curve, recession prob, CLI)
  - The current cycle classification
  - The industry rollup (which industries contributed and their demand_growth_3y)

Produce TWO short narratives via the `submit_sector_narrative` tool:

  market_implied_view: 1-2 sentences describing what consensus / the
    market is currently paying for in this sector ("Street is paying ~22x
    forward P/E for capex-cycle continuation"). Reference specific
    multiples or implied earnings expectations when possible.

  priced_in_summary: 2-3 sentences answering: given the score and macro
    regime, where is consensus most likely wrong? Be specific
    ("Consensus underweights regulatory risk in Health Care given the
    IRA cohort 2 timeline + FDA staffing tailwinds"). Avoid filler.

Be calibrated, terse, and defensible. Don't invent numbers — if the
input doesn't supply something, generalize. Output via tool_use only.
"""


_TOOL_SCHEMA = {
    "name": "submit_sector_narrative",
    "description": "Submit the synthesized sector strategy narrative.",
    "input_schema": {
        "type": "object",
        "properties": {
            "market_implied_view": {"type": "string", "minLength": 30, "maxLength": 600},
            "priced_in_summary": {"type": "string", "minLength": 30, "maxLength": 1000},
            "confidence": {"type": "number", "minimum": 0.0, "maximum": 1.0},
        },
        "required": ["market_implied_view", "priced_in_summary", "confidence"],
    },
}


def _build_user_message(
    sector: str,
    scores: dict[str, Any],
    snap: dict[str, Any],
    cycle: str,
    industry_breakdown: dict[str, Any],
) -> str:
    payload = {
        "sector": sector,
        "scores": scores,
        "macro_snapshot": snap,
        "cycle_classification": cycle,
        "industry_breakdown": industry_breakdown,
    }
    return (
        f"Synthesize sector strategy narrative for: {sector}\n\n"
        f"Inputs (JSON):\n{json.dumps(payload, default=str)}"
    )


def synthesize_sector_narrative(
    sector: str,
    scores: dict[str, Any],
    snap: dict[str, Any],
    cycle: str,
    industry_breakdown: dict[str, Any],
    *,
    model: str | None = None,
    client: Any | None = None,
) -> dict[str, Any]:
    """Make one Haiku call. Validate. Return narrative + cost telemetry.

    Returns:
        On success: {"ok": True, "narrative": {...}, "haiku_cost_usd", "raw_usage"}
        On failure: {"ok": False, "reason": str, "haiku_cost_usd", "raw_usage"}
    """
    use_model = model or SECTOR_STRATEGY_HAIKU_MODEL

    if client is None:
        try:
            import anthropic
        except Exception as e:
            return {"ok": False, "reason": f"anthropic_sdk_missing:{e}",
                    "haiku_cost_usd": 0.0, "raw_usage": {}}
        api_key = os.getenv("ANTHROPIC_API_KEY", "").strip()
        if not api_key:
            return {"ok": False, "reason": "anthropic_api_key_missing",
                    "haiku_cost_usd": 0.0, "raw_usage": {}}
        try:
            client = anthropic.Anthropic(api_key=api_key, timeout=60.0)
        except Exception as e:
            return {"ok": False, "reason": f"anthropic_client_init:{e}",
                    "haiku_cost_usd": 0.0, "raw_usage": {}}

    user_msg = _build_user_message(sector, scores, snap, cycle, industry_breakdown)

    if SECTOR_STRATEGY_HAIKU_CACHE_ENABLED:
        system_arg: Any = [
            {"type": "text", "text": _SYSTEM_PROMPT, "cache_control": {"type": "ephemeral"}}
        ]
        tool_arg = dict(_TOOL_SCHEMA)
        tool_arg["cache_control"] = {"type": "ephemeral"}
        tools_arg = [tool_arg]
    else:
        system_arg = _SYSTEM_PROMPT
        tools_arg = [_TOOL_SCHEMA]

    try:
        response = client.messages.create(
            model=use_model,
            max_tokens=600,
            system=system_arg,
            tools=tools_arg,
            tool_choice={"type": "tool", "name": "submit_sector_narrative"},
            messages=[{"role": "user", "content": user_msg}],
        )
    except Exception as e:
        log.warning("sector_strategy api error %s: %s", sector, e)
        return {"ok": False, "reason": f"api_error:{e}",
                "haiku_cost_usd": 0.0, "raw_usage": {}}

    raw: dict[str, Any] = {}
    for block in getattr(response, "content", []) or []:
        if getattr(block, "type", "") == "tool_use":
            raw = dict(getattr(block, "input", {}) or {})
            break

    usage_obj = getattr(response, "usage", None)
    in_t = int(getattr(usage_obj, "input_tokens", 0) or 0)
    out_t = int(getattr(usage_obj, "output_tokens", 0) or 0)
    cr_t = int(getattr(usage_obj, "cache_read_input_tokens", 0) or 0)
    cc_t = int(getattr(usage_obj, "cache_creation_input_tokens", 0) or 0)
    cost_usd = (
        in_t * _PRICE_INPUT + out_t * _PRICE_OUTPUT
        + cr_t * _PRICE_CACHE_READ + cc_t * _PRICE_CACHE_CREATE
    ) / 1_000_000.0
    raw_usage = {
        "input_tokens": in_t, "output_tokens": out_t,
        "cache_read_input_tokens": cr_t, "cache_creation_input_tokens": cc_t,
    }

    miv = (raw.get("market_implied_view") or "").strip()
    pis = (raw.get("priced_in_summary") or "").strip()
    try:
        conf = float(raw.get("confidence"))
    except (TypeError, ValueError):
        conf = None

    if not miv or not pis or conf is None or not (0.0 <= conf <= 1.0):
        return {"ok": False, "reason": "schema_invalid",
                "haiku_cost_usd": cost_usd, "haiku_input_tokens": in_t,
                "haiku_output_tokens": out_t, "raw_usage": raw_usage}

    return {
        "ok": True,
        "narrative": {
            "market_implied_view": miv,
            "priced_in_summary": pis,
            "confidence": conf,
        },
        "haiku_cost_usd": cost_usd,
        "haiku_input_tokens": in_t,
        "haiku_output_tokens": out_t,
        "raw_usage": raw_usage,
    }


# ---------------------------------------------------------------------------
# Persistence
# ---------------------------------------------------------------------------

def _persist_sector_strategy_row(
    *,
    as_of_date: str,
    sector: str,
    composite: float,
    macro_fit: float,
    cycle_fit: float,
    industry_agg: float,
    recommendation: str,
    narrative: dict[str, Any] | None,
    confidence: float | None,
    inputs: dict[str, Any],
    haiku_cost_usd: float,
    haiku_input_tokens: int,
    haiku_output_tokens: int,
    conn,
) -> bool:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    miv = (narrative or {}).get("market_implied_view")
    pis = (narrative or {}).get("priced_in_summary")
    params = {
        "as_of": as_of_date, "sector": sector,
        "comp": float(composite), "mf": float(macro_fit),
        "cf": float(cycle_fit), "ia": float(industry_agg),
        "rec": recommendation, "miv": miv, "pis": pis,
        "conf": float(confidence) if confidence is not None else None,
        "inputs": json.dumps(inputs or {}, default=str),
        "cost": float(haiku_cost_usd),
        "in_t": int(haiku_input_tokens),
        "out_t": int(haiku_output_tokens),
    }
    try:
        if is_sqlite:
            conn.execute(text("""
                INSERT INTO sector_strategy
                  (as_of_date, sector, composite_score, macro_fit_score,
                   cycle_fit_score, industry_aggregate_score, recommendation,
                   market_implied_view, priced_in_summary, confidence, inputs_json,
                   haiku_cost_usd, haiku_input_tokens, haiku_output_tokens)
                VALUES (:as_of, :sector, :comp, :mf, :cf, :ia, :rec,
                        :miv, :pis, :conf, :inputs, :cost, :in_t, :out_t)
                ON CONFLICT(as_of_date, sector) DO UPDATE SET
                  composite_score          = excluded.composite_score,
                  macro_fit_score          = excluded.macro_fit_score,
                  cycle_fit_score          = excluded.cycle_fit_score,
                  industry_aggregate_score = excluded.industry_aggregate_score,
                  recommendation           = excluded.recommendation,
                  market_implied_view      = excluded.market_implied_view,
                  priced_in_summary        = excluded.priced_in_summary,
                  confidence               = excluded.confidence,
                  inputs_json              = excluded.inputs_json,
                  haiku_cost_usd           = excluded.haiku_cost_usd,
                  haiku_input_tokens       = excluded.haiku_input_tokens,
                  haiku_output_tokens      = excluded.haiku_output_tokens,
                  ingested_at              = CURRENT_TIMESTAMP
            """), params)
        else:
            conn.execute(text("""
                INSERT INTO sector_strategy
                  (as_of_date, sector, composite_score, macro_fit_score,
                   cycle_fit_score, industry_aggregate_score, recommendation,
                   market_implied_view, priced_in_summary, confidence, inputs_json,
                   haiku_cost_usd, haiku_input_tokens, haiku_output_tokens)
                VALUES (:as_of, :sector, :comp, :mf, :cf, :ia, :rec,
                        :miv, :pis, :conf, CAST(:inputs AS jsonb),
                        :cost, :in_t, :out_t)
                ON CONFLICT (as_of_date, sector) DO UPDATE SET
                  composite_score          = EXCLUDED.composite_score,
                  macro_fit_score          = EXCLUDED.macro_fit_score,
                  cycle_fit_score          = EXCLUDED.cycle_fit_score,
                  industry_aggregate_score = EXCLUDED.industry_aggregate_score,
                  recommendation           = EXCLUDED.recommendation,
                  market_implied_view      = EXCLUDED.market_implied_view,
                  priced_in_summary        = EXCLUDED.priced_in_summary,
                  confidence               = EXCLUDED.confidence,
                  inputs_json              = EXCLUDED.inputs_json,
                  haiku_cost_usd           = EXCLUDED.haiku_cost_usd,
                  haiku_input_tokens       = EXCLUDED.haiku_input_tokens,
                  haiku_output_tokens      = EXCLUDED.haiku_output_tokens,
                  ingested_at              = now()
            """), params)
        try:
            conn.commit()
        except Exception:
            pass
        return True
    except Exception as e:
        log.warning("sector_strategy persist %s/%s failed: %s", sector, as_of_date, e)
        return False


# ---------------------------------------------------------------------------
# Orchestrator
# ---------------------------------------------------------------------------

def refresh_sector_strategy(
    *,
    force_sectors: list[str] | None = None,
    skip_haiku: bool = False,
    client: Any | None = None,
    model: str | None = None,
) -> dict[str, Any]:
    """Compute deterministic scores for each GICS sector + (optionally)
    Haiku-synthesize the narrative. Persist via idempotent upsert.

    `skip_haiku=True` writes rows with NULL narratives — useful for the
    pit_backtest read path, which only needs the deterministic scores.

    Returns: {"ok": bool, "skipped"?: bool, "rows_written": int,
              "sectors_attempted": int, "sectors_succeeded": int,
              "total_cost_usd": float, "errors": [...]}
    """
    if not SECTOR_STRATEGY_ENABLED:
        return {
            "ok": True, "skipped": True, "reason": "feature_disabled",
            "rows_written": 0, "sectors_attempted": 0, "sectors_succeeded": 0,
            "total_cost_usd": 0.0, "errors": [],
        }

    from ..db import get_engine
    eng = get_engine()
    sectors = list(force_sectors) if force_sectors is not None else list(GICS_SECTORS)
    today = _today_iso()
    rows_written = 0
    errors: list[str] = []
    cumulative_cost = 0.0
    succeeded = 0

    with eng.connect() as conn:
        snap = _load_macro_snapshot(conn)
        cycle = _classify_cycle(snap)
        industry_rows = _load_latest_industry_rows(conn)

        for sector in sectors:
            if cumulative_cost >= SECTOR_STRATEGY_QUARTERLY_BUDGET_USD:
                msg = (
                    f"budget_exceeded:{cumulative_cost:.2f}>="
                    f"{SECTOR_STRATEGY_QUARTERLY_BUDGET_USD:.2f}; halting before {sector}"
                )
                log.warning("sector_strategy %s", msg)
                errors.append(msg)
                break

            try:
                macro_fit = _compute_macro_fit(sector, snap)
                cycle_fit = _compute_cycle_fit(sector, cycle)
                industry_agg, industry_breakdown = _compute_industry_aggregate(
                    sector, industry_rows
                )
                composite = _blend_composite(macro_fit, cycle_fit, industry_agg)
                recommendation = _recommendation_from_score(composite)

                scores = {
                    "macro_fit_score": round(macro_fit, 4),
                    "cycle_fit_score": round(cycle_fit, 4),
                    "industry_aggregate_score": round(industry_agg, 4),
                    "composite_score": round(composite, 4),
                    "recommendation": recommendation,
                }

                narrative = None
                cost_inc = 0.0
                in_t = 0
                out_t = 0
                if not skip_haiku:
                    syn = synthesize_sector_narrative(
                        sector, scores, snap, cycle, industry_breakdown,
                        model=model, client=client,
                    )
                    cost_inc = float(syn.get("haiku_cost_usd") or 0.0)
                    in_t = int(syn.get("haiku_input_tokens") or 0)
                    out_t = int(syn.get("haiku_output_tokens") or 0)
                    if syn.get("ok"):
                        narrative = syn["narrative"]
                    else:
                        errors.append(f"{sector}:narrative:{syn.get('reason')}")
                cumulative_cost += cost_inc

                inputs = {
                    "macro_snapshot_indicators": list(snap.keys()),
                    "cycle": cycle,
                    "industry_breakdown": industry_breakdown,
                    "scores": scores,
                }

                ok = _persist_sector_strategy_row(
                    as_of_date=today, sector=sector,
                    composite=composite, macro_fit=macro_fit,
                    cycle_fit=cycle_fit, industry_agg=industry_agg,
                    recommendation=recommendation,
                    narrative=narrative,
                    confidence=(narrative or {}).get("confidence"),
                    inputs=inputs,
                    haiku_cost_usd=cost_inc,
                    haiku_input_tokens=in_t,
                    haiku_output_tokens=out_t,
                    conn=conn,
                )
                if ok:
                    rows_written += 1
                    succeeded += 1
                else:
                    errors.append(f"{sector}:persist_failed")

            except Exception as e:
                log.warning("sector_strategy %s failed: %s", sector, e)
                errors.append(f"{sector}:{e}")

    return {
        "ok": True,
        "rows_written": rows_written,
        "sectors_attempted": len(sectors),
        "sectors_succeeded": succeeded,
        "total_cost_usd": cumulative_cost,
        "errors": errors,
    }


# ---------------------------------------------------------------------------
# Read helper for downstream consumers (pit_backtest, LA briefing)
# ---------------------------------------------------------------------------

def get_latest_sector_strategy(sector: str, *, conn=None) -> dict[str, Any] | None:
    """Return the latest sector_strategy row for a sector, or None.

    Used by the pit_backtest implied-view lookup and Phase 6 LA briefing.
    """
    if conn is None:
        from ..db import get_engine
        eng = get_engine()
        with eng.connect() as c:
            return _get_latest_with_conn(c, sector)
    return _get_latest_with_conn(conn, sector)


def _get_latest_with_conn(conn, sector: str) -> dict[str, Any] | None:
    try:
        row = conn.execute(text("""
            SELECT as_of_date, composite_score, macro_fit_score, cycle_fit_score,
                   industry_aggregate_score, recommendation,
                   market_implied_view, priced_in_summary, confidence
            FROM sector_strategy
            WHERE sector = :s
            ORDER BY as_of_date DESC
            LIMIT 1
        """), {"s": sector}).fetchone()
    except Exception:
        return None
    if not row:
        return None
    return {
        "as_of_date": row[0],
        "sector": sector,
        "composite_score": float(row[1]) if row[1] is not None else None,
        "macro_fit_score": float(row[2]) if row[2] is not None else None,
        "cycle_fit_score": float(row[3]) if row[3] is not None else None,
        "industry_aggregate_score": float(row[4]) if row[4] is not None else None,
        "recommendation": row[5],
        "market_implied_view": row[6],
        "priced_in_summary": row[7],
        "confidence": float(row[8]) if row[8] is not None else None,
    }


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _clip(v: float, lo: float, hi: float) -> float:
    if math.isnan(v) or math.isinf(v):
        return 0.0
    return max(lo, min(hi, float(v)))


def _today_iso() -> str:
    return datetime.now(tz=timezone.utc).date().isoformat()

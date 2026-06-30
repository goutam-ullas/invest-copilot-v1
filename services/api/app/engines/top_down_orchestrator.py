"""top_down_orchestrator — agentic regime → sector → names market read (Part B2).

2026-06-29 — Holistic-agentic build. Dawo had rich macro substrate (regime,
regime_outcomes, macro_view, sector scorecards) but NO orchestration tying it to
names — the LA never chained the top-down tools. This is that missing chain: a
``call_claude_agentic`` loop that runs

    market regime  →  get_regime_sector_opportunities  →  get_sector_valuation_regime
    →  screen_names_in_sector  →  submit_topdown_scorecard  →  finalize_market_read

and persists ONE region-level "market read" to ``market_reads``. The
deterministic tools compute the favored/avoided sectors + valuation + shortlist;
the LLM reasons over them and authors the thesis + variant + bear case.

TAXONOMY: regime_outcomes emits Taxonomy-A GICS names ('Information Technology');
the NL screener + sector_research use Taxonomy-B ('Technology'). We normalize
A→B via sector_research._normalize_sector before screening. recession_prob from
get_latest_regime is a 0-100 PERCENT nowcast (0.44 == 0.44%) — displayed as-is,
never compared to fractional base rates.

Everything returns ``{"ok": ...}`` / ``dict`` and never raises. Flag-gated by
``TOP_DOWN_AGENT_ENABLED`` (default off).
"""

from __future__ import annotations

import json
import logging
import os
import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text

from ..db import get_engine
from ..core.config import settings

log = logging.getLogger(__name__)

TOP_DOWN_AGENT_ENABLED = os.getenv("TOP_DOWN_AGENT_ENABLED", "0").lower() in ("1", "true", "yes", "on")
TOP_DOWN_MODEL = os.getenv("TOP_DOWN_MODEL", "") or None
TOP_DOWN_MAX_ITERATIONS = int(os.getenv("TOP_DOWN_MAX_ITERATIONS", "10"))


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _norm_sector(name: str) -> str:
    try:
        from .sector_research import _normalize_sector
        return _normalize_sector(name)
    except Exception:
        return name


# ── Tool handlers ──────────────────────────────────────────────────────


def _h_get_regime_sector_opportunities(params: dict) -> dict:
    """Regime → favored / avoided sectors. Ranks sector forward-return cells from
    regime_outcomes (12m horizon) and cross-references the macro_view house tilts.
    Sector names normalized to Taxonomy B."""
    region = (params or {}).get("region", "us")
    try:
        from .macro_regime import get_latest_regime
        reg = get_latest_regime() or {}
    except Exception:
        reg = {}
    regime = reg.get("regime")
    if not regime:
        return {"ok": True, "regime": None, "favored": [], "avoided": [], "reason": "no_regime"}

    favored: list[dict] = []
    avoided: list[dict] = []
    try:
        from .macro_regime_outcomes import get_regime_outcomes
        rows = get_regime_outcomes(regime, dimension="sector", region=region) or []
        cells = [r for r in rows if r.get("horizon_months") == 12 and r.get("fwd_return_mean") is not None]
        cells.sort(key=lambda r: r["fwd_return_mean"], reverse=True)

        def _pack(r: dict) -> dict:
            return {
                "sector": _norm_sector(r.get("bucket") or ""),
                "fwd_return_mean": round(r["fwd_return_mean"], 4),
                "fwd_vol": round(r["fwd_vol"], 4) if r.get("fwd_vol") is not None else None,
                "sample_n": r.get("sample_n"),
            }
        favored = [_pack(r) for r in cells[:4]]
        avoided = [_pack(r) for r in cells[-3:][::-1]]
    except Exception as e:
        log.debug("top_down: regime_outcomes failed: %s", e)

    house = {}
    try:
        from .macro_view import get_macro_view
        mv = get_macro_view(region=region) or {}
        fe = mv.get("favored_exposures") or {}
        house = {"lean_into": fe.get("lean_into") or [], "avoid": fe.get("avoid") or [],
                 "variant_view": mv.get("variant_view"), "headline": mv.get("headline")}
    except Exception as e:
        log.debug("top_down: macro_view failed: %s", e)

    return {
        "ok": True,
        "regime": regime,
        "recession_prob_pct": reg.get("recession_prob"),  # 0-100 nowcast, display only
        "rate_trend": reg.get("rate_trend"),
        "active_signals": reg.get("active_signals") or [],
        "favored": favored,
        "avoided": avoided,
        "house_view": house,
    }


def _h_get_sector_valuation_regime(params: dict) -> dict:
    """For one (Taxonomy-B) sector: regime-conditional expected return/vol +
    current valuation label from the sector scorecard."""
    sector = (params or {}).get("sector", "")
    region = (params or {}).get("region", "us")
    if not sector:
        return {"ok": False, "error": "sector required"}
    out: dict[str, Any] = {"ok": True, "sector": sector}
    # regime-conditional outcome
    try:
        from .macro_regime import get_latest_regime
        from .macro_regime_outcomes import get_regime_outcomes
        regime = (get_latest_regime() or {}).get("regime")
        if regime:
            rows = get_regime_outcomes(regime, dimension="sector", region=region) or []
            for r in rows:
                if r.get("horizon_months") == 12 and _norm_sector(r.get("bucket") or "") == sector:
                    out["regime"] = regime
                    out["fwd_return_mean"] = round(r["fwd_return_mean"], 4) if r.get("fwd_return_mean") is not None else None
                    out["fwd_vol"] = round(r["fwd_vol"], 4) if r.get("fwd_vol") is not None else None
                    out["sample_n"] = r.get("sample_n")
                    break
    except Exception as e:
        log.debug("top_down: sector outcome failed: %s", e)
    # current valuation label
    try:
        from .sector_research import get_sector_detail
        det = get_sector_detail(sector) or {}
        srow = det.get("sector") or {}
        vals = srow.get("valuations") or {}
        out["valuation_label"] = vals.get("valuation_label")
        out["median_pe"] = vals.get("median_pe")
        out["recommendation"] = srow.get("recommendation")
        out["composite_score"] = srow.get("composite_score")
    except Exception as e:
        log.debug("top_down: sector_detail failed: %s", e)
    return out


# The NL screener's keyword parser scans an ordered map and breaks on the FIRST
# hit: it checks 'consumer' (→ Consumer Cyclical) BEFORE 'defensive'/'staples'
# (→ Consumer Defensive), so a query containing the literal "Consumer Defensive"
# resolves to Consumer Cyclical. Override the colliding sector with a keyword that
# resolves unambiguously (doesn't contain 'consumer'). All other Taxonomy-B names
# round-trip correctly, so they fall through to the name itself.
_SECTOR_SCREEN_KEYWORD: dict[str, str] = {
    "Consumer Defensive": "staples",
}


def _h_screen_names_in_sector(params: dict) -> dict:
    """Shortlist names in a (Taxonomy-B) sector via the NL screener (sector
    keyword injected). Returns top names by composite factor score."""
    sector = (params or {}).get("sector", "")
    if not sector:
        return {"ok": False, "error": "sector required"}
    limit = int((params or {}).get("limit", 8))
    try:
        from .nl_screener import run_nl_screen
        # Inject the sector as a keyword; the rule parser maps it to a sector= filter.
        kw = _SECTOR_SCREEN_KEYWORD.get(sector, sector)
        q = f"quality {kw} stocks with momentum"
        res = run_nl_screen(q, max_results=limit)
        if not res.get("ok"):
            return {"ok": True, "sector": sector, "names": [], "reason": res.get("error")}
        names = [
            {"symbol": r.get("symbol"), "sector": r.get("sector"),
             "score_quality": r.get("score_quality"), "score_momentum": r.get("score_momentum"),
             "pe_fwd": r.get("pe_fwd")}
            for r in (res.get("results") or [])[:limit]
        ]
        return {"ok": True, "sector": sector, "names": names, "total_matches": res.get("total_matches")}
    except Exception as e:
        log.warning("top_down: screen_names_in_sector(%s) failed: %s", sector, e)
        return {"ok": False, "error": str(e)}


def _h_get_regime_scenarios(params: dict) -> dict:
    """Regime-conditional expected return + downside proxy for a sector (or the
    market). Shared with the Deploy Verification agent (B3) as a macro-downside
    input. Uses regime_outcomes mean − 1 vol as a rough p~16 downside band."""
    sector = (params or {}).get("sector")
    region = (params or {}).get("region", "us")
    try:
        from .macro_regime import get_latest_regime
        from .macro_regime_outcomes import get_regime_outcomes
        reg = get_latest_regime() or {}
        regime = reg.get("regime")
        if not regime:
            return {"ok": True, "regime": None, "reason": "no_regime"}
        rows = get_regime_outcomes(regime, dimension="sector", region=region) or []
        cells = [r for r in rows if r.get("horizon_months") == 12 and r.get("fwd_return_mean") is not None]
        if sector:
            cells = [r for r in cells if _norm_sector(r.get("bucket") or "") == sector]
        if not cells:
            return {"ok": True, "regime": regime, "scenarios": None, "reason": "no_cells"}
        mean = sum(r["fwd_return_mean"] for r in cells) / len(cells)
        vols = [r["fwd_vol"] for r in cells if r.get("fwd_vol") is not None]
        vol = (sum(vols) / len(vols)) if vols else None
        return {
            "ok": True,
            "regime": regime,
            "sector": sector,
            "expected_return_12m": round(mean, 4),
            "downside_1sigma": round(mean - vol, 4) if vol is not None else None,
            "upside_1sigma": round(mean + vol, 4) if vol is not None else None,
            "interpretation": (
                f"In a {regime} regime, {sector or 'the market'} has historically "
                f"returned ~{mean*100:.0f}% over 12m"
                + (f" (±{vol*100:.0f}% 1σ)." if vol is not None else ".")
            ),
        }
    except Exception as e:
        log.warning("top_down: get_regime_scenarios failed: %s", e)
        return {"ok": False, "error": str(e)}


def _h_submit_topdown_scorecard(params: dict) -> dict:
    """Count dimension votes → suggested market stance. dims: regime_clarity,
    valuation, breadth, rotation (POSITIVE=constructive)."""
    scores = (params or {}).get("scores") or {}
    pos = sum(1 for v in scores.values() if str(v).upper() == "POSITIVE")
    neg = sum(1 for v in scores.values() if str(v).upper() == "NEGATIVE")
    neu = sum(1 for v in scores.values() if str(v).upper() == "NEUTRAL")
    if pos >= 3:
        stance = "constructive"
    elif neg >= 3:
        stance = "defensive"
    else:
        stance = "balanced"
    return {
        "ok": True,
        "votes": {"POSITIVE": pos, "NEUTRAL": neu, "NEGATIVE": neg},
        "suggested_stance": stance,
        "guidance": f"{pos} constructive / {neu} neutral / {neg} defensive → {stance}. "
                    "Reflect this stance in finalize_market_read.",
    }


def _h_finalize_market_read(params: dict) -> dict:
    """TERMINAL. Validate + echo the market read for persistence."""
    p = params or {}
    errors = []
    if not str(p.get("thesis", "")).strip():
        errors.append("thesis is required")
    if not isinstance(p.get("favored_sectors"), list) or not p.get("favored_sectors"):
        errors.append("favored_sectors[] is required")
    if errors:
        return {"ok": False, "reconciliation_ok": False, "errors": errors,
                "instruction": "Fix the fields and call finalize_market_read again.", "last_attempt": p}
    # `regime` must be a SHORT label for the UI chip. The LLM sometimes dumps
    # prose here (the analysis belongs in `thesis`). For US, prefer the canonical
    # short regime label from the live regime read (macro_regime is US-only —
    # get_latest_regime is NOT region-scoped, so do NOT apply it to other
    # regions or it would clobber a regional regime with the US one). Always
    # apply the prose-truncation safety net regardless of region.
    region = (p.get("region") or "us").lower()
    regime_label = (p.get("regime") or "").strip()
    if region == "us":
        try:
            from .macro_regime import get_latest_regime
            live = (get_latest_regime() or {}).get("regime")
            if live:
                regime_label = live
        except Exception:
            pass
    if len(regime_label) > 48:
        regime_label = regime_label.split(".")[0].split(" — ")[0].strip()[:48]
    return {
        "ok": True,
        "reconciliation_ok": True,
        "verdict": {
            "regime": regime_label,
            "regime_confidence": p.get("regime_confidence"),
            "thesis": str(p.get("thesis")).strip(),
            "variant_vs_consensus": p.get("variant_vs_consensus"),
            "market_bear_case": p.get("market_bear_case"),
            "favored_sectors": p.get("favored_sectors") or [],
            "avoided_sectors": p.get("avoided_sectors") or [],
            "name_shortlist": p.get("name_shortlist") or [],
        },
    }


_TOOL_HANDLERS = {
    "get_regime_sector_opportunities": _h_get_regime_sector_opportunities,
    "get_sector_valuation_regime": _h_get_sector_valuation_regime,
    "screen_names_in_sector": _h_screen_names_in_sector,
    "get_regime_scenarios": _h_get_regime_scenarios,
    "submit_topdown_scorecard": _h_submit_topdown_scorecard,
    "finalize_market_read": _h_finalize_market_read,
}


def run_top_down_tool(tool_name: str, params: dict) -> dict:
    """Dispatch a top-down tool by name. Never raises."""
    try:
        h = _TOOL_HANDLERS.get(tool_name)
        if h is None:
            return {"ok": False, "error": f"unknown tool: {tool_name}"}
        return h(params or {})
    except Exception as e:
        log.warning("run_top_down_tool(%s) failed: %s", tool_name, e)
        return {"ok": False, "error": str(e)}


def get_top_down_tool_definitions() -> list[dict]:
    return [
        {"name": "get_regime_sector_opportunities",
         "description": "Read the current market regime and rank sectors by regime-conditional 12m forward return; cross-reference the house view. Call FIRST.",
         "input_schema": {"type": "object", "properties": {"region": {"type": "string"}}}},
        {"name": "get_sector_valuation_regime",
         "description": "For one sector: regime-conditional expected return/vol + current valuation label + recommendation.",
         "input_schema": {"type": "object", "properties": {"sector": {"type": "string"}, "region": {"type": "string"}}, "required": ["sector"]}},
        {"name": "screen_names_in_sector",
         "description": "Shortlist the top quality/momentum names in a sector (factor screen).",
         "input_schema": {"type": "object", "properties": {"sector": {"type": "string"}, "limit": {"type": "integer"}}, "required": ["sector"]}},
        {"name": "get_regime_scenarios",
         "description": "Regime-conditional expected return + 1σ downside/upside band for a sector or the market.",
         "input_schema": {"type": "object", "properties": {"sector": {"type": "string"}, "region": {"type": "string"}}}},
        {"name": "submit_topdown_scorecard",
         "description": "Score 4 dimensions (regime_clarity/valuation/breadth/rotation; POSITIVE=constructive) → suggested stance. REQUIRED before finalize.",
         "input_schema": {"type": "object", "properties": {"scores": {"type": "object", "properties": {
             d: {"type": "string", "enum": ["POSITIVE", "NEUTRAL", "NEGATIVE"]}
             for d in ("regime_clarity", "valuation", "breadth", "rotation")}}}, "required": ["scores"]}},
        {"name": "finalize_market_read",
         "description": "TERMINAL. Emit the market read: regime, favored/avoided sectors, name shortlist, thesis, variant vs consensus, bear case.",
         "input_schema": {"type": "object", "properties": {
             "regime": {"type": "string", "description": "SHORT regime label ONLY (e.g. 'late_cycle', 'US Expansion') — a chip label, NOT prose. Put the analysis in `thesis`."},
             "regime_confidence": {"type": "string"},
             "thesis": {"type": "string"}, "variant_vs_consensus": {"type": "string"},
             "market_bear_case": {"type": "string"},
             "favored_sectors": {"type": "array", "items": {"type": "string"}},
             "avoided_sectors": {"type": "array", "items": {"type": "string"}},
             "name_shortlist": {"type": "array", "items": {"type": "string"}},
         }, "required": ["thesis", "favored_sectors"]}},
    ]


_SYSTEM_PROMPT = """You are Dawo's Top-Down Market Strategist. You build a research market read by reasoning regime → favored sectors → sector valuation → name shortlist. This is research, NOT advice and NOT a trade list.

Mandatory sequence:
1. get_regime_sector_opportunities — read the regime + rank sectors.
2. get_sector_valuation_regime — for each of the top favored sectors, check regime-conditional return + current valuation (cheap sectors in a favorable regime are the sweet spot; expensive ones are crowded).
3. screen_names_in_sector — shortlist names in the 1-2 most attractive sectors.
4. submit_topdown_scorecard — score the read.
5. finalize_market_read — emit regime, favored/avoided sectors, a name shortlist, a thesis, where you DIFFER from consensus (variant_vs_consensus), and a market bear case.

Be specific and honest about regime uncertainty (recession_prob is a current nowcast, not a 12m-ahead probability). The user decides; you supply the read."""


# ── Orchestration + persistence ────────────────────────────────────────


def run_market_read(region: str = "us", run_id: str | None = None) -> dict:
    """Run the agentic top-down read and persist it. Returns {"ok": bool, ...}."""
    if not TOP_DOWN_AGENT_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}

    run_id = run_id or f"mkt-{uuid.uuid4().hex[:12]}"
    try:
        from .agent_progress import start_run, emit_stage, mark_complete, mark_failed, stage_index_for_tool
    except Exception:
        start_run = emit_stage = mark_complete = mark_failed = stage_index_for_tool = None  # type: ignore

    if start_run:
        start_run(run_id, "top_down", scope_key=region)

    from ..integrations.openai_llm import run_llm_agentic

    def tool_executor(tool_name: str, tool_input: dict) -> dict:
        if emit_stage and stage_index_for_tool:
            try:
                idx = stage_index_for_tool("top_down", tool_name)
                if idx is not None:
                    emit_stage(run_id, idx, tool_name)
            except Exception:
                pass
        ti = dict(tool_input or {})
        ti.setdefault("region", region)
        return run_top_down_tool(tool_name, ti)

    initial = (
        f"Build the current top-down market read for region '{region}'. Work through the "
        "mandatory sequence and finalize with favored/avoided sectors + a name shortlist."
    )

    try:
        verdict = run_llm_agentic(
            use_case="market_read",
            system=_SYSTEM_PROMPT,
            initial_message=initial,
            tools=get_top_down_tool_definitions(),
            tool_executor=tool_executor,
            max_iterations=TOP_DOWN_MAX_ITERATIONS,
            terminal_tool="finalize_market_read",
            model=TOP_DOWN_MODEL or settings.ADVISOR_MODEL,
        )
    except Exception as e:
        log.exception("run_market_read(%s) loop failed: %s", region, e)
        if mark_failed:
            mark_failed(run_id, str(e))
        return {"ok": False, "error": str(e), "run_id": run_id}

    persisted = _persist(region, verdict or {})
    if mark_complete:
        mark_complete(run_id)
    return {"ok": True, "run_id": run_id, "verdict": verdict, "persisted": persisted}


def _persist(region: str, verdict: dict) -> bool:
    try:
        eng = get_engine()
        with eng.connect() as conn:
            conn.execute(
                text(
                    """
                    INSERT INTO market_reads
                        (region, run_ts, regime, regime_confidence, thesis,
                         variant_vs_consensus, market_bear_case, favored_sectors_json,
                         avoided_sectors_json, shortlist_json, model_version, created_at)
                    VALUES (:r, :ts, :regime, :rc, :th, :var, :bear, :fav, :avo, :sl, 'top_down:v1', :ts)
                    """
                ),
                {
                    "r": region, "ts": _now_iso(),
                    "regime": verdict.get("regime"),
                    "rc": verdict.get("regime_confidence"),
                    "th": verdict.get("thesis"),
                    "var": verdict.get("variant_vs_consensus"),
                    "bear": verdict.get("market_bear_case"),
                    "fav": json.dumps(verdict.get("favored_sectors") or []),
                    "avo": json.dumps(verdict.get("avoided_sectors") or []),
                    "sl": json.dumps(verdict.get("name_shortlist") or []),
                },
            )
            conn.commit()
        return True
    except Exception as e:
        log.warning("top_down: _persist(%s) failed: %s", region, e)
        return False


def fetch_latest_market_read(region: str = "us") -> dict | None:
    """Read the most recent persisted market read for a region. None if absent."""
    try:
        eng = get_engine()
        with eng.connect() as conn:
            row = conn.execute(
                text(
                    "SELECT regime, regime_confidence, thesis, variant_vs_consensus, "
                    "market_bear_case, favored_sectors_json, avoided_sectors_json, "
                    "shortlist_json, run_ts FROM market_reads WHERE region = :r "
                    "ORDER BY run_ts DESC LIMIT 1"
                ),
                {"r": region},
            ).fetchone()
        if not row:
            return None

        def _ld(v):
            if not v:
                return []
            if isinstance(v, (list, dict)):
                return v
            try:
                return json.loads(v)
            except Exception:
                return []

        return {
            "regime": row[0],
            "regime_confidence": row[1],
            "thesis": row[2],
            "variant_vs_consensus": row[3],
            "market_bear_case": row[4],
            "favored_sectors": _ld(row[5]),
            "avoided_sectors": _ld(row[6]),
            "name_shortlist": _ld(row[7]),
            "run_ts": str(row[8]) if row[8] else None,
            "source": "top_down:v1",
        }
    except Exception as e:
        log.warning("fetch_latest_market_read(%s) failed: %s", region, e)
        return None

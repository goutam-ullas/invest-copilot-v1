"""portfolio_review_agent — holistic, agentic portfolio review (Part B1).

2026-06-29 — Holistic-agentic build. The per-symbol Lead Analyst has a deep
agentic loop; the portfolio surface had none (only deterministic tools + a
rule-based review + one narrative brief). This module is the Lead-Analyst
*analogue for the whole portfolio*: it reuses ``call_claude_agentic`` to drive
a mandatory sequence —

    portfolio_summary  →  portfolio_stress_ranking  →  portfolio_thesis_coherence
    →  portfolio_adversarial_challenge  →  submit_portfolio_scorecard
    →  finalize_portfolio_review

— and persists ONE holistic verdict (KEEP / REBALANCE / PIVOT) to
``portfolio_reviews``. The verdict is rendered atop the Portfolio screen and
seeds a portfolio-level conviction capture.

The deterministic tools compute real exposure/coherence/stress facts; the LLM
reasons over them and authors the prose (the_one_thing, portfolio_bear_case).
Everything returns ``{"ok": ...}`` / ``dict`` and never raises. Flag-gated by
``PORTFOLIO_REVIEW_AGENT_ENABLED`` (default off).

The Part-C reasoning tools are ALSO registered into the chat copilot registry
(see ``register_portfolio_tools``) so the conversational agent can call them
directly — e.g. "what's the one thing to fix in my portfolio?".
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

PORTFOLIO_REVIEW_AGENT_ENABLED = os.getenv(
    "PORTFOLIO_REVIEW_AGENT_ENABLED", "0"
).lower() in ("1", "true", "yes", "on")

PORTFOLIO_REVIEW_MODEL = os.getenv("PORTFOLIO_REVIEW_MODEL", "") or None
PORTFOLIO_REVIEW_MAX_ITERATIONS = int(os.getenv("PORTFOLIO_REVIEW_MAX_ITERATIONS", "10"))

_VALID_VERDICTS = {"KEEP", "REBALANCE", "PIVOT"}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


# ── Data helpers ───────────────────────────────────────────────────────


def _load_holdings(user_id: str, region: str = "us") -> list[dict]:
    """Symbol + market value + weight for a user's non-zero positions, by weight
    desc. Self-contained read (xray doesn't expose the raw list). Never raises."""
    try:
        eng = get_engine()
        with eng.connect() as conn:
            rows = [
                dict(r._mapping)
                for r in conn.execute(
                    text(
                        "SELECT symbol, mkt_value FROM portfolio_positions "
                        "WHERE (user_id = :u OR user_id IS NULL) "
                        "AND COALESCE(qty, 0) <> 0"
                    ),
                    {"u": user_id},
                ).fetchall()
            ]
        holdings = [
            {"symbol": str(r.get("symbol") or "").upper(), "mkt_value": float(r.get("mkt_value") or 0.0)}
            for r in rows
            if r.get("symbol")
        ]
        total = sum(h["mkt_value"] for h in holdings) or 1.0
        for h in holdings:
            h["weight_pct"] = round(100.0 * h["mkt_value"] / total, 2)
        holdings.sort(key=lambda h: h["weight_pct"], reverse=True)
        return holdings
    except Exception as e:
        log.warning("portfolio_review: _load_holdings(%s) failed: %s", user_id, e)
        return []


def _thesis_health_by_symbol(user_id: str, symbols: list[str]) -> dict[str, dict]:
    """Map symbol → its thesis-health snapshot (status/score). Empty-safe."""
    out: dict[str, dict] = {}
    if not symbols:
        return out
    try:
        from .thesis_health import compute_thesis_health
        res = compute_thesis_health(user_id, symbols)
        # compute_thesis_health returns list[dict]; tolerate dict-wrapped too.
        if isinstance(res, list):
            items = res
        elif isinstance(res, dict):
            items = res.get("health") or res.get("results") or []
            if isinstance(items, dict):
                items = list(items.values())
        else:
            items = []
        for it in items:
            sym = str((it or {}).get("symbol") or "").upper()
            if sym:
                out[sym] = it
    except Exception as e:
        log.debug("portfolio_review: thesis_health lookup failed: %s", e)
    return out


# ── Tool handlers (deterministic data; LLM authors prose) ──────────────


def _h_portfolio_stress_ranking(user_id: str, params: dict) -> dict:
    """Rank holdings by potential portfolio-$ impact. Uses realized beta when
    available (weight × beta), else weight. Surfaces 'the one that hurts most'."""
    holdings = _load_holdings(user_id)
    if not holdings:
        return {"ok": True, "ranked": [], "reason": "no_holdings"}
    betas: dict[str, float] = {}
    try:
        from .risk_analytics import compute_betas_for_symbols
        syms = [h["symbol"] for h in holdings]
        eng = get_engine()
        with eng.connect() as conn:
            betas = compute_betas_for_symbols(conn, syms) or {}
        if not isinstance(betas, dict):
            betas = {}
    except Exception as e:
        log.debug("portfolio_review: beta lookup failed: %s", e)
    ranked = []
    for h in holdings:
        beta = betas.get(h["symbol"])
        b = float(beta) if isinstance(beta, (int, float)) else 1.0
        ranked.append({
            "symbol": h["symbol"],
            "weight_pct": h["weight_pct"],
            "beta": round(b, 2),
            "impact_score": round(h["weight_pct"] * b, 2),
        })
    ranked.sort(key=lambda r: r["impact_score"], reverse=True)
    top = ranked[0] if ranked else None
    return {
        "ok": True,
        "ranked": ranked[:15],
        "biggest_risk_contributor": top,
        "interpretation": (
            f"{top['symbol']} carries the most portfolio risk "
            f"({top['weight_pct']:.0f}% weight × {top['beta']:.1f} beta)."
            if top else "No holdings to rank."
        ),
    }


def _h_portfolio_thesis_coherence(user_id: str, params: dict) -> dict:
    """Surface per-holding thesis status and flag coherence problems: how much
    portfolio value sits in 'threatened'/'watch' theses, and un-thesised weight."""
    holdings = _load_holdings(user_id)
    if not holdings:
        return {"ok": True, "conflicts": [], "reason": "no_holdings"}
    syms = [h["symbol"] for h in holdings]
    health = _thesis_health_by_symbol(user_id, syms)
    weight_by_sym = {h["symbol"]: h["weight_pct"] for h in holdings}
    threatened_weight = 0.0
    watch_weight = 0.0
    no_thesis_weight = 0.0
    per_holding = []
    for sym in syms:
        hh = health.get(sym)
        status = (hh or {}).get("status")
        w = weight_by_sym.get(sym, 0.0)
        if status in ("threatened",):
            threatened_weight += w
        elif status in ("watch",):
            watch_weight += w
        elif not hh:
            no_thesis_weight += w
        per_holding.append({"symbol": sym, "weight_pct": w, "thesis_status": status})
    conflicts = []
    if threatened_weight >= 15:
        conflicts.append({
            "kind": "threatened_concentration",
            "detail": f"{threatened_weight:.0f}% of portfolio sits in theses flagged 'threatened'.",
            "weight_pct": round(threatened_weight, 1),
        })
    if no_thesis_weight >= 40:
        conflicts.append({
            "kind": "unexamined_weight",
            "detail": f"{no_thesis_weight:.0f}% of portfolio has no living thesis to check against.",
            "weight_pct": round(no_thesis_weight, 1),
        })
    return {
        "ok": True,
        "per_holding": per_holding,
        "conflicts": conflicts,
        "threatened_weight_pct": round(threatened_weight, 1),
        "watch_weight_pct": round(watch_weight, 1),
        "no_thesis_weight_pct": round(no_thesis_weight, 1),
    }


def _h_portfolio_adversarial_challenge(user_id: str, params: dict) -> dict:
    """Assemble the structured risk facts the LLM composes a portfolio bear case
    from: top concentration, threatened-thesis weight, biggest risk contributor.
    The agent authors the narrative; this returns the evidence."""
    stress = _h_portfolio_stress_ranking(user_id, {})
    coherence = _h_portfolio_thesis_coherence(user_id, {})
    holdings = _load_holdings(user_id)
    top5 = sum(h["weight_pct"] for h in holdings[:5])
    risks = []
    top = stress.get("biggest_risk_contributor")
    if top:
        risks.append(f"Single largest risk contributor: {top['symbol']} ({top['weight_pct']:.0f}% × {top['beta']:.1f}β).")
    if top5 >= 50:
        risks.append(f"Top-5 holdings are {top5:.0f}% of the book — a concentrated drawdown risk.")
    for c in coherence.get("conflicts", []):
        risks.append(c["detail"])
    return {
        "ok": True,
        "risk_inputs": {
            "biggest_risk_contributor": top,
            "top5_weight_pct": round(top5, 1),
            "threatened_weight_pct": coherence.get("threatened_weight_pct"),
            "no_thesis_weight_pct": coherence.get("no_thesis_weight_pct"),
        },
        "key_risks": risks,
        "guidance": (
            "Compose a portfolio-level bear case: what single regime/shock would "
            "hurt this book most, and which holdings transmit it. Be specific and "
            "honest; this is research, not a directive to trade."
        ),
    }


def _h_submit_portfolio_scorecard(user_id: str, params: dict) -> dict:
    """Count dimension votes → suggested verdict + guidance. Mirrors the LA
    scorecard gate (forces a structured call instead of hedging).

    params.scores: {concentration|coherence|thesis_health|factor_risk|macro_fit|
    liquidity: 'POSITIVE'|'NEUTRAL'|'NEGATIVE'}  (POSITIVE = healthy)."""
    scores = (params or {}).get("scores") or {}
    pos = sum(1 for v in scores.values() if str(v).upper() == "POSITIVE")
    neg = sum(1 for v in scores.values() if str(v).upper() == "NEGATIVE")
    neu = sum(1 for v in scores.values() if str(v).upper() == "NEUTRAL")
    # Healthy book → KEEP; meaningful problems → REBALANCE; broken → PIVOT.
    if neg >= 3:
        suggested = "PIVOT"
    elif neg >= 1 or neu >= 3:
        suggested = "REBALANCE"
    else:
        suggested = "KEEP"
    return {
        "ok": True,
        "votes": {"POSITIVE": pos, "NEUTRAL": neu, "NEGATIVE": neg},
        "suggested_verdict": suggested,
        "guidance": (
            f"{pos} healthy / {neu} neutral / {neg} problem dimensions → suggested "
            f"{suggested}. In finalize_portfolio_review, MATCH this unless you state "
            "why the evidence overrides it. Name the single highest-leverage fix as "
            "`the_one_thing`."
        ),
    }


def _h_finalize_portfolio_review(user_id: str, params: dict) -> dict:
    """Terminal tool. Validates the holistic verdict shape and echoes it back as
    the loop's return value (persisted by run_portfolio_review)."""
    p = params or {}
    verdict = str(p.get("verdict", "")).upper().strip()
    errors = []
    if verdict not in _VALID_VERDICTS:
        errors.append(f"verdict must be one of {sorted(_VALID_VERDICTS)}; got {verdict!r}")
    if not str(p.get("the_one_thing", "")).strip():
        errors.append("the_one_thing is required (the single highest-leverage action)")
    priorities = p.get("priorities") or []
    if not isinstance(priorities, list) or not priorities:
        errors.append("priorities[] is required (ordered list of what to address)")
    if errors:
        return {
            "ok": False,
            "reconciliation_ok": False,
            "errors": errors,
            "instruction": "Fix the listed fields and call finalize_portfolio_review again.",
            "last_attempt": p,
        }
    # call_claude_agentic returns term_result["verdict"] when reconciliation_ok.
    return {
        "ok": True,
        "reconciliation_ok": True,
        "verdict": {
            "verdict": verdict,
            "the_one_thing": str(p.get("the_one_thing")).strip(),
            "priorities": priorities,
            "cross_holding_conflicts": p.get("cross_holding_conflicts") or [],
            "portfolio_bear_case": p.get("portfolio_bear_case"),
            "confidence": p.get("confidence"),
            "rationale": p.get("rationale"),
        },
    }


# Read tools delegate to the existing deterministic copilot handlers, scoped to
# the user. Kept thin so the portfolio reasoning lives in the new tools above.
_READ_TOOLS = {"portfolio_summary", "concentration_analysis", "factor_attribution", "stress_test"}

_NEW_TOOL_HANDLERS = {
    "portfolio_stress_ranking": _h_portfolio_stress_ranking,
    "portfolio_thesis_coherence": _h_portfolio_thesis_coherence,
    "portfolio_adversarial_challenge": _h_portfolio_adversarial_challenge,
    "submit_portfolio_scorecard": _h_submit_portfolio_scorecard,
    "finalize_portfolio_review": _h_finalize_portfolio_review,
}


def run_portfolio_tool(tool_name: str, params: dict, user_id: str) -> dict:
    """Dispatch a portfolio-review tool by name. New reasoning tools resolve
    here; read tools delegate to copilot_tools.run_tool. Never raises."""
    try:
        h = _NEW_TOOL_HANDLERS.get(tool_name)
        if h is not None:
            return h(user_id, params or {})
        if tool_name in _READ_TOOLS:
            from .copilot_tools import run_tool
            return run_tool(tool_name, params or {}, user_id=user_id)
        return {"ok": False, "error": f"unknown tool: {tool_name}"}
    except Exception as e:
        log.warning("run_portfolio_tool(%s) failed: %s", tool_name, e)
        return {"ok": False, "error": str(e)}


# ── Tool schemas (Anthropic format) ────────────────────────────────────


def get_portfolio_tool_definitions() -> list[dict]:
    return [
        {"name": "portfolio_summary",
         "description": "Portfolio overview: performance, concentration (HHI), sector mix, risk analytics. Call FIRST.",
         "input_schema": {"type": "object", "properties": {}}},
        {"name": "portfolio_stress_ranking",
         "description": "Rank holdings by potential portfolio-$ impact (weight × beta). Surfaces the single biggest risk contributor.",
         "input_schema": {"type": "object", "properties": {}}},
        {"name": "portfolio_thesis_coherence",
         "description": "Per-holding thesis status + coherence flags: how much value sits in threatened/unexamined theses.",
         "input_schema": {"type": "object", "properties": {}}},
        {"name": "portfolio_adversarial_challenge",
         "description": "Structured risk facts for composing a portfolio-level bear case (concentration, threatened weight, top risk).",
         "input_schema": {"type": "object", "properties": {}}},
        {"name": "submit_portfolio_scorecard",
         "description": "Score 6 dimensions (POSITIVE=healthy) → suggested verdict. REQUIRED before finalize.",
         "input_schema": {
             "type": "object",
             "properties": {
                 "scores": {
                     "type": "object",
                     "description": "Map each dimension to POSITIVE|NEUTRAL|NEGATIVE.",
                     "properties": {
                         d: {"type": "string", "enum": ["POSITIVE", "NEUTRAL", "NEGATIVE"]}
                         for d in ("concentration", "coherence", "thesis_health", "factor_risk", "macro_fit", "liquidity")
                     },
                 }
             },
             "required": ["scores"],
         }},
        {"name": "finalize_portfolio_review",
         "description": "TERMINAL. Emit the holistic verdict. Must match the scorecard unless you justify an override.",
         "input_schema": {
             "type": "object",
             "properties": {
                 "verdict": {"type": "string", "enum": sorted(_VALID_VERDICTS)},
                 "the_one_thing": {"type": "string", "description": "The single highest-leverage action."},
                 "priorities": {"type": "array", "items": {"type": "string"}, "description": "Ordered list of what to address."},
                 "cross_holding_conflicts": {"type": "array", "items": {"type": "string"}},
                 "portfolio_bear_case": {"type": "string"},
                 "confidence": {"type": "integer", "description": "0-100."},
                 "rationale": {"type": "string"},
             },
             "required": ["verdict", "the_one_thing", "priorities"],
         }},
    ]


_SYSTEM_PROMPT = """You are Dawo's Portfolio Review Agent. You reason holistically across a user's ENTIRE portfolio and produce ONE research verdict — KEEP, REBALANCE, or PIVOT — never a directive to trade.

Mandatory sequence (call the tools in this order):
1. portfolio_summary — read the whole book.
2. portfolio_stress_ranking — find what could hurt most.
3. portfolio_thesis_coherence — check holdings for conflicts / unexamined weight.
4. portfolio_adversarial_challenge — assemble the bear case evidence, then author a portfolio-level bear case.
5. submit_portfolio_scorecard — score the 6 dimensions.
6. finalize_portfolio_review — emit the verdict; MATCH the scorecard unless you justify an override, and name the single highest-leverage fix as `the_one_thing`.

This is research the user reasons with — NOT advice and NOT execution. Be specific, honest about uncertainty, and frame everything as "here's what I see" so the user authors their own decision."""


# ── Orchestration + persistence ────────────────────────────────────────


def run_portfolio_review(user_id: str, region: str = "us", run_id: str | None = None) -> dict:
    """Run the agentic portfolio review and persist the verdict. Returns
    {"ok": bool, ...}. Never raises."""
    if not PORTFOLIO_REVIEW_AGENT_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}
    if not user_id:
        return {"ok": False, "error": "no_user"}

    run_id = run_id or f"prv-{uuid.uuid4().hex[:12]}"
    try:
        from .agent_progress import start_run, emit_stage, mark_complete, mark_failed, stage_index_for_tool
    except Exception:
        start_run = emit_stage = mark_complete = mark_failed = stage_index_for_tool = None  # type: ignore

    if start_run:
        start_run(run_id, "portfolio_review", scope_key=user_id, user_id=user_id)

    holdings = _load_holdings(user_id, region)
    if not holdings:
        if mark_failed:
            mark_failed(run_id, "no_holdings")
        return {"ok": False, "error": "no_holdings", "run_id": run_id}

    from ..integrations.openai_llm import run_llm_agentic

    def tool_executor(tool_name: str, tool_input: dict) -> dict:
        if emit_stage and stage_index_for_tool:
            try:
                idx = stage_index_for_tool("portfolio_review", tool_name)
                if idx is not None:
                    emit_stage(run_id, idx, tool_name)
            except Exception:
                pass
        return run_portfolio_tool(tool_name, tool_input, user_id)

    initial = (
        f"Review this portfolio of {len(holdings)} holdings. Largest positions: "
        + ", ".join(f"{h['symbol']} {h['weight_pct']:.0f}%" for h in holdings[:8])
        + ". Work through the mandatory sequence and finalize a holistic verdict."
    )

    try:
        verdict = run_llm_agentic(
            use_case="portfolio_review",
            system=_SYSTEM_PROMPT,
            initial_message=initial,
            tools=get_portfolio_tool_definitions(),
            tool_executor=tool_executor,
            max_iterations=PORTFOLIO_REVIEW_MAX_ITERATIONS,
            terminal_tool="finalize_portfolio_review",
            model=PORTFOLIO_REVIEW_MODEL or settings.ADVISOR_MODEL,
        )
    except Exception as e:
        log.exception("run_portfolio_review(%s) loop failed: %s", user_id, e)
        if mark_failed:
            mark_failed(run_id, str(e))
        return {"ok": False, "error": str(e), "run_id": run_id}

    persisted = _persist(user_id, region, verdict or {})
    if mark_complete:
        mark_complete(run_id)
    return {"ok": True, "run_id": run_id, "verdict": verdict, "persisted": persisted}


def _persist(user_id: str, region: str, verdict: dict) -> bool:
    try:
        eng = get_engine()
        with eng.connect() as conn:
            conn.execute(
                text(
                    """
                    INSERT INTO portfolio_reviews
                        (user_id, region, run_ts, verdict, the_one_thing, confidence,
                         rationale_json, attention_priority, checklist_json, model_version, created_at)
                    VALUES (:u, :r, :ts, :v, :one, :conf, :rat, :pri, :ck, 'portfolio_review:v1', :ts)
                    """
                ),
                {
                    "u": user_id,
                    "r": region,
                    "ts": _now_iso(),
                    "v": verdict.get("verdict"),
                    "one": verdict.get("the_one_thing"),
                    "conf": verdict.get("confidence"),
                    "rat": json.dumps({"rationale": verdict.get("rationale"),
                                       "portfolio_bear_case": verdict.get("portfolio_bear_case")}),
                    "pri": json.dumps(verdict.get("priorities") or []),
                    "ck": json.dumps({"cross_holding_conflicts": verdict.get("cross_holding_conflicts") or []}),
                },
            )
            conn.commit()
        return True
    except Exception as e:
        log.warning("portfolio_review: _persist(%s) failed: %s", user_id, e)
        return False


def fetch_latest_portfolio_review(user_id: str, region: str = "us") -> dict | None:
    """Read the most recent persisted portfolio verdict for a user. None if absent."""
    if not user_id:
        return None
    try:
        eng = get_engine()
        with eng.connect() as conn:
            row = conn.execute(
                text(
                    "SELECT verdict, the_one_thing, confidence, rationale_json, "
                    "attention_priority, checklist_json, run_ts "
                    "FROM portfolio_reviews WHERE user_id = :u AND region = :r "
                    "ORDER BY run_ts DESC LIMIT 1"
                ),
                {"u": user_id, "r": region},
            ).fetchone()
        if not row:
            return None

        def _ld(v):
            if not v:
                return {}
            if isinstance(v, (dict, list)):
                return v
            try:
                return json.loads(v)
            except Exception:
                return {}

        rat = _ld(row[3])
        ck = _ld(row[5])
        return {
            "verdict": row[0],
            "the_one_thing": row[1],
            "confidence": row[2],
            "rationale": rat.get("rationale") if isinstance(rat, dict) else None,
            "portfolio_bear_case": rat.get("portfolio_bear_case") if isinstance(rat, dict) else None,
            "priorities": _ld(row[4]),
            "cross_holding_conflicts": ck.get("cross_holding_conflicts") if isinstance(ck, dict) else [],
            "run_ts": str(row[6]) if row[6] else None,
            "source": "portfolio_review:v1",
        }
    except Exception as e:
        log.warning("fetch_latest_portfolio_review(%s) failed: %s", user_id, e)
        return None

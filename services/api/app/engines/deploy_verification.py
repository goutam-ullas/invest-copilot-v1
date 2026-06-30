"""deploy_verification — adversarial pre-capture check on an allocation (Part B3).

2026-06-29 — Holistic-agentic build. `run_research_plan` produced an allocation
with no "what could go wrong with THIS plan" check. This agent stress-tests a
proposed allocation BEFORE the user captures conviction:

    apply-plan what-if  →  stress the post-plan portfolio  →  deploy_plan_adversarial
    →  finalize_deploy_review

and persists a PROCEED / ADJUST / RECONSIDER verdict (with plan risks + a sizing
critique + a regime-fit note) to ``deploy_reviews`` so the verification becomes
part of the user's authored decision record. It critiques a plan the USER
authors and captures — never executes, never auto-allocates.

On-demand (no cron). Reuses copilot_tools (portfolio_what_if, stress_test) and
top_down_orchestrator.get_regime_scenarios. Flag-gated by
``DEPLOY_VERIFY_AGENT_ENABLED`` (default off). Never raises.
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

DEPLOY_VERIFY_AGENT_ENABLED = os.getenv("DEPLOY_VERIFY_AGENT_ENABLED", "0").lower() in ("1", "true", "yes", "on")
DEPLOY_VERIFY_MODEL = os.getenv("DEPLOY_VERIFY_MODEL", "") or None
DEPLOY_VERIFY_MAX_ITERATIONS = int(os.getenv("DEPLOY_VERIFY_MAX_ITERATIONS", "8"))

_VALID_VERDICTS = {"PROCEED", "ADJUST", "RECONSIDER"}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _plan_allocation(plan: dict) -> list[dict]:
    return [a for a in (plan or {}).get("allocation", []) if isinstance(a, dict)]


# ── Tool handlers ──────────────────────────────────────────────────────


def _h_apply_plan_what_if(user_id: str, params: dict, plan: dict) -> dict:
    """Apply the plan's allocation as buys and re-check portfolio concentration /
    overlap via the existing portfolio_what_if copilot tool."""
    alloc = _plan_allocation(plan)
    if not alloc:
        return {"ok": True, "applied": [], "reason": "empty_allocation"}
    changes = [{"action": "buy", "symbol": a.get("symbol"), "weight_pct": a.get("pct_of_plan")}
               for a in alloc if a.get("symbol")]
    try:
        from .copilot_tools import run_tool
        res = run_tool("portfolio_what_if", {"changes": changes}, user_id=user_id)
        inner = res.get("result") if isinstance(res, dict) else None
        return {"ok": True, "applied": changes, "what_if": inner}
    except Exception as e:
        log.debug("deploy_verify: portfolio_what_if failed: %s", e)
        return {"ok": True, "applied": changes, "what_if": None}


def _h_stress_post_plan(user_id: str, params: dict) -> dict:
    """Stress the (post-plan) portfolio with a scenario via the stress_test tool."""
    scenario = (params or {}).get("scenario", "market_crash")
    try:
        from .copilot_tools import run_tool
        res = run_tool("stress_test", {"scenario": scenario}, user_id=user_id)
        inner = res.get("result") if isinstance(res, dict) else None
        return {"ok": True, "scenario": scenario, "stress": inner}
    except Exception as e:
        log.debug("deploy_verify: stress_test failed: %s", e)
        return {"ok": True, "scenario": scenario, "stress": None}


def _h_deploy_plan_adversarial(user_id: str, params: dict, plan: dict) -> dict:
    """Assemble structured risk facts for a bear case on the ALLOCATION itself:
    single-name concentration of the plan, sector clustering, regime downside,
    and how much of the plan sits in NEUTRAL/uncovered names. The LLM composes
    the narrative; this returns the evidence."""
    alloc = _plan_allocation(plan)
    risks: list[str] = []
    top = max(alloc, key=lambda a: a.get("pct_of_plan", 0), default=None) if alloc else None
    if top and (top.get("pct_of_plan") or 0) >= 25:
        risks.append(f"{top.get('symbol')} is {top.get('pct_of_plan'):.0f}% of the plan — concentrated single-name bet.")
    # sector clustering
    by_sector: dict[str, float] = {}
    for a in alloc:
        sec = a.get("sector") or "Unknown"
        by_sector[sec] = by_sector.get(sec, 0.0) + (a.get("pct_of_plan") or 0.0)
    if by_sector:
        worst_sec, worst_w = max(by_sector.items(), key=lambda kv: kv[1])
        if worst_w >= 40:
            risks.append(f"{worst_w:.0f}% of the plan is in {worst_sec} — sector-concentrated.")
    # regime downside
    regime_fit = None
    try:
        from .top_down_orchestrator import _h_get_regime_scenarios
        sc = _h_get_regime_scenarios({})
        if sc.get("ok") and sc.get("downside_1sigma") is not None:
            regime_fit = sc.get("interpretation")
            if sc["downside_1sigma"] < -0.10:
                risks.append(f"Regime downside is material: {sc['interpretation']}")
    except Exception as e:
        log.debug("deploy_verify: regime_scenarios failed: %s", e)
    # coverage
    fit = (plan or {}).get("portfolio_fit") or {}
    for w in (fit.get("concentration_warnings") or []):
        risks.append(str(w))
    return {
        "ok": True,
        "risk_inputs": {
            "biggest_position": top,
            "sector_weights": {k: round(v, 1) for k, v in by_sector.items()},
            "regime_fit": regime_fit,
        },
        "key_risks": risks,
        "guidance": ("Compose a bear case on THIS plan — what regime/shock hurts it most, "
                     "where it's concentrated, and what sizing you'd question. Research, not "
                     "a directive; the user authors the final allocation."),
    }


def _h_finalize_deploy_review(user_id: str, params: dict) -> dict:
    """TERMINAL. Validate + echo the deploy verdict for persistence."""
    p = params or {}
    verdict = str(p.get("verdict", "")).upper().strip()
    errors = []
    if verdict not in _VALID_VERDICTS:
        errors.append(f"verdict must be one of {sorted(_VALID_VERDICTS)}; got {verdict!r}")
    if not isinstance(p.get("plan_risks"), list) or not p.get("plan_risks"):
        errors.append("plan_risks[] is required")
    if errors:
        return {"ok": False, "reconciliation_ok": False, "errors": errors,
                "instruction": "Fix the fields and call finalize_deploy_review again.", "last_attempt": p}
    return {
        "ok": True,
        "reconciliation_ok": True,
        "verdict": {
            "verdict": verdict,
            "plan_risks": p.get("plan_risks") or [],
            "sizing_critique": p.get("sizing_critique"),
            "worst_case_drawdown": p.get("worst_case_drawdown"),
            "regime_fit": p.get("regime_fit"),
            "rationale": p.get("rationale"),
        },
    }


def get_deploy_tool_definitions() -> list[dict]:
    return [
        {"name": "apply_plan_what_if",
         "description": "Apply the proposed allocation as buys and re-check portfolio concentration/overlap. Call FIRST.",
         "input_schema": {"type": "object", "properties": {}}},
        {"name": "stress_post_plan",
         "description": "Stress the post-plan portfolio with a scenario (default market_crash).",
         "input_schema": {"type": "object", "properties": {"scenario": {"type": "string"}}}},
        {"name": "deploy_plan_adversarial",
         "description": "Assemble the bear-case evidence for THIS allocation (concentration, sector clustering, regime downside), then author the bear case.",
         "input_schema": {"type": "object", "properties": {}}},
        {"name": "finalize_deploy_review",
         "description": "TERMINAL. Emit the verdict: PROCEED/ADJUST/RECONSIDER + plan_risks + sizing_critique + worst_case_drawdown + regime_fit.",
         "input_schema": {"type": "object", "properties": {
             "verdict": {"type": "string", "enum": sorted(_VALID_VERDICTS)},
             "plan_risks": {"type": "array", "items": {"type": "string"}},
             "sizing_critique": {"type": "string"},
             "worst_case_drawdown": {"type": "string"},
             "regime_fit": {"type": "string"},
             "rationale": {"type": "string"},
         }, "required": ["verdict", "plan_risks"]}},
    ]


_SYSTEM_PROMPT = """You are Dawo's Deploy Verification analyst. The user has a PROPOSED allocation plan and is about to commit capital. Your job is to pressure-test the PLAN — surface what could go wrong — so the user commits with eyes open. You critique the plan; you do NOT execute it or author it.

Mandatory sequence:
1. apply_plan_what_if — apply the allocation and see what it does to concentration/overlap.
2. stress_post_plan — stress the resulting portfolio.
3. deploy_plan_adversarial — assemble the risk evidence, then author a bear case on the plan.
4. finalize_deploy_review — verdict PROCEED (sound) / ADJUST (fixable issues) / RECONSIDER (serious concerns), with concrete plan_risks, a sizing_critique, the worst-case drawdown, and the regime fit.

Be specific and honest. This is research that strengthens the user's OWN decision — never a directive to trade."""


# ── Orchestration + persistence ────────────────────────────────────────


def run_deploy_verification(user_id: str, plan: dict, allocation_batch_id: str | None = None,
                            run_id: str | None = None) -> dict:
    """Verify a proposed allocation plan. `plan` is a run_research_plan result
    (must carry an `allocation`). Returns {"ok": bool, ...}. Never raises."""
    if not DEPLOY_VERIFY_AGENT_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}
    if not user_id:
        return {"ok": False, "error": "no_user"}
    if not _plan_allocation(plan):
        return {"ok": False, "error": "no_allocation"}

    run_id = run_id or f"dpv-{uuid.uuid4().hex[:12]}"
    try:
        from .agent_progress import start_run, emit_stage, mark_complete, mark_failed, stage_index_for_tool
    except Exception:
        start_run = emit_stage = mark_complete = mark_failed = stage_index_for_tool = None  # type: ignore

    if start_run:
        start_run(run_id, "deploy_verify", scope_key=allocation_batch_id or user_id, user_id=user_id)

    from ..integrations.openai_llm import run_llm_agentic

    def tool_executor(tool_name: str, tool_input: dict) -> dict:
        if emit_stage and stage_index_for_tool:
            try:
                idx = stage_index_for_tool("deploy_verify", tool_name)
                if idx is not None:
                    emit_stage(run_id, idx, tool_name)
            except Exception:
                pass
        ti = dict(tool_input or {})
        if tool_name == "apply_plan_what_if":
            return _h_apply_plan_what_if(user_id, ti, plan)
        if tool_name == "stress_post_plan":
            return _h_stress_post_plan(user_id, ti)
        if tool_name == "deploy_plan_adversarial":
            return _h_deploy_plan_adversarial(user_id, ti, plan)
        if tool_name == "finalize_deploy_review":
            return _h_finalize_deploy_review(user_id, ti)
        return {"ok": False, "error": f"unknown tool: {tool_name}"}

    alloc = _plan_allocation(plan)
    # Guard the format: a malformed allocation item (pct_of_plan=None) must not
    # raise out of this engine entry point ("never raises" contract).
    initial = (
        "Verify this proposed allocation before the user commits. Allocation: "
        + ", ".join(f"{a.get('symbol')} {(a.get('pct_of_plan') or 0):.0f}%" for a in alloc if a.get("symbol"))
        + ". Work through the mandatory sequence and finalize a verdict."
    )

    try:
        verdict = run_llm_agentic(
            use_case="deploy_verification",
            system=_SYSTEM_PROMPT,
            initial_message=initial,
            tools=get_deploy_tool_definitions(),
            tool_executor=tool_executor,
            max_iterations=DEPLOY_VERIFY_MAX_ITERATIONS,
            terminal_tool="finalize_deploy_review",
            model=DEPLOY_VERIFY_MODEL or settings.ADVISOR_MODEL,
        )
    except Exception as e:
        log.exception("run_deploy_verification(%s) loop failed: %s", user_id, e)
        if mark_failed:
            mark_failed(run_id, str(e))
        return {"ok": False, "error": str(e), "run_id": run_id}

    persisted = _persist(user_id, allocation_batch_id, plan, verdict or {})
    if mark_complete:
        mark_complete(run_id)
    return {"ok": True, "run_id": run_id, "verdict": verdict, "persisted": persisted}


def _persist(user_id: str, batch_id: str | None, plan: dict, verdict: dict) -> bool:
    try:
        eng = get_engine()
        plan_summary = {"allocation": _plan_allocation(plan),
                        "screen": (plan or {}).get("screen"),
                        "overall_rationale": (plan or {}).get("overall_rationale")}
        with eng.connect() as conn:
            conn.execute(
                text(
                    """
                    INSERT INTO deploy_reviews
                        (user_id, run_ts, allocation_batch_id, verdict, sizing_critique,
                         worst_case_drawdown, regime_fit, plan_summary_json, risks_json,
                         model_version, created_at)
                    VALUES (:u, :ts, :bid, :v, :sc, :wcd, :rf, :plan, :risks, 'deploy_verify:v1', :ts)
                    """
                ),
                {
                    "u": user_id, "ts": _now_iso(), "bid": batch_id,
                    "v": verdict.get("verdict"),
                    "sc": verdict.get("sizing_critique"),
                    "wcd": verdict.get("worst_case_drawdown"),
                    "rf": verdict.get("regime_fit"),
                    "plan": json.dumps(plan_summary),
                    "risks": json.dumps(verdict.get("plan_risks") or []),
                },
            )
            conn.commit()
        return True
    except Exception as e:
        log.warning("deploy_verify: _persist(%s) failed: %s", user_id, e)
        return False


def fetch_latest_deploy_review(user_id: str, allocation_batch_id: str | None = None) -> dict | None:
    """Read the most recent deploy review for a user (optionally a batch). None if absent."""
    if not user_id:
        return None
    try:
        eng = get_engine()
        with eng.connect() as conn:
            if allocation_batch_id:
                row = conn.execute(
                    text("SELECT verdict, sizing_critique, worst_case_drawdown, regime_fit, "
                         "risks_json, run_ts FROM deploy_reviews "
                         "WHERE user_id = :u AND allocation_batch_id = :b "
                         "ORDER BY run_ts DESC LIMIT 1"),
                    {"u": user_id, "b": allocation_batch_id},
                ).fetchone()
            else:
                row = conn.execute(
                    text("SELECT verdict, sizing_critique, worst_case_drawdown, regime_fit, "
                         "risks_json, run_ts FROM deploy_reviews WHERE user_id = :u "
                         "ORDER BY run_ts DESC LIMIT 1"),
                    {"u": user_id},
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
            "verdict": row[0],
            "sizing_critique": row[1],
            "worst_case_drawdown": row[2],
            "regime_fit": row[3],
            "plan_risks": _ld(row[4]),
            "run_ts": str(row[5]) if row[5] else None,
            "source": "deploy_verify:v1",
        }
    except Exception as e:
        log.warning("fetch_latest_deploy_review(%s) failed: %s", user_id, e)
        return None

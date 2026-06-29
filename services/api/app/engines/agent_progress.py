"""agent_progress — generalized per-run stage tracker for ALL deep agents.

2026-06-29 — Holistic-agentic build, shared scaffolding (Part A1).

This is the multi-agent generalization of `analyst_progress.py`. The Lead
Analyst keeps its own dedicated tracker (untouched, additive-only); the new
deep agents — Portfolio Review, Top-Down Orchestrator, Deploy Verification —
share this one, keyed by ``(agent_type, run_id)`` against the
``agent_run_progress`` table (migration v20260629_0200).

Each agent registers its mandatory tool sequence in ``STAGES_BY_AGENT`` so
backend instrumentation and frontend rendering stay in lock-step. The chat
SSE bridge (A1) reads ``get_progress(run_id)`` to emit ``agent_stage`` events
as the loop advances.

Public surface (all return ``{"ok": bool, ...}`` or ``dict | None``,
never raise):
- ``start_run(run_id, agent_type, scope_key=None, symbol=None, user_id=None)``
- ``emit_stage(run_id, stage_index, stage_name)``
- ``mark_complete(run_id)`` / ``mark_failed(run_id, reason)``
- ``get_progress(run_id) -> dict | None``
- ``stage_index_for_tool(agent_type, tool_name) -> int | None``
- ``stages_reference(agent_type) -> list[dict]``
"""

from __future__ import annotations

import json
import logging
import threading
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)


# ── Per-agent stage catalogues ─────────────────────────────────────────
#
# Order matches each agent's mandatory tool sequence (see the agent's system
# prompt). Auxiliary/helper tools that aren't user-meaningful are simply not
# registered — they don't advance the visible bar. Tools that share a stage
# (e.g. the bear + bull challengers) map to the same index.

STAGES_BY_AGENT: dict[str, list[dict[str, Any]]] = {
    "portfolio_review": [
        {"index": 0, "name": "portfolio_summary", "label": "Reading your whole portfolio"},
        {"index": 1, "name": "portfolio_stress_ranking", "label": "Ranking what could hurt most"},
        {"index": 2, "name": "portfolio_thesis_coherence", "label": "Checking your holdings for conflicts"},
        {"index": 3, "name": "portfolio_adversarial_challenge", "label": "Stress-testing the portfolio thesis"},
        {"index": 4, "name": "submit_portfolio_scorecard", "label": "Scoring the portfolio"},
        {"index": 5, "name": "finalize_portfolio_review", "label": "Writing the review"},
    ],
    "top_down": [
        {"index": 0, "name": "market_pulse", "label": "Reading the market regime"},
        {"index": 1, "name": "get_regime_sector_opportunities", "label": "Finding sectors that fit the regime"},
        {"index": 2, "name": "get_sector_valuation_regime", "label": "Valuing the favored sectors"},
        {"index": 3, "name": "screen_names_in_sector", "label": "Shortlisting names"},
        {"index": 4, "name": "submit_topdown_scorecard", "label": "Scoring the read"},
        {"index": 5, "name": "finalize_market_read", "label": "Writing the market read"},
    ],
    "deploy_verify": [
        {"index": 0, "name": "portfolio_what_if", "label": "Applying the plan to your portfolio"},
        {"index": 1, "name": "stress_test", "label": "Stress-testing the result"},
        {"index": 2, "name": "deploy_plan_adversarial", "label": "Challenging the plan"},
        {"index": 3, "name": "finalize_deploy_review", "label": "Writing the verdict"},
    ],
}

# Tools that share a visible stage with a primary tool (alias → primary).
# Keyed by agent_type so the same tool name can map differently per agent.
_TOOL_ALIASES: dict[str, dict[str, str]] = {
    "portfolio_review": {
        "concentration_analysis": "portfolio_summary",
        "factor_attribution": "portfolio_summary",
        "monte_carlo_simulation": "portfolio_stress_ranking",
        "historical_scenario_replay": "portfolio_stress_ranking",
        "stress_test": "portfolio_stress_ranking",
        "portfolio_catalyst_synthesis": "portfolio_thesis_coherence",
        "portfolio_risk_decomposition": "portfolio_stress_ranking",
    },
    "top_down": {
        "sector_lens": "get_regime_sector_opportunities",
        "get_sector_flows": "get_regime_sector_opportunities",
        "get_policy_stance": "market_pulse",
        "get_regional_rotation": "market_pulse",
        "get_la_verdict": "screen_names_in_sector",
    },
    "deploy_verify": {
        "get_regime_scenarios": "stress_test",
    },
}


def _stage_index_map(agent_type: str) -> dict[str, int]:
    stages = STAGES_BY_AGENT.get(agent_type) or []
    idx = {s["name"]: int(s["index"]) for s in stages}
    for alias, primary in (_TOOL_ALIASES.get(agent_type) or {}).items():
        if primary in idx:
            idx[alias] = idx[primary]
    return idx


def stage_index_for_tool(agent_type: str, tool_name: str) -> int | None:
    """Map a tool name to its visible stage index for the given agent.
    Unknown tools return None so callers can no-op rather than mis-advance."""
    if not agent_type or not tool_name:
        return None
    return _stage_index_map(agent_type).get(tool_name)


def total_stages(agent_type: str) -> int:
    return len(STAGES_BY_AGENT.get(agent_type) or [])


def stages_reference(agent_type: str) -> list[dict[str, Any]]:
    return [dict(s) for s in (STAGES_BY_AGENT.get(agent_type) or [])]


# ── Thread-local run_id context (mirrors analyst_progress) ─────────────

_thread_local = threading.local()


def set_current_run_id(run_id: str | None) -> None:
    _thread_local.run_id = run_id


def get_current_run_id() -> str | None:
    return getattr(_thread_local, "run_id", None)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


# ── Write side ─────────────────────────────────────────────────────────


def start_run(
    run_id: str | None,
    agent_type: str,
    scope_key: str | None = None,
    symbol: str | None = None,
    user_id: str | None = None,
) -> dict:
    """Create the progress row when a run is enqueued. No-op on falsy run_id.
    Idempotent — re-call with the same run_id updates scope without raising."""
    if not run_id:
        return {"ok": True, "skipped": True, "reason": "no_run_id"}
    try:
        eng = get_engine()
        now = _now_iso()
        tot = total_stages(agent_type)
        with eng.connect() as conn:
            is_sqlite = conn.engine.dialect.name == "sqlite"
            conflict = "ON CONFLICT(run_id) DO UPDATE SET" if is_sqlite else "ON CONFLICT (run_id) DO UPDATE SET"
            conn.execute(
                text(
                    f"""
                    INSERT INTO agent_run_progress
                        (run_id, agent_type, scope_key, symbol, user_id, status,
                         total_stages, started_at, updated_at)
                    VALUES (:run_id, :atype, :scope, :symbol, :user_id, 'queued',
                            :tot, :now, :now)
                    {conflict}
                        agent_type = excluded.agent_type,
                        scope_key  = excluded.scope_key,
                        symbol     = excluded.symbol,
                        user_id    = excluded.user_id,
                        total_stages = excluded.total_stages,
                        updated_at = excluded.updated_at
                    """
                    if is_sqlite
                    else f"""
                    INSERT INTO agent_run_progress
                        (run_id, agent_type, scope_key, symbol, user_id, status,
                         total_stages, started_at, updated_at)
                    VALUES (:run_id, :atype, :scope, :symbol, :user_id, 'queued',
                            :tot, :now, :now)
                    {conflict}
                        agent_type = EXCLUDED.agent_type,
                        scope_key  = EXCLUDED.scope_key,
                        symbol     = EXCLUDED.symbol,
                        user_id    = EXCLUDED.user_id,
                        total_stages = EXCLUDED.total_stages,
                        updated_at = EXCLUDED.updated_at
                    """
                ),
                {
                    "run_id": run_id,
                    "atype": agent_type,
                    "scope": scope_key,
                    "symbol": (symbol or "").upper() or None,
                    "user_id": user_id,
                    "tot": tot,
                    "now": now,
                },
            )
            conn.commit()
        return {"ok": True, "run_id": run_id}
    except Exception as e:
        log.warning("agent_progress.start_run(%s) failed: %s", run_id, e)
        return {"ok": False, "error": str(e)}


def emit_stage(
    run_id: str | None,
    stage_index: int,
    stage_name: str,
    detail: str | None = None,
) -> dict:
    """Advance the visible stage. Marks all earlier stages complete and flips
    status queued→running on first call. Forward-only (never regresses)."""
    if not run_id:
        return {"ok": True, "skipped": True, "reason": "no_run_id"}
    try:
        eng = get_engine()
        now = _now_iso()
        with eng.connect() as conn:
            row = conn.execute(
                text(
                    "SELECT current_stage_index, completed_stages_json, status "
                    "FROM agent_run_progress WHERE run_id = :rid"
                ),
                {"rid": run_id},
            ).fetchone()
            prev_index = None
            prev_completed: list[int] = []
            prev_status = "queued"
            if row is not None:
                prev_index = row[0]
                raw = row[1]
                if raw:
                    try:
                        loaded = json.loads(raw) if isinstance(raw, str) else raw
                        if isinstance(loaded, list):
                            prev_completed = [int(x) for x in loaded if x is not None]
                    except Exception:
                        prev_completed = []
                prev_status = row[2] or "queued"

            if prev_index is not None and stage_index < prev_index:
                if stage_index not in prev_completed:
                    prev_completed.append(stage_index)
                conn.execute(
                    text(
                        "UPDATE agent_run_progress SET "
                        "completed_stages_json = :completed, updated_at = :now "
                        "WHERE run_id = :rid"
                    ),
                    {"completed": json.dumps(sorted(set(prev_completed))), "now": now, "rid": run_id},
                )
                conn.commit()
                return {"ok": True, "run_id": run_id, "stage_index": prev_index, "advanced": False}

            new_completed = sorted(set(prev_completed + list(range(stage_index))))
            new_status = "running" if prev_status in ("queued", "running") else prev_status

            if row is None:
                conn.execute(
                    text(
                        """
                        INSERT INTO agent_run_progress
                            (run_id, agent_type, status, current_stage_index,
                             current_stage_name, completed_stages_json, detail,
                             started_at, updated_at)
                        VALUES (:rid, '', 'running', :idx, :name, :completed, :detail, :now, :now)
                        """
                    ),
                    {
                        "rid": run_id,
                        "idx": stage_index,
                        "name": stage_name,
                        "completed": json.dumps(new_completed),
                        "detail": (detail or "")[:500] or None,
                        "now": now,
                    },
                )
            else:
                conn.execute(
                    text(
                        "UPDATE agent_run_progress SET "
                        "current_stage_index = :idx, current_stage_name = :name, "
                        "completed_stages_json = :completed, status = :status, "
                        "detail = :detail, updated_at = :now WHERE run_id = :rid"
                    ),
                    {
                        "idx": stage_index,
                        "name": stage_name,
                        "completed": json.dumps(new_completed),
                        "status": new_status,
                        "detail": (detail or "")[:500] or None,
                        "now": now,
                        "rid": run_id,
                    },
                )
            conn.commit()
        return {"ok": True, "run_id": run_id, "stage_index": stage_index, "advanced": True}
    except Exception as e:
        log.warning("agent_progress.emit_stage(%s, %s) failed: %s", run_id, stage_index, e)
        return {"ok": False, "error": str(e)}


def mark_complete(run_id: str | None) -> dict:
    if not run_id:
        return {"ok": True, "skipped": True, "reason": "no_run_id"}
    try:
        eng = get_engine()
        now = _now_iso()
        with eng.connect() as conn:
            cur = conn.execute(
                text("SELECT agent_type, total_stages FROM agent_run_progress WHERE run_id = :rid"),
                {"rid": run_id},
            ).fetchone()
            tot = (cur[1] if cur and cur[1] else (total_stages(cur[0]) if cur else 0)) or 0
            last_name = ""
            stages = STAGES_BY_AGENT.get(cur[0] if cur else "") or []
            if stages:
                last_name = stages[-1]["name"]
            conn.execute(
                text(
                    "UPDATE agent_run_progress SET status = 'complete', "
                    "current_stage_index = :last, current_stage_name = :name, "
                    "completed_stages_json = :completed, updated_at = :now, finished_at = :now "
                    "WHERE run_id = :rid"
                ),
                {
                    "last": max(tot - 1, 0),
                    "name": last_name,
                    "completed": json.dumps(list(range(tot))),
                    "now": now,
                    "rid": run_id,
                },
            )
            conn.commit()
        return {"ok": True, "run_id": run_id}
    except Exception as e:
        log.warning("agent_progress.mark_complete(%s) failed: %s", run_id, e)
        return {"ok": False, "error": str(e)}


def mark_failed(run_id: str | None, reason: str | None = None) -> dict:
    if not run_id:
        return {"ok": True, "skipped": True, "reason": "no_run_id"}
    try:
        eng = get_engine()
        now = _now_iso()
        with eng.connect() as conn:
            conn.execute(
                text(
                    "UPDATE agent_run_progress SET status = 'failed', "
                    "error_reason = :reason, updated_at = :now, finished_at = :now "
                    "WHERE run_id = :rid"
                ),
                {"reason": (reason or "unknown")[:500], "now": now, "rid": run_id},
            )
            conn.commit()
        return {"ok": True, "run_id": run_id}
    except Exception as e:
        log.warning("agent_progress.mark_failed(%s) failed: %s", run_id, e)
        return {"ok": False, "error": str(e)}


# ── Read side ──────────────────────────────────────────────────────────


def get_progress(run_id: str) -> dict | None:
    """Return the latest progress snapshot for a run. None if no row."""
    try:
        eng = get_engine()
        with eng.connect() as conn:
            row = conn.execute(
                text(
                    "SELECT run_id, agent_type, scope_key, symbol, user_id, status, "
                    "current_stage_index, current_stage_name, completed_stages_json, "
                    "total_stages, detail, error_reason, started_at, updated_at, finished_at "
                    "FROM agent_run_progress WHERE run_id = :rid"
                ),
                {"rid": run_id},
            ).fetchone()
        if row is None:
            return None
        completed_raw = row[8]
        completed: list[int] = []
        if completed_raw:
            try:
                loaded = json.loads(completed_raw) if isinstance(completed_raw, str) else completed_raw
                if isinstance(loaded, list):
                    completed = [int(x) for x in loaded if x is not None]
            except Exception:
                completed = []
        agent_type = row[1] or ""
        tot = row[9] or total_stages(agent_type)
        return {
            "run_id": row[0],
            "agent_type": agent_type,
            "scope_key": row[2],
            "symbol": row[3],
            "user_id": row[4],
            "status": row[5],
            "current_stage_index": row[6],
            "current_stage_name": row[7],
            "completed_stage_indices": completed,
            "detail": row[10],
            "error_reason": row[11],
            "started_at": str(row[12]) if row[12] else None,
            "updated_at": str(row[13]) if row[13] else None,
            "finished_at": str(row[14]) if row[14] else None,
            "total_stages": tot,
            "stages": stages_reference(agent_type),
        }
    except Exception as e:
        log.warning("agent_progress.get_progress(%s) failed: %s", run_id, e)
        return None

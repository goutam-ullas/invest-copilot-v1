"""analyst_progress — per-run stage tracker for the Lead Analyst loop.

2026-05-20 — Phase B of the deep-research UX rework. Writes to the
`analyst_run_progress` table (migration v20260520_0140) so the frontend
can render a stage-by-stage checklist during the 2–7 minute LA wait.

Public surface (all return ``{"ok": bool, ...}`` or ``dict | None``,
never raise):

- ``start_run(run_id, symbol, user_id=None)`` — call right after the LA
  job is enqueued via durable_jobs.queue.submit(). Creates the row in
  status='queued' so the frontend can show "queued" framing on its
  very first /analyst/progress poll, even if the worker hasn't picked
  the job up yet.
- ``emit_stage(run_id, stage_index, stage_name)`` — called by
  lead_analyst.py before each tool dispatch. The first call also
  flips status from 'queued' to 'running'.
- ``mark_complete(run_id)`` — called when ``finalize_report`` succeeds.
- ``mark_failed(run_id, reason)`` — called on terminal errors.
- ``get_progress(run_id) -> dict | None`` — read-side; powers the
  ``GET /analyst/progress/{run_id}`` endpoint.

Stage definitions (canonical mapping from LA tool names to user-facing
labels) live here so backend instrumentation + frontend rendering stay
in lock-step. The frontend mirrors STAGES via the
``/analyst/progress/stages`` reference endpoint (Phase B.4 adds it) so
the labels don't need to be duplicated in TS.
"""

from __future__ import annotations

import json
import logging
import threading
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text

from ..db import get_engine
from .expectations import read_pref

log = logging.getLogger(__name__)


# ── Thread-local run_id context ────────────────────────────────────────
# durable_jobs._target sets this before invoking the queued fn so the
# Lead Analyst loop can emit stage events without needing the run_id
# threaded through every intermediate function signature. The frontend
# polls /analyst/progress/{run_id} where run_id is the same value
# returned by queue.submit() in ensure_analysis_for_click.

_thread_local = threading.local()


def set_current_run_id(run_id: str | None) -> None:
    """Set the run_id for the current thread. Called by the queue
    worker (durable_jobs._target) before invoking the queued fn.
    Cleared with None after the fn returns."""
    _thread_local.run_id = run_id


def get_current_run_id() -> str | None:
    """Read the run_id for the current thread. Returns None when called
    outside a queued-job context (tests, direct API calls, etc.) — in
    which case the progress write functions safely no-op."""
    return getattr(_thread_local, "run_id", None)


# ── Stage catalogue ───────────────────────────────────────────────────
#
# Order tracks the SIX-stage sequence in lead_analyst.py's system prompt.
# Reconciled 2026-08-29, when three lists disagreed: this one carried
# `reconcile_scenario_methods` (since removed with the blend it served) and
# omitted `submit_narrative_sensitivity`, which IS enforced — so an agent doing
# that work advanced no visible stage at all. It still maps the legacy
# `run_custom_dcf`, deliberately, for LA_SCENARIO_PIPELINE=0 runs.
#
# It drives a user-visible progress bar, mirrored verbatim in
# apps/web/src/lib/client.ts, so changing an index renumbers what a user sees
# mid-analysis. Tool names that aren't user-meaningful
# (e.g. internal helper tools) are not registered — they don't advance
# the visible stage. Repeated tools (run_scenario_valuation ×3) keep the
# stage on the same index until a later-stage tool fires.

STAGES: list[dict[str, Any]] = [
    {"index": 0, "name": "understand_symbol", "label": "Reading the business"},
    {"index": 1, "name": "propose_scenarios", "label": "Drafting bull / base / bear cases"},
    {"index": 2, "name": "run_scenario_valuation", "label": "Running DCF + Forward P/E + peer multiples"},
    {"index": 3, "name": "run_scenario_stress", "label": "Stress-testing assumptions"},
    {"index": 4, "name": "submit_valuation_scorecard", "label": "Bear vs bull pressure test"},
    {"index": 5, "name": "finalize_report", "label": "Writing the thesis"},
]

# Some tool names share a stage with a primary tool (e.g. adversarial +
# bull_champion are part of the "Bear vs bull pressure test" stage with
# submit_valuation_scorecard). Map them to the same index so the agent
# calling either advances the visible stage correctly.
TOOL_TO_STAGE_INDEX: dict[str, int] = {
    "understand_symbol": 0,
    "propose_scenarios": 1,
    "run_scenario_valuation": 2,
    "run_custom_dcf": 2,             # legacy / pre-scenario pipeline
    "run_scenario_stress": 3,
    "deep_comps": 3,                 # alternative to stress
    "submit_valuation_scorecard": 4,
    "adversarial_challenge": 4,
    "bull_champion": 4,
    # submit_narrative_sensitivity was ABSENT from this map, so an agent doing
    # that work advanced no visible stage. It is the third of the stage's three
    # required outputs and IS genuinely enforced, in _handle_finalize_report --
    # unlike two tools this list used to carry.
    "submit_narrative_sensitivity": 4,
    "finalize_report": 5,
}


def stage_index_for_tool(tool_name: str) -> int | None:
    """Map a tool name to its user-facing stage index. Unknown tools
    return None so callers can no-op rather than mis-advance the bar."""
    if not tool_name:
        return None
    return TOOL_TO_STAGE_INDEX.get(tool_name)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


# ── Write side ────────────────────────────────────────────────────────


def start_run(run_id: str | None, symbol: str, user_id: str | None = None) -> dict:
    """Create the progress row when a new LA run is enqueued. No-op on
    falsy run_id (some test paths skip the queue). Idempotent — re-call
    with the same run_id updates `started_at` without raising."""
    if not run_id:
        return {"ok": True, "skipped": True, "reason": "no_run_id"}
    try:
        eng = get_engine()
        now = _now_iso()
        with eng.connect() as conn:
            is_sqlite = conn.engine.dialect.name == "sqlite"
            if is_sqlite:
                conn.execute(
                    text(
                        """
                        INSERT INTO analyst_run_progress
                            (run_id, symbol, user_id, status, started_at, updated_at)
                        VALUES (:run_id, :symbol, :user_id, 'queued', :now, :now)
                        ON CONFLICT(run_id) DO UPDATE SET
                            symbol = excluded.symbol,
                            user_id = excluded.user_id,
                            updated_at = excluded.updated_at
                        """
                    ),
                    {"run_id": run_id, "symbol": (symbol or "").upper(), "user_id": user_id, "now": now},
                )
            else:
                conn.execute(
                    text(
                        """
                        INSERT INTO analyst_run_progress
                            (run_id, symbol, user_id, status, started_at, updated_at)
                        VALUES (:run_id, :symbol, :user_id, 'queued', :now, :now)
                        ON CONFLICT (run_id) DO UPDATE SET
                            symbol = EXCLUDED.symbol,
                            user_id = EXCLUDED.user_id,
                            updated_at = EXCLUDED.updated_at
                        """
                    ),
                    {"run_id": run_id, "symbol": (symbol or "").upper(), "user_id": user_id, "now": now},
                )
            conn.commit()
        return {"ok": True, "run_id": run_id}
    except Exception as e:
        log.warning("analyst_progress.start_run(%s) failed: %s", run_id, e)
        return {"ok": False, "error": str(e)}


def emit_stage(run_id: str | None, stage_index: int, stage_name: str) -> dict:
    """Advance the visible stage. Adds the stage to `completed_stages_json`
    on the next call (i.e. each stage is marked complete when a *later*
    stage fires), and flips status from 'queued' to 'running' on the
    first call."""
    if not run_id:
        return {"ok": True, "skipped": True, "reason": "no_run_id"}
    try:
        eng = get_engine()
        now = _now_iso()
        with eng.connect() as conn:
            row = conn.execute(
                text(
                    "SELECT current_stage_index, completed_stages_json, status "
                    "FROM analyst_run_progress WHERE run_id = :rid"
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

            # Guard: only advance forward. If a tool out-of-order fires
            # (very rare, but the agent can retry tools), keep the bar
            # at the highest index seen so far. This prevents the UI
            # from appearing to "regress".
            if prev_index is not None and stage_index < prev_index:
                # Out-of-order; still mark the older stage as completed
                # but don't move the current pointer back.
                if stage_index not in prev_completed:
                    prev_completed.append(stage_index)
                conn.execute(
                    text(
                        "UPDATE analyst_run_progress SET "
                        "completed_stages_json = :completed, updated_at = :now "
                        "WHERE run_id = :rid"
                    ),
                    {
                        "completed": json.dumps(sorted(set(prev_completed))),
                        "now": now,
                        "rid": run_id,
                    },
                )
                conn.commit()
                return {"ok": True, "run_id": run_id, "stage_index": prev_index, "advanced": False}

            # Mark all stages strictly below the new index as completed.
            new_completed = sorted(set(prev_completed + list(range(stage_index))))
            new_status = "running" if prev_status in ("queued", "running") else prev_status

            if row is None:
                # First emit but start_run wasn't called — create the
                # row defensively so we don't drop the signal.
                conn.execute(
                    text(
                        """
                        INSERT INTO analyst_run_progress
                            (run_id, symbol, status, current_stage_index,
                             current_stage_name, completed_stages_json,
                             started_at, updated_at)
                        VALUES (:rid, :sym, 'running', :idx, :name, :completed, :now, :now)
                        """
                    ),
                    {
                        "rid": run_id,
                        "sym": "",  # symbol unknown here; start_run should have set it
                        "idx": stage_index,
                        "name": stage_name,
                        "completed": json.dumps(new_completed),
                        "now": now,
                    },
                )
            else:
                conn.execute(
                    text(
                        "UPDATE analyst_run_progress SET "
                        "current_stage_index = :idx, "
                        "current_stage_name = :name, "
                        "completed_stages_json = :completed, "
                        "status = :status, "
                        "updated_at = :now "
                        "WHERE run_id = :rid"
                    ),
                    {
                        "idx": stage_index,
                        "name": stage_name,
                        "completed": json.dumps(new_completed),
                        "status": new_status,
                        "now": now,
                        "rid": run_id,
                    },
                )
            conn.commit()
        return {"ok": True, "run_id": run_id, "stage_index": stage_index, "advanced": True}
    except Exception as e:
        log.warning("analyst_progress.emit_stage(%s, %s) failed: %s", run_id, stage_index, e)
        return {"ok": False, "error": str(e)}


def mark_complete(run_id: str | None) -> dict:
    """Terminal-success transition. Stamps `finished_at` and sets all
    7 stages complete so the frontend can render the final ✓-check."""
    if not run_id:
        return {"ok": True, "skipped": True, "reason": "no_run_id"}
    try:
        eng = get_engine()
        now = _now_iso()
        all_complete = json.dumps(list(range(len(STAGES))))
        with eng.connect() as conn:
            conn.execute(
                text(
                    "UPDATE analyst_run_progress SET "
                    "status = 'complete', "
                    "current_stage_index = :last, "
                    "current_stage_name = :name, "
                    "completed_stages_json = :completed, "
                    "updated_at = :now, "
                    "finished_at = :now "
                    "WHERE run_id = :rid"
                ),
                {
                    "last": len(STAGES) - 1,
                    "name": STAGES[-1]["name"],
                    "completed": all_complete,
                    "now": now,
                    "rid": run_id,
                },
            )
            conn.commit()
        return {"ok": True, "run_id": run_id}
    except Exception as e:
        log.warning("analyst_progress.mark_complete(%s) failed: %s", run_id, e)
        return {"ok": False, "error": str(e)}


def mark_failed(run_id: str | None, reason: str | None = None) -> dict:
    """Terminal-failure transition. Stores the reason so the frontend can
    surface a real error message instead of a generic timeout."""
    if not run_id:
        return {"ok": True, "skipped": True, "reason": "no_run_id"}
    try:
        eng = get_engine()
        now = _now_iso()
        with eng.connect() as conn:
            conn.execute(
                text(
                    "UPDATE analyst_run_progress SET "
                    "status = 'failed', "
                    "error_reason = :reason, "
                    "updated_at = :now, "
                    "finished_at = :now "
                    "WHERE run_id = :rid"
                ),
                {"reason": (reason or "unknown")[:500], "now": now, "rid": run_id},
            )
            conn.commit()
        return {"ok": True, "run_id": run_id}
    except Exception as e:
        log.warning("analyst_progress.mark_failed(%s) failed: %s", run_id, e)
        return {"ok": False, "error": str(e)}


# ── Read side ─────────────────────────────────────────────────────────


def reconcile_progress(
    run_id: str | None,
    symbol: str | None,
    status: str | None,
    started_at: Any,
) -> str:
    """Self-heal a non-terminal progress row against verdict existence.

    If a Lead Analyst verdict for `symbol` was written at/after this run
    started, the run is effectively done — mark the row complete and return
    'complete'. Prevents the UI showing "stuck" when the result actually exists
    (e.g. a worker restart orphaned the row before its completion hook ran).
    Genuinely in-flight runs (no verdict yet) are left untouched. Never raises.
    """
    if status not in ("queued", "running") or not run_id or not symbol or not started_at:
        return status or "queued"
    try:
        eng = get_engine()
        with eng.connect() as conn:
            row = conn.execute(
                text(
                    "SELECT 1 FROM analyst_research "
                    f"WHERE symbol = :sym AND {read_pref.mv_filter()} "
                    "AND created_at >= :started LIMIT 1"
                ),
                {"sym": str(symbol).upper(), "started": started_at},
            ).fetchone()
        if row is not None:
            mark_complete(run_id)
            return "complete"
    except Exception as e:
        log.debug("analyst_progress.reconcile_progress(%s) failed: %s", run_id, e)
    return status


def get_progress(run_id: str) -> dict | None:
    """Return the latest progress snapshot for a run. Returns None if
    no row exists (e.g. run pre-dates this instrumentation)."""
    try:
        eng = get_engine()
        with eng.connect() as conn:
            row = conn.execute(
                text(
                    "SELECT run_id, symbol, user_id, status, "
                    "current_stage_index, current_stage_name, "
                    "completed_stages_json, error_reason, "
                    "started_at, updated_at, finished_at "
                    "FROM analyst_run_progress WHERE run_id = :rid"
                ),
                {"rid": run_id},
            ).fetchone()
        if row is None:
            return None
        completed_raw = row[6]
        completed: list[int] = []
        if completed_raw:
            try:
                loaded = json.loads(completed_raw) if isinstance(completed_raw, str) else completed_raw
                if isinstance(loaded, list):
                    completed = [int(x) for x in loaded if x is not None]
            except Exception:
                completed = []
        started_at = row[8]
        finished_at = row[10]
        # Self-heal: if the verdict already landed, don't keep reporting
        # 'queued'/'running' (a worker restart can orphan the row before its
        # completion hook fires — the "stuck" case).
        status = row[3]
        if status in ("queued", "running"):
            _eff = reconcile_progress(row[0], row[1], status, started_at)
            if _eff != status:
                status = _eff
                finished_at = finished_at or datetime.now(timezone.utc)
        elapsed_sec: float | None = None
        try:
            if started_at:
                start_dt = (
                    datetime.fromisoformat(started_at)
                    if isinstance(started_at, str)
                    else started_at
                )
                end_dt = (
                    datetime.fromisoformat(finished_at)
                    if isinstance(finished_at, str) and finished_at
                    else (finished_at if finished_at else datetime.now(timezone.utc))
                )
                if start_dt.tzinfo is None:
                    start_dt = start_dt.replace(tzinfo=timezone.utc)
                if hasattr(end_dt, "tzinfo") and end_dt.tzinfo is None:
                    end_dt = end_dt.replace(tzinfo=timezone.utc)
                elapsed_sec = (end_dt - start_dt).total_seconds()
        except Exception:
            elapsed_sec = None
        return {
            "run_id": row[0],
            "symbol": row[1],
            "user_id": row[2],
            "status": status,
            "current_stage_index": row[4],
            "current_stage_name": row[5],
            "completed_stage_indices": completed,
            "error_reason": row[7],
            "started_at": str(started_at) if started_at else None,
            "updated_at": str(row[9]) if row[9] else None,
            "finished_at": str(finished_at) if finished_at else None,
            "elapsed_sec": elapsed_sec,
            "total_stages": len(STAGES),
        }
    except Exception as e:
        log.warning("analyst_progress.get_progress(%s) failed: %s", run_id, e)
        return None


def reconcile_stale_progress(max_age_minutes: int = 20) -> dict:
    """Sweep non-terminal progress rows older than `max_age_minutes` that the
    read-path reconcile never touched (no one polled them): mark complete if a
    verdict landed, else failed. Belt-and-suspenders for orphaned rows. Never
    raises."""
    try:
        from datetime import timedelta
        cutoff = (datetime.now(timezone.utc) - timedelta(minutes=max_age_minutes)).isoformat()
        eng = get_engine()
        with eng.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT run_id, symbol, status, started_at "
                    "FROM analyst_run_progress "
                    "WHERE status IN ('queued', 'running') AND started_at < :cutoff "
                    "LIMIT 200"
                ),
                {"cutoff": cutoff},
            ).fetchall()
        completed = failed = 0
        for r in rows:
            if reconcile_progress(r[0], r[1], r[2], r[3]) == "complete":
                completed += 1
            else:
                mark_failed(r[0], "run did not finish (stale sweep)")
                failed += 1
        return {"ok": True, "swept": len(rows), "completed": completed, "failed": failed}
    except Exception as e:
        log.warning("analyst_progress.reconcile_stale_progress failed: %s", e)
        return {"ok": False, "error": str(e)}


def stages_reference() -> list[dict[str, Any]]:
    """Read-only canonical stage list. Powers ``GET /analyst/progress/
    stages`` so the frontend doesn't duplicate the labels."""
    return [dict(s) for s in STAGES]

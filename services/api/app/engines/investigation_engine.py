"""
Investigation Engine — CRUD for the portfolio analysis workspace.

First-class objects: investigations, findings, analysis_runs, change_sets.
These form the reasoning layer (L4) between the analytics engine and the agent.

All functions return {"ok": bool, ...} or dict | None. Never raise.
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

log = logging.getLogger(__name__)

WORKSPACE_ENABLED = os.getenv("WORKSPACE_ENABLED", "1").lower() in ("1", "true", "yes")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _uuid() -> str:
    return str(uuid.uuid4())


def _json_dumps(obj: Any) -> str | None:
    if obj is None:
        return None
    return json.dumps(obj, default=str)


def _json_loads(val: str | dict | None) -> Any:
    if val is None:
        return None
    if isinstance(val, dict):
        return val
    if isinstance(val, list):
        return val
    try:
        return json.loads(val)
    except Exception:
        return val


# ---------------------------------------------------------------------------
# Investigations
# ---------------------------------------------------------------------------

def create_investigation(
    user_id: str,
    title: str,
    question: str | None = None,
    investigation_type: str = "custom",
    scope: dict | None = None,
    source: str = "user",
    parent_id: str | None = None,
    priority: str = "normal",
) -> dict:
    """Create a new investigation. Returns {"ok": True, "investigation_id": "..."}."""
    if not WORKSPACE_ENABLED:
        return {"ok": True, "skipped": True, "reason": "workspace_disabled"}
    try:
        inv_id = _uuid()
        now = _now()
        eng = get_engine()
        with eng.connect() as conn:
            conn.execute(text("""
                INSERT INTO investigations
                    (investigation_id, user_id, title, question, status,
                     investigation_type, scope_json, priority, source, parent_id,
                     created_at, updated_at)
                VALUES
                    (:inv_id, :uid, :title, :question, 'open',
                     :inv_type, :scope, :priority, :source, :parent_id,
                     :now, :now)
            """), {
                "inv_id": inv_id, "uid": user_id, "title": title,
                "question": question, "inv_type": investigation_type,
                "scope": _json_dumps(scope), "priority": priority,
                "source": source, "parent_id": parent_id, "now": now,
            })
            conn.commit()
        return {"ok": True, "investigation_id": inv_id}
    except Exception as e:
        log.exception("create_investigation failed: %s", e)
        return {"ok": False, "error": str(e)}


def get_investigation(investigation_id: str) -> dict | None:
    """Return a single investigation by ID, or None."""
    try:
        eng = get_engine()
        with eng.connect() as conn:
            row = conn.execute(text("""
                SELECT * FROM investigations WHERE investigation_id = :inv_id
            """), {"inv_id": investigation_id}).mappings().first()
        if row is None:
            return None
        result = dict(row)
        for col in ("scope_json", "conclusion_json"):
            result[col] = _json_loads(result.get(col))
        return result
    except Exception as e:
        log.warning("get_investigation(%s) failed: %s", investigation_id, e)
        return None


def list_investigations(
    user_id: str,
    status: str | None = None,
    limit: int = 20,
) -> list[dict]:
    """List investigations for a user, optionally filtered by status."""
    try:
        eng = get_engine()
        with eng.connect() as conn:
            if status:
                rows = conn.execute(text("""
                    SELECT * FROM investigations
                    WHERE user_id = :uid AND status = :status
                    ORDER BY updated_at DESC
                    LIMIT :lim
                """), {"uid": user_id, "status": status, "lim": limit}).mappings().all()
            else:
                rows = conn.execute(text("""
                    SELECT * FROM investigations
                    WHERE user_id = :uid
                    ORDER BY updated_at DESC
                    LIMIT :lim
                """), {"uid": user_id, "lim": limit}).mappings().all()
        results = []
        for row in rows:
            d = dict(row)
            for col in ("scope_json", "conclusion_json"):
                d[col] = _json_loads(d.get(col))
            results.append(d)
        return results
    except Exception as e:
        log.warning("list_investigations(%s) failed: %s", user_id, e)
        return []


def update_investigation(investigation_id: str, **kwargs) -> dict:
    """Update investigation fields. Allowed: status, title, priority, conclusion, conclusion_json."""
    allowed = {"status", "title", "priority", "conclusion", "conclusion_json"}
    updates = {k: v for k, v in kwargs.items() if k in allowed}
    if not updates:
        return {"ok": True, "changed": False}
    try:
        eng = get_engine()
        sets = []
        params: dict[str, Any] = {"inv_id": investigation_id, "now": _now()}
        for k, v in updates.items():
            if k == "conclusion_json":
                params[k] = _json_dumps(v)
            else:
                params[k] = v
            sets.append(f"{k} = :{k}")
        sets.append("updated_at = :now")
        if updates.get("status") == "concluded":
            sets.append("concluded_at = :now")
        set_clause = ", ".join(sets)
        with eng.connect() as conn:
            conn.execute(text(f"""
                UPDATE investigations SET {set_clause}
                WHERE investigation_id = :inv_id
            """), params)
            conn.commit()
        return {"ok": True, "changed": True}
    except Exception as e:
        log.exception("update_investigation failed: %s", e)
        return {"ok": False, "error": str(e)}


def conclude_investigation(
    investigation_id: str,
    conclusion: str,
    conclusion_json: dict | None = None,
) -> dict:
    """Conclude an investigation with a summary."""
    return update_investigation(
        investigation_id,
        status="concluded",
        conclusion=conclusion,
        conclusion_json=conclusion_json,
    )


# ---------------------------------------------------------------------------
# Findings
# ---------------------------------------------------------------------------

def create_finding(
    user_id: str,
    finding_type: str,
    severity: str,
    title: str,
    description: str | None = None,
    symbols: list[str] | str | None = None,
    drivers: list[dict] | None = None,
    evidence: list[dict] | None = None,
    next_investigations: list[dict] | None = None,
    investigation_id: str | None = None,
) -> dict:
    """Create a structured finding. Returns {"ok": True, "finding_id": "..."}."""
    if not WORKSPACE_ENABLED:
        return {"ok": True, "skipped": True, "reason": "workspace_disabled"}
    try:
        fid = _uuid()
        now = _now()
        sym_str = ",".join(symbols) if isinstance(symbols, list) else symbols
        eng = get_engine()
        with eng.connect() as conn:
            conn.execute(text("""
                INSERT INTO findings
                    (finding_id, investigation_id, user_id, finding_type, severity,
                     title, description, symbols, drivers_json, evidence_json,
                     next_investigations_json, status, created_at, updated_at)
                VALUES
                    (:fid, :inv_id, :uid, :ftype, :sev,
                     :title, :desc, :symbols, :drivers, :evidence,
                     :next_inv, 'active', :now, :now)
            """), {
                "fid": fid, "inv_id": investigation_id, "uid": user_id,
                "ftype": finding_type, "sev": severity, "title": title,
                "desc": description, "symbols": sym_str,
                "drivers": _json_dumps(drivers), "evidence": _json_dumps(evidence),
                "next_inv": _json_dumps(next_investigations), "now": now,
            })
            conn.commit()
        return {"ok": True, "finding_id": fid}
    except Exception as e:
        log.exception("create_finding failed: %s", e)
        return {"ok": False, "error": str(e)}


def supersede_old_findings(investigation_id: str, finding_type: str) -> None:
    """Mark existing active findings of the same type as superseded before creating new ones."""
    try:
        eng = get_engine()
        with eng.connect() as conn:
            conn.execute(text("""
                UPDATE findings SET status = 'superseded', updated_at = :now
                WHERE investigation_id = :inv AND finding_type = :ftype AND status = 'active'
            """), {"inv": investigation_id, "ftype": finding_type, "now": _now()})
            conn.commit()
    except Exception:
        pass  # best-effort


def list_findings(
    user_id: str,
    investigation_id: str | None = None,
    status: str = "active",
    severity: str | None = None,
    limit: int = 50,
) -> list[dict]:
    """List findings for a user, optionally filtered."""
    try:
        eng = get_engine()
        conditions = ["user_id = :uid"]
        params: dict[str, Any] = {"uid": user_id, "lim": limit}
        if investigation_id:
            conditions.append("investigation_id = :inv_id")
            params["inv_id"] = investigation_id
        if status:
            conditions.append("status = :status")
            params["status"] = status
        if severity:
            conditions.append("severity = :sev")
            params["sev"] = severity
        where = " AND ".join(conditions)
        with eng.connect() as conn:
            rows = conn.execute(text(f"""
                SELECT * FROM findings
                WHERE {where}
                ORDER BY
                    CASE severity
                        WHEN 'critical' THEN 0
                        WHEN 'warning' THEN 1
                        WHEN 'info' THEN 2
                        WHEN 'positive' THEN 3
                        ELSE 4
                    END,
                    updated_at DESC
                LIMIT :lim
            """), params).mappings().all()
        results = []
        for row in rows:
            d = dict(row)
            for col in ("drivers_json", "evidence_json", "next_investigations_json"):
                d[col] = _json_loads(d.get(col))
            results.append(d)
        return results
    except Exception as e:
        log.warning("list_findings(%s) failed: %s", user_id, e)
        return []


def acknowledge_finding(finding_id: str) -> dict:
    """Mark a finding as acknowledged."""
    return _update_finding_status(finding_id, "acknowledged")


def dismiss_finding(finding_id: str) -> dict:
    """Dismiss a finding."""
    return _update_finding_status(finding_id, "dismissed")


def _update_finding_status(finding_id: str, status: str) -> dict:
    try:
        eng = get_engine()
        with eng.connect() as conn:
            conn.execute(text("""
                UPDATE findings SET status = :status, updated_at = :now
                WHERE finding_id = :fid
            """), {"fid": finding_id, "status": status, "now": _now()})
            conn.commit()
        return {"ok": True}
    except Exception as e:
        log.warning("update_finding_status(%s) failed: %s", finding_id, e)
        return {"ok": False, "error": str(e)}


# ---------------------------------------------------------------------------
# Analysis Runs
# ---------------------------------------------------------------------------

def record_analysis_run(
    user_id: str,
    tool_name: str,
    input_json: dict,
    output_json: dict,
    duration_ms: int = 0,
    investigation_id: str | None = None,
    status: str = "completed",
    error: str | None = None,
) -> dict:
    """Persist a copilot tool execution. Returns {"ok": True, "run_id": "..."}."""
    if not WORKSPACE_ENABLED:
        return {"ok": True, "skipped": True, "reason": "workspace_disabled"}
    try:
        rid = _uuid()
        eng = get_engine()
        with eng.connect() as conn:
            conn.execute(text("""
                INSERT INTO analysis_runs
                    (run_id, investigation_id, user_id, tool_name,
                     input_json, output_json, status, duration_ms, error, created_at)
                VALUES
                    (:rid, :inv_id, :uid, :tool,
                     :inp, :out, :status, :dur, :err, :now)
            """), {
                "rid": rid, "inv_id": investigation_id, "uid": user_id,
                "tool": tool_name, "inp": _json_dumps(input_json),
                "out": _json_dumps(output_json), "status": status,
                "dur": duration_ms, "err": error, "now": _now(),
            })
            conn.commit()
        return {"ok": True, "run_id": rid}
    except Exception as e:
        log.exception("record_analysis_run failed: %s", e)
        return {"ok": False, "error": str(e)}


def list_analysis_runs(
    user_id: str,
    investigation_id: str | None = None,
    tool_name: str | None = None,
    limit: int = 20,
) -> list[dict]:
    """List analysis runs, optionally filtered."""
    try:
        eng = get_engine()
        conditions = ["user_id = :uid"]
        params: dict[str, Any] = {"uid": user_id, "lim": limit}
        if investigation_id:
            conditions.append("investigation_id = :inv_id")
            params["inv_id"] = investigation_id
        if tool_name:
            conditions.append("tool_name = :tool")
            params["tool"] = tool_name
        where = " AND ".join(conditions)
        with eng.connect() as conn:
            rows = conn.execute(text(f"""
                SELECT run_id, investigation_id, user_id, tool_name,
                       status, duration_ms, findings_extracted, error, created_at
                FROM analysis_runs
                WHERE {where}
                ORDER BY created_at DESC
                LIMIT :lim
            """), params).mappings().all()
        return [dict(r) for r in rows]
    except Exception as e:
        log.warning("list_analysis_runs(%s) failed: %s", user_id, e)
        return []


def update_run_findings_count(run_id: str, count: int) -> None:
    """Update the findings_extracted count for a run."""
    try:
        eng = get_engine()
        with eng.connect() as conn:
            conn.execute(text("""
                UPDATE analysis_runs SET findings_extracted = :cnt WHERE run_id = :rid
            """), {"rid": run_id, "cnt": count})
            conn.commit()
    except Exception:
        pass  # best-effort


# ---------------------------------------------------------------------------
# Change Sets
# ---------------------------------------------------------------------------

def create_change_set(
    user_id: str,
    title: str | None,
    changes: list[dict],
    investigation_id: str | None = None,
) -> dict:
    """Create a hypothetical portfolio change set."""
    if not WORKSPACE_ENABLED:
        return {"ok": True, "skipped": True, "reason": "workspace_disabled"}
    try:
        csid = _uuid()
        now = _now()
        eng = get_engine()
        with eng.connect() as conn:
            conn.execute(text("""
                INSERT INTO change_sets
                    (change_set_id, investigation_id, user_id, title,
                     changes_json, status, created_at, updated_at)
                VALUES
                    (:csid, :inv_id, :uid, :title,
                     :changes, 'draft', :now, :now)
            """), {
                "csid": csid, "inv_id": investigation_id, "uid": user_id,
                "title": title, "changes": _json_dumps(changes), "now": now,
            })
            conn.commit()
        return {"ok": True, "change_set_id": csid}
    except Exception as e:
        log.exception("create_change_set failed: %s", e)
        return {"ok": False, "error": str(e)}


def evaluate_change_set(change_set_id: str) -> dict:
    """Evaluate a change set by running portfolio_what_if. Updates before/after/impact."""
    try:
        eng = get_engine()
        with eng.connect() as conn:
            row = conn.execute(text("""
                SELECT * FROM change_sets WHERE change_set_id = :csid
            """), {"csid": change_set_id}).mappings().first()
        if row is None:
            return {"ok": False, "error": "Change set not found"}

        changes = _json_loads(row["changes_json"])
        user_id = row["user_id"]

        from .copilot_tools import run_tool
        result = run_tool("portfolio_what_if", {"changes": changes}, user_id=user_id)
        what_if = result.get("result", {})

        with eng.connect() as conn:
            conn.execute(text("""
                UPDATE change_sets
                SET before_json = :before, after_json = :after,
                    impact_json = :impact, status = 'evaluated', updated_at = :now
                WHERE change_set_id = :csid
            """), {
                "csid": change_set_id,
                "before": _json_dumps(what_if.get("before")),
                "after": _json_dumps(what_if.get("after")),
                "impact": _json_dumps(what_if.get("delta")),
                "now": _now(),
            })
            conn.commit()
        return {"ok": True, "what_if": what_if}
    except Exception as e:
        log.exception("evaluate_change_set failed: %s", e)
        return {"ok": False, "error": str(e)}


def get_change_set(change_set_id: str) -> dict | None:
    """Get a single change set."""
    try:
        eng = get_engine()
        with eng.connect() as conn:
            row = conn.execute(text("""
                SELECT * FROM change_sets WHERE change_set_id = :csid
            """), {"csid": change_set_id}).mappings().first()
        if row is None:
            return None
        d = dict(row)
        for col in ("changes_json", "before_json", "after_json", "impact_json"):
            d[col] = _json_loads(d.get(col))
        return d
    except Exception as e:
        log.warning("get_change_set(%s) failed: %s", change_set_id, e)
        return None


def list_change_sets(
    user_id: str,
    investigation_id: str | None = None,
    status: str | None = None,
    limit: int = 20,
) -> list[dict]:
    """List change sets."""
    try:
        eng = get_engine()
        conditions = ["user_id = :uid"]
        params: dict[str, Any] = {"uid": user_id, "lim": limit}
        if investigation_id:
            conditions.append("investigation_id = :inv_id")
            params["inv_id"] = investigation_id
        if status:
            conditions.append("status = :status")
            params["status"] = status
        where = " AND ".join(conditions)
        with eng.connect() as conn:
            rows = conn.execute(text(f"""
                SELECT * FROM change_sets
                WHERE {where}
                ORDER BY updated_at DESC
                LIMIT :lim
            """), params).mappings().all()
        results = []
        for row in rows:
            d = dict(row)
            for col in ("changes_json", "before_json", "after_json", "impact_json"):
                d[col] = _json_loads(d.get(col))
            results.append(d)
        return results
    except Exception as e:
        log.warning("list_change_sets(%s) failed: %s", user_id, e)
        return []


# ---------------------------------------------------------------------------
# Investigation Recommender
# ---------------------------------------------------------------------------

def suggest_investigations(user_id: str, limit: int = 5) -> list[dict]:
    """
    Suggest investigations based on portfolio state and existing findings.
    Pure data logic — no LLM calls.
    """
    suggestions: list[dict] = []

    try:
        eng = get_engine()
        with eng.connect() as conn:
            # Check if user has any investigations
            inv_count = conn.execute(text(
                "SELECT COUNT(*) FROM investigations WHERE user_id = :uid"
            ), {"uid": user_id}).scalar() or 0

            if inv_count == 0:
                suggestions.append({
                    "title": "Portfolio Health Check",
                    "question": "Run a full diagnostic on my portfolio — concentration, risk, quality, and factor profile",
                    "investigation_type": "portfolio_health",
                    "priority": "high",
                    "reason": "No investigations yet — start with a comprehensive review",
                })

            # Check for critical/warning findings without follow-up
            critical_findings = conn.execute(text("""
                SELECT COUNT(*) FROM findings
                WHERE user_id = :uid AND status = 'active'
                  AND severity IN ('critical', 'warning')
            """), {"uid": user_id}).scalar() or 0

            if critical_findings > 0:
                suggestions.append({
                    "title": "Address Active Warnings",
                    "question": f"I have {critical_findings} active warnings — what should I prioritize?",
                    "investigation_type": "risk_exposure",
                    "priority": "high",
                    "reason": f"{critical_findings} unresolved critical/warning findings",
                })

            # Check for stale thesis (>30 days)
            try:
                stale_thesis = conn.execute(text("""
                    SELECT DISTINCT symbol FROM thesis_versions
                    WHERE user_id = :uid AND status = 'active'
                      AND created_at < :cutoff
                    LIMIT 3
                """), {
                    "uid": user_id,
                    "cutoff": datetime.now(timezone.utc).isoformat(),
                }).fetchall()
                for row in stale_thesis:
                    sym = row[0] if row else None
                    if sym:
                        suggestions.append({
                            "title": f"Thesis Review: {sym}",
                            "question": f"Review and update my investment thesis for {sym}",
                            "investigation_type": "thesis_challenge",
                            "priority": "normal",
                            "reason": f"Thesis for {sym} hasn't been updated recently",
                        })
            except Exception:
                pass  # thesis_versions table may not exist

            # Always suggest stress test if no recent runs
            try:
                recent_stress = conn.execute(text("""
                    SELECT COUNT(*) FROM analysis_runs
                    WHERE user_id = :uid AND tool_name = 'stress_test'
                      AND created_at > :cutoff
                """), {
                    "uid": user_id,
                    "cutoff": (datetime.now(timezone.utc)).isoformat(),
                }).scalar() or 0
                if recent_stress == 0:
                    suggestions.append({
                        "title": "Stress Test Your Holdings",
                        "question": "What happens to my portfolio in a market crash, tech crash, and recession?",
                        "investigation_type": "risk_exposure",
                        "priority": "normal",
                        "reason": "No recent stress test on record",
                    })
            except Exception:
                pass

    except Exception as e:
        log.warning("suggest_investigations(%s) failed: %s", user_id, e)
        # Return default suggestions on failure
        suggestions = [{
            "title": "Portfolio Health Check",
            "question": "Run a full diagnostic on my portfolio",
            "investigation_type": "portfolio_health",
            "priority": "high",
            "reason": "Start with a comprehensive review",
        }]

    return suggestions[:limit]

from __future__ import annotations

"""
Reanalysis manual-gate queue.

Event-driven reanalysis + net-new-eligible crons no longer auto-run the
Lead Analyst (Opus is ~$4-5/symbol; a backlog of triggered symbols hitting
at once produced large unattended spend). Instead they ENQUEUE candidates
here with the triggers that fired, and a human operator approves or
dismisses each from the founder dashboard. Approval enqueues a durable
Lead Analyst job on the operator-chosen model.

All entry points return {"ok": bool, ...} and never raise to the caller.
"""

import json
import logging
import os
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text

from ..db import get_engine
from ..llm.registry import DEFAULT_MODELS, resolve_llm

log = logging.getLogger(__name__)

# Operator picks "opus" (deep) or "sonnet" (~1/5 cost) per approval. Bind each
# label to an explicit model string — do NOT reuse the ambiguous
# LEAD_ANALYST_MODEL default (which may itself be set to sonnet in some envs),
# or the "opus" label could silently map to a non-opus model. Both overridable
# via dedicated env vars. Kept in step with DEFAULT_MODELS' deep/balanced tiers:
# these run the SAME Lead Analyst task as the scheduled path, so an operator-
# approved re-analysis must not silently be a generation behind it.
_MODEL_OPUS = os.getenv("LEAD_ANALYST_MODEL_OPUS", DEFAULT_MODELS["anthropic"]["deep"])
_MODEL_SONNET = os.getenv("LEAD_ANALYST_MODEL_SONNET",
                          DEFAULT_MODELS["anthropic"]["balanced"])


def _resolve_model(label: str | None) -> tuple[str, str]:
    """Map an operator label to (label, model_string). Defaults to opus."""
    lbl = (label or "opus").strip().lower()
    if lbl == "sonnet":
        return "sonnet", _MODEL_SONNET
    return "opus", _MODEL_OPUS


def _resolve_provider_choice(
    *,
    model: str | None,
    provider: str | None,
    tier: str | None,
    model_override: str | None,
) -> tuple[str, str, str, str]:
    legacy = (model or "").strip().lower()
    if legacy in ("opus", "sonnet") and not provider and not tier and not model_override:
        label, model_string = _resolve_model(legacy)
        return label, model_string, "anthropic", "deep" if label == "opus" else "balanced"

    base = resolve_llm("lead_analyst")
    p = (provider or base.provider or "anthropic").strip().lower()
    if p not in DEFAULT_MODELS:
        p = base.provider
    t = (tier or base.tier or "deep").strip().lower()
    if t not in DEFAULT_MODELS[p]:
        t = base.tier
    model_string = (model_override or "").strip() or DEFAULT_MODELS[p][t]
    return f"{p}:{t}", model_string, p, t


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _loads(v: Any) -> Any:
    if v is None:
        return None
    if isinstance(v, (dict, list)):
        return v
    try:
        return json.loads(v)
    except Exception:
        return None


def enqueue_candidates(
    candidates: list[str],
    triggers: dict[str, list[str]] | None,
    source: str = "event_driven",
    region: str = "us",
) -> dict:
    """Upsert pending queue rows for each candidate.

    `triggers` is the {trigger_name: [symbols...]} map from
    detect_reanalysis_candidates. For each candidate we store the subset of
    trigger names that fired for it. If a pending row already exists for the
    symbol+region we merge/refresh its triggers + detected_at rather than
    stacking duplicates (the partial unique index enforces one open row).
    """
    if not candidates:
        return {"ok": True, "enqueued": 0, "updated": 0}

    triggers = triggers or {}
    # Invert {trigger: [syms]} -> {sym: {trigger: [evidence-or-True]}}
    per_symbol: dict[str, dict[str, Any]] = {}
    for tname, syms in triggers.items():
        if not isinstance(syms, list):
            continue
        for s in syms:
            per_symbol.setdefault(s, {})[tname] = True

    enqueued = 0
    updated = 0
    try:
        eng = get_engine()
        with eng.connect() as conn:
            for sym in candidates:
                sym = (sym or "").strip().upper()
                if not sym:
                    continue
                trig = per_symbol.get(sym, {})
                trig_json = json.dumps(trig)
                existing = conn.execute(text(
                    "SELECT id FROM reanalysis_queue "
                    "WHERE symbol = :s AND region = :r AND status = 'pending' "
                    "LIMIT 1"
                ), {"s": sym, "r": region}).fetchone()
                if existing:
                    conn.execute(text(
                        "UPDATE reanalysis_queue "
                        "SET triggers = :t, detected_at = :now, source = :src, updated_at = :now "
                        "WHERE id = :id"
                    ), {"t": trig_json, "now": _now_iso(), "src": source, "id": existing[0]})
                    updated += 1
                else:
                    conn.execute(text(
                        "INSERT INTO reanalysis_queue "
                        "(symbol, region, source, triggers, status, detected_at) "
                        "VALUES (:s, :r, :src, :t, 'pending', :now)"
                    ), {"s": sym, "r": region, "src": source, "t": trig_json, "now": _now_iso()})
                    enqueued += 1
            conn.commit()
        log.info("reanalysis_queue: enqueued=%d updated=%d (source=%s)", enqueued, updated, source)
        return {"ok": True, "enqueued": enqueued, "updated": updated}
    except Exception as e:
        log.exception("reanalysis_queue.enqueue_candidates failed: %s", e)
        return {"ok": False, "error": str(e)}


# Queue sources that represent PROACTIVE screening candidates (we think these
# are worth analyzing) vs reactive event triggers (something changed on an
# existing name). The dashboard renders these as two separate views.
SCREENING_SOURCES = {"sonnet_prescreen", "new_eligible"}
EVENT_SOURCES = {"event_driven", "event_monitor"}


def _attach_sonnet_rank(conn, items: list[dict]) -> None:
    """For screening-sourced queue items, attach the latest Sonnet pre-screen
    verdict (view / conviction / upside%) so the dashboard can rank view 1 by
    Sonnet's own call. Mutates `items` in place. Never raises."""
    syms = sorted({it["symbol"] for it in items if it.get("source") in SCREENING_SOURCES})
    if not syms:
        return
    try:
        ph = ", ".join(f":s{i}" for i in range(len(syms)))
        params = {f"s{i}": s for i, s in enumerate(syms)}
        rows = conn.execute(text(
            f"SELECT symbol, view, conviction, target_range, price_snapshot, run_ts "
            f"FROM analyst_research "
            f"WHERE model_version = 'lead_analyst:sonnet:v1' AND symbol IN ({ph}) "
            f"ORDER BY run_ts DESC"
        ), params).fetchall()
        latest: dict[str, dict] = {}
        for r in rows:
            m = r._mapping
            if m["symbol"] in latest:
                continue  # rows are newest-first; keep the first per symbol
            tr = _loads(m["target_range"]) or {}
            ps = _loads(m["price_snapshot"]) or {}
            tb, px = tr.get("target_base"), ps.get("price")
            # Upside to the central (base) target, as a clean percent. We do NOT
            # read the persisted `upside_pct` column — it stores a fraction off
            # the probability-weighted EXPECTED price (a different, easily
            # mis-scaled number); computing from target_base is unambiguous.
            upside = None
            if isinstance(tb, (int, float)) and isinstance(px, (int, float)) and px > 0:
                upside = round((tb - px) / px * 100.0, 1)
            latest[m["symbol"]] = {
                "view": m["view"], "conviction": m["conviction"], "upside_pct": upside,
            }
        for it in items:
            if it.get("source") in SCREENING_SOURCES and it["symbol"] in latest:
                s = latest[it["symbol"]]
                it["sonnet_view"] = s["view"]
                it["sonnet_conviction"] = s["conviction"]
                it["sonnet_upside_pct"] = s["upside_pct"]
    except Exception as e:
        log.warning("reanalysis_queue: sonnet-rank enrichment failed: %s", e)


def list_queue(status: str = "pending", region: str | None = None, limit: int = 200) -> dict:
    """Return queue rows (newest first). status='all' returns everything."""
    try:
        eng = get_engine()
        clauses = []
        params: dict[str, Any] = {"lim": int(limit)}
        if status and status != "all":
            clauses.append("status = :st")
            params["st"] = status
        if region:
            clauses.append("region = :rg")
            params["rg"] = region
        where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        with eng.connect() as conn:
            rows = conn.execute(text(
                f"SELECT id, symbol, region, source, triggers, status, detected_at, "
                f"decided_at, decided_by, model_used, run_id, result "
                f"FROM reanalysis_queue {where} "
                f"ORDER BY detected_at DESC LIMIT :lim"
            ), params).fetchall()
        out = []
        for r in rows:
            m = r._mapping
            out.append({
                "id": m["id"],
                "symbol": m["symbol"],
                "region": m["region"],
                "source": m["source"],
                "triggers": _loads(m["triggers"]) or {},
                "trigger_names": sorted((_loads(m["triggers"]) or {}).keys()),
                "status": m["status"],
                "detected_at": str(m["detected_at"]) if m["detected_at"] else None,
                "decided_at": str(m["decided_at"]) if m["decided_at"] else None,
                "decided_by": m["decided_by"],
                "model_used": m["model_used"],
                "run_id": m["run_id"],
                "result": _loads(m["result"]),
            })
        # Attach Sonnet pre-screen rank/upside to screening-sourced items so the
        # dashboard can show + sort the "screening candidates" view by Sonnet's
        # own verdict. Event-triggered items are left untouched.
        with eng.connect() as conn:
            _attach_sonnet_rank(conn, out)
        return {"ok": True, "count": len(out), "items": out}
    except Exception as e:
        log.exception("reanalysis_queue.list_queue failed: %s", e)
        return {"ok": False, "error": str(e), "items": []}


def dismiss(queue_id: int, operator: str | None = None) -> dict:
    """Mark a pending row dismissed (operator declined to re-analyze)."""
    try:
        eng = get_engine()
        with eng.connect() as conn:
            res = conn.execute(text(
                "UPDATE reanalysis_queue "
                "SET status = 'dismissed', decided_at = :now, decided_by = :op, updated_at = :now "
                "WHERE id = :id AND status = 'pending'"
            ), {"now": _now_iso(), "op": operator or "operator", "id": int(queue_id)})
            conn.commit()
            affected = res.rowcount or 0
        if affected == 0:
            return {"ok": False, "error": "not_found_or_not_pending"}
        return {"ok": True, "id": int(queue_id), "status": "dismissed"}
    except Exception as e:
        log.exception("reanalysis_queue.dismiss failed: %s", e)
        return {"ok": False, "error": str(e)}


def _mark(queue_id: int, status: str, result: dict | None = None, run_id: str | None = None) -> None:
    try:
        eng = get_engine()
        with eng.connect() as conn:
            sets = ["status = :st", "updated_at = :now"]
            params: dict[str, Any] = {"st": status, "now": _now_iso(), "id": int(queue_id)}
            if result is not None:
                sets.append("result = :res")
                params["res"] = json.dumps(result, default=str)
            if run_id is not None:
                sets.append("run_id = :rid")
                params["rid"] = run_id
            conn.execute(text(
                f"UPDATE reanalysis_queue SET {', '.join(sets)} WHERE id = :id"
            ), params)
            conn.commit()
    except Exception as e:
        log.warning("reanalysis_queue._mark(%s, %s) failed: %s", queue_id, status, e)


def approve(
    queue_id: int,
    model: str | None = None,
    operator: str | None = None,
    provider: str | None = None,
    tier: str | None = None,
    model_override: str | None = None,
) -> dict:
    """Approve a queued candidate → enqueue a durable Lead Analyst job on the
    operator-chosen model. Returns immediately with the run handle; the row
    transitions pending → running → done/failed as the job executes."""
    try:
        eng = get_engine()
        with eng.connect() as conn:
            row = conn.execute(text(
                "SELECT symbol, region, status FROM reanalysis_queue WHERE id = :id"
            ), {"id": int(queue_id)}).fetchone()
        if not row:
            return {"ok": False, "error": "not_found"}
        if row[2] != "pending":
            return {"ok": False, "error": f"not_pending (status={row[2]})"}
        symbol, region = row[0], row[1]
        model_label, model_string, model_provider, model_tier = _resolve_provider_choice(
            model=model,
            provider=provider,
            tier=tier,
            model_override=model_override,
        )

        # Mark approved immediately so the row leaves the pending list even if
        # the worker pickup is slightly delayed.
        with eng.connect() as conn:
            conn.execute(text(
                "UPDATE reanalysis_queue "
                "SET status = 'approved', decided_at = :now, decided_by = :op, "
                "model_used = :ml, model_string = :ms, updated_at = :now "
                "WHERE id = :id"
            ), {"now": _now_iso(), "op": operator or "operator",
                "ml": model_label, "ms": model_string, "id": int(queue_id)})
            conn.commit()

        def _run() -> None:
            _mark(queue_id, "running")
            try:
                if model_label == "sonnet":
                    # Route Sonnet approvals through the dedicated pre-screen so
                    # the verdict persists under 'lead_analyst:sonnet:v1' —
                    # isolated from prod reads (which filter 'lead_analyst:v1')
                    # and tracked by the Sonnet-vs-Opus bake-off. Using
                    # run_analyst_latest here would mislabel it as prod v1.
                    from .sonnet_prescreen import run_sonnet_prescreen
                    r = run_sonnet_prescreen([symbol], region=region)
                else:
                    from .analyst import run_analyst_latest
                    r = run_analyst_latest(
                        symbols_override=[symbol],
                        region=region,
                        user_id=None,
                        model_override=model_string,
                    )
                ok = bool(r.get("ok"))
                _mark(queue_id, "done" if ok else "failed", result=r)
            except Exception as e:
                log.exception("reanalysis_queue: LA run failed for %s: %s", symbol, e)
                _mark(queue_id, "failed", result={"error": str(e)})

        from ..workers.durable_jobs import queue as _queue
        state = _queue.submit(
            job_name="reanalysis.approved",
            fn=_run,
            payload={
                "symbol": symbol,
                "region": region,
                "model": model_label,
                "provider": model_provider,
                "tier": model_tier,
                "queue_id": int(queue_id),
            },
            max_attempts=1,
            idempotency_key=f"reanalysis-{queue_id}",
        )
        run_id = getattr(state, "run_id", None)
        if run_id:
            _mark(queue_id, "running", run_id=run_id)
        return {
            "ok": True, "id": int(queue_id), "symbol": symbol,
            "model": model_label, "provider": model_provider, "tier": model_tier,
            "model_string": model_string, "run_id": run_id,
        }
    except Exception as e:
        log.exception("reanalysis_queue.approve failed: %s", e)
        return {"ok": False, "error": str(e)}

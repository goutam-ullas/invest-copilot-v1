from __future__ import annotations

import uuid
from collections import Counter
from typing import Any

from sqlalchemy import text

from ..core.user_scope import normalize_user_id
from ..db import get_engine
from ..migrations import has_table, require_table
from .research_factory_store import dumps_json, json_bind, loads_json, normalize_region, now_iso, parse_db_row, ts_bind

_VALID_VERDICTS = {"agree", "disagree", "not_sure"}


def _normalize_tags(tags: list[str] | None) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for raw in tags or []:
        tag = str(raw or "").strip().lower().replace(" ", "_")
        if not tag:
            continue
        if len(tag) > 64:
            tag = tag[:64]
        if tag in seen:
            continue
        seen.add(tag)
        out.append(tag)
    return out[:12]


def _resolve_recommendation(
    *,
    recommendation_id: str | None,
    run_id: str | None,
    symbol: str | None,
    user_id: str,
    region: str,
) -> dict[str, Any] | None:
    if not has_table("user_recommendations"):
        return None
    rec_id = str(recommendation_id or "").strip()
    sym = str(symbol or "").strip().upper()
    rid = str(run_id or "").strip()
    with get_engine().connect() as conn:
        if rec_id:
            row = conn.execute(
                text(
                    """
                    SELECT recommendation_id, run_id, symbol
                    FROM user_recommendations
                    WHERE recommendation_id=:recommendation_id
                      AND user_id=:user_id
                      AND region=:region
                    LIMIT 1
                    """
                ),
                {"recommendation_id": rec_id, "user_id": user_id, "region": region},
            ).mappings().first()
            return dict(row) if row else None
        if rid and sym:
            row = conn.execute(
                text(
                    """
                    SELECT recommendation_id, run_id, symbol
                    FROM user_recommendations
                    WHERE run_id=:run_id
                      AND user_id=:user_id
                      AND region=:region
                      AND symbol=:symbol
                    LIMIT 1
                    """
                ),
                {"run_id": rid, "user_id": user_id, "region": region, "symbol": sym},
            ).mappings().first()
            return dict(row) if row else None
    return None


def record_user_recommendation_feedback(
    *,
    user_id: str | None,
    region: str | None = None,
    verdict: str,
    reason_tags: list[str] | None = None,
    note: str | None = None,
    recommendation_id: str | None = None,
    run_id: str | None = None,
    symbol: str | None = None,
    context_json: dict[str, Any] | None = None,
) -> dict[str, Any]:
    require_table("user_recommendation_feedback")
    uid = normalize_user_id(user_id)
    reg = normalize_region(region)
    verdict_norm = str(verdict or "").strip().lower()
    if verdict_norm not in _VALID_VERDICTS:
        raise ValueError("verdict must be one of: agree, disagree, not_sure")

    linked = _resolve_recommendation(
        recommendation_id=recommendation_id,
        run_id=run_id,
        symbol=symbol,
        user_id=uid,
        region=reg,
    )
    rid = str((linked or {}).get("run_id") or run_id or "").strip() or None
    rec_id = str((linked or {}).get("recommendation_id") or recommendation_id or "").strip() or None
    sym = str((linked or {}).get("symbol") or symbol or "").strip().upper() or None

    row = {
        "feedback_id": uuid.uuid4().hex,
        "user_id": uid,
        "region": reg,
        "run_id": rid,
        "recommendation_id": rec_id,
        "symbol": sym,
        "verdict": verdict_norm,
        "reason_tags_json": dumps_json(_normalize_tags(reason_tags)),
        "note": (str(note or "").strip() or None),
        "context_json": dumps_json(context_json or {}),
        "created_at": now_iso(),
    }
    with get_engine().begin() as conn:
        conn.execute(
            text(
                f"""
                INSERT INTO user_recommendation_feedback (
                  feedback_id, user_id, region, run_id, recommendation_id, symbol,
                  verdict, reason_tags_json, note, context_json, created_at
                ) VALUES (
                  :feedback_id, :user_id, :region, :run_id, :recommendation_id, :symbol,
                  :verdict, {json_bind('reason_tags_json')}, :note, {json_bind('context_json')}, {ts_bind('created_at')}
                )
                """
            ),
            row,
        )
    row["reason_tags_json"] = loads_json(row.get("reason_tags_json"), default=[])
    row["context_json"] = loads_json(row.get("context_json"), default={})
    return {"ok": True, "feedback": row}


def list_user_recommendation_feedback(
    *,
    user_id: str | None,
    region: str | None = None,
    run_id: str | None = None,
    limit: int = 100,
) -> dict[str, Any]:
    require_table("user_recommendation_feedback")
    uid = normalize_user_id(user_id)
    reg = normalize_region(region)
    lim = max(1, min(int(limit), 200))
    where = ["user_id=:user_id", "region=:region"]
    params: dict[str, Any] = {"user_id": uid, "region": reg, "lim": lim}
    if str(run_id or "").strip():
        where.append("run_id=:run_id")
        params["run_id"] = str(run_id).strip()

    with get_engine().connect() as conn:
        rows = conn.execute(
            text(
                """
                SELECT *
                FROM user_recommendation_feedback
                WHERE """
                + " AND ".join(where)
                + """
                ORDER BY created_at DESC
                LIMIT :lim
                """
            ),
            params,
        ).mappings().all()

    results: list[dict[str, Any]] = []
    verdict_counts = Counter()
    reason_counts = Counter()
    for row in rows:
        rec = parse_db_row(dict(row))
        rec["reason_tags_json"] = loads_json(rec.get("reason_tags_json"), default=[])
        rec["context_json"] = loads_json(rec.get("context_json"), default={})
        verdict = str(rec.get("verdict") or "").strip().lower()
        if verdict:
            verdict_counts[verdict] += 1
        for tag in rec.get("reason_tags_json") or []:
            t = str(tag or "").strip().lower()
            if t:
                reason_counts[t] += 1
        results.append(rec)

    return {
        "count": len(results),
        "results": results,
        "summary": {
            "verdict_counts": dict(verdict_counts),
            "top_reason_tags": [
                {"tag": tag, "count": int(cnt)}
                for tag, cnt in reason_counts.most_common(12)
            ],
        },
        "user_id": uid,
        "region": reg,
        "run_id": str(run_id or "").strip() or None,
    }

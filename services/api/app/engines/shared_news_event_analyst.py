from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text

from ..core.config import settings
from ..core.user_scope import normalize_user_id
from ..db import get_engine
from ..migrations import has_table
from .research_factory_store import loads_json, normalize_region, normalize_symbol, safe_float, table_has_column


def _parse_ts(value: Any) -> datetime | None:
    if not value:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    except Exception:
        return None


def _freshness_hours(value: Any) -> float | None:
    ts = _parse_ts(value)
    if not ts:
        return None
    return max(0.0, (datetime.now(timezone.utc) - ts).total_seconds() / 3600.0)


def run_shared_news_event_analyst(
    *,
    symbol: str,
    region: str | None = None,
    user_id: str | None = None,
) -> dict[str, Any]:
    sym = normalize_symbol(symbol)
    reg = normalize_region(region)
    uid = normalize_user_id(user_id or settings.DEFAULT_USER_ID)

    if not has_table("analyst_research"):
        return {
            "symbol": sym,
            "region": reg,
            "asof_ts": None,
            "event_score": None,
            "catalysts": [],
            "triggers": [],
            "why_now": None,
            "summary": "No event packet available.",
            "evidence_refs": [],
            "claims": [],
        }

    has_region = table_has_column("analyst_research", "region")
    has_user = table_has_column("analyst_research", "user_id")
    sql = """
        SELECT run_ts, checklist_json, why_now, evidence_ids, sources_used
        FROM analyst_research
        WHERE symbol = :symbol
    """
    params: dict[str, Any] = {"symbol": sym}
    if has_region:
        sql += " AND region = :region"
        params["region"] = reg
    if has_user:
        sql += " AND user_id = :user_id"
        params["user_id"] = uid
    sql += " ORDER BY run_ts DESC LIMIT 1"

    with get_engine().connect() as conn:
        row = conn.execute(text(sql), params).mappings().first()

    if not row:
        return {
            "symbol": sym,
            "region": reg,
            "asof_ts": None,
            "event_score": None,
            "catalysts": [],
            "triggers": [],
            "why_now": None,
            "summary": "No event packet available.",
            "evidence_refs": [],
            "claims": [],
        }

    checklist = loads_json(row.get("checklist_json"), default={})
    catalysts = checklist.get("catalysts") if isinstance(checklist.get("catalysts"), list) else []
    triggers = checklist.get("monitoring_triggers") if isinstance(checklist.get("monitoring_triggers"), list) else []
    why_now = str(row.get("why_now") or "").strip() or None

    evidence_ids = loads_json(row.get("evidence_ids"), default=[])
    evidence_refs = [{"source_id": f"analyst_evidence:{eid}", "source_kind": "analyst_evidence"} for eid in evidence_ids[:12]]
    sources_used = [s for s in str(row.get("sources_used") or "").split("+") if s]

    freshness = _freshness_hours(row.get("run_ts"))
    event_score = 50.0
    event_score += min(25.0, len(catalysts) * 6.0)
    event_score += min(10.0, len(triggers) * 3.0)
    if freshness is not None:
        if freshness <= 24:
            event_score += 10.0
        elif freshness <= 72:
            event_score += 5.0
        else:
            event_score -= 10.0
    event_score = max(0.0, min(100.0, event_score))

    summary_parts: list[str] = []
    if catalysts:
        summary_parts.append(f"{len(catalysts)} active catalysts")
    if triggers:
        summary_parts.append(f"{len(triggers)} monitoring triggers")
    if why_now:
        summary_parts.append("why-now thesis available")
    if sources_used:
        summary_parts.append(f"sources: {', '.join(sources_used[:4])}")
    summary = "; ".join(summary_parts) if summary_parts else "No event context available"

    claims = [
        {
            "claim_type": "event_intensity",
            "claim_text": f"{sym} event/catalyst intensity score is {round(event_score, 1)}.",
            "confidence": 0.58,
            "evidence_refs": evidence_refs[:3],
        },
        {
            "claim_type": "why_now",
            "claim_text": why_now or f"No near-term catalyst thesis is currently captured for {sym}.",
            "confidence": 0.62 if why_now else 0.35,
            "evidence_refs": evidence_refs[:2],
        },
    ]

    return {
        "symbol": sym,
        "region": reg,
        "asof_ts": row.get("run_ts"),
        "event_score": safe_float(event_score),
        "catalysts": [str(x)[:200] for x in catalysts[:10]],
        "triggers": [str(x)[:200] for x in triggers[:10]],
        "why_now": why_now,
        "freshness_hours": freshness,
        "summary": summary,
        "sources_used": sources_used,
        "evidence_refs": evidence_refs,
        "claims": claims,
    }

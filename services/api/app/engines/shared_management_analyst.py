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


def _keyword_score(text_blob: str) -> float:
    txt = (text_blob or "").lower()
    score = 50.0
    positive = ["disciplined", "capital allocation", "buyback", "shareholder", "margin expansion", "execution", "guidance beat"]
    negative = ["dilution", "restatement", "governance", "related party", "missed guidance", "impairment", "turnover"]
    for token in positive:
        if token in txt:
            score += 5.0
    for token in negative:
        if token in txt:
            score -= 7.0
    return max(5.0, min(95.0, score))


def run_shared_management_analyst(
    *,
    symbol: str,
    region: str | None = None,
    user_id: str | None = None,
) -> dict[str, Any]:
    sym = normalize_symbol(symbol)
    reg = normalize_region(region)
    uid = normalize_user_id(user_id or settings.DEFAULT_USER_ID)

    if not has_table("analyst_deep_insights"):
        return {
            "symbol": sym,
            "region": reg,
            "asof_ts": None,
            "management_score": None,
            "governance_risks": [],
            "capital_allocation_notes": [],
            "summary": "No management packet available.",
            "evidence_refs": [],
            "claims": [],
        }

    has_region = table_has_column("analyst_deep_insights", "region")
    has_user = table_has_column("analyst_deep_insights", "user_id")
    sql = """
        SELECT updated_at, summary_text, insight_json, evidence_json
        FROM analyst_deep_insights
        WHERE symbol = :symbol
    """
    params: dict[str, Any] = {"symbol": sym}
    if has_region:
        sql += " AND region = :region"
        params["region"] = reg
    if has_user:
        sql += " AND user_id = :user_id"
        params["user_id"] = uid
    sql += " ORDER BY updated_at DESC LIMIT 1"

    with get_engine().connect() as conn:
        row = conn.execute(text(sql), params).mappings().first()

    if not row:
        return {
            "symbol": sym,
            "region": reg,
            "asof_ts": None,
            "management_score": None,
            "governance_risks": [],
            "capital_allocation_notes": [],
            "summary": "No management packet available.",
            "evidence_refs": [],
            "claims": [],
        }

    summary = str(row.get("summary_text") or "").strip()
    insight = loads_json(row.get("insight_json"), default={})
    evidence = loads_json(row.get("evidence_json"), default=[])

    insights_blob = summary
    if isinstance(insight, dict):
        insights_blob += " " + " ".join(str(v) for v in insight.values() if isinstance(v, (str, int, float)))

    management_score = _keyword_score(insights_blob)

    governance_risks: list[str] = []
    capital_allocation_notes: list[str] = []

    if isinstance(insight, dict):
        raw_risks = insight.get("governance_risks")
        if isinstance(raw_risks, list):
            governance_risks.extend([str(x) for x in raw_risks if str(x).strip()][:6])
        raw_alloc = insight.get("capital_allocation")
        if isinstance(raw_alloc, list):
            capital_allocation_notes.extend([str(x) for x in raw_alloc if str(x).strip()][:6])
        elif isinstance(raw_alloc, str) and raw_alloc.strip():
            capital_allocation_notes.append(raw_alloc.strip()[:300])

    if not governance_risks:
        for token in ["governance", "related party", "dilution", "turnover", "restatement"]:
            if token in insights_blob.lower():
                governance_risks.append(f"Potential {token} concern")

    if not capital_allocation_notes:
        for token in ["buyback", "dividend", "capex", "deleveraging", "acquisition"]:
            if token in insights_blob.lower():
                capital_allocation_notes.append(f"Mentions {token} in capital allocation context")

    evidence_refs: list[dict[str, Any]] = []
    if isinstance(evidence, list):
        for idx, ev in enumerate(evidence[:12], start=1):
            if isinstance(ev, dict):
                evidence_refs.append(
                    {
                        "source_id": str(ev.get("source_id") or ev.get("doc_id") or f"deep_evidence:{idx}"),
                        "source_kind": str(ev.get("source_kind") or "deep_dive"),
                        "source_url": str(ev.get("source_url") or "") or None,
                        "quote_span": str(ev.get("quote") or ev.get("excerpt") or "")[:500] or None,
                    }
                )
            else:
                evidence_refs.append({"source_id": f"deep_evidence:{idx}", "source_kind": "deep_dive"})

    claims = [
        {
            "claim_type": "management_quality",
            "claim_text": f"{sym} management quality score is {round(management_score, 1)} based on governance and capital-allocation cues.",
            "confidence": 0.64,
            "evidence_refs": evidence_refs[:3],
        },
        {
            "claim_type": "governance_risks",
            "claim_text": (
                f"{sym} governance watch items: {', '.join(governance_risks)}."
                if governance_risks
                else f"{sym} has no major governance alerts in the latest management packet."
            ),
            "confidence": 0.6,
            "evidence_refs": evidence_refs[:2],
        },
    ]

    return {
        "symbol": sym,
        "region": reg,
        "asof_ts": row.get("updated_at"),
        "management_score": safe_float(management_score),
        "governance_risks": governance_risks[:8],
        "capital_allocation_notes": capital_allocation_notes[:8],
        "freshness_hours": _freshness_hours(row.get("updated_at")),
        "summary": summary[:500] if summary else "Management update available in deep-dive packet.",
        "evidence_refs": evidence_refs,
        "claims": claims,
    }

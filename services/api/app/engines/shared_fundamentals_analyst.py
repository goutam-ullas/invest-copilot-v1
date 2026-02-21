from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text

from ..core.config import settings
from ..core.user_scope import normalize_user_id
from ..db import get_engine
from ..migrations import has_table
from .research_factory_store import (
    loads_json,
    normalize_region,
    normalize_symbol,
    safe_float,
    table_has_column,
)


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


def _freshness_hours(run_ts: Any) -> float | None:
    dt = _parse_ts(run_ts)
    if not dt:
        return None
    return max(0.0, (datetime.now(timezone.utc) - dt).total_seconds() / 3600.0)


def _score_from_signals(signals: dict[str, Any] | None) -> float | None:
    if not isinstance(signals, dict) or not signals:
        return None
    confs: list[float] = []
    for value in signals.values():
        if not isinstance(value, dict):
            continue
        c = safe_float(value.get("confidence"))
        if c is None:
            continue
        confs.append(max(0.0, min(1.0, c)))
    if not confs:
        return None
    return round(sum(confs) / len(confs) * 100.0, 2)


def run_shared_fundamentals_analyst(
    *,
    symbol: str,
    region: str | None = None,
    user_id: str | None = None,
) -> dict[str, Any]:
    sym = normalize_symbol(symbol)
    reg = normalize_region(region)
    uid = normalize_user_id(user_id or settings.DEFAULT_USER_ID)

    if not has_table("analyst_analysis_packets"):
        return {
            "symbol": sym,
            "region": reg,
            "asof_ts": None,
            "quality_score": None,
            "freshness_hours": None,
            "signals": {},
            "facts_availability": {},
            "accounting_flags": [],
            "summary": "No fundamentals packet available yet.",
            "evidence_refs": [],
            "claims": [],
        }

    has_region = table_has_column("analyst_analysis_packets", "region")
    has_user = table_has_column("analyst_analysis_packets", "user_id")
    sql = """
        SELECT run_ts, checklist_json, thesis, risks, evidence_ids
        FROM analyst_analysis_packets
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
            "quality_score": None,
            "freshness_hours": None,
            "signals": {},
            "facts_availability": {},
            "accounting_flags": [],
            "summary": "No fundamentals packet available yet.",
            "evidence_refs": [],
            "claims": [],
        }

    checklist = loads_json(row.get("checklist_json"), default={})
    signals = checklist.get("signals_merged") if isinstance(checklist.get("signals_merged"), dict) else {}
    facts_availability = checklist.get("facts_availability") if isinstance(checklist.get("facts_availability"), dict) else {}
    data_quality = checklist.get("data_quality") if isinstance(checklist.get("data_quality"), dict) else {}
    red_flags = checklist.get("red_flags") if isinstance(checklist.get("red_flags"), list) else []

    quality_score = safe_float(data_quality.get("score_0_100"))
    if quality_score is None:
        quality_score = _score_from_signals(signals)

    asof_ts = row.get("run_ts")
    freshness = _freshness_hours(asof_ts)

    accounting_flags: list[str] = []
    for flag in red_flags:
        txt = str(flag or "").strip()
        if not txt:
            continue
        lower = txt.lower()
        if any(k in lower for k in ("accrual", "restatement", "impair", "working capital", "receivable", "inventory")):
            accounting_flags.append(txt)
    accounting_flags = accounting_flags[:6]

    evidence_ids = loads_json(row.get("evidence_ids"), default=[])
    evidence_refs = [{"source_id": f"analyst_evidence:{eid}", "source_kind": "analyst_evidence"} for eid in evidence_ids[:12]]

    summary = str(row.get("thesis") or "").strip() or "Fundamentals summary unavailable"
    summary = summary.split("\n")[0][:400]

    claims = [
        {
            "claim_type": "fundamentals_quality",
            "claim_text": f"{sym} fundamentals quality score is {round(quality_score, 1) if quality_score is not None else 'unknown'}.",
            "confidence": 0.72 if quality_score is not None else 0.35,
            "evidence_refs": evidence_refs[:3],
        },
        {
            "claim_type": "accounting_flags",
            "claim_text": (
                f"{sym} accounting and reporting flags detected: {', '.join(accounting_flags)}."
                if accounting_flags
                else f"{sym} has no major accounting flags in the latest packet."
            ),
            "confidence": 0.65,
            "evidence_refs": evidence_refs[:2],
        },
    ]

    return {
        "symbol": sym,
        "region": reg,
        "asof_ts": asof_ts,
        "quality_score": quality_score,
        "freshness_hours": freshness,
        "signals": signals,
        "facts_availability": facts_availability,
        "accounting_flags": accounting_flags,
        "summary": summary,
        "evidence_refs": evidence_refs,
        "claims": claims,
    }

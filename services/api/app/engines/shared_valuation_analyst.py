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


def _freshness_hours(value: Any) -> float | None:
    ts = _parse_ts(value)
    if not ts:
        return None
    return max(0.0, (datetime.now(timezone.utc) - ts).total_seconds() / 3600.0)


def run_shared_valuation_analyst(
    *,
    symbol: str,
    region: str | None = None,
    user_id: str | None = None,
) -> dict[str, Any]:
    sym = normalize_symbol(symbol)
    reg = normalize_region(region)
    uid = normalize_user_id(user_id or settings.DEFAULT_USER_ID)

    if not has_table("analyst_rankings"):
        return {
            "symbol": sym,
            "region": reg,
            "asof_ts": None,
            "upside_pct": None,
            "target_range": {},
            "valuation_band": {},
            "confidence": None,
            "summary": "No valuation packet available.",
            "evidence_refs": [],
            "claims": [],
        }

    has_region = table_has_column("analyst_rankings", "region")
    has_user = table_has_column("analyst_rankings", "user_id")
    sql = """
        SELECT run_ts, analyst_score, upside_pct, target_range, evidence_ids, checklist_json
        FROM analyst_rankings
        WHERE symbol = :symbol
    """
    params: dict[str, Any] = {"symbol": sym}
    if has_region:
        sql += " AND region = :region"
        params["region"] = reg
    if has_user:
        sql += " AND user_id = :user_id"
        params["user_id"] = uid
    sql += " ORDER BY run_ts DESC, rank ASC LIMIT 1"

    with get_engine().connect() as conn:
        row = conn.execute(text(sql), params).mappings().first()

    if not row:
        return {
            "symbol": sym,
            "region": reg,
            "asof_ts": None,
            "upside_pct": None,
            "target_range": {},
            "valuation_band": {},
            "confidence": None,
            "summary": "No valuation packet available.",
            "evidence_refs": [],
            "claims": [],
        }

    target = loads_json(row.get("target_range"), default={})
    checklist = loads_json(row.get("checklist_json"), default={})
    evidence_ids = loads_json(row.get("evidence_ids"), default=[])
    evidence_refs = [{"source_id": f"analyst_evidence:{eid}", "source_kind": "analyst_evidence"} for eid in evidence_ids[:12]]

    low = safe_float(target.get("target_low"))
    base = safe_float(target.get("target_base"))
    high = safe_float(target.get("target_high"))
    upside = safe_float(row.get("upside_pct"))
    score = safe_float(row.get("analyst_score"))
    target_conf = safe_float(target.get("confidence"), 0.5)

    band_spread = None
    if low is not None and high is not None and low > 0:
        band_spread = (high - low) / low

    consensus = checklist.get("sell_side_consensus") if isinstance(checklist.get("sell_side_consensus"), dict) else {}

    summary_parts: list[str] = []
    if base is not None:
        summary_parts.append(f"Base fair value near {round(base, 2)}")
    if upside is not None:
        summary_parts.append(f"implied upside {round(upside * 100.0, 1)}%")
    if band_spread is not None:
        summary_parts.append(f"valuation band width {round(band_spread * 100.0, 1)}%")
    summary = "; ".join(summary_parts) if summary_parts else "Valuation range is not yet available"

    claims = [
        {
            "claim_type": "valuation_band",
            "claim_text": (
                f"{sym} fair-value range is {round(low, 2) if low is not None else 'n/a'} to {round(high, 2) if high is not None else 'n/a'}, base {round(base, 2) if base is not None else 'n/a'}."
            ),
            "confidence": max(0.35, min(0.9, float(target_conf or 0.5))),
            "evidence_refs": evidence_refs[:3],
        },
        {
            "claim_type": "upside_case",
            "claim_text": (
                f"{sym} implied upside at current price is {round(upside * 100.0, 1)}%."
                if upside is not None
                else f"{sym} implied upside is unavailable due to missing target range or price snapshot."
            ),
            "confidence": 0.7 if upside is not None else 0.3,
            "evidence_refs": evidence_refs[:2],
        },
    ]

    return {
        "symbol": sym,
        "region": reg,
        "asof_ts": row.get("run_ts"),
        "upside_pct": upside,
        "target_range": target,
        "valuation_band": {
            "low": low,
            "base": base,
            "high": high,
            "spread_ratio": band_spread,
        },
        "consensus": consensus,
        "analyst_score": score,
        "confidence": target_conf,
        "freshness_hours": _freshness_hours(row.get("run_ts")),
        "summary": summary,
        "evidence_refs": evidence_refs,
        "claims": claims,
    }

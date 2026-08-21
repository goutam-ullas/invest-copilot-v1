"""Fail-closed limits for bounded Program 4 Lead Analyst issuance."""

from __future__ import annotations

import hashlib
import json
from typing import Any, Mapping


def validate_policy(payload: Mapping[str, Any]) -> dict[str, Any]:
    if payload.get("schema_version") != "1.0":
        raise ValueError("issuance schema differs")
    if payload.get("enforce_server_derived_view") is not True:
        raise ValueError("server-derived view enforcement required")
    symbols = payload.get("fixed_symbol_universe")
    if not isinstance(symbols, list) or not symbols:
        raise ValueError("fixed symbol universe missing")
    normalized = [str(symbol).strip().upper() for symbol in symbols]
    if any(not symbol or not symbol.replace(".", "").isalnum() for symbol in normalized):
        raise ValueError("fixed symbol universe invalid")
    if len(set(normalized)) != len(normalized):
        raise ValueError("fixed symbol universe contains duplicates")
    attempts = int(payload.get("maximum_attempts_per_calendar_month", 0))
    total_attempts = int(payload.get("maximum_total_attempts", 0))
    ceiling = float(payload.get("monthly_cost_ceiling_usd", 0))
    reserve = float(payload.get("pre_call_cost_reserve_usd", 0))
    if attempts <= 0 or total_attempts <= 0 or ceiling <= 0 or reserve <= 0:
        raise ValueError("positive issuance limits required")
    if reserve > ceiling:
        raise ValueError("pre-call reserve exceeds cost ceiling")
    return {**dict(payload), "fixed_symbol_universe": normalized}


def issuance_decision(
    policy: Mapping[str, Any], *, external_authority: bool,
    attempts_this_month: int, total_attempts: int,
    measured_program_cost_this_month_usd: float,
) -> tuple[bool, str]:
    policy = validate_policy(policy)
    if policy.get("enabled") is not True:
        return False, "POLICY_DISABLED"
    if not external_authority:
        return False, "EXTERNAL_AUTHORITY_MISSING"
    if total_attempts >= int(policy["maximum_total_attempts"]):
        return False, "TOTAL_ATTEMPT_LIMIT_REACHED"
    if attempts_this_month >= int(policy["maximum_attempts_per_calendar_month"]):
        return False, "MONTHLY_ATTEMPT_LIMIT_REACHED"
    projected = measured_program_cost_this_month_usd + float(policy["pre_call_cost_reserve_usd"])
    if projected > float(policy["monthly_cost_ceiling_usd"]):
        return False, "MONTHLY_COST_CEILING_REACHED"
    return True, "AUTHORIZED_BOUNDED_ATTEMPT"


def evidence_event_key(state: Mapping[str, Any]) -> str:
    payload = {
        "symbol": str(state.get("symbol") or "").upper(),
        "latest_doc_ingested_at": state.get("latest_doc_ingested_at"),
        "latest_fact_ingested_at": state.get("latest_fact_ingested_at"),
    }
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("ascii")
    ).hexdigest()


def event_candidates(
    policy: Mapping[str, Any], states: list[Mapping[str, Any]],
    attempted_event_keys: set[str],
) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    policy = validate_policy(policy)
    by_symbol = {str(row.get("symbol") or "").upper(): row for row in states}
    eligible, rejected = [], []
    for symbol in policy["fixed_symbol_universe"]:
        state = dict(by_symbol.get(symbol) or {})
        if not state.get("latest_doc_ingested_at") or not state.get("latest_fact_ingested_at"):
            rejected.append({"symbol": symbol, "reason": "SOURCE_COMPLETE_EVIDENCE_MISSING"})
            continue
        event_key = evidence_event_key({**state, "symbol": symbol})
        if event_key in attempted_event_keys:
            rejected.append({"symbol": symbol, "reason": "EVIDENCE_EVENT_ALREADY_ATTEMPTED"})
            continue
        latest_event = max(state["latest_doc_ingested_at"], state["latest_fact_ingested_at"])
        latest_analysis = state.get("latest_lead_analyst_run_ts")
        if latest_analysis and latest_event <= latest_analysis:
            rejected.append({"symbol": symbol, "reason": "NO_NEW_EVIDENCE_SINCE_LAST_ANALYSIS"})
            continue
        eligible.append({**state, "symbol": symbol, "evidence_event_key": event_key})
    return eligible, rejected


__all__ = ("event_candidates", "evidence_event_key", "issuance_decision", "validate_policy")

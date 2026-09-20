"""Owner-only messages for integrity-gate failures that could not self-repair.

This is intentionally not a user notification path. The public read can say it
is held for repair; the diagnosis, attempted repair, missing data, and manual
next step live here for the operator.
"""
from __future__ import annotations

import hashlib
import html
import json
import logging
import os
from datetime import datetime, timezone
from typing import Any

import requests
from sqlalchemy import text

from ...core.config import settings

log = logging.getLogger(__name__)

OPERATOR_WARNING_CODES = {
    "material_definition_missing",
    "stale_material_driver",
    "kernel_gap_unexplained",
    "street_gap_unexplained",
    "forecast_calibration_bias",
    "kernel_inputs_reconciliation_required",
    "provider_contradiction",
    "read_rationale_stale_or_contradictory",
    "usefulness_case_misses_top_driver",
    "usefulness_missing_evidence",
    "usefulness_missing_case",
    "usefulness_missing_price_needs_summary",
    "usefulness_missing_scenario",
    "usefulness_missing_sensitivity_map",
    "usefulness_missing_watch",
    "usefulness_stale_case",
    "usefulness_top_driver_hidden",
    "usefulness_top_driver_unsupported",
    "usefulness_unbalanced_case",
}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _json(v: Any) -> str:
    return json.dumps(v if v is not None else {}, default=str, sort_keys=True)


def _gate_blockers(audit: dict[str, Any]) -> list[dict[str, Any]]:
    gate = audit.get("gate") or {}
    return [b for b in (gate.get("blockers") or []) if isinstance(b, dict)]


def _gate_attention_items(audit: dict[str, Any]) -> list[dict[str, Any]]:
    gate = audit.get("gate") or {}
    blockers = [b for b in (gate.get("blockers") or []) if isinstance(b, dict)]
    warnings = [
        w for w in (gate.get("warnings") or [])
        if isinstance(w, dict) and w.get("code") in OPERATOR_WARNING_CODES
    ]
    return blockers or warnings


def _driver_ids(items: list[dict[str, Any]]) -> list[str]:
    out = sorted({str(i.get("driver_id")) for i in items if i.get("driver_id")})
    return out[:8]


def _status(items: list[dict[str, Any]], repair: dict[str, Any] | None, gate_status: str = "blocked") -> str:
    if not repair:
        return "blocked_without_repair" if gate_status == "blocked" else "readiness_attention_required"
    if repair.get("error") or repair.get("rejected_repair"):
        return "repair_failed"
    unfixed = repair.get("unfixed") or []
    text_blob = " ".join(
        str(x.get("repair_status") or x.get("root_cause") or x.get("code") or "")
        for x in unfixed
        if isinstance(x, dict)
    ).lower()
    if "source" in text_blob or "observation" in text_blob or "no_structure" in text_blob:
        return "missing_data_or_source_repair_required"
    if repair.get("changed") is False or unfixed:
        return "manual_repair_required"
    return "still_blocked_after_repair" if gate_status == "blocked" else "still_degraded_after_repair"


def _task(provider: str, action: str, *, reason: str, source: str | None = None, severity: str = "high") -> dict[str, Any]:
    return {k: v for k, v in {
        "provider": provider,
        "action": action,
        "reason": reason,
        "source": source,
        "severity": severity,
    }.items() if v}


def _walk_dicts(obj: Any):
    if isinstance(obj, dict):
        yield obj
        for v in obj.values():
            yield from _walk_dicts(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _walk_dicts(v)


def _provider_error_blob(repair: dict[str, Any] | None, aliases: set[str]) -> str:
    """Return only error-ish payloads explicitly tied to a provider.

    The full repair payload also contains driver ids and source refs such as
    ``subscription_services_growth`` and ``fmp:2026Q1``. Provider task routing
    must not treat those as evidence of a provider subscription failure.
    """
    if not isinstance(repair, dict):
        return ""
    wanted = {a.lower().replace("-", "_").replace(" ", "_") for a in aliases}
    chunks: list[str] = []
    for node in _walk_dicts(repair):
        provider = str(node.get("provider") or node.get("provider_key") or "").lower().replace("-", "_").replace(" ", "_")
        if provider and provider in wanted:
            chunks.append(json.dumps(node, default=str).lower())
    return " ".join(chunks)


def _operator_tasks(repair: dict[str, Any] | None, items: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    blob = json.dumps(repair if isinstance(repair, dict) else {}, default=str).lower()
    item_codes = {str(i.get("code") or "") for i in (items or []) if isinstance(i, dict)}
    item_blob = json.dumps(items or [], default=str).lower()
    tasks: list[dict[str, Any]] = []
    anthropic_blob = _provider_error_blob(repair, {"anthropic"}) or blob
    if "anthropic" in anthropic_blob and "credit balance is too low" in anthropic_blob:
        if "refresh_driver_case" in blob:
            tasks.append(_task(
                "Anthropic",
                "Top up Anthropic API credits or switch XE_CASE_V2_MODEL to a funded provider for case generation.",
                reason="Driver case generation failed with Anthropic credit balance too low.",
                source="driver case generation",
            ))
        else:
            tasks.append(_task(
                "Anthropic",
                "Top up Anthropic API credits or switch DRIVER_KPI_EXTRACT_MODEL to a funded provider.",
                reason="Driver KPI/cross-entity extraction failed with Anthropic credit balance too low.",
                source="filing/press-release/cross-entity extraction",
            ))
    elif "anthropic" in anthropic_blob and ("rate" in anthropic_blob or "429" in anthropic_blob):
        tasks.append(_task(
            "Anthropic",
            "Check Anthropic API rate limits and retry the driver KPI refresh after the window clears.",
            reason="LLM extraction hit an Anthropic rate-limit style error.",
            source="filing/press-release/cross-entity extraction",
        ))
    elif "anthropic" in anthropic_blob and ("auth" in anthropic_blob or "api key" in anthropic_blob):
        tasks.append(_task(
            "Anthropic",
            "Check ANTHROPIC_API_KEY / provider credentials for driver extraction.",
            reason="LLM extraction hit an Anthropic authentication/configuration error.",
            source="filing/press-release/cross-entity extraction",
        ))

    fmp_error_blob = _provider_error_blob(repair, {"fmp", "financial_modeling_prep", "financial modeling prep"})
    fmp_blob = bool(fmp_error_blob)
    fmp_transcript_blob = fmp_blob and (
        "transcript" in fmp_error_blob
        or "earning-call" in fmp_error_blob
        or "earning_call_transcript" in fmp_error_blob
        or "earnings transcripts" in fmp_error_blob
    )
    if fmp_transcript_blob and ("missing_api_key" in fmp_error_blob or "fmp_api_key" in fmp_error_blob):
        tasks.append(_task(
            "Financial Modeling Prep",
            "Set FMP_API_KEY for the FMP Ultimate account and rerun transcript refresh.",
            reason="FMP transcript provider is configured as primary but has no API key.",
            source="earnings transcripts",
        ))
    elif fmp_transcript_blob and ("402" in fmp_error_blob or "premium" in fmp_error_blob or "subscription" in fmp_error_blob or "entitlement" in fmp_error_blob):
        tasks.append(_task(
            "Financial Modeling Prep",
            "Upgrade/enable FMP Ultimate transcript access for FMP_API_KEY, then rerun driver KPI refresh.",
            reason="FMP transcript fetch indicates plan or entitlement failure.",
            source="earnings transcripts",
        ))
    elif fmp_transcript_blob and ("authorization_failed" in fmp_error_blob or "401" in fmp_error_blob or "403" in fmp_error_blob):
        tasks.append(_task(
            "Financial Modeling Prep",
            "Check FMP_API_KEY authorization for FMP Ultimate transcript endpoints.",
            reason="FMP transcript provider returned an authorization failure.",
            source="earnings transcripts",
        ))
    elif fmp_transcript_blob and ("rate_limited" in fmp_error_blob or "429" in fmp_error_blob):
        tasks.append(_task(
            "Financial Modeling Prep",
            "Wait for FMP rate limits to clear or lower transcript refresh concurrency, then rerun driver KPI refresh.",
            reason="FMP transcript provider is rate limited.",
            source="earnings transcripts",
            severity="medium",
        ))

    api_ninjas_blob = _provider_error_blob(repair, {"api_ninjas", "api ninjas"})
    if api_ninjas_blob and "premium subscribers only" in api_ninjas_blob:
        tasks.append(_task(
            "API Ninjas",
            "Keep API Ninjas disabled or upgrade its earningstranscript endpoint only if it is needed as fallback.",
            reason="Transcript fetch returned premium-subscriber-only access error.",
            source="earnings transcripts",
        ))
    elif api_ninjas_blob and ("authorization_failed" in api_ninjas_blob or "401" in api_ninjas_blob or "403" in api_ninjas_blob):
        tasks.append(_task(
            "API Ninjas",
            "Check API_NINJAS_API_KEY authorization for the earningstranscript endpoint.",
            reason="Transcript provider returned an authorization failure.",
            source="earnings transcripts",
        ))
    elif api_ninjas_blob and "missing_api_key" in api_ninjas_blob:
        tasks.append(_task(
            "API Ninjas",
            "Set API_NINJAS_API_KEY or disable transcript refresh for driver KPI repair.",
            reason="Transcript provider key is missing.",
            source="earnings transcripts",
        ))
    elif api_ninjas_blob and ("rate_limited" in api_ninjas_blob or "429" in api_ninjas_blob or "circuit_breaker_open" in api_ninjas_blob):
        tasks.append(_task(
            "API Ninjas",
            "Wait for API Ninjas rate-limit/circuit breaker to clear, then rerun driver KPI refresh.",
            reason="Transcript provider is rate limited or circuit breaker is open.",
            source="earnings transcripts",
            severity="medium",
        ))

    if fmp_blob and not fmp_transcript_blob and ("premium" in fmp_error_blob or "subscription" in fmp_error_blob or "unauthorized" in fmp_error_blob or "403" in fmp_error_blob):
        tasks.append(_task(
            "Financial Modeling Prep",
            "Check FMP_API_KEY plan access for segment revenue endpoints.",
            reason="Segment refresh indicates FMP access/subscription failure.",
            source="company_segments",
        ))
    if "fred" in blob and ("no fred key" in blob or "fred_api_key" in blob):
        tasks.append(_task(
            "FRED",
            "Set FRED_API_KEY or disable watch-series refresh for this repair path.",
            reason="Watch-series refresh lacks FRED access.",
            source="watch series",
            severity="medium",
        ))
    if "kernel_reconciliation_required" in blob or "kernel_input_reconciliation_required" in blob or "kernel_gap_unexplained" in item_codes or "kernel_inputs_reconciliation_required" in item_codes:
        tasks.append(_task(
            "Dawo valuation kernel",
            "Complete the valuation-kernel reconciliation: margin path, WACC, terminal multiple, cash conversion, tax, dilution, capex, NWC, and share count.",
            reason="The read has a valuation-kernel bridge or filing-checked input mismatch that was not auto-repaired.",
            source="valuation kernel",
        ))
    if "consensus_reconciliation_required" in blob or "street_gap_unexplained" in item_codes:
        tasks.append(_task(
            "Dawo driver model",
            "Reconcile the trend revenue path to street revenue or mark the read explicitly as a variant view.",
            reason="At-trend revenue path diverges from consensus beyond the gate band.",
            source="driver trends vs consensus",
        ))
    if "calibration_rebuild_required" in blob or "forecast_calibration_bias" in blob or "forecast_calibration_bias" in item_codes:
        tasks.append(_task(
            "Dawo calibration loop",
            "Refit the driver's trend/fade prior or source mapping, then rerun the analysis quality baseline.",
            reason="Resolved forecast history shows a repeat bias in the current trend forecast source.",
            source="analysis forecast ledger",
        ))
    if "stale_material_driver" in item_codes and "source_refresh_failed" not in blob:
        tasks.append(_task(
            "Dawo data refresh",
            "Rerun driver KPI refresh for stale material drivers; if still stale, inspect segment, filing, transcript, and XBRL source mapping.",
            reason="A material driver is behind the newest reported period used by the read.",
            source="driver KPI observations",
        ))
    if "stale_displayed_driver" in item_codes and "source_refresh_failed" not in blob:
        tasks.append(_task(
            "Dawo data refresh",
            "Rerun targeted driver KPI refresh for stale displayed rows; if still stale, inspect the specific source mapping before publishing the read.",
            reason="A driver shown to investors is outside the freshness window even if it is not the largest valuation sensitivity.",
            source="driver KPI observations",
        ))
    if "stale_symbol_financials" in item_codes or "statement_fact_refresh_required" in blob:
        tasks.append(_task(
            "Dawo statement refresh",
            "Refresh FMP statements, SEC/IFRS facts, segments, filings, and transcripts for this symbol before publishing its read.",
            reason="The newest company revenue fact on file is outside the investor-read freshness window.",
            source="company facts and segments",
        ))
    if "provider_contradiction" in item_codes or "provider_data_disagreement" in item_blob:
        tasks.append(_task(
            "Dawo data reconciliation",
            "Compare FMP, filings/segments, transcript, and XBRL values for the conflicting driver print; admit one source and quarantine the rest.",
            reason="Two or more providers disagree on a material driver value used by the read.",
            source="provider cross-check",
        ))
    if "rationale_rewrite_required" in blob or "read_rationale_stale_or_contradictory" in item_codes:
        tasks.append(_task(
            "Dawo read composer",
            "Rewrite the investor-facing rationale from the active driver structure and remove stale labels or repair-history text.",
            reason="The read's prose does not match the current driver model even though the numbers may be current.",
            source="read rationale coherence",
            severity="medium",
        ))
    if "watch_template_rebuild_required" in blob or "usefulness_missing_watch" in item_codes:
        tasks.append(_task(
            "Dawo watch engine",
            "Generate a watch condition for the largest valuation driver and attach the observable to the read.",
            reason="The read has clean math but does not tell the investor what next print would confirm or break the top assumption.",
            source="driver watches",
            severity="medium",
        ))
    if "case_rebuild_required" in blob or item_codes & {"usefulness_missing_case", "usefulness_stale_case", "usefulness_unbalanced_case", "usefulness_case_misses_top_driver"}:
        tasks.append(_task(
            "Dawo case engine",
            "Refresh the cached two-sided case from the current read pack and tie bear/bull weightings to the top driver.",
            reason="The read lacks a balanced bull/bear explanation for the load-bearing valuation driver.",
            source="driver case cache",
            severity="medium",
        ))
    if "decision_surface_rebuild_required" in blob or item_codes & {"usefulness_missing_sensitivity_map", "usefulness_top_driver_hidden", "usefulness_top_driver_unsupported"}:
        tasks.append(_task(
            "Dawo read composer",
            "Rebuild the price-needs sentence, fragility map, and support tags around the largest measured valuation driver.",
            reason="The read passes arithmetic checks but hides or undersupports the assumption that moves valuation most.",
            source="decision surface",
            severity="medium",
        ))
    if "price_needs_sentence_rebuild_required" in blob or "usefulness_missing_price_needs_summary" in item_codes:
        tasks.append(_task(
            "Dawo read composer",
            "Rebuild the price-needs summary so it names the largest valuation driver and the exact assumption today's price requires.",
            reason="The read is numerically clean but the headline summary is not bound to the load-bearing driver.",
            source="price-needs sentence",
            severity="medium",
        ))
    if "evidence_tagging_rebuild_required" in blob or "usefulness_missing_evidence" in item_codes:
        tasks.append(_task(
            "Dawo evidence engine",
            "Retag evidence for the largest valuation driver before allowing the read to pass usefulness.",
            reason="The load-bearing valuation driver is not backed by tagged source evidence in the investor-facing read.",
            source="driver evidence",
            severity="medium",
        ))
    if "scenario_surface_rebuild_required" in blob or "usefulness_missing_scenario" in item_codes:
        tasks.append(_task(
            "Dawo scenario engine",
            "Rebuild the price-implied solve and scenario/reprice surface for the largest valuation driver.",
            reason="The read does not let the investor test the assumption that moves valuation most.",
            source="scenario surface",
            severity="medium",
        ))
    seen: set[tuple[str, str]] = set()
    out: list[dict[str, Any]] = []
    for t in tasks:
        key = (str(t.get("provider")), str(t.get("action")))
        if key not in seen:
            seen.add(key)
            out.append(t)
    return out[:8]


def _build(symbol: str, region: str, structure_version: int, audit: dict[str, Any]) -> dict[str, Any] | None:
    gate = audit.get("gate") or {}
    gate_status = str(gate.get("status") or "")
    if gate_status not in {"blocked", "degraded"}:
        return None
    items = _gate_attention_items(audit)
    if not items:
        return None
    repair = audit.get("repair") if isinstance(audit.get("repair"), dict) else None
    unresolved = [u for u in ((repair or {}).get("unfixed") or []) if isinstance(u, dict)] or items
    codes = sorted({str(b.get("code") or "unknown") for b in items})
    drivers = _driver_ids(items + unresolved)
    causes = sorted({str(b.get("root_cause")) for b in items if b.get("root_cause")})
    repair_states = sorted({
        str(u.get("repair_status"))
        for u in unresolved
        if isinstance(u, dict) and u.get("repair_status")
    })
    operator_tasks = _operator_tasks(repair, items + unresolved)
    status = _status(items, repair, gate_status)
    pieces = [", ".join(codes)]
    if drivers:
        pieces.append("drivers " + ", ".join(drivers))
    if causes:
        pieces.append("root cause " + ", ".join(c.replace("_", " ") for c in causes))
    if repair_states:
        pieces.append("repair status " + ", ".join(s.replace("_", " ") for s in repair_states))
    if gate_status == "blocked":
        message = f"{symbol.upper()} read held by integrity gate: " + "; ".join(pieces) + "."
    else:
        message = f"{symbol.upper()} read needs investor-readiness repair: " + "; ".join(pieces) + "."
    task_keys = ",".join(f"{t.get('provider')}:{t.get('action')}" for t in operator_tasks)
    dedup_src = "|".join([symbol.upper(), region, str(structure_version), gate_status, ",".join(codes), ",".join(drivers), status, task_keys])
    dedup_key = "driver-integrity:" + hashlib.sha256(dedup_src.encode("utf-8")).hexdigest()[:24]
    payload = {
        "symbol": symbol.upper(),
        "region": region,
        "structure_version": int(structure_version),
        "status": status,
        "severity": "high" if gate_status == "blocked" or int(audit.get("n_high") or 0) > 0 else "medium",
        "gate_status": gate_status,
        "codes": codes,
        "driver_ids": drivers,
        "root_causes": causes,
        "repair_statuses": repair_states,
        "operator_tasks": operator_tasks,
        "message": message,
        "dedup_key": dedup_key,
        "checked_at": gate.get("checked_at") or audit.get("audited_at"),
    }
    return {"payload": payload, "gate": gate, "repair": repair or {}, "message": message, "dedup_key": dedup_key}


def _send_operator_email(payload: dict[str, Any], gate: dict[str, Any], repair: dict[str, Any], dedup_key: str) -> bool:
    if not settings.INTEGRITY_OPERATOR_EMAIL_ENABLED or not settings.INTEGRITY_OPERATOR_EMAIL:
        return False
    try:
        from ..email_sender import _send

        symbol = html.escape(str(payload.get("symbol") or ""))
        subject = f"[Dawo integrity] {symbol} read needs attention"
        body = (
            f"<h3>Integrity gate needs attention: {symbol}</h3>"
            f"<p>{html.escape(str(payload.get('message') or ''))}</p>"
            f"<p><strong>Status:</strong> {html.escape(str(payload.get('status') or ''))}</p>"
            f"<p><strong>Version:</strong> {html.escape(str(payload.get('structure_version') or ''))}</p>"
            f"<p><strong>Dedup:</strong> {html.escape(dedup_key)}</p>"
            "<h4>Gate</h4>"
            f"<pre>{html.escape(json.dumps(gate, indent=2, default=str))}</pre>"
            "<h4>Repair</h4>"
            f"<pre>{html.escape(json.dumps(repair, indent=2, default=str))}</pre>"
        )
        return bool(_send(settings.INTEGRITY_OPERATOR_EMAIL, subject, body, "driver_integrity", dedup_key))
    except Exception as e:
        log.warning("driver integrity operator email failed: %s", e)
        return False


def _send_operator_notification(payload: dict[str, Any]) -> bool:
    uid = (settings.INTEGRITY_OPERATOR_USER_ID or "").strip()
    if not uid:
        return False
    try:
        from .. import notifications

        out = notifications.enqueue(
            uid,
            "driver_integrity_repair_needed",
            {
                "symbol": payload.get("symbol"),
                "headline": f"{payload.get('symbol')} read needs integrity repair",
                "reason": payload.get("message"),
                "status": payload.get("status"),
                "structure_version": payload.get("structure_version"),
                "dedup_key": payload.get("dedup_key"),
                "action_hint": "Open read",
            },
        )
        return bool(out.get("ok") and not out.get("skipped"))
    except Exception as e:
        log.warning("driver integrity operator notification failed: %s", e)
        return False


def _slack_webhook() -> str:
    return (
        (os.getenv("INTEGRITY_SLACK_WEBHOOK_URL") or "").strip()
        or (os.getenv("ALERTS_SLACK_WEBHOOK_URL") or "").strip()
        or (os.getenv("SLACK_WEBHOOK_URL") or "").strip()
    )


def _send_operator_slack(payload: dict[str, Any], gate: dict[str, Any], repair: dict[str, Any], dedup_key: str) -> bool:
    webhook = _slack_webhook()
    if not webhook:
        return False
    from . import operator_control as OC

    mention = (
        (os.getenv("INTEGRITY_SLACK_MENTION") or "").strip()
        or (os.getenv("ALERTS_SLACK_MENTION") or "").strip()
    )
    env_name = (os.getenv("ENVIRONMENT") or os.getenv("FLY_APP_NAME") or "unknown").strip()
    symbol = str(payload.get("symbol") or "").upper()
    codes = ", ".join(str(c) for c in (payload.get("codes") or [])) or "unknown"
    drivers = ", ".join(str(d) for d in (payload.get("driver_ids") or [])) or "none"
    statuses = ", ".join(str(s).replace("_", " ") for s in (payload.get("repair_statuses") or [])) or str(payload.get("status") or "")
    items = (gate.get("blockers") or []) or (gate.get("warnings") or [])
    top_item = str((items[0] or {}).get("text") or "")[:500] if items else ""
    actions = repair.get("actions") or []
    action_text = ", ".join(str(a.get("kind") or "repair").replace("_", " ") for a in actions if isinstance(a, dict)) or "none"
    operator_tasks = payload.get("operator_tasks") or []
    app_base = (os.getenv("APP_BASE_URL") or "https://www.dawo.ai").rstrip("/")
    lines: list[str] = []
    if mention:
        lines.append(mention)
    lines.extend([
        f"*Dawo integrity repair needs attention: `{symbol}`*",
        f"- env: `{env_name}`",
        f"- status: `{payload.get('status')}`",
        f"- gate: `{payload.get('gate_status')}`",
        f"- version: `{payload.get('structure_version')}`",
        f"- issues: `{codes}`",
        f"- drivers: `{drivers}`",
        f"- repair status: `{statuses}`",
        f"- attempted actions: `{action_text}`",
        f"- dedup: `{dedup_key}`",
        f"- read: {app_base}/read/{symbol}",
    ])
    for i, task in enumerate(operator_tasks[:5], start=1):
        lines.append(
            f"- operator task {i}: `{task.get('provider')}` - {task.get('action')} "
            f"({task.get('reason')})"
        )
    if top_item:
        lines.append(f"- top issue: {top_item}")
    button_specs = OC.slack_action_specs(payload, repair, dedup_key)
    buttons = []
    for spec in button_specs:
        value_payload = spec.get("value") if isinstance(spec.get("value"), dict) else {}
        button = {
            "type": "button",
            "text": {"type": "plain_text", "text": str(spec.get("label") or "Run action")[:75]},
            "action_id": str(spec.get("action_id") or OC.SLACK_DYNAMIC_ACTION_ID),
            "value": json.dumps(value_payload, default=str, separators=(",", ":"), sort_keys=True)[:2000],
        }
        if spec.get("style") in {"primary", "danger"}:
            button["style"] = spec["style"]
        buttons.append(button)
    blocks = [
        {
            "type": "section",
            "text": {"type": "mrkdwn", "text": "\n".join(lines)[:2800]},
        },
    ]
    if buttons:
        blocks.append({"type": "actions", "elements": buttons[:5]})
    try:
        requests.post(webhook, json={"text": "\n".join(lines)[:3000], "blocks": blocks}, timeout=10).raise_for_status()
        return True
    except Exception as e:
        log.warning("driver integrity Slack alert failed: %s", e)
        return False


def _set_notified(conn, message_id: int, *, slack: bool, in_app: bool, email: bool) -> None:
    if not (slack or in_app or email):
        return
    now = _now_iso()
    sets = []
    params: dict[str, Any] = {"id": int(message_id), "now": now}
    if slack:
        sets.append("notified_slack_at = COALESCE(notified_slack_at, :now)")
    if in_app:
        sets.append("notified_in_app_at = COALESCE(notified_in_app_at, :now)")
    if email:
        sets.append("notified_email_at = COALESCE(notified_email_at, :now)")
    try:
        with conn.begin_nested():
            conn.execute(text(f"UPDATE driver_integrity_messages SET {', '.join(sets)} WHERE id = :id"), params)
        conn.commit()
    except Exception as e:
        try:
            conn.rollback()
        except Exception:
            pass
        log.warning("driver integrity notify stamp failed: %s", e)


def resolve_symbol_messages(
    conn,
    symbol: str,
    region: str,
    *,
    keep_dedup_key: str | None = None,
) -> int:
    """Resolve stale owner messages for a symbol.

    A symbol has one current read state. When a fresh diagnosis supersedes an
    older one, or a baseline proves the read now passes, the older messages
    should leave the open work queue while remaining in history.
    """
    sym = str(symbol or "").upper()
    reg = str(region or "us")
    if not sym:
        return 0
    now = _now_iso()
    params: dict[str, Any] = {"s": sym, "r": reg, "now": now}
    extra = ""
    if keep_dedup_key:
        params["keep"] = keep_dedup_key
        extra = "AND dedup_key <> :keep"
    try:
        with conn.begin_nested():
            res = conn.execute(
                text(
                    f"""
                    UPDATE driver_integrity_messages
                    SET resolved_at = COALESCE(resolved_at, :now)
                    WHERE symbol = :s AND region = :r AND resolved_at IS NULL
                    {extra}
                    """
                ),
                params,
            )
        conn.commit()
        return int(getattr(res, "rowcount", 0) or 0)
    except Exception as e:
        try:
            conn.rollback()
        except Exception:
            pass
        log.warning("driver integrity message resolve failed for %s: %s", sym, e)
        return 0


def record(conn, symbol: str, region: str, structure_version: int, audit: dict[str, Any]) -> dict[str, Any] | None:
    """Persist and fan out an owner-only message for unresolved blocked reads.

    Returns a compact reference that can be stored with the audit ledger. It
    never raises; a failure here must not affect the read path.
    """
    built = _build(symbol, region, structure_version, audit)
    if not built:
        return None
    payload = built["payload"]
    dedup_key = built["dedup_key"]
    now = _now_iso()
    message_id: int | None = None
    created = False
    try:
        with conn.begin_nested():
            row = conn.execute(
                text("SELECT id FROM driver_integrity_messages WHERE dedup_key = :d"),
                {"d": dedup_key},
            ).fetchone()
            params = {
                "s": symbol.upper(),
                "r": region,
                "v": int(structure_version),
                "status": payload["status"],
                "severity": payload["severity"],
                "d": dedup_key,
                "m": built["message"],
                "g": _json(built["gate"]),
                "rp": _json(built["repair"]),
                "p": _json(payload),
                "now": now,
            }
            if row:
                message_id = int(row[0])
                conn.execute(
                    text(
                        """
                        UPDATE driver_integrity_messages
                        SET status = :status, severity = :severity, message = :m,
                            gate_json = :g, repair_json = :rp, payload_json = :p,
                            updated_at = :now, resolved_at = NULL
                        WHERE dedup_key = :d
                        """
                    ),
                    params,
                )
            else:
                created = True
                conn.execute(
                    text(
                        """
                        INSERT INTO driver_integrity_messages
                          (symbol, region, structure_version, status, severity, dedup_key,
                           message, gate_json, repair_json, payload_json, created_at, updated_at)
                        VALUES
                          (:s, :r, :v, :status, :severity, :d, :m, :g, :rp, :p, :now, :now)
                        """
                    ),
                    params,
                )
                fetched = conn.execute(
                    text("SELECT id FROM driver_integrity_messages WHERE dedup_key = :d"),
                    {"d": dedup_key},
                ).fetchone()
                message_id = int(fetched[0]) if fetched else None
        conn.commit()
    except Exception as e:
        try:
            conn.rollback()
        except Exception:
            pass
        log.warning("driver integrity message record failed for %s: %s", symbol, e)
        return {"ok": False, "error": str(e)[:200], "dedup_key": dedup_key}

    notified = {"slack": False, "in_app": False, "email": False}
    if created:
        notified["slack"] = _send_operator_slack(payload, built["gate"], built["repair"], dedup_key)
        notified["in_app"] = _send_operator_notification(payload)
        if not notified["slack"]:
            notified["email"] = _send_operator_email(payload, built["gate"], built["repair"], dedup_key)
        if message_id:
            _set_notified(conn, message_id, slack=notified["slack"], in_app=notified["in_app"], email=notified["email"])
    resolve_symbol_messages(conn, symbol, region, keep_dedup_key=dedup_key)
    return {
        "ok": True,
        "id": message_id,
        "created": created,
        "status": payload["status"],
        "dedup_key": dedup_key,
        "notified": notified,
    }

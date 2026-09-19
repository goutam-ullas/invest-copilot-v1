"""Human-operator controls for driver integrity repair.

This module is intentionally transport-neutral. Slack, CLI scripts, or an
internal dashboard can all call the same functions so the audit trail and retry
semantics stay identical.
"""
from __future__ import annotations

import json
import logging
import re
import shlex
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text

from ...db import get_engine

log = logging.getLogger(__name__)

HELP_TEXT = (
    "Dawo operator commands:\n"
    "`/dawo retry <SYMBOL|driver-integrity:...|demo>` - rerun the persisted repair path.\n"
    "`/dawo continue <SYMBOL|driver-integrity:...|demo>` - alias for retry.\n"
    "`/dawo status [SYMBOL|driver-integrity:...|demo]` - show current operator status.\n"
    "`/dawo baseline [demo|SYMBOL[,SYMBOL...]]` - run the persisted quality baseline."
)

SLACK_DYNAMIC_ACTION_ID = "dawo_operator_action"


def _json(v: Any) -> str:
    return json.dumps(v if v is not None else {}, default=str, sort_keys=True)


def _json_expr(conn, name: str) -> str:
    return f":{name}" if conn.engine.dialect.name == "sqlite" else f"CAST(:{name} AS JSONB)"


def _load(v: Any, default: Any = None) -> Any:
    if v is None:
        return default
    if isinstance(v, (dict, list)):
        return v
    try:
        return json.loads(v)
    except Exception:
        return default


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _symbolish(value: str) -> bool:
    return bool(re.fullmatch(r"[A-Z][A-Z0-9.\-]{0,9}", str(value or "").upper()))


def _short_label(text_value: str, limit: int = 75) -> str:
    text_value = " ".join(str(text_value or "").split())
    if len(text_value) <= limit:
        return text_value
    return text_value[: max(0, limit - 3)].rstrip() + "..."


def _dynamic_action_id(action: str, fix_type: str) -> str:
    suffix = re.sub(r"[^a-z0-9_]+", "_", f"{action}_{fix_type}".lower()).strip("_")
    return f"{SLACK_DYNAMIC_ACTION_ID}_{suffix[:180] or 'run'}"


def _first_present(payload: dict[str, Any], *names: str) -> str:
    for name in names:
        value = str(payload.get(name) or "").strip()
        if value:
            return value
    return ""


def _operator_action_payload(
    alert_payload: dict[str, Any],
    *,
    action: str,
    label: str,
    fix_type: str,
    provider: str | None = None,
    source: str | None = None,
) -> dict[str, Any]:
    target = _first_present(alert_payload, "dedup_key", "symbol") or "demo"
    out = {
        "schema": "dawo.operator_action.v1",
        "action": action,
        "label": label,
        "target": target,
        "dedup_key": str(alert_payload.get("dedup_key") or ""),
        "symbol": str(alert_payload.get("symbol") or "").upper(),
        "region": str(alert_payload.get("region") or "us"),
        "fix_type": fix_type,
        "provider": provider or "",
        "source": source or "",
        "codes": [str(c) for c in (alert_payload.get("codes") or [])[:6]],
        "repair_statuses": [str(s) for s in (alert_payload.get("repair_statuses") or [])[:6]],
        "driver_ids": [str(d) for d in (alert_payload.get("driver_ids") or [])[:6]],
    }
    return {k: v for k, v in out.items() if v not in ("", [], None)}


def _operator_button(
    alert_payload: dict[str, Any],
    *,
    label: str,
    fix_type: str,
    provider: str | None = None,
    source: str | None = None,
    action: str = "retry_after_human_fix",
    style: str | None = None,
) -> dict[str, Any]:
    value = _operator_action_payload(
        alert_payload,
        action=action,
        label=label,
        fix_type=fix_type,
        provider=provider,
        source=source,
    )
    out = {
        "label": _short_label(label),
        "action_id": _dynamic_action_id(action, fix_type),
        "value": value,
    }
    if style:
        out["style"] = style
    return out


def _append_action_once(actions: list[dict[str, Any]], action: dict[str, Any]) -> None:
    value = action.get("value") if isinstance(action, dict) else {}
    key = (
        str((value or {}).get("action") or ""),
        str((value or {}).get("fix_type") or ""),
        str((value or {}).get("provider") or ""),
        str((value or {}).get("source") or ""),
    )
    for existing in actions:
        ev = existing.get("value") or {}
        existing_key = (
            str(ev.get("action") or ""),
            str(ev.get("fix_type") or ""),
            str(ev.get("provider") or ""),
            str(ev.get("source") or ""),
        )
        if existing_key == key:
            return
    actions.append(action)


def slack_action_specs(
    alert_payload: dict[str, Any],
    repair: dict[str, Any] | None = None,
    dedup_key: str | None = None,
) -> list[dict[str, Any]]:
    """Build context-specific Slack actions for an integrity alert.

    The buttons describe the human action that has just been completed, then
    route back through the same persisted repair/retry path.
    """
    payload = dict(alert_payload or {})
    if dedup_key and not payload.get("dedup_key"):
        payload["dedup_key"] = dedup_key
    actions: list[dict[str, Any]] = []
    tasks = [t for t in (payload.get("operator_tasks") or []) if isinstance(t, dict)]
    codes = {str(c) for c in (payload.get("codes") or [])}
    statuses = {str(s) for s in (payload.get("repair_statuses") or [])}
    repair_blob = json.dumps(repair or {}, default=str).lower()

    for task in tasks:
        provider = str(task.get("provider") or "")
        source = str(task.get("source") or "")
        p = provider.lower()
        s = source.lower()
        task_blob = json.dumps(task, default=str).lower()
        style = "primary" if not actions else None
        if p == "anthropic":
            if "case" in s or "xe_case" in task_blob:
                label = "Anthropic fixed - retry case generation"
                fix_type = "anthropic_case_generation_restored"
            else:
                label = "Anthropic fixed - retry extraction"
                fix_type = "anthropic_extraction_restored"
            _append_action_once(actions, _operator_button(
                payload, label=label, fix_type=fix_type, provider=provider, source=source, style=style
            ))
        elif p == "financial modeling prep":
            if "transcript" in s or "transcript" in task_blob:
                label = "FMP fixed - rerun transcript refresh"
                fix_type = "fmp_transcript_access_restored"
            else:
                label = "FMP fixed - rerun data refresh"
                fix_type = "fmp_data_access_restored"
            _append_action_once(actions, _operator_button(
                payload, label=label, fix_type=fix_type, provider=provider, source=source, style=style
            ))
        elif p == "api ninjas":
            _append_action_once(actions, _operator_button(
                payload,
                label="API Ninjas fixed - retry fallback",
                fix_type="api_ninjas_access_restored",
                provider=provider,
                source=source,
                style=style,
            ))
        elif p == "fred":
            _append_action_once(actions, _operator_button(
                payload,
                label="FRED fixed - rerun watch refresh",
                fix_type="fred_access_restored",
                provider=provider,
                source=source,
                style=style,
            ))
        elif p == "dawo valuation kernel":
            _append_action_once(actions, _operator_button(
                payload,
                label="Kernel inputs reviewed - rerun gate",
                fix_type="valuation_kernel_reconciled",
                provider=provider,
                source=source,
                style=style,
            ))
        elif p == "dawo driver model":
            _append_action_once(actions, _operator_button(
                payload,
                label="Consensus mapping fixed - rerun gate",
                fix_type="consensus_driver_mapping_reconciled",
                provider=provider,
                source=source,
                style=style,
            ))
        elif p == "dawo calibration loop":
            _append_action_once(actions, _operator_button(
                payload,
                label="Calibration rebuilt - rerun read",
                fix_type="forecast_calibration_rebuilt",
                provider=provider,
                source=source,
                style=style,
            ))
        elif p == "dawo data refresh":
            _append_action_once(actions, _operator_button(
                payload,
                label="Driver data refreshed - recheck read",
                fix_type="driver_data_refresh_completed",
                provider=provider,
                source=source,
                style=style,
            ))
        elif p == "dawo data reconciliation":
            _append_action_once(actions, _operator_button(
                payload,
                label="Provider values reconciled - recheck",
                fix_type="provider_values_reconciled",
                provider=provider,
                source=source,
                style=style,
            ))
        elif p == "dawo watch engine":
            _append_action_once(actions, _operator_button(
                payload,
                label="Watch added - recheck read",
                fix_type="watch_condition_added",
                provider=provider,
                source=source,
                style=style,
            ))
        elif p == "dawo case engine":
            _append_action_once(actions, _operator_button(
                payload,
                label="Case rebuilt - recheck read",
                fix_type="two_sided_case_rebuilt",
                provider=provider,
                source=source,
                style=style,
            ))
        elif p == "dawo read composer":
            _append_action_once(actions, _operator_button(
                payload,
                label="Decision surface rebuilt - recheck",
                fix_type="decision_surface_rebuilt",
                provider=provider,
                source=source,
                style=style,
            ))

    if not actions:
        if statuses & {"anthropic_credits_required", "anthropic_credentials_required", "anthropic_rate_limit_retry_required"} or "anthropic" in repair_blob:
            _append_action_once(actions, _operator_button(
                payload,
                label="Anthropic fixed - retry repair",
                fix_type="anthropic_restored",
                provider="Anthropic",
                style="primary",
            ))
        if codes & {"stale_material_driver", "provider_contradiction"} or statuses & {"source_refresh_failed", "observation_refresh_attempted_recheck_required"}:
            _append_action_once(actions, _operator_button(
                payload,
                label="Data source fixed - rerun refresh",
                fix_type="source_refresh_completed",
                provider="Dawo data refresh",
                style="primary" if not actions else None,
            ))
        if codes & {"usefulness_missing_case", "usefulness_stale_case", "usefulness_unbalanced_case"} or "case_rebuild_required" in statuses:
            _append_action_once(actions, _operator_button(
                payload,
                label="Case rebuilt - recheck read",
                fix_type="two_sided_case_rebuilt",
                provider="Dawo case engine",
                style="primary" if not actions else None,
            ))
        if "usefulness_missing_watch" in codes or "watch_template_rebuild_required" in statuses:
            _append_action_once(actions, _operator_button(
                payload,
                label="Watch added - recheck read",
                fix_type="watch_condition_added",
                provider="Dawo watch engine",
                style="primary" if not actions else None,
            ))
        if "usefulness_missing_evidence" in codes or "evidence_tagging_rebuild_required" in statuses:
            _append_action_once(actions, _operator_button(
                payload,
                label="Evidence retagged - recheck read",
                fix_type="evidence_tags_rebuilt",
                provider="Dawo evidence engine",
                style="primary" if not actions else None,
            ))
        if "usefulness_missing_price_needs_summary" in codes or "price_needs_sentence_rebuild_required" in statuses:
            _append_action_once(actions, _operator_button(
                payload,
                label="Summary rebuilt - recheck read",
                fix_type="price_needs_sentence_rebuilt",
                provider="Dawo read composer",
                style="primary" if not actions else None,
            ))
        if "usefulness_missing_scenario" in codes or "scenario_surface_rebuild_required" in statuses:
            _append_action_once(actions, _operator_button(
                payload,
                label="Scenario rebuilt - recheck read",
                fix_type="scenario_surface_rebuilt",
                provider="Dawo scenario engine",
                style="primary" if not actions else None,
            ))
        if codes & {"kernel_gap_unexplained", "kernel_inputs_reconciliation_required"} or "kernel_reconciliation_required" in statuses:
            _append_action_once(actions, _operator_button(
                payload,
                label="Kernel inputs reviewed - rerun gate",
                fix_type="valuation_kernel_reconciled",
                provider="Dawo valuation kernel",
                style="primary" if not actions else None,
            ))

    if not actions:
        _append_action_once(actions, _operator_button(
            payload,
            label="Repair completed - retry gate",
            fix_type="manual_repair_completed",
            style="primary",
        ))

    target = _first_present(payload, "dedup_key", "symbol") or "demo"
    status_value = {
        "schema": "dawo.operator_action.v1",
        "action": "show_status",
        "target": target,
        "dedup_key": str(payload.get("dedup_key") or ""),
        "symbol": str(payload.get("symbol") or "").upper(),
        "region": str(payload.get("region") or "us"),
    }
    status_value = {k: v for k, v in status_value.items() if v not in ("", [], None)}
    status_action = {
        "label": "Show current status",
        "action_id": _dynamic_action_id("show_status", "current_status"),
        "value": status_value,
    }
    return actions[:4] + [status_action]


def command_from_action_payload(payload: dict[str, Any]) -> str | None:
    action = str(payload.get("action") or "").strip()
    target = _first_present(payload, "target", "dedup_key", "symbol") or "demo"
    if action in {
        "retry_after_human_fix",
        "retry_repair",
        "rerun_case_generation",
        "rerun_data_refresh",
        "rerun_kernel_reconciliation",
        "rerun_read_composer",
    }:
        return f"retry {target}"
    if action == "show_status":
        return f"status {target}"
    if action == "run_baseline":
        return f"baseline {target or 'demo'}"
    return None


def command_from_slack_action(action: dict[str, Any]) -> str | None:
    action_id = str(action.get("action_id") or "")
    value = str(action.get("value") or "").strip()
    if (action_id == SLACK_DYNAMIC_ACTION_ID or action_id.startswith(f"{SLACK_DYNAMIC_ACTION_ID}_")) and value:
        try:
            payload = json.loads(value)
        except json.JSONDecodeError:
            payload = {}
        if isinstance(payload, dict):
            return command_from_action_payload(payload)
        return None
    if action_id == "dawo_retry_repair" and value:
        return f"retry {value}"
    if action_id == "dawo_show_status":
        return f"status {value or 'demo'}"
    if action_id == "dawo_run_demo_baseline":
        return "baseline demo"
    return None


def _record_action(conn, payload: dict[str, Any]) -> None:
    try:
        js = {name: _json_expr(conn, name) for name in ("request_json", "result_json")}
        with conn.begin_nested():
            conn.execute(text(f"""
                INSERT INTO driver_operator_actions
                  (source, action, actor_user_id, actor_user_name, channel_id, channel_name,
                   command_text, target, dedup_key, symbol, region, status, request_json, result_json)
                VALUES
                  (:source, :action, :actor_user_id, :actor_user_name, :channel_id, :channel_name,
                   :command_text, :target, :dedup_key, :symbol, :region, :status,
                   {js['request_json']}, {js['result_json']})
            """), {
                "source": str(payload.get("source") or "unknown"),
                "action": str(payload.get("action") or "unknown"),
                "actor_user_id": payload.get("actor_user_id"),
                "actor_user_name": payload.get("actor_user_name"),
                "channel_id": payload.get("channel_id"),
                "channel_name": payload.get("channel_name"),
                "command_text": payload.get("command_text"),
                "target": payload.get("target"),
                "dedup_key": payload.get("dedup_key"),
                "symbol": payload.get("symbol"),
                "region": payload.get("region") or "us",
                "status": str(payload.get("status") or "unknown"),
                "request_json": _json(payload.get("request")),
                "result_json": _json(payload.get("result")),
            })
        conn.commit()
    except Exception as e:
        try:
            conn.rollback()
        except Exception:
            pass
        log.warning("driver operator action audit failed: %s", e)


def _message_by_dedup(conn, dedup_key: str) -> dict[str, Any] | None:
    row = conn.execute(text("""
        SELECT symbol, region, structure_version, payload_json, status, severity, resolved_at
        FROM driver_integrity_messages
        WHERE dedup_key = :d
        LIMIT 1
    """), {"d": dedup_key}).fetchone()
    if not row:
        return None
    return {
        "symbol": str(row[0] or "").upper(),
        "region": str(row[1] or "us"),
        "structure_version": row[2],
        "payload": _load(row[3], {}) or {},
        "status": row[4],
        "severity": row[5],
        "resolved_at": str(row[6]) if row[6] else None,
    }


def _read_summary(read: dict[str, Any], region: str) -> dict[str, Any]:
    from . import forecast_ledger as FL

    baseline = FL.build_quality_baseline([read], scope="slack_operator_retry", region=region)
    row = (baseline.get("rows") or [{}])[0]
    audit = read.get("audit") or {}
    repair = audit.get("repair") if isinstance(audit.get("repair"), dict) else {}
    return {
        "symbol": str(read.get("symbol") or row.get("symbol") or "").upper(),
        "ok": bool(read.get("ok", True)),
        "gate": row.get("gate"),
        "polish": row.get("polish"),
        "warnings": row.get("warnings") or [],
        "blockers": row.get("blockers") or [],
        "high_flags": row.get("high_flags") or [],
        "medium_flags": row.get("medium_flags") or [],
        "operator_attention": row.get("operator_attention"),
        "repair": {
            "changed": repair.get("changed"),
            "actions": [a.get("kind") for a in (repair.get("actions") or []) if isinstance(a, dict)],
            "unfixed": [
                {k: u.get(k) for k in ("code", "driver_id", "repair_status") if u.get(k) is not None}
                for u in (repair.get("unfixed") or [])
                if isinstance(u, dict)
            ],
        } if repair else None,
    }


def retry_symbol(symbol: str, *, region: str = "us", source: str = "slack", actor: dict[str, Any] | None = None,
                 command_text: str | None = None, target: str | None = None, dedup_key: str | None = None) -> dict[str, Any]:
    sym = str(symbol or "").strip().upper()
    reg = str(region or "us")
    actor = actor or {}
    if not _symbolish(sym):
        out = {"ok": False, "status": "invalid_symbol", "text": f"Invalid symbol `{symbol}`."}
        return out
    with get_engine().connect() as conn:
        from .consultation import consult
        from . import operator_messages as OM

        try:
            read = consult(sym, reg, conn=conn, persist=True, _sanitize_audit=False)
            summary = _read_summary(read if isinstance(read, dict) else {"symbol": sym, "ok": False}, reg)
            if summary.get("gate") == "pass":
                OM.resolve_symbol_messages(conn, sym, reg, keep_dedup_key=None)
            status = "repaired" if summary.get("gate") == "pass" else "still_needs_attention"
            out = {"ok": True, "action": "retry", "status": status, **summary}
        except Exception as e:
            try:
                conn.rollback()
            except Exception:
                pass
            out = {"ok": False, "action": "retry", "status": "retry_failed", "symbol": sym, "error": str(e)[:300]}
        _record_action(conn, {
            "source": source,
            "action": "retry",
            "actor_user_id": actor.get("user_id"),
            "actor_user_name": actor.get("user_name"),
            "channel_id": actor.get("channel_id"),
            "channel_name": actor.get("channel_name"),
            "command_text": command_text,
            "target": target or sym,
            "dedup_key": dedup_key,
            "symbol": sym,
            "region": reg,
            "status": out.get("status"),
            "request": {"symbol": sym, "region": reg, "dedup_key": dedup_key},
            "result": out,
        })
        return out


def retry_dedup(dedup_key: str, *, source: str = "slack", actor: dict[str, Any] | None = None,
                command_text: str | None = None) -> dict[str, Any]:
    dedup = str(dedup_key or "").strip()
    actor = actor or {}
    if not dedup.startswith("driver-integrity:"):
        return {"ok": False, "status": "invalid_dedup_key", "text": "Expected a `driver-integrity:...` key."}
    with get_engine().connect() as conn:
        msg = _message_by_dedup(conn, dedup)
    if not msg or not msg.get("symbol"):
        out = {"ok": False, "status": "dedup_not_found", "dedup_key": dedup, "text": f"No open integrity message found for `{dedup}`."}
        with get_engine().connect() as conn:
            _record_action(conn, {
                "source": source,
                "action": "retry",
                "actor_user_id": actor.get("user_id"),
                "actor_user_name": actor.get("user_name"),
                "channel_id": actor.get("channel_id"),
                "channel_name": actor.get("channel_name"),
                "command_text": command_text,
                "target": dedup,
                "dedup_key": dedup,
                "status": out["status"],
                "request": {"dedup_key": dedup},
                "result": out,
            })
        return out
    return retry_symbol(
        msg["symbol"],
        region=msg.get("region") or "us",
        source=source,
        actor=actor,
        command_text=command_text,
        target=dedup,
        dedup_key=dedup,
    )


def run_quality_baseline(target: str = "demo", *, region: str = "us", source: str = "slack",
                         actor: dict[str, Any] | None = None, command_text: str | None = None) -> dict[str, Any]:
    from . import forecast_ledger as FL

    actor = actor or {}
    raw = str(target or "demo").strip()
    if raw.lower() in {"demo", "demo_portfolio", "all", "see-it-live", "see_it_live"}:
        symbols = list(FL.DEFAULT_QUALITY_BASELINE_SYMBOLS)
        include_tsm = True
        label = "demo_portfolio"
    else:
        symbols = [s.strip().upper() for s in raw.split(",") if s.strip()]
        include_tsm = "TSM" in symbols
        symbols = [s for s in symbols if s != "TSM"]
        label = "slack_operator"
    with get_engine().connect() as conn:
        try:
            baseline = FL.run_quality_baseline(
                symbols,
                region=region,
                scope=label,
                include_tsm=include_tsm,
                persist=True,
            )
            metrics = baseline.get("metrics") or {}
            out = {
                "ok": bool(baseline.get("ok")),
                "action": "baseline",
                "status": "baseline_complete",
                "scope": label,
                "symbols": baseline.get("symbols") or symbols,
                "run_id": baseline.get("run_id"),
                "metrics": metrics,
            }
        except Exception as e:
            out = {"ok": False, "action": "baseline", "status": "baseline_failed", "error": str(e)[:300]}
        _record_action(conn, {
            "source": source,
            "action": "baseline",
            "actor_user_id": actor.get("user_id"),
            "actor_user_name": actor.get("user_name"),
            "channel_id": actor.get("channel_id"),
            "channel_name": actor.get("channel_name"),
            "command_text": command_text,
            "target": raw,
            "region": region,
            "status": out.get("status"),
            "request": {"target": raw, "region": region},
            "result": out,
        })
        return out


def status_report(target: str | None = None, *, region: str = "us", source: str = "slack",
                  actor: dict[str, Any] | None = None, command_text: str | None = None) -> dict[str, Any]:
    from . import forecast_ledger as FL

    actor = actor or {}
    raw = str(target or "demo").strip()
    dedup_key = raw if raw.startswith("driver-integrity:") else None
    symbols: list[str] | None = None
    if dedup_key:
        with get_engine().connect() as conn:
            msg = _message_by_dedup(conn, dedup_key)
        symbols = [msg["symbol"]] if msg and msg.get("symbol") else []
    elif raw and raw.lower() not in {"demo", "demo_portfolio", "all", "see-it-live", "see_it_live"}:
        symbols = [s.strip().upper() for s in raw.split(",") if s.strip()]
    with get_engine().connect() as conn:
        try:
            report = FL.operator_health_report(conn, region=region, scope="demo_portfolio", symbols=symbols)
            out = {
                "ok": True,
                "action": "status",
                "status": "status_complete",
                "symbols": report.get("symbols") or symbols or report.get("symbols"),
                "open_messages": report.get("open_messages") or [],
                "degraded": report.get("degraded") or [],
                "latest_metrics": ((report.get("latest_baseline") or {}).get("metrics") or {}),
            }
        except Exception as e:
            out = {"ok": False, "action": "status", "status": "status_failed", "error": str(e)[:300]}
        _record_action(conn, {
            "source": source,
            "action": "status",
            "actor_user_id": actor.get("user_id"),
            "actor_user_name": actor.get("user_name"),
            "channel_id": actor.get("channel_id"),
            "channel_name": actor.get("channel_name"),
            "command_text": command_text,
            "target": raw,
            "dedup_key": dedup_key,
            "region": region,
            "status": out.get("status"),
            "request": {"target": raw, "region": region},
            "result": out,
        })
        return out


def run_command(text_value: str, *, source: str = "slack", actor: dict[str, Any] | None = None) -> dict[str, Any]:
    text_value = str(text_value or "").strip()
    actor = actor or {}
    try:
        parts = shlex.split(text_value)
    except ValueError:
        parts = text_value.split()
    if not parts or parts[0].lower() in {"help", "-h", "--help"}:
        return {"ok": True, "action": "help", "status": "help", "text": HELP_TEXT}
    action = parts[0].lower()
    target = parts[1] if len(parts) > 1 else ""
    if action in {"retry", "continue", "rerun"}:
        if not target:
            return {"ok": False, "action": "retry", "status": "usage_error", "text": "Usage: `/dawo retry <SYMBOL|driver-integrity:...|demo>`"}
        if target.startswith("driver-integrity:"):
            return retry_dedup(target, source=source, actor=actor, command_text=text_value)
        if target.lower() in {"demo", "demo_portfolio", "all", "see-it-live", "see_it_live"}:
            return run_quality_baseline("demo", source=source, actor=actor, command_text=text_value)
        return retry_symbol(target, source=source, actor=actor, command_text=text_value, target=target)
    if action in {"baseline", "run-baseline"}:
        return run_quality_baseline(target or "demo", source=source, actor=actor, command_text=text_value)
    if action in {"status", "show"}:
        return status_report(target or "demo", source=source, actor=actor, command_text=text_value)
    return {"ok": False, "action": action, "status": "usage_error", "text": HELP_TEXT}


def format_result(result: dict[str, Any]) -> str:
    if not isinstance(result, dict):
        return "Dawo operator command finished with an unknown result."
    if result.get("action") == "help":
        return str(result.get("text") or HELP_TEXT)
    if not result.get("ok"):
        return f"*Dawo operator command failed*: `{result.get('status')}`\n{result.get('text') or result.get('error') or ''}".strip()
    action = result.get("action")
    if action == "retry":
        symbol = result.get("symbol") or "symbol"
        lines = [
            f"*Retry complete for `{symbol}`*: `{result.get('status')}`",
            f"- gate: `{result.get('gate')}`",
            f"- polish: `{result.get('polish')}`",
        ]
        if result.get("warnings"):
            lines.append(f"- warnings: `{', '.join(result.get('warnings') or [])}`")
        repair = result.get("repair") or {}
        if repair.get("actions"):
            lines.append(f"- repair actions: `{', '.join(repair.get('actions') or [])}`")
        op = result.get("operator_attention") or {}
        tasks = op.get("operator_tasks") or []
        for i, task in enumerate(tasks[:4], start=1):
            lines.append(f"- next task {i}: `{task.get('provider')}` - {task.get('action')}")
        return "\n".join(lines)
    if action == "baseline":
        metrics = result.get("metrics") or {}
        gate = metrics.get("gate") or {}
        polish = metrics.get("polish") or {}
        op = metrics.get("operator_attention") or {}
        return "\n".join([
            f"*Baseline complete*: `{result.get('scope')}`",
            f"- symbols: `{len(result.get('symbols') or [])}`",
            f"- gate: `{gate}`",
            f"- polish: `{polish}`",
            f"- operator attention: `{op.get('symbols', 0)}` symbols",
            f"- run: `{result.get('run_id') or 'not persisted'}`",
        ])
    if action == "status":
        open_messages = result.get("open_messages") or []
        degraded = result.get("degraded") or []
        lines = [
            "*Dawo operator status*",
            f"- open messages: `{len(open_messages)}`",
            f"- degraded reads: `{len(degraded)}`",
        ]
        for item in open_messages[:5]:
            lines.append(f"- `{item.get('symbol')}` {item.get('status')}: {', '.join(item.get('codes') or [])}")
        return "\n".join(lines)
    return f"Dawo operator command complete: `{result.get('status')}`"

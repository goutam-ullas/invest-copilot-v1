from __future__ import annotations

import os
import uuid
from datetime import datetime, timezone
from typing import Any

import requests
from sqlalchemy import text

from ..db import get_engine
from ..migrations import has_table, require_table
from .phase1_sources import PHASE1_SOURCE_IDS
from .research_factory_store import dumps_json, json_bind, loads_json, normalize_region, now_iso, ts_bind

_SOFT_PHASE1_ERROR_SOURCES = {
    s.strip().lower()
    for s in (os.getenv("PHASE1_SOFT_ERROR_SOURCES", "finra_short_interest").split(","))
    if s.strip()
}


def _parse_dt(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    except Exception:
        return None


def _table_has_column(table_name: str, column_name: str) -> bool:
    eng = get_engine()
    with eng.connect() as conn:
        if eng.dialect.name == "sqlite":
            try:
                rows = conn.execute(text(f"PRAGMA table_info({table_name})")).mappings().all()
            except Exception:
                return False
            return any(str(r.get("name") or "").lower() == column_name.lower() for r in rows)
        row = conn.execute(
            text(
                """
                SELECT 1
                FROM information_schema.columns
                WHERE table_schema='public'
                  AND table_name=:table_name
                  AND column_name=:column_name
                LIMIT 1
                """
            ),
            {"table_name": table_name, "column_name": column_name},
        ).first()
    return bool(row)


def _tenant_table_targets() -> list[str]:
    return [
        "user_investment_policy",
        "user_candidate_sets",
        "user_recommendations",
        "user_portfolio_proposals",
        "user_rebalance_plans",
        "recommendation_gate_audit",
    ]


def _check_tenant_columns() -> dict[str, Any]:
    missing_tables: list[str] = []
    missing_columns: dict[str, list[str]] = {}
    for table_name in _tenant_table_targets():
        if not has_table(table_name):
            missing_tables.append(table_name)
            continue
        table_missing: list[str] = []
        for col in ("user_id", "region"):
            if not _table_has_column(table_name, col):
                table_missing.append(col)
        if table_missing:
            missing_columns[table_name] = table_missing
    passed = not missing_tables and not missing_columns
    return {
        "check_name": "tenant_columns_present",
        "severity": "blocker",
        "passed": passed,
        "details": {
            "missing_tables": missing_tables,
            "missing_columns": missing_columns,
        },
    }


def _check_tenant_value_integrity() -> dict[str, Any]:
    offenders: list[dict[str, Any]] = []
    with get_engine().connect() as conn:
        for table_name in _tenant_table_targets():
            if not has_table(table_name):
                continue
            if not _table_has_column(table_name, "user_id"):
                continue
            if not _table_has_column(table_name, "region"):
                continue
            row = conn.execute(
                text(
                    f"""
                    SELECT
                      SUM(CASE WHEN user_id IS NULL OR btrim(COALESCE(user_id, '')) = '' THEN 1 ELSE 0 END) AS bad_user_rows,
                      SUM(CASE WHEN region IS NULL OR lower(btrim(COALESCE(region, ''))) NOT IN ('us', 'india') THEN 1 ELSE 0 END) AS bad_region_rows
                    FROM {table_name}
                    """
                )
            ).mappings().first()
            bad_user = int((row or {}).get("bad_user_rows") or 0)
            bad_region = int((row or {}).get("bad_region_rows") or 0)
            if bad_user > 0 or bad_region > 0:
                offenders.append(
                    {
                        "table_name": table_name,
                        "bad_user_rows": bad_user,
                        "bad_region_rows": bad_region,
                    }
                )
    return {
        "check_name": "tenant_values_valid",
        "severity": "blocker",
        "passed": len(offenders) == 0,
        "details": {"offenders": offenders},
    }


def _check_tenant_constraints_present() -> dict[str, Any]:
    if get_engine().dialect.name == "sqlite":
        return {
            "check_name": "tenant_constraints_present",
            "severity": "warning",
            "passed": True,
            "details": {"skipped": "sqlite"},
        }
    expected: list[str] = []
    for table_name in _tenant_table_targets():
        expected.append(f"ck_{table_name}_user_id_nonempty")
        expected.append(f"ck_{table_name}_region_scope")

    with get_engine().connect() as conn:
        rows = conn.execute(text("SELECT conname FROM pg_constraint")).all()
    found = {str(r[0]) for r in rows}
    missing = [name for name in expected if name not in found]
    return {
        "check_name": "tenant_constraints_present",
        "severity": "blocker",
        "passed": len(missing) == 0,
        "details": {"missing_constraints": missing},
    }


def _check_recommendation_gate_integrity() -> dict[str, Any]:
    if not has_table("user_recommendations") or not has_table("recommendation_gate_audit"):
        return {
            "check_name": "recommendation_gate_integrity",
            "severity": "warning",
            "passed": True,
            "details": {"skipped": "required_tables_missing"},
        }

    def _approved_rows_missing_row_gate(limit: int | None = None) -> list[dict[str, Any]]:
        with get_engine().connect() as conn:
            rows = conn.execute(
                text(
                    """
                    SELECT r.recommendation_id, r.run_id, r.user_id, r.region,
                           g.passed AS gate_passed, g.metrics_json
                    FROM user_recommendations r
                    LEFT JOIN recommendation_gate_audit g
                      ON g.run_id = r.run_id
                     AND g.user_id = r.user_id
                     AND g.region = r.region
                    WHERE lower(COALESCE(r.status, '')) = 'approved'
                    ORDER BY r.region, r.user_id, r.run_id, r.recommendation_id
                    """
                ),
            ).mappings().all()

        offenders: list[dict[str, Any]] = []
        for row in rows:
            rec_id = str(row.get("recommendation_id") or "").strip()
            metrics = loads_json(row.get("metrics_json"), default={})
            checks = metrics.get("checks") if isinstance(metrics, dict) else None

            row_passed = False
            if isinstance(checks, list):
                row_passed = any(
                    str((check or {}).get("recommendation_id") or "").strip() == rec_id
                    and bool((check or {}).get("passed"))
                    for check in checks
                    if isinstance(check, dict)
                )
            elif bool(row.get("gate_passed")):
                # Backward-compatible all-pass audit rows written before the
                # gate stored per-recommendation checks.
                row_passed = True

            if not row_passed:
                offenders.append(
                    {
                        "recommendation_id": rec_id,
                        "run_id": str(row.get("run_id") or ""),
                        "user_id": str(row.get("user_id") or ""),
                        "region": str(row.get("region") or ""),
                    }
                )
                if limit is not None and len(offenders) >= limit:
                    break
        return offenders

    def _count_ungated_approved() -> int:
        return len(_approved_rows_missing_row_gate())

    ungated_before = _count_ungated_approved()
    remediation: dict[str, Any] | None = None
    auto_remediate = os.getenv("VALIDATION_AUTO_REMEDIATE_UNGATED", "1").strip().lower() not in {"0", "false", "no"}
    if ungated_before > 0 and auto_remediate:
        from .recommendation_gate import run_recommendation_gate

        limit = max(1, min(int(os.getenv("VALIDATION_AUTO_REMEDIATE_UNGATED_LIMIT", "500") or "500"), 2000))
        rows = _approved_rows_missing_row_gate(limit=limit)
        seen_scopes: set[tuple[str, str, str]] = set()
        scopes: list[dict[str, str]] = []
        for r in rows:
            scope = {
                "run_id": str(r.get("run_id") or ""),
                "user_id": str(r.get("user_id") or ""),
                "region": str(r.get("region") or ""),
            }
            if not scope["run_id"].strip() or not scope["user_id"].strip():
                continue
            scope_key = (scope["run_id"], scope["user_id"], scope["region"])
            if scope_key in seen_scopes:
                continue
            seen_scopes.add(scope_key)
            scopes.append(scope)

        remediated = 0
        errors: list[dict[str, Any]] = []
        for scope in scopes:
            try:
                run_recommendation_gate(
                    run_id=scope["run_id"],
                    user_id=scope["user_id"],
                    region=scope["region"],
                )
                remediated += 1
            except Exception as exc:  # noqa: BLE001
                errors.append({"scope": scope, "error": str(exc)[:240]})

        remediation = {
            "attempted_scopes": len(scopes),
            "remediated_scopes": remediated,
            "errors": errors,
        }

    ungated_after = _count_ungated_approved()
    details: dict[str, Any] = {"ungated_approved": ungated_after}
    if remediation is not None:
        details["ungated_approved_before"] = ungated_before
        details["auto_remediation"] = remediation

    return {
        "check_name": "recommendation_gate_integrity",
        "severity": "blocker",
        "passed": ungated_after == 0,
        "details": details,
    }


def _phase1_threshold_days(source_id: str) -> int:
    if source_id in {"sec_ticker_map", "nasdaq_symbol_directory"}:
        return 10
    if source_id in {"finra_daily_short_volume"}:
        return 14
    if source_id in {"finra_ats_transparency"}:
        return 35
    if source_id in {"finra_short_interest", "sec_fails_to_deliver", "cftc_cot"}:
        return 35
    if source_id in {"bls_api"}:
        return 70
    if source_id in {"bea_api"}:
        return 120
    if source_id in {"treasury_fiscaldata_api"}:
        return 70
    if source_id in {"fred_api", "fed_h15"}:
        return 21
    return 35


def _check_phase1_source_freshness(*, region: str) -> dict[str, Any]:
    if not has_table("external_source_snapshots"):
        return {
            "check_name": "phase1_source_freshness",
            "severity": "blocker",
            "passed": False,
            "details": {"reason": "external_source_snapshots_missing"},
        }
    with get_engine().connect() as conn:
        rows = conn.execute(
            text(
                """
                SELECT source_id, status, asof_ts, updated_at, record_count
                FROM external_source_snapshots
                WHERE region = :region
                ORDER BY source_id, updated_at DESC, created_at DESC, asof_ts DESC
                """
            ),
            {"region": region},
        ).mappings().all()

    rows_by_source: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        source_id = str(row.get("source_id") or "")
        if not source_id:
            continue
        rows_by_source.setdefault(source_id, []).append(dict(row))

    now = datetime.now(timezone.utc)
    missing: list[str] = []
    stale: list[dict[str, Any]] = []
    errored: list[dict[str, Any]] = []
    soft_errored: list[dict[str, Any]] = []
    transient_errored: list[dict[str, Any]] = []
    for source_id in PHASE1_SOURCE_IDS:
        history = rows_by_source.get(source_id) or []
        if not history:
            missing.append(source_id)
            continue
        latest = history[0]
        latest_status = str(latest.get("status") or "").lower()
        usable = next((r for r in history if str(r.get("status") or "").lower() not in {"error", "failed"}), None)
        rec = usable or latest
        status = str(rec.get("status") or "").lower()
        # Freshness for source monitoring uses the latest successful snapshot update time.
        # Some sources can legitimately have older as-of dates while still being recently refreshed.
        asof = _parse_dt(rec.get("updated_at")) or _parse_dt(rec.get("asof_ts"))
        age_days = None
        is_stale = False
        if asof:
            age_days = (now - asof).total_seconds() / 86400.0
            if age_days > float(_phase1_threshold_days(source_id)):
                is_stale = True
                stale.append({"source_id": source_id, "age_days": round(age_days, 2), "status": status})
        else:
            is_stale = True
            stale.append({"source_id": source_id, "age_days": None, "status": status})

        if latest_status in {"error", "failed"}:
            entry = {"source_id": source_id, "status": latest_status}
            if source_id.lower() in _SOFT_PHASE1_ERROR_SOURCES:
                soft_errored.append(entry)
            elif usable is not None and not is_stale:
                transient_errored.append(entry)
            else:
                errored.append(entry)

    passed = not missing and not stale and not errored
    return {
        "check_name": "phase1_source_freshness",
        "severity": "blocker",
        "passed": passed,
        "details": {
            "missing_sources": missing,
            "stale_sources": stale,
            "errored_sources": errored,
            "soft_errored_sources": soft_errored,
            "transient_errored_sources": transient_errored,
            "sources_seen": sorted(rows_by_source.keys()),
        },
    }


def _check_running_job_staleness() -> dict[str, Any]:
    if not has_table("engine_run_state"):
        return {
            "check_name": "running_job_staleness",
            "severity": "warning",
            "passed": True,
            "details": {"skipped": "engine_run_state_missing"},
        }
    cols = ["run_id", "job_name", "status", "updated_at", "started_at"]
    if _table_has_column("engine_run_state", "last_heartbeat_at"):
        cols.append("last_heartbeat_at")
    with get_engine().connect() as conn:
        rows = conn.execute(
            text(f"SELECT {', '.join(cols)} FROM engine_run_state WHERE status='running'")
        ).mappings().all()

    now = datetime.now(timezone.utc)
    stale_rows: list[dict[str, Any]] = []
    for row in rows:
        ref = _parse_dt(row.get("last_heartbeat_at")) or _parse_dt(row.get("updated_at")) or _parse_dt(row.get("started_at"))
        if not ref:
            continue
        age_minutes = (now - ref).total_seconds() / 60.0
        if age_minutes > 30.0:
            stale_rows.append(
                {
                    "run_id": row.get("run_id"),
                    "job_name": row.get("job_name"),
                    "age_minutes": round(age_minutes, 2),
                }
            )
    return {
        "check_name": "running_job_staleness",
        "severity": "warning",
        "passed": len(stale_rows) == 0,
        "details": {"stale_runs": stale_rows, "running_count": len(rows)},
    }


def _insert_findings(*, validation_run_id: str, checks: list[dict[str, Any]]) -> None:
    require_table("production_validation_findings")
    require_table("tenant_hardening_audit")
    now = now_iso()
    with get_engine().begin() as conn:
        for check in checks:
            conn.execute(
                text(
                    f"""
                    INSERT INTO production_validation_findings (
                      finding_id, validation_run_id, check_name, severity, passed, details_json, created_at
                    ) VALUES (
                      :finding_id, :validation_run_id, :check_name, :severity, :passed, {json_bind('details_json')}, {ts_bind('created_at')}
                    )
                    """
                ),
                {
                    "finding_id": uuid.uuid4().hex,
                    "validation_run_id": validation_run_id,
                    "check_name": str(check.get("check_name") or "unknown"),
                    "severity": str(check.get("severity") or "warning"),
                    "passed": bool(check.get("passed")),
                    "details_json": dumps_json(check.get("details") or {}),
                    "created_at": now,
                },
            )
            if str(check.get("check_name") or "").startswith("tenant_"):
                conn.execute(
                    text(
                        f"""
                        INSERT INTO tenant_hardening_audit (
                          audit_id, validation_run_id, check_name, table_name, passed, details_json, created_at
                        ) VALUES (
                          :audit_id, :validation_run_id, :check_name, :table_name, :passed, {json_bind('details_json')}, {ts_bind('created_at')}
                        )
                        """
                    ),
                    {
                        "audit_id": uuid.uuid4().hex,
                        "validation_run_id": validation_run_id,
                        "check_name": str(check.get("check_name") or "unknown"),
                        "table_name": None,
                        "passed": bool(check.get("passed")),
                        "details_json": dumps_json(check.get("details") or {}),
                        "created_at": now,
                    },
                )


def _start_validation_run(*, region: str, strict: bool, run_scope: str) -> str:
    require_table("production_validation_runs")
    validation_run_id = uuid.uuid4().hex
    now = now_iso()
    with get_engine().begin() as conn:
        conn.execute(
            text(
                f"""
                INSERT INTO production_validation_runs (
                  validation_run_id, region, run_scope, status, strict_mode,
                  summary_json, blockers_json, warnings_json, error,
                  created_at, completed_at, updated_at
                ) VALUES (
                  :validation_run_id, :region, :run_scope, 'running', :strict_mode,
                  {json_bind('summary_json')}, {json_bind('blockers_json')}, {json_bind('warnings_json')}, NULL,
                  {ts_bind('created_at')}, NULL, {ts_bind('updated_at')}
                )
                """
            ),
            {
                "validation_run_id": validation_run_id,
                "region": region,
                "run_scope": run_scope,
                "strict_mode": bool(strict),
                "summary_json": dumps_json({}),
                "blockers_json": dumps_json([]),
                "warnings_json": dumps_json([]),
                "created_at": now,
                "updated_at": now,
            },
        )
    return validation_run_id


def _finish_validation_run(
    *,
    validation_run_id: str,
    status: str,
    summary: dict[str, Any],
    blockers: list[dict[str, Any]],
    warnings: list[dict[str, Any]],
    error: str | None = None,
) -> None:
    now = now_iso()
    with get_engine().begin() as conn:
        conn.execute(
            text(
                f"""
                UPDATE production_validation_runs
                SET status=:status,
                    summary_json={json_bind('summary_json')},
                    blockers_json={json_bind('blockers_json')},
                    warnings_json={json_bind('warnings_json')},
                    error=:error,
                    completed_at={ts_bind('completed_at')},
                    updated_at={ts_bind('updated_at')}
                WHERE validation_run_id=:validation_run_id
                """
            ),
            {
                "validation_run_id": validation_run_id,
                "status": status,
                "summary_json": dumps_json(summary),
                "blockers_json": dumps_json(blockers),
                "warnings_json": dumps_json(warnings),
                "error": (str(error)[:1000] if error else None),
                "completed_at": now,
                "updated_at": now,
            },
        )


def _slack_alert_webhook() -> str:
    return (
        (os.getenv("ALERTS_SLACK_WEBHOOK_URL") or "").strip()
        or (os.getenv("SLACK_WEBHOOK_URL") or "").strip()
    )


def _send_validation_slack_alert(
    *,
    validation_run_id: str,
    region: str,
    strict: bool,
    passed: bool,
    summary: dict[str, Any] | None,
    blockers: list[dict[str, Any]] | None,
    warnings: list[dict[str, Any]] | None,
    error: str | None = None,
) -> None:
    webhook = _slack_alert_webhook()
    if not webhook:
        return

    mention = (os.getenv("ALERTS_SLACK_MENTION") or "").strip()
    env_name = (os.getenv("ENVIRONMENT") or os.getenv("FLY_APP_NAME") or "unknown").strip()
    status = "PASSED" if passed else "FAILED"
    blocker_count = len(blockers or [])
    warning_count = len(warnings or [])
    check_total = int((summary or {}).get("checks_total") or 0)
    check_passed = int((summary or {}).get("checks_passed") or 0)
    top_blocker = ""
    if blockers:
        top_blocker = str((blockers[0] or {}).get("check_name") or "")

    lines: list[str] = []
    if mention:
        lines.append(mention)
    lines.append(f"*Production Validation {status}*")
    lines.append(f"- env: `{env_name}`")
    lines.append(f"- region: `{region}`")
    lines.append(f"- run_id: `{validation_run_id}`")
    lines.append(f"- strict: `{str(bool(strict)).lower()}`")
    lines.append(f"- checks: `{check_passed}/{check_total}`")
    lines.append(f"- blockers: `{blocker_count}` | warnings: `{warning_count}`")
    if top_blocker:
        lines.append(f"- top_blocker: `{top_blocker}`")
    if error:
        lines.append(f"- error: `{str(error)[:300]}`")

    try:
        requests.post(
            webhook,
            json={"text": "\n".join(lines)},
            timeout=10,
        ).raise_for_status()
    except Exception:
        # Never fail validation pipeline due to notification errors.
        return


def run_production_validation(
    *,
    region: str | None = None,
    strict: bool = True,
    run_scope: str = "ops",
) -> dict[str, Any]:
    require_table("production_validation_runs")
    require_table("production_validation_findings")
    require_table("tenant_hardening_audit")
    reg = normalize_region(region)
    validation_run_id = _start_validation_run(region=reg, strict=bool(strict), run_scope=run_scope)

    try:
        checks = [
            _check_tenant_columns(),
            _check_tenant_value_integrity(),
            _check_tenant_constraints_present(),
            _check_recommendation_gate_integrity(),
            _check_phase1_source_freshness(region=reg),
            _check_running_job_staleness(),
        ]
        _insert_findings(validation_run_id=validation_run_id, checks=checks)

        blockers = [c for c in checks if str(c.get("severity") or "") == "blocker" and not bool(c.get("passed"))]
        warnings = [c for c in checks if str(c.get("severity") or "") != "blocker" and not bool(c.get("passed"))]
        passed = len(blockers) == 0
        if strict and warnings:
            passed = False

        summary = {
            "checks_total": len(checks),
            "checks_passed": sum(1 for c in checks if bool(c.get("passed"))),
            "blockers": len(blockers),
            "warnings": len(warnings),
            "strict_mode": bool(strict),
            "passed": passed,
        }
        _finish_validation_run(
            validation_run_id=validation_run_id,
            status="complete" if passed else "failed",
            summary=summary,
            blockers=blockers,
            warnings=warnings,
            error=None,
        )
        if not passed:
            _send_validation_slack_alert(
                validation_run_id=validation_run_id,
                region=reg,
                strict=bool(strict),
                passed=False,
                summary=summary,
                blockers=blockers,
                warnings=warnings,
                error=None,
            )
        return {
            "ok": passed,
            "validation_run_id": validation_run_id,
            "region": reg,
            "strict": bool(strict),
            "summary": summary,
            "checks": checks,
        }
    except Exception as exc:  # noqa: BLE001
        _finish_validation_run(
            validation_run_id=validation_run_id,
            status="failed",
            summary={"passed": False},
            blockers=[],
            warnings=[],
            error=str(exc),
        )
        _send_validation_slack_alert(
            validation_run_id=validation_run_id,
            region=reg,
            strict=bool(strict),
            passed=False,
            summary={"passed": False},
            blockers=[],
            warnings=[],
            error=str(exc),
        )
        raise


def get_latest_production_validation(*, region: str | None = None) -> dict[str, Any] | None:
    if not has_table("production_validation_runs"):
        return None
    reg = normalize_region(region)
    with get_engine().connect() as conn:
        run_row = conn.execute(
            text(
                """
                SELECT *
                FROM production_validation_runs
                WHERE region=:region
                ORDER BY created_at DESC
                LIMIT 1
                """
            ),
            {"region": reg},
        ).mappings().first()
        if not run_row:
            return None
        findings = conn.execute(
            text(
                """
                SELECT *
                FROM production_validation_findings
                WHERE validation_run_id=:validation_run_id
                ORDER BY created_at ASC
                """
            ),
            {"validation_run_id": run_row.get("validation_run_id")},
        ).mappings().all()

    out = dict(run_row)
    for key in ("summary_json", "blockers_json", "warnings_json"):
        out[key] = loads_json(out.get(key), default={} if key == "summary_json" else [])

    findings_out: list[dict[str, Any]] = []
    for row in findings:
        rec = dict(row)
        rec["details_json"] = loads_json(rec.get("details_json"), default={})
        findings_out.append(rec)
    out["findings"] = findings_out
    return out

"""Read-only audit of the fund's Stage 3 scenario foundation.

Usage:
    python scripts/audit_fund_scenario_foundation.py
    python scripts/audit_fund_scenario_foundation.py --json-out ../../docs/fund/report.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import sys
from datetime import date, datetime, timezone
from typing import Any, Mapping

from sqlalchemy import inspect, text

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from app.fund_policy.scenario_foundation import (  # noqa: E402
    REQUIRED_ACCOUNT_MEASURES,
    registry_manifest,
    validate_scenario_foundation,
    verify_signed_acceptance,
)
from app.fund_policy.owner_config import DEFAULT_OWNER_PROFILE_PATH, load_owner_profile  # noqa: E402
from scripts.audit_starting_portfolio import _ensure_env  # noqa: E402


REGIME_COLUMNS = {
    "asof_date", "regime", "generated_at", "growth_state", "inflation_state",
    "regime_confidence", "regime_dimensions",
}
SCENARIO_EVIDENCE_TABLE = "fund_scenario_results"
DEFAULT_STAGE1_ARTIFACT = pathlib.Path(__file__).resolve().parents[3] / "docs/fund/account-truth-stage1-2026-08-03.json"
DEFAULT_MEASUREMENT_CONFIG_DIR = pathlib.Path(__file__).resolve().parents[1] / "config/fund_measurement"
DEFAULT_TRUSTED_REVIEWERS = pathlib.Path(__file__).resolve().parents[1] / "config/fund_governance/trusted_reviewers.json"


def _json_value(value: Any) -> Any:
    if isinstance(value, str):
        try:
            return json.loads(value)
        except (TypeError, ValueError):
            return value
    return value


def _exact_date(value: Any) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None


def _load_stage1_binding(
    path: pathlib.Path,
    owner_profile_id: str,
    acceptance: Mapping[str, Any] | None,
    trusted_reviewer_keys: Mapping[str, str],
) -> tuple[dict[str, Any] | None, str | None, dict[str, Any]]:
    audit = {"path": str(path), "present": path.is_file(), "accepted": False}
    if not path.is_file():
        return None, None, audit
    raw = path.read_bytes()
    try:
        payload = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError):
        audit["reason"] = "stage1_artifact_invalid_json"
        return None, None, audit
    assessment = payload.get("stage_assessment") if isinstance(payload, dict) else None
    artifact = payload.get("artifact") if isinstance(payload, dict) else None
    scope = payload.get("account_scope") if isinstance(payload, dict) else None
    artifact_hash = hashlib.sha256(raw).hexdigest()
    binding = dict(acceptance) if isinstance(acceptance, Mapping) else None
    audit["accepted"] = bool(
        isinstance(binding, Mapping)
        and verify_signed_acceptance(binding, trusted_reviewer_keys)
        and binding.get("artifact_type") == "stage1_reconciliation_independent_acceptance"
        and binding.get("decision") == "accepted"
        and binding.get("signed_reconciliation") is True
        and binding.get("owner_profile_id") == owner_profile_id
        and binding.get("stage1_artifact_hash") == artifact_hash
        and isinstance(assessment, dict) and assessment.get("complete") is True
        and assessment.get("signed_reconciliation") is True
        and isinstance(artifact, dict) and artifact.get("owner_profile_id") == owner_profile_id
        and binding.get("account_scope_hash") and binding.get("position_snapshot_hash")
    )
    if not audit["accepted"]:
        audit["reason"] = "stage1_artifact_not_accepted_or_missing_scope_binding"
        return None, artifact_hash, audit
    return binding, artifact_hash, audit


def _load_json_mapping(path: pathlib.Path | None) -> dict[str, Any] | None:
    if path is None:
        return None
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError(f"JSON object required: {path}")
    return payload


def _load_trusted_reviewer_keys(path: pathlib.Path) -> dict[str, str]:
    payload = _load_json_mapping(path) if path.is_file() else None
    keys = payload.get("trusted_ed25519_public_keys") if payload else None
    return {str(key): str(value) for key, value in keys.items()} if isinstance(keys, dict) else {}


def _measurement_taxonomy(owner_profile_id: str) -> tuple[str | None, set[str] | None, dict[str, Any]]:
    path = DEFAULT_MEASUREMENT_CONFIG_DIR / f"{owner_profile_id}.json"
    audit = {"path": str(path), "present": path.is_file()}
    if not path.is_file():
        return None, None, audit
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        ids = sorted(str(row["id"]) for row in payload["policy_benchmarks"])
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, KeyError, TypeError):
        audit["reason"] = "measurement_sleeve_taxonomy_invalid"
        return None, None, audit
    digest = hashlib.sha256(json.dumps(ids, separators=(",", ":")).encode("utf-8")).hexdigest()
    audit["sleeve_count"] = len(ids)
    audit["taxonomy_hash"] = digest
    return digest, set(ids), audit


def _regime_audit(
    conn, tables: set[str], as_of_date: date | None = None
) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    as_of_date = as_of_date or date.today()
    if "macro_regime" not in tables:
        return None, {"table_present": False, "schema_complete": False, "missing_columns": sorted(REGIME_COLUMNS)}
    inspector = inspect(conn)
    columns = {column["name"] for column in inspector.get_columns("macro_regime")}
    missing = sorted(REGIME_COLUMNS - columns)
    audit = {"table_present": True, "schema_complete": not missing, "missing_columns": missing}
    if "asof_date" in columns:
        latest_date = conn.execute(
            text("SELECT MAX(asof_date) FROM macro_regime WHERE asof_date<=:as_of_date"),
            {"as_of_date": as_of_date.isoformat()},
        ).scalar()
        if latest_date is not None:
            parsed = _exact_date(latest_date)
            if parsed is None:
                audit["reason"] = "regime_latest_date_invalid"
                return None, audit
            age_days = (as_of_date - parsed).days
            audit["latest_as_of_date"] = parsed.isoformat()
            audit["age_days"] = age_days
            audit["fresh_within_14_days"] = 0 <= age_days <= 14
    if missing:
        return None, audit
    row = conn.execute(text(
        "SELECT asof_date, regime, generated_at, growth_state, inflation_state, "
        "regime_confidence, regime_dimensions FROM macro_regime "
        "WHERE asof_date<=:as_of_date ORDER BY asof_date DESC LIMIT 1"
    ), {"as_of_date": as_of_date.isoformat()}).mappings().first()
    audit["row_present"] = row is not None
    if not row:
        return None, audit
    evidence = {
        "as_of_date": str(row["asof_date"])[:10],
        "regime": row["regime"],
        "generated_at": str(row["generated_at"]) if row["generated_at"] is not None else None,
        "growth_state": row["growth_state"],
        "inflation_state": row["inflation_state"],
        "regime_confidence": row["regime_confidence"],
        "regime_dimensions": _json_value(row["regime_dimensions"]),
    }
    audit["latest"] = evidence
    return evidence, audit


def _resolve_user_id(conn, tables: set[str], owner_email: str) -> str | None:
    if "app_users" not in tables:
        return None
    rows = conn.execute(
        text("SELECT id FROM app_users WHERE LOWER(email)=LOWER(:email)"),
        {"email": owner_email},
    ).fetchall()
    return str(rows[0][0]) if len(rows) == 1 else None


def _account_evidence_audit(
    conn,
    tables: set[str],
    user_id: str | None = None,
    as_of_date: date | None = None,
    owner_profile_id: str | None = None,
) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    as_of_date = as_of_date or date.today()
    audit: dict[str, Any] = {
        "expected_table": SCENARIO_EVIDENCE_TABLE,
        "table_present": SCENARIO_EVIDENCE_TABLE in tables,
        "user_resolved": user_id is not None,
    }
    if SCENARIO_EVIDENCE_TABLE not in tables:
        audit["reason"] = "no_canonical_current_account_scenario_results_table"
        return None, audit
    columns = {column["name"] for column in inspect(conn).get_columns(SCENARIO_EVIDENCE_TABLE)}
    required = {
        "user_id", "owner_profile_id", "account_scope_hash", "asof_date", "scenario_id", "position_snapshot_id",
        "position_snapshot_hash", "model_version", "model_content_hash", "scenario_registry_hash",
        "policy_currency", "sleeve_taxonomy_hash", "nav", *REQUIRED_ACCOUNT_MEASURES,
    }
    missing = sorted(required - columns)
    audit["missing_columns"] = missing
    if missing:
        audit["reason"] = "scenario_evidence_schema_incomplete"
        return None, audit
    if user_id is None:
        audit["reason"] = "starting_user_not_uniquely_resolved"
        return None, audit
    rows = conn.execute(text(
        f"SELECT * FROM {SCENARIO_EVIDENCE_TABLE} "
        "WHERE CAST(user_id AS TEXT)=:user_id AND owner_profile_id=:owner_profile_id "
        "AND asof_date<=:as_of_date "
        "ORDER BY asof_date DESC, scenario_id"
    ), {
        "user_id": user_id,
        "owner_profile_id": owner_profile_id or "",
        "as_of_date": as_of_date.isoformat(),
    }).mappings().all()
    if not rows:
        audit["reason"] = "no_current_account_scenario_rows"
        return None, audit
    latest_parsed = _exact_date(rows[0]["asof_date"])
    if latest_parsed is None:
        audit["reason"] = "current_scenario_evidence_date_invalid"
        return None, audit
    latest_date = latest_parsed.isoformat()
    latest = [row for row in rows if _exact_date(row["asof_date"]) == latest_parsed]
    scope_hashes = {str(row["account_scope_hash"]) for row in latest}
    audit["mandate_scope_count"] = len(scope_hashes)
    if len(scope_hashes) != 1:
        audit["reason"] = "current_scenario_evidence_requires_one_canonical_mandate_scope_hash"
        return None, audit
    account_scope_hash = next(iter(scope_hashes))
    navs = {row.get("nav") for row in latest}
    snapshots = {str(row["position_snapshot_id"]) for row in latest}
    model_versions = {str(row["model_version"]) for row in latest}
    scenario_ids = [str(row["scenario_id"]) for row in latest]
    if len(navs) != 1 or len(snapshots) != 1 or len(model_versions) != 1:
        audit["reason"] = "current_scenario_evidence_metadata_inconsistent"
        return None, audit
    if len(scenario_ids) != len(set(scenario_ids)):
        audit["reason"] = "current_scenario_evidence_duplicate_scenarios"
        return None, audit
    nav = next(iter(navs))
    evidence = {
        "owner_profile_id": owner_profile_id,
        "account_scope_hash": account_scope_hash,
        "as_of_date": latest_date,
        "nav": nav,
        "policy_currency": latest[0]["policy_currency"],
        "position_snapshot_id": latest[0]["position_snapshot_id"],
        "position_snapshot_hash": latest[0]["position_snapshot_hash"],
        "model_version": latest[0]["model_version"],
        "model_content_hash": latest[0]["model_content_hash"],
        "scenario_registry_hash": latest[0]["scenario_registry_hash"],
        "sleeve_taxonomy_hash": latest[0]["sleeve_taxonomy_hash"],
        "scenario_results": [
            {
                "scenario_id": row["scenario_id"],
                "measures": {measure: _json_value(row[measure]) for measure in REQUIRED_ACCOUNT_MEASURES},
            }
            for row in latest
        ],
    }
    audit["latest_as_of_date"] = latest_date
    audit["row_count"] = len(latest)
    return evidence, audit


def build_report(
    owner_config: str | pathlib.Path = DEFAULT_OWNER_PROFILE_PATH,
    *,
    as_of_date: date | None = None,
    stage1_artifact: pathlib.Path = DEFAULT_STAGE1_ARTIFACT,
    calibration_acceptance: dict[str, Any] | None = None,
    calibration_evidence: bytes | None = None,
    regime_lineage_acceptance: dict[str, Any] | None = None,
    regime_source_registry: bytes | None = None,
    stage1_acceptance: dict[str, Any] | None = None,
    trusted_reviewer_keys: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    as_of_date = as_of_date or date.today()
    _ensure_env()
    from app.db import get_engine

    profile = load_owner_profile(owner_config)
    trusted_reviewer_keys = trusted_reviewer_keys or {}
    stage1_binding, stage1_artifact_hash, stage1_audit = _load_stage1_binding(
        stage1_artifact, profile.profile_id, stage1_acceptance, trusted_reviewer_keys
    )
    taxonomy_hash, sleeve_ids, taxonomy_audit = _measurement_taxonomy(profile.profile_id)
    database_audit: dict[str, Any] = {"connected": False}
    regime_evidence = None
    account_evidence = None
    try:
        with get_engine().connect() as conn:
            database_audit["connected"] = True
            database_audit["dialect"] = conn.engine.dialect.name
            tables = set(inspect(conn).get_table_names())
            regime_evidence, database_audit["regime"] = _regime_audit(conn, tables, as_of_date)
            user_id = _resolve_user_id(conn, tables, profile.primary_portfolio_email)
            account_evidence, database_audit["current_account_scenarios"] = _account_evidence_audit(
                conn, tables, user_id, as_of_date, profile.profile_id
            )
    except Exception as exc:
        database_audit["error"] = f"{type(exc).__name__}: {exc}"

    validation = validate_scenario_foundation(
        account_evidence=account_evidence,
        regime_evidence=regime_evidence,
        as_of_date=as_of_date,
        expected_owner_profile_id=profile.profile_id,
        expected_account_scope_hash=(stage1_binding or {}).get("account_scope_hash"),
        expected_sleeve_taxonomy_hash=taxonomy_hash,
        expected_sleeve_ids=sleeve_ids,
        stage1_acceptance=stage1_binding,
        stage1_artifact_hash=stage1_artifact_hash,
        calibration_acceptance=calibration_acceptance,
        calibration_evidence=calibration_evidence,
        regime_lineage_acceptance=regime_lineage_acceptance,
        regime_source_registry=regime_source_registry,
        trusted_reviewer_keys=trusted_reviewer_keys,
    )
    validation_hash = hashlib.sha256(
        json.dumps(validation, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    return {
        "report_type": "fund_scenario_foundation_stage3_audit",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "as_of_date": as_of_date.isoformat(),
        "scope": {
            "owner_profile_id": profile.profile_id,
            "owner_email": profile.primary_portfolio_email,
            "account_scope": "resolved_from_database",
            "read_only": True,
        },
        "scenario_registry": registry_manifest(),
        "database_audit": database_audit,
        "upstream_artifacts": {
            "stage1": stage1_audit,
            "measurement_sleeve_taxonomy": taxonomy_audit,
        },
        "validation": validation,
        "lineage": {
            "validation_hash": validation_hash,
            "foundation_version": validation["foundation_version"],
            "registry_version": validation["registry"]["registry_version"],
            "registry_content_hash": validation["registry"]["content_hash"],
            "reference_result_hash": validation["reference_portfolios"]["result_hash"],
            "as_of_date": as_of_date.isoformat(),
        },
        "conclusion": {
            "gate_1_status": validation["gate_1"]["status"],
            "gate_1_opened": False,
            "candidate_selection_authorized": False,
            "capital_deployment_authorized": False,
            "trade_execution_authorized": False,
            "scenario_losses_fabricated": False,
            "next_required_action": "produce current-account results and independently accept fresh regime and scenario evidence",
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--owner-config", type=pathlib.Path, default=DEFAULT_OWNER_PROFILE_PATH)
    parser.add_argument("--as-of", type=date.fromisoformat)
    parser.add_argument("--json-out", type=pathlib.Path)
    parser.add_argument("--stage1-artifact", type=pathlib.Path, default=DEFAULT_STAGE1_ARTIFACT)
    parser.add_argument("--calibration-acceptance", type=pathlib.Path)
    parser.add_argument("--calibration-evidence", type=pathlib.Path)
    parser.add_argument("--regime-lineage-acceptance", type=pathlib.Path)
    parser.add_argument("--regime-source-registry", type=pathlib.Path)
    parser.add_argument("--stage1-acceptance", type=pathlib.Path)
    args = parser.parse_args()
    calibration_acceptance = _load_json_mapping(args.calibration_acceptance)
    regime_lineage_acceptance = _load_json_mapping(args.regime_lineage_acceptance)
    stage1_acceptance = _load_json_mapping(args.stage1_acceptance)
    trusted_reviewer_keys = _load_trusted_reviewer_keys(DEFAULT_TRUSTED_REVIEWERS)
    report = build_report(
        args.owner_config,
        as_of_date=args.as_of,
        stage1_artifact=args.stage1_artifact,
        calibration_acceptance=calibration_acceptance,
        calibration_evidence=args.calibration_evidence.read_bytes() if args.calibration_evidence else None,
        regime_lineage_acceptance=regime_lineage_acceptance,
        regime_source_registry=args.regime_source_registry.read_bytes() if args.regime_source_registry else None,
        stage1_acceptance=stage1_acceptance,
        trusted_reviewer_keys=trusted_reviewer_keys,
    )
    rendered = json.dumps(report, indent=2, sort_keys=True)
    if args.json_out:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)
    return 0 if report["validation"]["foundation_ready_for_independent_review"] else 2


if __name__ == "__main__":
    raise SystemExit(main())

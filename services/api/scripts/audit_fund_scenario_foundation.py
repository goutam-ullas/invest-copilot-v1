"""Read-only audit of the fund's Stage 3 scenario foundation.

Usage:
    python scripts/audit_fund_scenario_foundation.py
    python scripts/audit_fund_scenario_foundation.py --json-out ../../docs/fund/report.json
"""

from __future__ import annotations

import argparse
import json
import pathlib
import sys
from datetime import date, datetime, timezone
from typing import Any

from sqlalchemy import inspect, text

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from app.fund_policy.scenario_foundation import (  # noqa: E402
    REQUIRED_ACCOUNT_MEASURES,
    registry_manifest,
    validate_scenario_foundation,
)
from app.fund_policy.owner_config import DEFAULT_OWNER_PROFILE_PATH, load_owner_profile  # noqa: E402
from scripts.audit_starting_portfolio import _ensure_env  # noqa: E402


REGIME_COLUMNS = {
    "asof_date", "regime", "generated_at", "growth_state", "inflation_state",
    "regime_confidence", "regime_dimensions",
}
SCENARIO_EVIDENCE_TABLE = "fund_scenario_results"


def _json_value(value: Any) -> Any:
    if isinstance(value, str):
        try:
            return json.loads(value)
        except (TypeError, ValueError):
            return value
    return value


def _regime_audit(conn, tables: set[str]) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    if "macro_regime" not in tables:
        return None, {"table_present": False, "schema_complete": False, "missing_columns": sorted(REGIME_COLUMNS)}
    inspector = inspect(conn)
    columns = {column["name"] for column in inspector.get_columns("macro_regime")}
    missing = sorted(REGIME_COLUMNS - columns)
    audit = {"table_present": True, "schema_complete": not missing, "missing_columns": missing}
    if "asof_date" in columns:
        latest_date = conn.execute(text("SELECT MAX(asof_date) FROM macro_regime")).scalar()
        if latest_date is not None:
            parsed = date.fromisoformat(str(latest_date)[:10])
            age_days = (date.today() - parsed).days
            audit["latest_as_of_date"] = parsed.isoformat()
            audit["age_days"] = age_days
            audit["fresh_within_14_days"] = 0 <= age_days <= 14
    if missing:
        return None, audit
    row = conn.execute(text(
        "SELECT asof_date, regime, generated_at, growth_state, inflation_state, "
        "regime_confidence, regime_dimensions FROM macro_regime ORDER BY asof_date DESC LIMIT 1"
    )).mappings().first()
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
    conn, tables: set[str], user_id: str | None = None
) -> tuple[dict[str, Any] | None, dict[str, Any]]:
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
        "user_id", "account_id", "asof_date", "scenario_id", "position_snapshot_id",
        "model_version", "nav", *REQUIRED_ACCOUNT_MEASURES,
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
        "WHERE CAST(user_id AS TEXT)=:user_id "
        "ORDER BY asof_date DESC, scenario_id"
    ), {"user_id": user_id}).mappings().all()
    if not rows:
        audit["reason"] = "no_current_account_scenario_rows"
        return None, audit
    latest_date = str(rows[0]["asof_date"])[:10]
    latest = [row for row in rows if str(row["asof_date"])[:10] == latest_date]
    account_ids = {str(row["account_id"]) for row in latest}
    audit["account_count"] = len(account_ids)
    if len(account_ids) != 1:
        audit["reason"] = "current_scenario_evidence_requires_one_canonical_account_scope"
        return None, audit
    account_id = next(iter(account_ids))
    nav = latest[0].get("nav") if "nav" in columns else None
    evidence = {
        "user_id": user_id,
        "account_id": account_id,
        "as_of_date": latest_date,
        "nav": nav,
        "position_snapshot_id": latest[0]["position_snapshot_id"],
        "model_version": latest[0]["model_version"],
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


def build_report(owner_config: str | pathlib.Path = DEFAULT_OWNER_PROFILE_PATH) -> dict[str, Any]:
    _ensure_env()
    from app.db import get_engine

    profile = load_owner_profile(owner_config)
    database_audit: dict[str, Any] = {"connected": False}
    regime_evidence = None
    account_evidence = None
    try:
        with get_engine().connect() as conn:
            database_audit["connected"] = True
            database_audit["dialect"] = conn.engine.dialect.name
            tables = set(inspect(conn).get_table_names())
            regime_evidence, database_audit["regime"] = _regime_audit(conn, tables)
            user_id = _resolve_user_id(conn, tables, profile.primary_portfolio_email)
            account_evidence, database_audit["current_account_scenarios"] = _account_evidence_audit(
                conn, tables, user_id
            )
    except Exception as exc:
        database_audit["error"] = f"{type(exc).__name__}: {exc}"

    validation = validate_scenario_foundation(
        account_evidence=account_evidence,
        regime_evidence=regime_evidence,
        as_of_date=date.today(),
    )
    return {
        "report_type": "fund_scenario_foundation_stage3_audit",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "as_of_date": date.today().isoformat(),
        "scope": {
            "owner_profile_id": profile.profile_id,
            "owner_email": profile.primary_portfolio_email,
            "account_scope": "resolved_from_database",
            "read_only": True,
        },
        "scenario_registry": registry_manifest(),
        "database_audit": database_audit,
        "validation": validation,
        "conclusion": {
            "gate_1_status": validation["gate_1"]["status"],
            "gate_1_opened": False,
            "scenario_losses_fabricated": False,
            "next_required_action": "produce current-account results and independently accept fresh regime and scenario evidence",
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--owner-config", type=pathlib.Path, default=DEFAULT_OWNER_PROFILE_PATH)
    parser.add_argument("--json-out", type=pathlib.Path)
    args = parser.parse_args()
    report = build_report(args.owner_config)
    rendered = json.dumps(report, indent=2, sort_keys=True)
    if args.json_out:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)
    return 0 if report["validation"]["foundation_ready_for_independent_review"] else 2


if __name__ == "__main__":
    raise SystemExit(main())

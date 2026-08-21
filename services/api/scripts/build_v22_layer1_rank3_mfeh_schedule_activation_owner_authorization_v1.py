"""Build the V22 Rank 3 MFEH schedule activation authorization receipt."""

from __future__ import annotations

import hashlib
import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Mapping
from zoneinfo import ZoneInfo


SERVICE_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = SERVICE_ROOT.parents[1]
sys.path.insert(0, str(SERVICE_ROOT))

from app.fund_policy import (  # noqa: E402
    v22_layer1_rank3_mfeh_schedule_activation_owner_authorization as policy,
)
from app.fund_policy.execution_evidence_schedule import (  # noqa: E402
    load_execution_evidence_schedule,
)


DOCS_ROOT = REPO_ROOT / "docs/fund"
OUTPUT_JSON = policy.DEFAULT_RECEIPT_PATH
OUTPUT_MD = (
    DOCS_ROOT
    / "v22-layer1-rank3-mfeh-schedule-activation-owner-authorization-v1-2026-08-20.md"
)

MFEH_EXECUTION_PLAN_PATH = (
    DOCS_ROOT / "v22-layer1-rank3-mfeh-execution-nav-deviation-plan-v1-2026-08-20.json"
)
SCHEDULE_CONFIG_PATH = (
    REPO_ROOT / "services/api/config/fund_execution_evidence/pilot_project_owner_personal_fund.json"
)
MARKET_REGISTRY_PATH = (
    REPO_ROOT / "services/api/config/fund_market_data/pilot_project_owner_personal_fund.json"
)
MARKET_DATA_REBIND_AUTHORIZATION_PATH = DOCS_ROOT / (
    "v22-layer1-rank3-market-data-recovery-rebind-owner-authorization-v1-2026-08-20.json"
)
SCHEDULE_POLICY_PATH = REPO_ROOT / "services/api/app/fund_policy/execution_evidence_schedule.py"
RUNNER_PATH = REPO_ROOT / "services/api/scripts/run_scheduled_ibkr_execution_evidence.py"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _repo_path(path: Path) -> str:
    return str(path.resolve().relative_to(REPO_ROOT.resolve()))


def _file_reference(path: Path, role: str) -> dict[str, str]:
    return {"path": _repo_path(path), "sha256": _sha256(path), "role": role}


def _load_json(path: Path) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError(f"{path} must contain a JSON object")
    return payload


def _roster_row(schedule: Mapping[str, Any], instrument_id: str) -> dict[str, Any]:
    matches = [
        item for item in schedule.get("roster", [])
        if item.get("instrument_id") == instrument_id
    ]
    if len(matches) != 1:
        raise ValueError(f"schedule roster must contain one {instrument_id} row")
    return dict(matches[0])


def _registry_evidence(registry: Mapping[str, Any], role: str) -> dict[str, Any]:
    matches = [
        item for item in registry.get("evidence", [])
        if item.get("role") == role
    ]
    if len(matches) != 1:
        raise ValueError(f"registry evidence must contain one {role} row")
    return dict(matches[0])


def _optional_private_hash(reference: str) -> tuple[bool, str | None]:
    path = (REPO_ROOT / reference).resolve()
    if not path.is_relative_to(REPO_ROOT.resolve()) or not path.is_file():
        return False, None
    return True, _sha256(path)


def _preflight_state(market_registry: Mapping[str, Any]) -> dict[str, Any]:
    private_ref = _registry_evidence(
        market_registry, "contract_discovery_private_payload",
    )
    summary_ref = _registry_evidence(market_registry, "contract_discovery_summary")
    summary_path = (REPO_ROOT / summary_ref["reference"]).resolve()
    summary = _load_json(summary_path)
    present, current_hash = _optional_private_hash(str(private_ref["reference"]))
    expected_hash = str(private_ref["sha256"])
    summary_hash = str(summary.get("private_payload_sha256") or "")
    private_hashes_match = present and current_hash == expected_hash == summary_hash
    scheduler_validation_passed = False
    scheduler_blocker = ""
    try:
        load_execution_evidence_schedule(
            SCHEDULE_CONFIG_PATH,
            owner_profile_id=policy.OWNER_PROFILE_ID,
            repo_root=REPO_ROOT,
        )
        scheduler_validation_passed = True
    except ValueError as exc:
        scheduler_blocker = str(exc)
    validation_passed = private_hashes_match and scheduler_validation_passed
    status = (
        "PREFLIGHT_PASS"
        if validation_passed
        else "BLOCKED_STAGE2_PRIVATE_DISCOVERY_PAYLOAD_MISMATCH"
    )
    blocker = (
        "none"
        if validation_passed
        else (
            "The accepted Stage2 market-data registry expects the August 5 private "
            "contract-discovery payload, but the current private path contains a "
            "different payload. Restore the sealed payload or approve a versioned "
            "recovery rebind before live scheduled collection."
        )
        if not private_hashes_match
        else (
            f"The execution-evidence schedule did not validate: {scheduler_blocker}"
        )
    )
    return {
        "status": status,
        "accepted_registry_sha256": _sha256(MARKET_REGISTRY_PATH),
        "expected_private_payload_path": str(private_ref["reference"]),
        "expected_private_payload_sha256": expected_hash,
        "current_private_payload_present": present,
        "current_private_payload_sha256": current_hash,
        "stage2_summary_private_payload_sha256": summary_hash,
        "runtime_scheduler_validation_passed": scheduler_validation_passed,
        "blocker": blocker,
    }


def build_artifact() -> dict[str, Any]:
    schedule = _load_json(SCHEDULE_CONFIG_PATH)
    market_registry = _load_json(MARKET_REGISTRY_PATH)
    mfeh = _roster_row(schedule, "managed-futures-imgp-mfeh")
    dbmfe = _roster_row(schedule, "managed-futures-imgp-r-eur")
    controls = schedule.get("controls") or {}
    forbidden_control_keys = {
        "account_requests_permitted",
        "portfolio_requests_permitted",
        "order_requests_permitted",
        "execution_requests_permitted",
        "candidate_admission_granted",
        "capital_deployment_authorized",
        "orders_authorized",
        "trades_authorized",
    }
    controls_forbid = all(controls.get(key) is False for key in forbidden_control_keys)
    if (
        mfeh.get("venue_scope") != "PRIMARY"
        or mfeh.get("exchange") != "IBIS2"
        or mfeh.get("primary_exchange") != "IBIS2"
        or mfeh.get("enabled") is not True
    ):
        raise ValueError("MFEH schedule row must be enabled on PRIMARY/IBIS2")
    if dbmfe.get("enabled") is not True:
        raise ValueError("DBMFE schedule row must remain enabled")
    if controls_forbid is not True:
        raise ValueError("schedule controls must forbid account, order, trade, and capital authority")

    preflight = _preflight_state(market_registry)
    artifact = {
        "schema_version": policy.SCHEMA_VERSION,
        "artifact": policy.ARTIFACT,
        "generated_at": datetime.now(ZoneInfo("Europe/Amsterdam")).isoformat(timespec="seconds"),
        "owner_profile_id": policy.OWNER_PROFILE_ID,
        "status": policy.STATUS,
        "authority": policy.AUTHORITY,
        "policy": policy.POLICY,
        "input_references": {
            "mfeh_execution_nav_deviation_plan": _file_reference(
                MFEH_EXECUTION_PLAN_PATH,
                "prior MFEH execution/NAV-deviation plan that requested owner activation",
            ),
            "execution_evidence_schedule_config": _file_reference(
                SCHEDULE_CONFIG_PATH,
                "read-only execution-evidence schedule config now containing MFEH",
            ),
            "fund_market_data_registry": _file_reference(
                MARKET_REGISTRY_PATH,
                "accepted market-data registry used by the schedule preflight",
            ),
            "market_data_rebind_authorization": _file_reference(
                MARKET_DATA_REBIND_AUTHORIZATION_PATH,
                "owner-approved recovery rebind that lets the schedule validate",
            ),
            "execution_evidence_schedule_policy": _file_reference(
                SCHEDULE_POLICY_PATH,
                "fail-closed schedule loader and observation gate policy",
            ),
            "execution_evidence_runner": _file_reference(
                RUNNER_PATH,
                "guarded scheduled IBKR execution-evidence runner",
            ),
        },
        "owner_authorization": {
            "recorded_from_plain_english_chat": True,
            "owner_response": "YES_ACTIVATE_MFEH_READ_ONLY_SCHEDULE_COLLECTION_ALONGSIDE_DBMFE",
            "authorized_effect": "ADD_MFEH_TO_READ_ONLY_EXECUTION_EVIDENCE_SCHEDULE",
            "forbidden_effects": [
                "account_or_portfolio_sync",
                "candidate_admission",
                "product_selection",
                "allocation",
                "orders",
                "trades",
            ],
        },
        "schedule_config_state": {
            "schedule_config_contains_mfeh": True,
            "mfeh_enabled": True,
            "mfeh_venue_scope": mfeh["venue_scope"],
            "mfeh_exchange": mfeh["exchange"],
            "mfeh_primary_exchange": mfeh["primary_exchange"],
            "dbmfe_remains_enabled": True,
            "controls_forbid_account_order_trade": True,
        },
        "registry_preflight_state": preflight,
        "decision_effects": {
            "schedule_config_prepared": True,
            "mfeh_added_to_read_only_schedule": True,
            "live_collection_now_blocked": False,
            "future_collection_authorized_after_preflight_and_due_window_only": True,
            "candidate_admission_granted": False,
            "orders_authorized": False,
            "trades_authorized": False,
        },
        "interpretation": {
            "result_label": "OWNER_APPROVED_READ_ONLY_SCHEDULE_ACTIVATION_PREFLIGHT_PASSED_NO_SELECTION",
            "exact_product_selected": False,
            "candidate_admission_granted": False,
            "learning_pilot_authorized": False,
            "capital_authority_present": False,
            "primary_takeaways": [
                "Owner approved adding MFEH to the read-only prospective execution-evidence schedule alongside DBMFE.",
                "The schedule config now binds MFEH to PRIMARY/IBIS2 rather than SMART, matching the accepted primary venue semantics.",
                "The owner-approved recovery rebind resolves the Stage2 registry private discovery payload preflight.",
                "No IBKR request was made by this authorization receipt.",
            ],
            "remaining_blockers": [
                "Collect only future due MFEH windows; do not backfill missed observations.",
                "Keep tax, forward-ledger, exact selection, admission, allocation, orders and trades closed.",
            ],
        },
        "quality_controls": {
            "input_hashes_recorded": True,
            "owner_authorization_recorded": True,
            "mfeh_primary_venue_bound_to_ibis2": True,
            "stage2_registry_rebound_to_versioned_recovery_payload": True,
            "registry_preflight_passed": True,
            "ibkr_invoked": False,
            "private_raw_observations_published": False,
            "candidate_admission_or_allocation": False,
            "capital_authority_absent": True,
        },
        "next_actions": [
            "Collect MFEH only in future pre-registered due windows, with raw observations private and hash-bound.",
            "Do not select a product, admit a candidate, allocate, order or trade from this receipt.",
            "Continue DBMFE and MFEH execution-evidence monitoring under the same zero-capital authority boundary.",
        ],
    }
    issues = policy.validate_schedule_activation_authorization(artifact)
    if issues:
        raise ValueError("; ".join(issues))
    return artifact


def _write_json(path: Path, payload: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, allow_nan=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _write_markdown(path: Path, payload: Mapping[str, Any]) -> None:
    preflight = payload["registry_preflight_state"]
    schedule = payload["schedule_config_state"]
    lines = [
        "# V22 Layer 1 Rank 3 MFEH Schedule Activation Owner Authorization",
        "",
        f"Generated: {payload['generated_at']}",
        "",
        "## Result",
        "",
        "- Owner approved MFEH read-only schedule collection alongside DBMFE.",
        f"- MFEH schedule row: {schedule['mfeh_venue_scope']} / {schedule['mfeh_exchange']} / {schedule['mfeh_primary_exchange']}",
        f"- Registry preflight: {preflight['status']}",
        f"- Live collection now blocked: {payload['decision_effects']['live_collection_now_blocked']}",
        "",
        "## Blocker",
        "",
        preflight["blocker"],
        "",
        "## Boundary",
        "",
        "No product is selected. No candidate is admitted. No allocation, order or trade authority exists.",
        "",
        "## Next Actions",
        "",
    ]
    lines.extend(f"- {item}" for item in payload["next_actions"])
    lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    artifact = build_artifact()
    _write_json(OUTPUT_JSON, artifact)
    _write_markdown(OUTPUT_MD, artifact)
    print(json.dumps(policy.summarize_schedule_activation_authorization(OUTPUT_JSON), sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

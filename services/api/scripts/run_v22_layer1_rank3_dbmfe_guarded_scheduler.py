"""Run the V22 Rank 3 DBMFE scheduler with a fresh read-only Gateway confirmation."""

from __future__ import annotations

import json
import os
import pathlib
import socket
import subprocess
import sys
from datetime import datetime, timezone
from typing import Any, Mapping


REPO_ROOT = pathlib.Path(__file__).resolve().parents[3]
SERVICE_ENV = REPO_ROOT / "services/.env"
PYTHON = REPO_ROOT / "services/api/.venv/bin/python"
SCHEDULER = REPO_ROOT / "services/api/scripts/run_scheduled_ibkr_execution_evidence.py"
CONFIG = REPO_ROOT / "services/api/config/fund_execution_evidence/pilot_project_owner_personal_fund.json"
RECEIPT_JSON = REPO_ROOT / (
    "docs/fund/v22-layer1-rank3-dbmfe-scheduler-run-receipt-2026-08-20.json"
)
RECEIPT_MD = REPO_ROOT / (
    "docs/fund/v22-layer1-rank3-dbmfe-scheduler-run-receipt-2026-08-20.md"
)
OWNER_PROFILE_ID = "pilot_project_owner_personal_fund"


def _enabled(value: str | None) -> bool:
    return str(value or "").strip().lower() in {"1", "true", "yes", "on"}


def _sha256(path: pathlib.Path) -> str:
    import hashlib

    return hashlib.sha256(path.read_bytes()).hexdigest()


def _repo_path(path: pathlib.Path) -> str:
    return str(path.resolve().relative_to(REPO_ROOT.resolve()))


def build_runtime_environment(source: dict[str, str]) -> dict[str, str]:
    if _enabled(source.get("IBKR_ENABLED")):
        raise RuntimeError("broad IBKR access must remain disabled")
    if not _enabled(source.get("IBKR_MARKET_DATA_READ_ONLY_ENABLED")):
        raise RuntimeError("read-only market-data access must be enabled")
    try:
        attestation = json.loads(source["IBKR_MARKET_DATA_READ_ONLY_ATTESTATION"])
    except (KeyError, TypeError, json.JSONDecodeError) as exc:
        raise RuntimeError("valid read-only Gateway attestation required") from exc
    if any((
        attestation.get("platform") != "IB_GATEWAY",
        attestation.get("mode") != "live",
        attestation.get("host") != "127.0.0.1",
        attestation.get("port") != 4001,
        attestation.get("read_only_enabled") is not True,
    )):
        raise RuntimeError("Gateway attestation is outside the exact V22 Rank 3 runtime")
    runtime = dict(source)
    attestation["attested_at"] = datetime.now(timezone.utc).isoformat()
    runtime["IBKR_MARKET_DATA_READ_ONLY_ATTESTATION"] = json.dumps(
        attestation, sort_keys=True, separators=(",", ":"),
    )
    return runtime


def _run_scheduler(runtime: Mapping[str, str]) -> dict[str, Any]:
    completed = subprocess.run(
        [
            str(PYTHON),
            str(SCHEDULER),
            "--config",
            str(CONFIG),
            "--no-dry-run",
        ],
        cwd=REPO_ROOT,
        env=dict(runtime),
        check=False,
        capture_output=True,
        text=True,
        timeout=900,
    )
    if completed.returncode != 0:
        raise RuntimeError(completed.stderr.strip() or "V22 Rank 3 scheduler failed")
    try:
        payload = json.loads(completed.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError("V22 Rank 3 scheduler returned invalid JSON") from exc
    if not isinstance(payload, dict):
        raise RuntimeError("V22 Rank 3 scheduler result must be a JSON object")
    return payload


def _receipt(runtime: Mapping[str, str], summary: Mapping[str, Any]) -> dict[str, Any]:
    results = list(summary.get("results") or [])
    counts = {
        "scheduled_actions": len(results),
        "missed_actions": sum(item.get("status") == "missed" for item in results),
        "pending_actions": sum(item.get("status") == "pending" for item in results),
        "due_actions": sum(item.get("status") == "due" for item in results),
        "collected_actions": sum(item.get("status") == "collected" for item in results),
        "existing_eligible_actions": sum(item.get("status") == "existing" for item in results),
        "invalid_or_corrupt_actions": sum(
            item.get("status") in {"existing_invalid", "blocked_corrupt"} for item in results
        ),
    }
    pending_windows = [
        {
            "sample_label": item.get("sample_label"),
            "target_at": item.get("target_at"),
            "window_open": item.get("window_open"),
            "window_close": item.get("window_close"),
            "status": item.get("status"),
        }
        for item in results
        if item.get("status") in {"pending", "due"}
    ]
    gate = dict(summary.get("gate_status") or {})
    attestation = json.loads(runtime["IBKR_MARKET_DATA_READ_ONLY_ATTESTATION"])
    return {
        "schema_version": "1.0",
        "artifact": "v22_layer1_rank3_dbmfe_guarded_scheduler_run_receipt",
        "owner_profile_id": OWNER_PROFILE_ID,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "runtime_confirmation_at": attestation["attested_at"],
        "bindings": {
            "execution_schedule": {
                "path": _repo_path(CONFIG),
                "sha256": _sha256(CONFIG),
            },
            "scheduler": {
                "path": _repo_path(SCHEDULER),
                "sha256": _sha256(SCHEDULER),
            },
            "guarded_runner": {
                "path": _repo_path(pathlib.Path(__file__)),
                "sha256": _sha256(pathlib.Path(__file__)),
            },
        },
        "run_result": {
            "status": (
                "completed_collected_observation"
                if counts["collected_actions"]
                else "completed_due_without_collection"
                if counts["due_actions"]
                else "completed_no_due_slots"
            ),
            "ibkr_invoked": summary.get("ibkr_invoked") is True,
            "dry_run": summary.get("dry_run") is True,
            **counts,
            "eligible_observations_after_run": gate.get("eligible_observations"),
            "invalid_observations_retained_from_prior_runs": gate.get("invalid_observations"),
            "all_enabled_slots_provisional_research_sufficiency_satisfied": gate.get(
                "all_enabled_slots_provisional_research_sufficiency_satisfied"
            ),
            "all_enabled_slots_gate_satisfied": gate.get("all_enabled_slots_gate_satisfied"),
            "pending_or_due_windows": pending_windows,
        },
        "scheduler_summary": summary,
        "controls": {
            "account_requests_permitted": False,
            "portfolio_requests_permitted": False,
            "execution_requests_permitted": False,
            "order_requests_permitted": False,
            "allocation_authorized": False,
            "capital_deployment_authorized": False,
            "orders_authorized": False,
            "trades_authorized": False,
            "product_selected": False,
            "candidate_admitted": False,
        },
    }


def _write_markdown(receipt: Mapping[str, Any]) -> None:
    result = receipt["run_result"]
    lines = [
        "# V22 Layer 1 Rank 3 DBMFE Scheduler Run Receipt",
        "",
        f"Generated: {receipt['generated_at']}",
        "",
        "## Run Result",
        "",
        f"- Status: {result['status']}",
        f"- Scheduled actions: {result['scheduled_actions']}",
        f"- Collected actions: {result['collected_actions']}",
        f"- Missed actions: {result['missed_actions']}",
        f"- Pending actions: {result['pending_actions']}",
        f"- Eligible observations after run: {result['eligible_observations_after_run']}",
        f"- Invalid observations retained: {result['invalid_observations_retained_from_prior_runs']}",
        "",
        "## Pending Or Due Windows",
        "",
    ]
    if result["pending_or_due_windows"]:
        for item in result["pending_or_due_windows"]:
            lines.append(
                f"- {item['sample_label']}: {item['status']} "
                f"({item['window_open']} to {item['window_close']})"
            )
    else:
        lines.append("- None")
    lines.extend([
        "",
        "## Boundary",
        "",
        "No product is selected. No candidate is admitted. No allocation, order or trade authority exists.",
        "",
    ])
    RECEIPT_MD.write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    from dotenv import dotenv_values

    values = {
        key: str(value) for key, value in dotenv_values(SERVICE_ENV).items()
        if value is not None
    }
    runtime = build_runtime_environment({**os.environ, **values})
    with socket.create_connection((runtime["IBKR_HOST"], int(runtime["IBKR_PORT"])), timeout=3):
        pass
    summary = _run_scheduler(runtime)
    receipt = _receipt(runtime, summary)
    RECEIPT_JSON.parent.mkdir(parents=True, exist_ok=True)
    RECEIPT_JSON.write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    _write_markdown(receipt)
    print(json.dumps(receipt["run_result"], sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

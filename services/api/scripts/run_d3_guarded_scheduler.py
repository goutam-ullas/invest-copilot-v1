"""Run the exact D3 scheduler with a fresh, local read-only Gateway confirmation."""

from __future__ import annotations

import json
import os
import pathlib
import socket
import subprocess
import sys
from datetime import datetime, timezone


REPO_ROOT = pathlib.Path(__file__).resolve().parents[3]
SERVICE_ENV = REPO_ROOT / "services/.env"
PYTHON = REPO_ROOT / "services/api/.venv/bin/python"
SCHEDULER = REPO_ROOT / "services/api/scripts/run_scheduled_ibkr_execution_evidence.py"
STATUS_REPORTER = REPO_ROOT / "services/api/scripts/report_d3_staged_status.py"
CONFIG = REPO_ROOT / (
    "services/api/config/fund_execution_evidence/pilot_project_owner_personal_fund_d3.json"
)


def _enabled(value: str | None) -> bool:
    return str(value or "").strip().lower() in {"1", "true", "yes", "on"}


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
        raise RuntimeError("Gateway attestation is outside the exact D3 runtime")
    runtime = dict(source)
    attestation["attested_at"] = datetime.now(timezone.utc).isoformat()
    runtime["IBKR_MARKET_DATA_READ_ONLY_ATTESTATION"] = json.dumps(
        attestation, sort_keys=True, separators=(",", ":"),
    )
    return runtime


def main() -> int:
    from dotenv import dotenv_values

    values = {
        key: str(value) for key, value in dotenv_values(SERVICE_ENV).items()
        if value is not None
    }
    runtime = build_runtime_environment({**os.environ, **values})
    host = runtime["IBKR_HOST"]
    port = int(runtime["IBKR_PORT"])
    with socket.create_connection((host, port), timeout=3):
        pass
    command = [
        str(PYTHON), str(SCHEDULER), "--config", str(CONFIG), "--no-dry-run",
    ]
    completed = subprocess.run(
        command,
        cwd=REPO_ROOT,
        env=runtime,
        check=False,
        capture_output=True,
        text=True,
        timeout=900,
    )
    if completed.stdout:
        print(completed.stdout.strip())
    if completed.stderr:
        print(completed.stderr.strip(), file=sys.stderr)
    for stage in ("provisional", "full"):
        status = subprocess.run(
            [str(PYTHON), str(STATUS_REPORTER), "--stage", stage],
            cwd=REPO_ROOT,
            env=runtime,
            check=False,
            capture_output=True,
            text=True,
            timeout=60,
        )
        if status.stdout:
            print(status.stdout.strip())
        if status.stderr:
            print(status.stderr.strip(), file=sys.stderr)
        if status.returncode != 0 and completed.returncode == 0:
            completed = status
    return completed.returncode


if __name__ == "__main__":
    raise SystemExit(main())

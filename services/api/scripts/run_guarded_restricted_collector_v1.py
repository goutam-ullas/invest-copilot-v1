"""Run one allow-listed research collector after a local read-only Gateway check."""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import socket
import subprocess
import sys
from datetime import datetime, timezone
from typing import Mapping


REPO_ROOT = pathlib.Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO_ROOT / "services/api"))
SERVICE_ENV = REPO_ROOT / "services/.env"
PYTHON = REPO_ROOT / "services/api/.venv/bin/python"
OWNER_PROFILE_ID = "pilot_project_owner_personal_fund"
TARGETS = {
    "qv_us_pair": REPO_ROOT / "services/api/scripts/collect_d5_qv_us_pair_execution_v1.py",
    "bnp_liquidity": REPO_ROOT / "services/api/scripts/collect_v17_g1_bnp_liquidity_series_v1.py",
}


def _enabled(value: str | None) -> bool:
    return str(value or "").strip().lower() in {"1", "true", "yes", "on"}


def build_runtime_environment(
    source: Mapping[str, str], *, confirmed_at: datetime | None = None,
) -> dict[str, str]:
    if _enabled(source.get("IBKR_ENABLED")):
        raise RuntimeError("broad IBKR access must remain disabled")
    if not _enabled(source.get("IBKR_MARKET_DATA_READ_ONLY_ENABLED")):
        raise RuntimeError("read-only market-data access must be enabled")
    try:
        attestation = json.loads(source["IBKR_MARKET_DATA_READ_ONLY_ATTESTATION"])
        configured_port = int(source["IBKR_PORT"])
        configured_client_id = int(source["IBKR_MARKET_DATA_CLIENT_ID"])
    except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
        raise RuntimeError("valid read-only Gateway configuration required") from exc

    expected = {
        "platform": "IB_GATEWAY",
        "mode": "live",
        "owner_profile_id": OWNER_PROFILE_ID,
        "host": "127.0.0.1",
        "port": 4001,
        "client_id": 72,
        "read_only_enabled": True,
    }
    if any(attestation.get(key) != value for key, value in expected.items()):
        raise RuntimeError("Gateway attestation is outside the restricted collector runtime")
    if source.get("IBKR_HOST") != expected["host"]:
        raise RuntimeError("configured Gateway host differs from attestation")
    if configured_port != expected["port"] or configured_client_id != expected["client_id"]:
        raise RuntimeError("configured Gateway identity differs from attestation")

    runtime = dict(source)
    attestation["attested_at"] = (confirmed_at or datetime.now(timezone.utc)).isoformat()
    runtime["IBKR_MARKET_DATA_READ_ONLY_ATTESTATION"] = json.dumps(
        attestation, sort_keys=True, separators=(",", ":"),
    )
    return runtime


def run_target(target: str, runtime: Mapping[str, str]) -> int:
    try:
        script = TARGETS[target]
    except KeyError as exc:
        raise RuntimeError("collector target is not allow-listed") from exc
    with socket.create_connection(
        (runtime["IBKR_HOST"], int(runtime["IBKR_PORT"])), timeout=3,
    ):
        pass
    completed = subprocess.run(
        [str(PYTHON), str(script)],
        cwd=REPO_ROOT,
        env=dict(runtime),
        check=False,
        capture_output=True,
        text=True,
        timeout=180,
    )
    if completed.stdout:
        print(completed.stdout.strip())
    if completed.stderr:
        print(completed.stderr.strip(), file=sys.stderr)
    return completed.returncode


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--target", required=True, choices=sorted(TARGETS))
    args = parser.parse_args()

    from dotenv import dotenv_values

    values = {
        key: str(value) for key, value in dotenv_values(SERVICE_ENV).items()
        if value is not None
    }
    try:
        runtime = build_runtime_environment({**os.environ, **values})
        return run_target(args.target, runtime)
    except Exception as exc:
        from app.fund_policy.restricted_collector_runtime import classify_failure

        print(json.dumps({
            "ok": False,
            "status": "GUARD_FAILED",
            "failure_class": type(exc).__name__,
            "failure_reason_code": classify_failure(exc),
            "orders": False,
            "trades": False,
        }, sort_keys=True))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

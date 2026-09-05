#!/usr/bin/env python3
"""Collect one write-once G1 BNP liquidity observation; never submit orders."""

from __future__ import annotations

import hashlib
import json
import os
import pathlib
import sys
import tempfile
from datetime import datetime, timezone

ROOT = pathlib.Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "services/api"))

from ib_insync import Contract  # noqa: E402

from app.fund_policy.g1_bnp_liquidity import (  # noqa: E402
    classify_observation, collection_window, load_registry,
)
from app.fund_policy.restricted_collector_runtime import classify_failure  # noqa: E402


CONFIG = ROOT / "services/api/config/fund_execution_evidence/pilot_project_owner_personal_fund_bnp_managed_futures.json"
PRIVATE = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/g1-bnp-liquidity-v1"


def _canonical(payload: object) -> bytes:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("ascii") + b"\n"


def _write_once(path: pathlib.Path, body: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(path.parent, 0o700)
    descriptor, temporary_name = tempfile.mkstemp(prefix=".pending-", dir=path.parent)
    try:
        os.fchmod(descriptor, 0o600)
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(body)
            handle.flush()
            os.fsync(handle.fileno())
        os.link(temporary_name, path)
    finally:
        pathlib.Path(temporary_name).unlink(missing_ok=True)


def _run() -> int:
    registry = load_registry(CONFIG)
    now = datetime.now(timezone.utc)
    opened, closed = collection_window(registry, now)
    local_now = now.astimezone(opened.tzinfo)
    if local_now.weekday() >= 5 or not opened <= local_now <= closed:
        print(json.dumps({"ok": True, "status": "NOT_DUE", "ibkr_invoked": False, "orders": False, "trades": False}, sort_keys=True))
        return 0
    output = PRIVATE / "observations" / f"{local_now.date().isoformat()}.json"
    if output.exists():
        print(json.dumps({"ok": True, "status": "ALREADY_RECORDED", "ibkr_invoked": False, "orders": False, "trades": False}, sort_keys=True))
        return 0

    from dotenv import load_dotenv
    load_dotenv(ROOT / "services/.env", override=False)
    from app.core.config import settings
    from app.fund_policy.ibkr_execution import validate_read_only_attestation
    from app.integrations.ibkr.restricted_execution_evidence import RestrictedExecutionEvidenceClient

    if settings.IBKR_ENABLED or not settings.IBKR_MARKET_DATA_READ_ONLY_ENABLED:
        raise RuntimeError("broad IBKR must be disabled and read-only market data enabled")
    attestation = json.loads(settings.IBKR_MARKET_DATA_READ_ONLY_ATTESTATION)
    attestation["attested_at"] = validate_read_only_attestation(attestation.get("attested_at", ""))
    expected_attestation = {
        "owner_profile_id": registry["owner_profile_id"], "host": settings.IBKR_HOST,
        "port": settings.IBKR_PORT, "client_id": settings.IBKR_MARKET_DATA_CLIENT_ID,
        "read_only_enabled": True,
    }
    if any(attestation.get(key) != value for key, value in expected_attestation.items()):
        raise RuntimeError("runtime settings do not match the read-only attestation")

    identity = registry["instrument"]
    client = RestrictedExecutionEvidenceClient(
        settings.IBKR_HOST, settings.IBKR_PORT, settings.IBKR_MARKET_DATA_CLIENT_ID, timeout=12,
    )
    try:
        requested = Contract(
            conId=identity["con_id"], secType="STK", symbol=identity["symbol"],
            localSymbol=identity["local_symbol"], exchange=identity["exchange"],
            primaryExchange=identity["primary_exchange"], currency=identity["currency"],
            secIdType="ISIN", secId=identity["isin"],
        )
        matches = client.qualifyContracts(requested)
        if len(matches) != 1:
            raise RuntimeError("G1 BNP contract did not qualify uniquely")
        actual = matches[0]
        if (
            int(getattr(actual, "conId", 0)) != identity["con_id"]
            or str(getattr(actual, "verifiedIsin", "")) != identity["isin"]
            or str(getattr(actual, "localSymbol", "")) != identity["local_symbol"]
            or str(getattr(actual, "currency", "")) != identity["currency"]
        ):
            raise RuntimeError("G1 BNP qualified contract identity differs")
        observation = client.collect_quote_and_depth(actual, depth_rows=5, smart_depth=False)
        controls = client.audit_controls()
    finally:
        client.disconnect()

    classification = classify_observation(
        registry, observation, controls, now=datetime.now(timezone.utc),
    )
    payload = {
        "schema_version": "1.0", "artifact": "g1_bnp_liquidity_observation",
        "session_date": local_now.date().isoformat(), "window_open": opened.isoformat(),
        "window_close": closed.isoformat(), "instrument": identity,
        "observation": observation, "adapter_controls": controls,
        "eligibility": {key: classification[key] for key in ("status", "blockers")},
        "measurement": {key: classification[key] for key in ("midpoint", "relative_spread_bps")},
        "config_sha256": hashlib.sha256(CONFIG.read_bytes()).hexdigest(),
        "authority": registry["authority"],
    }
    body = _canonical(payload)
    _write_once(output, body)
    print(json.dumps({
        "ok": True,
        "status": "RECORDED" if classification["status"] == "eligible" else "INVALID_RECORDED",
        "eligibility": classification["status"], "snapshot_sha256": hashlib.sha256(body).hexdigest(),
        "private_output": True, "account_requests": 0, "order_requests": 0,
        "orders": False, "trades": False,
    }, sort_keys=True))
    return 0


def main() -> int:
    try:
        return _run()
    except Exception as exc:
        now = datetime.now(timezone.utc)
        receipt = {
            "schema_version": "1.0", "artifact": "g1_bnp_liquidity_failure_receipt",
            "failed_at": now.isoformat(), "failure_class": type(exc).__name__,
            "failure_reason_code": classify_failure(exc),
            "orders": False, "trades": False,
        }
        body = _canonical(receipt)
        _write_once(PRIVATE / "failures" / f"{now.strftime('%Y-%m-%dT%H%M%S.%fZ')}.json", body)
        print(json.dumps({
            "ok": False, "status": "FAILED_RECORDED", "failure_class": type(exc).__name__,
            "failure_reason_code": classify_failure(exc),
            "failure_sha256": hashlib.sha256(body).hexdigest(), "orders": False, "trades": False,
        }, sort_keys=True))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

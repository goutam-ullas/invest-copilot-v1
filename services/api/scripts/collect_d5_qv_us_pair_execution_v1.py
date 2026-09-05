"""Collect one E3 execution snapshot through the restricted IBKR adapter."""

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

from app.fund_policy.d5_qv_us_pair_execution import (  # noqa: E402
    collection_window, load_registry, validate_collection_bundle,
)
from app.fund_policy.restricted_collector_runtime import classify_failure  # noqa: E402


CONFIG = ROOT / "services/api/config/fund_execution_evidence/pilot_project_owner_personal_fund_qv_us_pair.json"
PRIVATE = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/d5-qv-us-pair-execution-v1"


def _canonical(payload) -> bytes:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("ascii") + b"\n"


def _write_once(path: pathlib.Path, body: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(path.parent, 0o700)
    descriptor, temporary_name = tempfile.mkstemp(prefix=".pending-", dir=path.parent)
    try:
        os.fchmod(descriptor, 0o600)
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(body); handle.flush(); os.fsync(handle.fileno())
        os.link(temporary_name, path)
    finally:
        pathlib.Path(temporary_name).unlink(missing_ok=True)


def _load_env() -> None:
    from dotenv import load_dotenv
    load_dotenv(ROOT / "services/.env", override=False)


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

    _load_env()
    from app.core.config import settings
    from app.fund_policy.ibkr_execution import validate_read_only_attestation
    from app.integrations.ibkr.restricted_execution_evidence import RestrictedExecutionEvidenceClient

    if settings.IBKR_ENABLED or not settings.IBKR_MARKET_DATA_READ_ONLY_ENABLED:
        raise RuntimeError("broad IBKR must be disabled and read-only market data enabled")
    attestation = json.loads(settings.IBKR_MARKET_DATA_READ_ONLY_ATTESTATION)
    attestation["attested_at"] = validate_read_only_attestation(attestation.get("attested_at", ""))
    expected = {
        "owner_profile_id": registry["owner_profile_id"], "host": settings.IBKR_HOST,
        "port": settings.IBKR_PORT, "client_id": settings.IBKR_MARKET_DATA_CLIENT_ID,
        "read_only_enabled": True,
    }
    if any(attestation.get(key) != value for key, value in expected.items()):
        raise RuntimeError("runtime settings do not match the read-only attestation")

    client = RestrictedExecutionEvidenceClient(
        settings.IBKR_HOST, settings.IBKR_PORT, settings.IBKR_MARKET_DATA_CLIENT_ID, timeout=10,
    )
    raw_by_role, identities = {}, registry["instruments"]
    try:
        for role in ("SPYI", "US_QUALITY", "US_VALUE"):
            expected_identity = identities[role]
            requested = Contract(
                conId=expected_identity["con_id"], secType="STK", symbol=expected_identity["symbol"],
                localSymbol=expected_identity["local_symbol"], exchange=expected_identity["exchange"],
                primaryExchange=expected_identity["primary_exchange"], currency="EUR",
                secIdType="ISIN", secId=expected_identity["isin"],
            )
            matches = client.qualifyContracts(requested)
            if len(matches) != 1:
                raise RuntimeError("E3 contract did not qualify uniquely")
            actual = matches[0]
            if any((
                int(getattr(actual, "conId", 0)) != expected_identity["con_id"],
                str(getattr(actual, "verifiedIsin", "")) != expected_identity["isin"],
                str(getattr(actual, "localSymbol", "")) != expected_identity["local_symbol"],
                str(getattr(actual, "currency", "")) != "EUR",
            )):
                raise RuntimeError("E3 qualified contract identity differs")
            raw_by_role[role] = client.collect_quote_and_depth(actual, depth_rows=5, smart_depth=False)
        controls = client.audit_controls()
        if controls.get("restricted_request_surface_observed") is not True or controls.get("orders_or_executions_requested") is not False:
            raise RuntimeError("E3 restricted adapter audit failed")
    finally:
        client.disconnect()

    classification = validate_collection_bundle(
        registry, raw_by_role, controls, now=datetime.now(timezone.utc),
    )
    payload = {
        "schema_version": "1.0", "artifact": "d5_qv_us_pair_execution_snapshot",
        "session_date": local_now.date().isoformat(), "window_open": opened.isoformat(),
        "window_close": closed.isoformat(),
        "marks": {
            role: {**identities[role], **(raw_by_role[role].get("quote") or {})}
            for role in identities
        },
        "depth": {role: raw_by_role[role]["depth"] for role in raw_by_role},
        "request_errors": {role: raw_by_role[role]["errors"] for role in raw_by_role},
        "eligibility": {key: classification[key] for key in ("status", "blockers")},
        "measurement": classification["measurement"], "adapter_controls": controls,
        "config_sha256": hashlib.sha256(CONFIG.read_bytes()).hexdigest(),
        "authority": registry["authority"],
    }
    body = _canonical(payload); _write_once(output, body)
    print(json.dumps({
        "ok": True,
        "status": "RECORDED" if classification["status"] == "eligible" else "INVALID_RECORDED",
        "eligibility": classification["status"], "private_output": True,
        "snapshot_sha256": hashlib.sha256(body).hexdigest(), "ibkr_invoked": True,
        "account_requests": 0, "order_requests": 0, "orders": False, "trades": False,
    }, sort_keys=True))
    return 0


def main() -> int:
    try:
        return _run()
    except Exception as exc:
        now = datetime.now(timezone.utc)
        receipt = {
            "schema_version": "1.0",
            "artifact": "d5_qv_us_pair_execution_failure_receipt",
            "failed_at": now.isoformat(),
            "failure_class": type(exc).__name__,
            "failure_reason_code": classify_failure(exc),
            "orders": False,
            "trades": False,
        }
        target = PRIVATE / "failures" / f"{now.strftime('%Y-%m-%dT%H%M%S.%fZ')}.json"
        body = _canonical(receipt)
        _write_once(target, body)
        print(json.dumps({
            "ok": False, "status": "FAILED_RECORDED", "failure_class": type(exc).__name__,
            "failure_reason_code": classify_failure(exc),
            "failure_sha256": hashlib.sha256(body).hexdigest(), "orders": False, "trades": False,
        }, sort_keys=True))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

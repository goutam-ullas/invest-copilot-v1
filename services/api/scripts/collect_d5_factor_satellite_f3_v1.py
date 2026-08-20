"""Collect one committed F3 paper mark using simultaneous read-only IBKR quotes."""

from __future__ import annotations

import json
import os
import pathlib
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from ib_insync import Contract  # noqa: E402

from app.fund_policy.d5_factor_satellite_f3 import (  # noqa: E402
    AUTHORITY, DECLARATION_NAME, INSTRUMENTS, SOURCE, build_declaration,
    canonical_bytes, sha256_bytes, write_session_record,
)


REPO_ROOT = pathlib.Path(__file__).resolve().parents[3]
OWNER = "pilot_project_owner_personal_fund"
CLIENT_ID = 71
LEDGER_ROOT = REPO_ROOT / f"services/api/.fund-account-truth/{OWNER}/d5-factor-satellite-f3-ledger-v3"
DECLARATION = REPO_ROOT / "docs/fund" / DECLARATION_NAME
REGISTRY = REPO_ROOT / "services/api/config/fund_market_data/pilot_project_owner_personal_fund.json"
LOCAL_TIMEZONE = ZoneInfo("Europe/Amsterdam")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _write_private_once(path: pathlib.Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(path.parent, 0o700)
    descriptor, temporary_name = tempfile.mkstemp(prefix=".pending-", dir=path.parent)
    temporary = pathlib.Path(temporary_name)
    try:
        os.fchmod(descriptor, 0o600)
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(canonical_bytes(payload))
            handle.flush()
            os.fsync(handle.fileno())
        os.link(temporary, path)
        directory = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        temporary.unlink(missing_ok=True)


def _preflight_commitment(path: pathlib.Path, session_date: str, now: datetime) -> dict:
    raw = path.read_bytes()
    commitment = json.loads(raw)
    if raw != canonical_bytes(commitment):
        raise RuntimeError("F3 commitment is not canonical")
    expected_keys = {
        "schema_version", "artifact", "session_date", "session_open", "session_close",
        "window_open", "window_close", "liquid_hours_sha256", "declaration_sha256",
        "declaration_authority",
    }
    if set(commitment) != expected_keys:
        raise RuntimeError("F3 commitment schema differs")
    expected_declaration = canonical_bytes(build_declaration(REPO_ROOT))
    if (
        commitment["schema_version"] != "1.0"
        or commitment["artifact"] != "d5_factor_satellite_f3_session_commitment"
        or commitment["session_date"] != session_date
        or commitment["declaration_sha256"] != sha256_bytes(expected_declaration)
        or commitment["declaration_authority"] != AUTHORITY
        or set(commitment["liquid_hours_sha256"]) != set(INSTRUMENTS)
    ):
        raise RuntimeError("F3 commitment identity differs")
    if DECLARATION.read_bytes() != expected_declaration:
        raise RuntimeError("F3 declaration binding differs")
    try:
        session_open = datetime.fromisoformat(commitment["session_open"])
        session_close = datetime.fromisoformat(commitment["session_close"])
        stored_window_open = datetime.fromisoformat(commitment["window_open"])
        stored_window_close = datetime.fromisoformat(commitment["window_close"])
    except (TypeError, ValueError) as exc:
        raise RuntimeError("F3 commitment timestamps differ") from exc
    timestamps = (session_open, session_close, stored_window_open, stored_window_close)
    if any(value.tzinfo is None or value.utcoffset() is None for value in timestamps):
        raise RuntimeError("F3 commitment timestamps must be timezone-aware")
    if (
        session_open.date().isoformat() != session_date
        or session_close.date().isoformat() != session_date
        or session_close <= session_open
    ):
        raise RuntimeError("F3 commitment session differs")
    midpoint = session_open + (session_close - session_open) / 2
    expected_window_open = midpoint - timedelta(seconds=300)
    expected_window_close = midpoint + timedelta(seconds=300)
    if (
        stored_window_open != expected_window_open
        or stored_window_close != expected_window_close
        or commitment["window_open"] != expected_window_open.isoformat()
        or commitment["window_close"] != expected_window_close.isoformat()
    ):
        raise RuntimeError("F3 commitment window differs from the session midpoint")
    window_open = stored_window_open.astimezone(timezone.utc)
    window_close = stored_window_close.astimezone(timezone.utc)
    if now.tzinfo is None or now.utcoffset() is None or not window_open <= now <= window_close:
        raise RuntimeError("F3 collector is outside the committed window")
    return commitment


def _load_env() -> None:
    from dotenv import dotenv_values
    from scripts.run_d3_guarded_scheduler import build_runtime_environment

    source = {
        key: str(value) for key, value in dotenv_values(REPO_ROOT / "services/.env").items()
        if value is not None
    }
    os.environ.update(build_runtime_environment({**os.environ, **source}))


def _contract(identity: dict) -> Contract:
    return Contract(
        conId=identity["con_id"], secType="STK", symbol=identity["symbol"],
        localSymbol=identity["local_symbol"], exchange=identity["exchange"],
        primaryExchange=identity["primary_exchange"], currency="EUR",
        secIdType="ISIN", secId=identity["isin"],
    )


def _verify_contract(actual: Contract, expected: dict) -> None:
    checks = {
        "conId": expected["con_id"], "secType": "STK", "symbol": expected["symbol"],
        "localSymbol": expected["local_symbol"], "currency": "EUR",
        "exchange": expected["exchange"], "primaryExchange": expected["primary_exchange"],
        "verifiedIsin": expected["isin"],
    }
    if any(getattr(actual, key, None) != value for key, value in checks.items()):
        raise RuntimeError("F3 qualified contract identity differs")


def main() -> int:
    now = _now()
    session_date = now.astimezone(LOCAL_TIMEZONE).date().isoformat()
    commitment = LEDGER_ROOT / "commitments" / f"{session_date}.json"
    if not commitment.is_file():
        print(json.dumps({"ok": True, "status": "NO_COMMITMENT", "ibkr_invoked": False}))
        return 0
    if (LEDGER_ROOT / "marks" / f"{session_date}.json").exists():
        print(json.dumps({"ok": True, "status": "ALREADY_RECORDED", "ibkr_invoked": False}))
        return 0

    _preflight_commitment(commitment, session_date, now)
    claim = LEDGER_ROOT / "attempts" / f"{session_date}.claim.json"
    if claim.exists():
        print(json.dumps({"ok": True, "status": "ATTEMPT_ALREADY_CONSUMED", "ibkr_invoked": False}))
        return 0

    _load_env()
    from app.core.config import settings
    from app.fund_policy.ibkr_execution import validate_read_only_attestation
    from app.integrations.ibkr.market_data import (
        load_market_data_registry, validate_runtime_gateway_attestation,
    )
    from app.integrations.ibkr.restricted_f3_quotes import RestrictedF3QuoteClient

    if settings.IBKR_ENABLED or not settings.IBKR_MARKET_DATA_READ_ONLY_ENABLED:
        raise RuntimeError("broad IBKR must be disabled and read-only market data enabled")
    attestation = json.loads(settings.IBKR_MARKET_DATA_READ_ONLY_ATTESTATION)
    attestation["attested_at"] = validate_read_only_attestation(attestation.get("attested_at", ""))
    registry, lineage = load_market_data_registry(
        REGISTRY, owner_profile_id=OWNER, repo_root=REPO_ROOT,
    )
    del registry
    validate_runtime_gateway_attestation(attestation, lineage, client_id=CLIENT_ID)

    _write_private_once(claim, {
        "schema_version": "1.0", "artifact": "d5_factor_satellite_f3_attempt_claim",
        "session_date": session_date, "claimed_at": now.isoformat(),
        "commitment_sha256": sha256_bytes(commitment.read_bytes()),
        "client_id": CLIENT_ID, "authority": AUTHORITY,
    })

    labels = list(INSTRUMENTS)
    requested = [_contract(INSTRUMENTS[label]) for label in labels]
    client = None
    try:
        client = RestrictedF3QuoteClient(settings.IBKR_HOST, settings.IBKR_PORT, CLIENT_ID)
        qualified = client.qualify(requested)
        for actual, label in zip(qualified, labels, strict=True):
            _verify_contract(actual, INSTRUMENTS[label])
        quotes = client.collect_simultaneous_quotes(qualified)
        controls = client.audit_controls()
        counts = controls["request_counts"]
        if (
            controls["restricted_request_surface_observed"] is not True
            or counts != {
                "contract_details": 3, "tick_by_tick_bid_ask": 3,
                "account_portfolio": 0, "orders_executions": 0, "market_depth": 0,
            }
        ):
            raise RuntimeError("F3 restricted request controls differ")
        marks = {
            label: {
                **INSTRUMENTS[label], "currency": "EUR", "source": SOURCE,
                **quote,
            }
            for label, quote in zip(labels, quotes, strict=True)
        }
        path, digest = write_session_record(
            LEDGER_ROOT, repo_root=REPO_ROOT, declaration_path=DECLARATION,
            session_date=session_date, marks=marks,
        )
        _write_private_once(LEDGER_ROOT / "attempts" / f"{session_date}.success.json", {
            "schema_version": "1.0", "artifact": "d5_factor_satellite_f3_attempt_success",
            "session_date": session_date, "claim_sha256": sha256_bytes(claim.read_bytes()),
            "record_sha256": digest, "authority": AUTHORITY,
        })
    except Exception as exc:
        _write_private_once(LEDGER_ROOT / "attempts" / f"{session_date}.failure.json", {
            "schema_version": "1.0", "artifact": "d5_factor_satellite_f3_attempt_failure",
            "session_date": session_date, "claim_sha256": sha256_bytes(claim.read_bytes()),
            "error_class": type(exc).__name__, "retry_authorized": False,
            "authority": AUTHORITY,
        })
        raise
    finally:
        if client is not None:
            client.disconnect()
    print(json.dumps({
        "ok": True, "status": "RECORDED", "session_date": session_date,
        "private_output": str(path), "record_sha256": digest,
        "ibkr_invoked": True, "account_requests": 0, "order_requests": 0,
        "trades_authorized": False,
    }, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

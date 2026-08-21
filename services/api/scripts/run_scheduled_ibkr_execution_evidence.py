"""Run due owner-configured IBKR execution-evidence samples once."""

from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import subprocess
import sys
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from ib_insync import Contract  # noqa: E402

from app.fund_policy.execution_evidence_schedule import (  # noqa: E402
    SessionMetadata,
    execute_scheduled_actions,
    load_execution_evidence_schedule,
    plan_scheduled_actions,
    schedule_summary,
)
from app.fund_policy.ibkr_execution import validate_read_only_attestation  # noqa: E402
from app.integrations.ibkr.market_data import (  # noqa: E402
    InstrumentRequest,
    load_market_data_registry,
    qualify_exact_contract,
    validate_request,
    validate_runtime_gateway_attestation,
)


def _load_service_env() -> None:
    try:
        from dotenv import load_dotenv
    except ImportError:
        return
    service_env = pathlib.Path(__file__).resolve().parents[2] / ".env"
    if service_env.exists():
        load_dotenv(service_env, override=False)


def _parse_session_metadata(raw: str | None) -> dict[str, SessionMetadata]:
    if not raw:
        return {}
    payload = json.loads(raw)
    if not isinstance(payload, dict):
        raise ValueError("session metadata must be a JSON object")
    sessions: dict[str, SessionMetadata] = {}
    for slot_id, value in payload.items():
        if not isinstance(value, dict) or set(value) != {"timezone_id", "liquid_hours"}:
            raise ValueError("session metadata entry schema is invalid")
        sessions[str(slot_id)] = SessionMetadata(
            timezone_id=str(value["timezone_id"]),
            liquid_hours=str(value["liquid_hours"]),
        )
    return sessions


def _instrument_request(registry: dict, instrument_id: str) -> InstrumentRequest:
    matches = [
        item for item in registry["instruments"]
        if item.get("instrument_id") == instrument_id
    ]
    if len(matches) != 1:
        raise ValueError("scheduled instrument must resolve uniquely in accepted registry")
    item = matches[0]
    request = InstrumentRequest(**{
        field: item[field] for field in InstrumentRequest.__dataclass_fields__
    })
    validate_request(request)
    return request


def _discover_ibkr_sessions(
    config, registry: dict, registry_lineage: dict,
) -> dict[str, SessionMetadata]:
    """Request contract details only; no quote, account, portfolio, order, or execution call."""
    from app.core.config import settings
    from app.integrations.ibkr.restricted_execution_evidence import (
        RestrictedExecutionEvidenceClient,
    )

    if settings.IBKR_ENABLED or not settings.IBKR_MARKET_DATA_READ_ONLY_ENABLED:
        raise RuntimeError("broad IBKR must be disabled and read-only market data enabled")
    try:
        attestation = json.loads(settings.IBKR_MARKET_DATA_READ_ONLY_ATTESTATION)
        attestation["attested_at"] = validate_read_only_attestation(
            attestation.get("attested_at", "")
        )
    except (TypeError, json.JSONDecodeError, ValueError) as exc:
        raise RuntimeError(f"valid market-data read-only attestation required: {exc}") from exc
    expected = {
        "owner_profile_id": config.owner_profile_id,
        "host": settings.IBKR_HOST,
        "port": settings.IBKR_PORT,
        "client_id": settings.IBKR_MARKET_DATA_CLIENT_ID,
        "read_only_enabled": True,
    }
    if any(attestation.get(key) != value for key, value in expected.items()):
        raise RuntimeError("runtime settings do not match the read-only attestation subject")
    validate_runtime_gateway_attestation(
        attestation,
        registry_lineage,
        client_id=settings.IBKR_MARKET_DATA_CLIENT_ID,
    )

    client = RestrictedExecutionEvidenceClient(
        settings.IBKR_HOST,
        settings.IBKR_PORT,
        settings.IBKR_MARKET_DATA_CLIENT_ID,
    )
    sessions: dict[str, SessionMetadata] = {}
    try:
        for entry in config.roster:
            if not entry.enabled:
                continue
            request = _instrument_request(registry, entry.instrument_id)
            contract = Contract(
                conId=request.con_id,
                secType=request.security_type,
                symbol=request.symbol,
                localSymbol=request.local_symbol,
                exchange=entry.exchange,
                primaryExchange=request.primary_exchange,
                tradingClass=request.trading_class,
                currency=request.currency,
                secIdType="ISIN",
                secId=request.isin,
            )
            qualified = qualify_exact_contract(client, contract, request=InstrumentRequest(**{
                **{
                    field: getattr(request, field)
                    for field in InstrumentRequest.__dataclass_fields__
                },
                "exchange": entry.exchange,
            }))
            details = getattr(qualified, "executionEvidenceDetails", None)
            timezone_id = str(getattr(details, "timeZoneId", "") or "")
            liquid_hours = str(getattr(details, "liquidHours", "") or "")
            if not timezone_id or not liquid_hours:
                raise RuntimeError("IBKR timezone and liquid hours are required")
            sessions[entry.slot_id] = SessionMetadata(timezone_id, liquid_hours)
        controls = client.audit_controls()
        counts = controls.get("request_counts") or {}
        if (
            controls.get("restricted_request_surface_observed") is not True
            or counts.get("account_portfolio") != 0
            or counts.get("orders_executions") != 0
            or counts.get("tick_by_tick_bid_ask") != 0
            or counts.get("market_depth") != 0
        ):
            raise RuntimeError("contract-details session discovery violated restricted controls")
    finally:
        client.disconnect()
    return sessions


def _collector_command(repo_root: pathlib.Path, config, entry, sample_label: str) -> list[str]:
    command = [
        sys.executable,
        str(repo_root / "services/api/scripts/collect_ibkr_execution_evidence.py"),
        "--owner-config", config.owner_config_reference,
        "--registry", config.registry_reference,
        "--instrument-id", entry.instrument_id,
        "--venue", entry.venue_scope,
        "--sample-label", sample_label,
        "--depth-rows", str(entry.depth_rows),
        "--methodology-acceptance", config.methodology_acceptance_reference,
        "--managed-futures-acceptance", config.managed_futures_acceptance_reference,
    ]
    if config.market_data_rebind_authorization_reference:
        command.extend([
            "--market-data-rebind-authorization",
            config.market_data_rebind_authorization_reference,
        ])
    return command


def _revalidate_governance_bindings(repo_root: pathlib.Path, config) -> None:
    bindings = (
        (config.owner_config_reference, config.owner_config_sha256),
        (config.registry_reference, config.registry_sha256),
        (config.methodology_acceptance_reference, config.methodology_acceptance_sha256),
        (config.managed_futures_acceptance_reference, config.managed_futures_acceptance_sha256),
    )
    if config.market_data_rebind_authorization_reference:
        bindings = (*bindings, (
            config.market_data_rebind_authorization_reference,
            config.market_data_rebind_authorization_sha256,
        ))
    for reference, expected in bindings:
        path = (repo_root / reference).resolve()
        if (
            not path.is_relative_to(repo_root.resolve())
            or not path.is_file()
            or hashlib.sha256(path.read_bytes()).hexdigest() != expected
        ):
            raise RuntimeError(f"governance binding changed after validation: {reference}")


def _run_collector(command: list[str], *, repo_root: pathlib.Path, timeout: int) -> dict:
    try:
        completed = subprocess.run(
            command,
            cwd=repo_root,
            check=False,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"restricted collector exceeded {timeout}s timeout") from exc
    if completed.returncode != 0:
        raise RuntimeError(f"restricted collector failed: {completed.stderr.strip()}")
    try:
        payload = json.loads(completed.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError("restricted collector returned invalid JSON") from exc
    if not isinstance(payload, dict):
        raise RuntimeError("restricted collector result must be a JSON object")
    return payload


def main() -> int:
    parser = argparse.ArgumentParser(description="Run due restricted IBKR evidence samples")
    parser.add_argument(
        "--config", type=pathlib.Path,
        default=pathlib.Path(
            "services/api/config/fund_execution_evidence/pilot_project_owner_personal_fund.json"
        ),
    )
    parser.add_argument("--owner-profile-id", default="pilot_project_owner_personal_fund")
    parser.add_argument("--dry-run", action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument(
        "--session-metadata-json",
        help="Dry-run-only mapping of instrument|venue to IBKR timezone_id/liquid_hours",
    )
    parser.add_argument("--now", help="Dry-run-only timezone-aware ISO timestamp")
    args = parser.parse_args()
    repo_root = pathlib.Path(__file__).resolve().parents[3]
    config_path = (repo_root / args.config).resolve()
    config = load_execution_evidence_schedule(
        config_path, owner_profile_id=args.owner_profile_id, repo_root=repo_root,
    )
    if not args.dry_run and (args.session_metadata_json or args.now):
        raise ValueError("live runs cannot override IBKR session metadata or scheduler time")

    now = datetime.now(timezone.utc)
    if args.now:
        now = datetime.fromisoformat(args.now)
        if now.tzinfo is None or now.utcoffset() is None:
            raise ValueError("--now must be timezone-aware")
    sessions = _parse_session_metadata(args.session_metadata_json)

    _load_service_env()
    registry, registry_lineage = load_market_data_registry(
        repo_root / config.registry_reference,
        owner_profile_id=config.owner_profile_id,
        repo_root=repo_root,
    )
    if not args.dry_run:
        sessions = _discover_ibkr_sessions(config, registry, registry_lineage)
    elif not sessions:
        print(json.dumps({
            "ok": True,
            "dry_run": True,
            "owner_profile_id": config.owner_profile_id,
            "status": "ibkr_session_metadata_required_for_schedule_preview",
            "ibkr_invoked": False,
        }, sort_keys=True))
        return 0

    actions = plan_scheduled_actions(config, sessions=sessions, now=now)

    def collect(entry, sample_label):
        _revalidate_governance_bindings(repo_root, config)
        return _run_collector(
            _collector_command(repo_root, config, entry, sample_label),
            repo_root=repo_root,
            timeout=config.collector_timeout_seconds,
        )

    results = execute_scheduled_actions(
        config, actions, dry_run=args.dry_run, collector=collect,
    )
    summary = schedule_summary(config, results)
    summary["dry_run"] = args.dry_run
    summary["ibkr_invoked"] = not args.dry_run
    print(json.dumps(summary, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Collect one private, prospective IBKR quote-and-depth research observation."""

from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import sys
from datetime import datetime
from zoneinfo import ZoneInfo

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from ib_insync import Contract  # noqa: E402

from app.fund_policy.execution_evidence import (  # noqa: E402
    SAMPLE_FRACTIONS,
    build_execution_observation,
    parse_ibkr_liquid_session,
    validate_private_observation,
    write_private_observation,
)
from app.fund_policy.ibkr_execution import validate_read_only_attestation  # noqa: E402
from app.fund_policy.market_data_rebind import (  # noqa: E402
    validate_market_data_rebind_authorization,
)
from app.fund_policy.managed_futures_acceptance import (  # noqa: E402
    validate_managed_futures_refresh_acceptance,
)
from app.fund_policy.owner_config import load_owner_profile  # noqa: E402
from app.fund_policy.reconciliation_acceptance import (  # noqa: E402
    validate_methodology_development_acceptance,
)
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


def _sha256(path: pathlib.Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser(description="Restricted IBKR execution-evidence collector")
    parser.add_argument("--owner-config", type=pathlib.Path, required=True)
    parser.add_argument("--registry", type=pathlib.Path, required=True)
    parser.add_argument("--instrument-id", required=True)
    parser.add_argument("--venue", choices=("SMART", "PRIMARY"), required=True)
    parser.add_argument("--sample-label", choices=sorted(SAMPLE_FRACTIONS), required=True)
    parser.add_argument("--depth-rows", type=int, default=5)
    parser.add_argument("--timeout", type=float, default=10.0)
    parser.add_argument(
        "--methodology-acceptance",
        type=pathlib.Path,
        default=pathlib.Path(
            "docs/fund/stage2-reconciliation-methodology-development-owner-acceptance-2026-08-05.json"
        ),
    )
    parser.add_argument(
        "--managed-futures-acceptance",
        type=pathlib.Path,
        default=pathlib.Path(
            "docs/fund/stage2-managed-futures-paper-only-evidence-refresh-owner-acceptance-2026-08-05.json"
        ),
    )
    parser.add_argument("--market-data-rebind-authorization", type=pathlib.Path)
    args = parser.parse_args()
    _load_service_env()

    from app.core.config import settings
    from app.integrations.ibkr.restricted_execution_evidence import (
        ADAPTER_VERSION,
        RestrictedExecutionEvidenceClient,
    )

    repo_root = pathlib.Path(__file__).resolve().parents[3]
    profile = load_owner_profile(args.owner_config)
    methodology_path = (repo_root / args.methodology_acceptance).resolve()
    methodology_acceptance = validate_methodology_development_acceptance(
        methodology_path,
        repo_root=repo_root,
        owner_profile_id=profile.profile_id,
    )
    if settings.IBKR_ENABLED or not settings.IBKR_MARKET_DATA_READ_ONLY_ENABLED:
        raise RuntimeError("broad IBKR must be disabled and read-only market data enabled")
    try:
        attestation = json.loads(settings.IBKR_MARKET_DATA_READ_ONLY_ATTESTATION)
        attestation["attested_at"] = validate_read_only_attestation(attestation.get("attested_at", ""))
    except (TypeError, json.JSONDecodeError, ValueError) as exc:
        raise RuntimeError(f"valid market-data read-only attestation required: {exc}") from exc
    expected_attestation = {
        "owner_profile_id": profile.profile_id,
        "host": settings.IBKR_HOST,
        "port": settings.IBKR_PORT,
        "client_id": settings.IBKR_MARKET_DATA_CLIENT_ID,
        "read_only_enabled": True,
    }
    if any(attestation.get(key) != value for key, value in expected_attestation.items()):
        raise RuntimeError("runtime settings do not match the read-only attestation subject")

    registry, registry_lineage = load_market_data_registry(
        args.registry, owner_profile_id=profile.profile_id, repo_root=repo_root
    )
    validate_runtime_gateway_attestation(
        attestation, registry_lineage, client_id=settings.IBKR_MARKET_DATA_CLIENT_ID
    )
    matches = [
        item for item in registry["instruments"]
        if item.get("instrument_id") == args.instrument_id
    ]
    if len(matches) != 1:
        raise ValueError("instrument must resolve uniquely in the accepted listing registry")
    item = matches[0]
    request = InstrumentRequest(**{
        field: item[field] for field in InstrumentRequest.__dataclass_fields__
    })
    validate_request(request)
    rebind_authorization = None
    if args.market_data_rebind_authorization:
        rebind_path = (repo_root / args.market_data_rebind_authorization).resolve()
        rebind_authorization = validate_market_data_rebind_authorization(
            rebind_path,
            repo_root=repo_root,
            owner_profile_id=profile.profile_id,
            accepted_registry_sha256=registry_lineage["registry_sha256"],
        )
    managed_acceptance_hash = None
    if item.get("sleeve") == "managed_futures":
        managed_path = (repo_root / args.managed_futures_acceptance).resolve()
        validate_managed_futures_refresh_acceptance(
            managed_path, repo_root=repo_root, owner_profile_id=profile.profile_id,
            market_data_rebind_authorization=rebind_authorization,
        )
        managed_acceptance_hash = _sha256(managed_path)

    exchange = "SMART" if args.venue == "SMART" else request.primary_exchange
    venue_request = InstrumentRequest(**{
        **{
            field: getattr(request, field)
            for field in InstrumentRequest.__dataclass_fields__
        },
        "exchange": exchange,
    })
    validate_request(venue_request)
    contract = Contract(
        conId=request.con_id,
        secType=request.security_type,
        symbol=request.symbol,
        localSymbol=request.local_symbol,
        exchange=exchange,
        primaryExchange=request.primary_exchange,
        tradingClass=request.trading_class,
        currency=request.currency,
        secIdType="ISIN",
        secId=request.isin,
    )
    adapter_path = pathlib.Path(__file__).resolve().parents[1] / (
        "app/integrations/ibkr/restricted_execution_evidence.py"
    )
    builder_path = pathlib.Path(__file__).resolve().parents[1] / (
        "app/fund_policy/execution_evidence.py"
    )
    client = RestrictedExecutionEvidenceClient(
        settings.IBKR_HOST,
        settings.IBKR_PORT,
        settings.IBKR_MARKET_DATA_CLIENT_ID,
        timeout=args.timeout,
    )
    try:
        qualified = qualify_exact_contract(client, contract, request=venue_request)
        details = getattr(qualified, "executionEvidenceDetails", None)
        if details is None:
            raise RuntimeError("qualified contract details are required for session binding")
        timezone_id = str(getattr(details, "timeZoneId", "") or "")
        liquid_hours = str(getattr(details, "liquidHours", "") or "")
        if not timezone_id or not liquid_hours:
            raise RuntimeError("IBKR timezone and liquid hours are required")
        local_now = datetime.now(ZoneInfo(timezone_id))
        session_open, session_close = parse_ibkr_liquid_session(
            liquid_hours, timezone_id, local_date=local_now.date().isoformat()
        )
        raw = client.collect_quote_and_depth(
            qualified,
            depth_rows=args.depth_rows,
            smart_depth=args.venue == "SMART",
        )
        collected_at = datetime.fromisoformat(raw["completed_at"])
        static_lineage = {
            "registry_sha256": registry_lineage["registry_sha256"],
            "methodology_acceptance_reference": str(args.methodology_acceptance),
            "methodology_acceptance_sha256": _sha256(methodology_path),
            "methodology_not_before_date": methodology_acceptance[
                "temporal_boundary"
            ]["first_complete_session_not_before_date"],
            "managed_futures_acceptance_sha256": managed_acceptance_hash,
            "adapter_version": ADAPTER_VERSION,
            "adapter_sha256": _sha256(adapter_path),
            "execution_evidence_builder_sha256": _sha256(builder_path),
            "collector_sha256": _sha256(pathlib.Path(__file__).resolve()),
            "gateway_attestation": attestation,
        }
        payload = build_execution_observation(
            owner_profile_id=profile.profile_id,
            instrument={
                "instrument_id": request.instrument_id,
                "sleeve": request.sleeve,
                "isin": request.isin,
                "con_id": request.con_id,
                "symbol": request.symbol,
                "exchange": exchange,
                "primary_exchange": request.primary_exchange,
                "currency": request.currency,
            },
            venue_scope=args.venue,
            sample_label=args.sample_label,
            session_open=session_open,
            session_close=session_close,
            collected_at=collected_at,
            quote=raw["quote"],
            depth=raw["depth"],
            depth_rows_requested=args.depth_rows,
            request_errors=raw["errors"],
            connection_events=raw["connection_events"],
            lineage={
                **static_lineage,
                "adapter_controls": client.audit_controls(),
            },
        )
        private_root = (
            pathlib.Path(__file__).resolve().parents[1]
            / ".fund-account-truth"
            / profile.profile_id
            / "execution-evidence"
        )
        _path, digest = write_private_observation(private_root, payload)
        validate_private_observation(
            _path,
            expected_owner_profile_id=profile.profile_id,
            expected_lineage=static_lineage,
        )
    finally:
        client.disconnect()

    print(json.dumps({
        "ok": True,
        "instrument_id": request.instrument_id,
        "venue_scope": args.venue,
        "sample_label": args.sample_label,
        "private_output": True,
        "observation_sha256": digest,
        "methodology_development_observation": payload["methodology_state"]["development_observation"],
        "blockers": payload["methodology_state"]["blockers"],
        "database_mutation_performed": False,
        "orders_created": False,
        "trades_authorized": False,
    }, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

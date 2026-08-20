"""Fetch exact-instrument research history from IBKR without account or order access."""

from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from ib_insync import Contract  # noqa: E402

from app.fund_policy.owner_config import load_owner_profile  # noqa: E402
from app.fund_policy.ibkr_execution import validate_read_only_attestation  # noqa: E402
from app.integrations.ibkr.market_data import (  # noqa: E402
    ALLOWED_SERIES,
    InstrumentRequest,
    fetch_history,
    load_market_data_registry,
    qualify_exact_contract,
    validate_runtime_gateway_attestation,
    validate_request,
    write_private_history,
)


def _load_service_env() -> None:
    """Load the repository service environment before settings are imported."""
    try:
        from dotenv import load_dotenv
    except ImportError:
        return
    service_env = pathlib.Path(__file__).resolve().parents[2] / ".env"
    if service_env.exists():
        load_dotenv(service_env, override=False)


def main() -> int:
    parser = argparse.ArgumentParser(description="Read-only IBKR fund market-data fetch")
    parser.add_argument("--owner-config", type=pathlib.Path, required=True)
    parser.add_argument("--registry", type=pathlib.Path, required=True)
    parser.add_argument("--instrument-id", required=True)
    parser.add_argument("--duration", default="10 Y")
    parser.add_argument("--series", nargs="+", default=sorted(ALLOWED_SERIES))
    parser.add_argument(
        "--private-output-stem",
        help="Safe private filename stem for versioned history evidence.",
    )
    args = parser.parse_args()
    _load_service_env()

    # These modules bind environment-backed settings at import time.
    from app.core.config import settings
    from app.integrations.ibkr.restricted_market_data import (
        ADAPTER_VERSION, RestrictedHistoricalDataClient,
    )

    if settings.IBKR_ENABLED:
        print("broad IBKR integration must remain disabled", file=sys.stderr)
        return 2
    if not settings.IBKR_MARKET_DATA_READ_ONLY_ENABLED:
        print("IBKR read-only market-data gate is disabled", file=sys.stderr)
        return 2
    profile = load_owner_profile(args.owner_config)
    try:
        attestation = json.loads(settings.IBKR_MARKET_DATA_READ_ONLY_ATTESTATION)
        attestation["attested_at"] = validate_read_only_attestation(
            attestation.get("attested_at", "")
        )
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
        raise RuntimeError("IBKR market-data read-only attestation subject mismatch")
    if attestation.get("platform") not in {"TWS", "IB_GATEWAY"} or attestation.get("mode") not in {"paper", "live"}:
        raise RuntimeError("IBKR market-data attestation platform or mode invalid")
    expected_port = {
        ("TWS", "paper"): 7497, ("TWS", "live"): 7496,
        ("IB_GATEWAY", "paper"): 4002, ("IB_GATEWAY", "live"): 4001,
    }[(attestation["platform"], attestation["mode"])]
    if settings.IBKR_PORT != expected_port:
        raise RuntimeError("IBKR market-data attestation mode does not match configured port")
    repo_root = pathlib.Path(__file__).resolve().parents[3]
    registry, registry_lineage = load_market_data_registry(
        args.registry,
        owner_profile_id=profile.profile_id,
        repo_root=repo_root,
    )
    validate_runtime_gateway_attestation(
        attestation, registry_lineage,
        client_id=settings.IBKR_MARKET_DATA_CLIENT_ID,
    )
    matches = [
        item for item in registry.get("instruments", [])
        if item.get("instrument_id") == args.instrument_id
    ]
    if len(matches) != 1:
        raise ValueError("instrument must resolve uniquely in registry")
    request = InstrumentRequest(**{
        field: matches[0][field]
        for field in InstrumentRequest.__dataclass_fields__
    })
    validate_request(request)
    contract = Contract(
        conId=request.con_id,
        secType=request.security_type,
        symbol=request.symbol,
        localSymbol=request.local_symbol,
        exchange=request.exchange,
        primaryExchange=request.primary_exchange,
        tradingClass=request.trading_class,
        currency=request.currency,
        secIdType="ISIN",
        secId=request.isin,
    )
    private_root = (
        pathlib.Path(__file__).resolve().parents[1]
        / ".fund-account-truth"
        / profile.profile_id
        / "market-data"
    )
    ib = RestrictedHistoricalDataClient(
        settings.IBKR_HOST,
        settings.IBKR_PORT,
        settings.IBKR_MARKET_DATA_CLIENT_ID,
    )
    try:
        qualified_contract = qualify_exact_contract(ib, contract, request=request)
        histories = {
            series: fetch_history(
                ib, contract, request=request, series=series, duration=args.duration,
                qualified_contract=qualified_contract,
            )
            for series in args.series
        }
        write_private_history(
            private_root, request, histories,
            adapter_controls=ib.audit_controls(), attestation=attestation,
            lineage=registry_lineage,
            acquisition={
                "duration": args.duration, "series": sorted(args.series),
                "bar_size": "1 day", "regular_trading_hours_only": True,
                "format_date": 2, "keep_up_to_date": False,
            },
            implementation_lineage={
                "restricted_adapter_version": ADAPTER_VERSION,
                "restricted_adapter_sha256": hashlib.sha256(
                    pathlib.Path(__file__).resolve().parents[1]
                    .joinpath("app/integrations/ibkr/restricted_market_data.py").read_bytes()
                ).hexdigest(),
                "market_data_policy_sha256": hashlib.sha256(
                    pathlib.Path(__file__).resolve().parents[1]
                    .joinpath("app/integrations/ibkr/market_data.py").read_bytes()
                ).hexdigest(),
                "fetch_script_sha256": hashlib.sha256(
                    pathlib.Path(__file__).resolve().read_bytes()
                ).hexdigest(),
            },
            output_stem=args.private_output_stem,
        )
    finally:
        ib.disconnect()
    print(json.dumps({
        "ok": True,
        "instrument_id": request.instrument_id,
        "series": sorted(histories),
        "private_output": True,
        "orders_created": False,
        "database_mutation_performed": False,
        "adapter_controls": ib.audit_controls(),
    }, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

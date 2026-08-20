"""Discover exact IBKR contracts by ISIN without account, market-data, or order calls."""

from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from app.fund_policy.ibkr_execution import (  # noqa: E402
    discover_contracts,
    load_execution_registry_bundle,
    validate_read_only_attestation,
    write_private_discovery,
)
from app.fund_policy.owner_config import load_owner_profile  # noqa: E402


def _load_service_env() -> None:
    from dotenv import load_dotenv
    load_dotenv(pathlib.Path(__file__).resolve().parents[2] / ".env", override=False)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--owner-config", type=pathlib.Path, required=True)
    parser.add_argument("--registry", type=pathlib.Path, required=True)
    parser.add_argument("--json-out", type=pathlib.Path, required=True)
    parser.add_argument(
        "--private-output-stem",
        default="ibkr-contract-discovery",
        help="Safe private JSON filename stem for versioned discovery evidence.",
    )
    args = parser.parse_args()
    _load_service_env()
    from app.core.config import settings
    from app.integrations.ibkr.contract_discovery import ADAPTER_VERSION, ContractDiscoveryClient

    if not settings.IBKR_CONTRACT_DISCOVERY_ENABLED:
        raise RuntimeError("IBKR contract-discovery capability is not enabled")
    if settings.IBKR_ENABLED:
        raise RuntimeError("broad IBKR integration must remain disabled for contract discovery")
    owner = load_owner_profile(args.owner_config)
    try:
        attestation = json.loads(settings.IBKR_TWS_READ_ONLY_ATTESTATION)
        attestation["attested_at"] = validate_read_only_attestation(
            attestation.get("attested_at", "")
        )
    except (TypeError, json.JSONDecodeError, ValueError) as exc:
        raise RuntimeError(f"valid structured IBKR read-only attestation required: {exc}") from exc
    expected_attestation = {
        "owner_profile_id": owner.profile_id,
        "host": settings.IBKR_HOST,
        "port": settings.IBKR_PORT,
        "client_id": settings.IBKR_CONTRACT_DISCOVERY_CLIENT_ID,
        "read_only_enabled": True,
    }
    if any(attestation.get(key) != value for key, value in expected_attestation.items()):
        raise RuntimeError("IBKR read-only attestation subject mismatch")
    if attestation.get("platform") not in {"TWS", "IB_GATEWAY"} or attestation.get("mode") not in {"paper", "live"}:
        raise RuntimeError("IBKR read-only attestation platform or mode invalid")
    expected_port = {
        ("TWS", "paper"): 7497,
        ("TWS", "live"): 7496,
        ("IB_GATEWAY", "paper"): 4002,
        ("IB_GATEWAY", "live"): 4001,
    }[(attestation["platform"], attestation["mode"])]
    if settings.IBKR_PORT != expected_port:
        raise RuntimeError("IBKR read-only attestation mode does not match configured port")
    registry = load_execution_registry_bundle(
        args.registry,
        owner_profile_id=owner.profile_id,
        repo_root=pathlib.Path(__file__).resolve().parents[3],
    )
    requests = list(registry.requests)
    ib = ContractDiscoveryClient(
        settings.IBKR_HOST,
        settings.IBKR_PORT,
        settings.IBKR_CONTRACT_DISCOVERY_CLIENT_ID,
    )
    try:
        results = {item.instrument_id: discover_contracts(ib, item) for item in requests}
    finally:
        ib.disconnect()
    private_root = (
        pathlib.Path(__file__).resolve().parents[1] / ".fund-account-truth"
        / owner.profile_id / "execution-data"
    )
    summary = write_private_discovery(
        private_root, requests, results,
        adapter_controls=ib.audit_controls(),
        attestation=attestation,
        output_stem=args.private_output_stem,
        lineage={
            "registry_sha256": registry.registry_sha256,
            "registry_evidence": list(registry.evidence),
            "owner_profile_sha256": hashlib.sha256(args.owner_config.read_bytes()).hexdigest(),
            "adapter_version": ADAPTER_VERSION,
            "adapter_module_sha256": hashlib.sha256(
                pathlib.Path(__file__).resolve().parents[1]
                .joinpath("app/integrations/ibkr/contract_discovery.py").read_bytes()
            ).hexdigest(),
        },
    )
    args.json_out.parent.mkdir(parents=True, exist_ok=True)
    args.json_out.write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n")
    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

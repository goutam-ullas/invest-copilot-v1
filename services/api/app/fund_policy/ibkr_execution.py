"""Read-only exact-ISIN contract discovery for fund execution research."""

from __future__ import annotations

import hashlib
import json
import os
import re
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping, Protocol

from ib_insync import Contract


_SAFE_ID = re.compile(r"[a-z0-9][a-z0-9_-]{1,63}")
_ISIN = re.compile(r"[A-Z]{2}[A-Z0-9]{9}[0-9]")


class ContractDetailsAPI(Protocol):
    def reqContractDetails(self, contract: Contract) -> Iterable[Any]: ...


@dataclass(frozen=True)
class DiscoveryRequest:
    instrument_id: str
    sleeve: str
    isin: str
    security_types: tuple[str, ...]
    expected_currencies: tuple[str, ...]
    name_tokens: tuple[str, ...]


@dataclass(frozen=True)
class ExecutionRegistry:
    requests: tuple[DiscoveryRequest, ...]
    registry_sha256: str
    evidence: tuple[dict[str, str], ...]


def load_execution_registry(
    path: Path, *, owner_profile_id: str, repo_root: Path
) -> list[DiscoveryRequest]:
    return list(load_execution_registry_bundle(
        path, owner_profile_id=owner_profile_id, repo_root=repo_root
    ).requests)


def load_execution_registry_bundle(
    path: Path, *, owner_profile_id: str, repo_root: Path
) -> ExecutionRegistry:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if payload.get("schema_version") != "1.0":
        raise ValueError("unsupported execution-registry schema")
    if payload.get("owner_profile_id") != owner_profile_id:
        raise ValueError("execution-registry owner mismatch")
    evidence_items = payload.get("evidence") or []
    if not evidence_items:
        raise ValueError("execution-registry evidence binding required")
    evidence_payloads = []
    normalized_evidence = []
    for evidence in evidence_items:
        evidence_path = (repo_root / str(evidence.get("reference") or "")).resolve()
        if (
            not evidence_path.is_relative_to(repo_root.resolve())
            or not evidence_path.is_file()
            or hashlib.sha256(evidence_path.read_bytes()).hexdigest()
            != evidence.get("sha256")
        ):
            raise ValueError("execution-registry evidence hash mismatch")
        evidence_payloads.append(json.loads(evidence_path.read_text(encoding="utf-8")))
        normalized_evidence.append({
            "reference": str(evidence["reference"]), "sha256": str(evidence["sha256"])
        })
    approval_documents = [
        item for item in evidence_payloads if item.get("approved_candidates") is not None
    ]
    if len(approval_documents) != 1:
        raise ValueError("exactly one candidate-approval evidence document required")
    approval_document = approval_documents[0]
    approval_controls = approval_document.get("controls") or {}
    if (
        approval_document.get("owner_profile_id") != owner_profile_id
        or approval_document.get("approval_scope") != "read_only_contract_discovery_only"
        or any(approval_controls.get(key) is not False for key in (
            "market_data_authorized", "capital_deployment_authorized",
            "trade_execution_authorized", "candidate_admission_granted",
        ))
    ):
        raise ValueError("candidate-approval evidence has invalid governance scope")
    approval_items = approval_document.get("approved_candidates") or []
    approval_ids = [str(item.get("instrument_id") or "") for item in approval_items]
    if not approval_ids or len(set(approval_ids)) != len(approval_ids):
        raise ValueError("candidate-approval evidence requires unique instrument IDs")
    approvals = dict(zip(approval_ids, approval_items, strict=True))
    requests = []
    for item in payload.get("candidates") or []:
        request = DiscoveryRequest(
            instrument_id=str(item.get("instrument_id") or ""),
            sleeve=str(item.get("sleeve") or ""),
            isin=str(item.get("isin") or ""),
            security_types=tuple(item.get("security_types") or ()),
            expected_currencies=tuple(item.get("expected_currencies") or ()),
            name_tokens=tuple(item.get("name_tokens") or ()),
        )
        validate_discovery_request(request)
        approval = approvals.get(request.instrument_id)
        if not approval or any((
            approval.get("sleeve") != request.sleeve,
            approval.get("isin") != request.isin,
            tuple(approval.get("security_types") or ()) != request.security_types,
            tuple(approval.get("expected_currencies") or ()) != request.expected_currencies,
            tuple(approval.get("name_tokens") or ()) != request.name_tokens,
        )):
            raise ValueError("candidate is not semantically bound to approved evidence")
        requests.append(request)
    if not requests or len({item.instrument_id for item in requests}) != len(requests):
        raise ValueError("execution registry requires unique candidates")
    return ExecutionRegistry(
        requests=tuple(requests),
        registry_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
        evidence=tuple(normalized_evidence),
    )


def validate_discovery_request(request: DiscoveryRequest) -> None:
    if not _SAFE_ID.fullmatch(request.instrument_id) or not _SAFE_ID.fullmatch(request.sleeve):
        raise ValueError("safe instrument and sleeve identifiers required")
    if not _ISIN.fullmatch(request.isin):
        raise ValueError("valid candidate ISIN required")
    if not _valid_isin_checksum(request.isin):
        raise ValueError("candidate ISIN checksum invalid")
    if not request.security_types or not set(request.security_types).issubset({"STK", "FUND"}):
        raise ValueError("only listed-product and fund discovery is supported")
    if not request.expected_currencies or any(
        not re.fullmatch(r"[A-Z]{3}", item) for item in request.expected_currencies
    ):
        raise ValueError("expected listing currencies required")
    if not request.name_tokens or any(not str(item).strip() for item in request.name_tokens):
        raise ValueError("expected product-name tokens required")


def validate_read_only_attestation(value: str, *, now: datetime | None = None) -> str:
    try:
        attested_at = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (AttributeError, TypeError, ValueError) as exc:
        raise ValueError("valid ISO-8601 read-only attestation required") from exc
    if attested_at.tzinfo is None:
        raise ValueError("read-only attestation must include a timezone")
    current = now or datetime.now(timezone.utc)
    age = current.astimezone(timezone.utc) - attested_at.astimezone(timezone.utc)
    if age < -timedelta(minutes=5) or age > timedelta(hours=24):
        raise ValueError("read-only attestation must be current within 24 hours")
    return attested_at.isoformat()


def _valid_isin_checksum(isin: str) -> bool:
    expanded = "".join(str(ord(char) - 55) if char.isalpha() else char for char in isin)
    total = 0
    for index, char in enumerate(reversed(expanded)):
        value = int(char) * (2 if index % 2 else 1)
        total += value // 10 + value % 10
    return total % 10 == 0


def discover_contracts(api: ContractDetailsAPI, request: DiscoveryRequest) -> list[dict[str, Any]]:
    validate_discovery_request(request)
    discovered: dict[tuple[int, str, str, str], dict[str, Any]] = {}
    for security_type in request.security_types:
        query = Contract(
            secType=security_type,
            exchange="SMART" if security_type == "STK" else "",
            secIdType="ISIN",
            secId=request.isin,
        )
        for detail in api.reqContractDetails(query):
            contract = getattr(detail, "contract", None)
            con_id = int(getattr(contract, "conId", 0) or 0)
            if not contract or con_id <= 0:
                continue
            sec_ids = {
                str(getattr(item, "tag", "")): str(getattr(item, "value", ""))
                for item in (getattr(detail, "secIdList", None) or [])
            }
            if sec_ids.get("ISIN") != request.isin:
                continue
            currency = str(getattr(contract, "currency", "") or "")
            long_name = str(getattr(detail, "longName", "") or "")
            if str(getattr(contract, "secType", "") or "") != security_type:
                continue
            if currency not in request.expected_currencies:
                continue
            if not all(token.upper() in long_name.upper() for token in request.name_tokens):
                continue
            row = {
                "con_id": con_id,
                "symbol": str(getattr(contract, "symbol", "") or ""),
                "local_symbol": str(getattr(contract, "localSymbol", "") or ""),
                "security_type": str(getattr(contract, "secType", "") or ""),
                "currency": currency,
                "exchange": str(getattr(contract, "exchange", "") or ""),
                "primary_exchange": str(getattr(contract, "primaryExchange", "") or ""),
                "trading_class": str(getattr(contract, "tradingClass", "") or ""),
                "long_name": long_name,
                "valid_exchanges": str(getattr(detail, "validExchanges", "") or ""),
                "min_tick": float(getattr(detail, "minTick", 0.0) or 0.0),
                "market_rule_ids": str(getattr(detail, "marketRuleIds", "") or ""),
                "isin_verified": sec_ids.get("ISIN") == request.isin,
            }
            key = (con_id, row["currency"], row["exchange"], row["local_symbol"])
            discovered[key] = row
    return [discovered[key] for key in sorted(discovered)]


def write_private_discovery(
    private_root: Path,
    requests: list[DiscoveryRequest],
    results: Mapping[str, list[dict[str, Any]]],
    *, adapter_controls: Mapping[str, Any], attestation: Mapping[str, Any],
    lineage: Mapping[str, Any], output_stem: str = "ibkr-contract-discovery",
) -> dict[str, Any]:
    counts = adapter_controls.get("request_counts")
    if not isinstance(counts, Mapping) or set(counts) != {
        "contract_details", "account_portfolio", "orders_executions", "market_data"
    }:
        raise ValueError("complete adapter request-count audit required")
    if (
        any(int(counts[key]) != 0 for key in (
            "account_portfolio", "orders_executions", "market_data"
        ))
        or not adapter_controls.get("contract_details_only_enforced")
    ):
        raise ValueError("adapter audit does not prove contract-details-only operation")
    expected_ids = {request.instrument_id for request in requests}
    if set(results) != expected_ids:
        raise ValueError("discovery results must exactly match requested candidates")
    expected_contract_requests = sum(len(request.security_types) for request in requests)
    if int(counts["contract_details"]) != expected_contract_requests:
        raise ValueError("contract-detail request count does not match approved registry")
    if not _SAFE_ID.fullmatch(output_stem):
        raise ValueError("private discovery output stem must be a safe lowercase identifier")
    private_root.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(private_root, 0o700)
    raw_path = private_root / f"{output_stem}.json"
    raw_payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "requests": [asdict(item) for item in requests],
        "results": dict(results),
        "lineage": dict(lineage),
        "read_only_attestation": dict(attestation),
    }
    raw_path.write_text(json.dumps(raw_payload, indent=2, sort_keys=True) + "\n")
    os.chmod(raw_path, 0o600)
    summary = {
        "schema_version": "1.0",
        "artifact": "ibkr_contract_discovery_summary",
        "generated_at": raw_payload["generated_at"],
        "candidate_count": len(requests),
        "result_counts": {key: len(value) for key, value in sorted(results.items())},
        "unique_product_contract_candidates": sorted(
            key for key, value in results.items() if len(value) == 1
        ),
        "ambiguous_contract_candidates": sorted(
            key for key, value in results.items() if len(value) > 1
        ),
        "missing_contract_candidates": sorted(
            key for key, value in results.items() if not value
        ),
        "listing_selection_required": sorted(
            key for key, value in results.items()
            if len(value) > 1 or (
                value and any(
                    len([item for item in row["valid_exchanges"].split(",") if item]) != 1
                    or row["exchange"] in {"", "SMART"}
                    for row in value
                )
            )
        ),
        "private_payload_sha256": hashlib.sha256(raw_path.read_bytes()).hexdigest(),
        "lineage": dict(lineage),
        "read_only_attestation_sha256": hashlib.sha256(
            json.dumps(dict(attestation), sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest(),
        "controls": {
            "adapter": dict(adapter_controls),
            "tws_gateway_read_only_attested_at": attestation["attested_at"],
            "account_portfolio_requests_issued": int(counts["account_portfolio"]) > 0,
            "market_data_requested": int(counts["market_data"]) > 0,
            "orders_created": False,
            "database_mutation_performed": False,
            "capital_deployment_authorized": False,
        },
    }
    return summary

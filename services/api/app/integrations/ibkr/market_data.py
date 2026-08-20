"""Read-only IBKR historical market-data acquisition for fund research."""

from __future__ import annotations

import csv
import hashlib
import json
import os
import re
from dataclasses import asdict, dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping, Protocol


ALLOWED_SERIES = {"ADJUSTED_LAST", "BID", "ASK"}
_SAFE_ID = re.compile(r"[a-z0-9][a-z0-9_-]{1,63}")
_EVIDENCE_ROLES = {
    "contract_discovery_private_payload", "contract_discovery_summary",
    "execution_registry", "candidate_approval", "gateway_owner_attestation",
    "personal_data_use_policy", "listing_proposal", "owner_listing_acceptance",
}
_DATA_GOVERNANCE_ROLES = {
    "superseding_owner_data_governance_policy",
    "owner_data_governance_direction",
}
_DISCOVERY_RECOVERY_KEYS = {
    "schema_version", "artifact", "expected_reference", "expected_sha256",
    "replacement_reference", "replacement_sha256", "reacquisition_reference",
    "reacquisition_sha256", "reacquisition_summary_reference",
    "reacquisition_summary_sha256", "reason", "controls",
}


class HistoricalDataAPI(Protocol):
    def qualifyContracts(self, *contracts: Any) -> list[Any]: ...

    def reqHistoricalData(
        self,
        contract: Any,
        endDateTime: str,
        durationStr: str,
        barSizeSetting: str,
        whatToShow: str,
        useRTH: bool,
        formatDate: int,
        keepUpToDate: bool,
    ) -> Iterable[Any]: ...


@dataclass(frozen=True)
class InstrumentRequest:
    instrument_id: str
    sleeve: str
    isin: str
    con_id: int
    symbol: str
    local_symbol: str
    security_type: str
    exchange: str
    primary_exchange: str
    trading_class: str
    currency: str


def _load_discovery_semantic_recovery(
    target: Path, *, expected_reference: str, expected_sha256: str, repo_root: Path,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Recover an overwritten private discovery only through exact semantic replay."""
    manifest_path = target.with_name(f"{target.stem}.semantic-recovery.json")
    if not manifest_path.is_file():
        raise ValueError("market-data evidence hash mismatch")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if set(manifest) != _DISCOVERY_RECOVERY_KEYS or any((
        manifest.get("schema_version") != "1.0",
        manifest.get("artifact") != "ibkr_contract_discovery_semantic_recovery",
        manifest.get("expected_reference") != expected_reference,
        manifest.get("expected_sha256") != expected_sha256,
    )):
        raise ValueError("contract-discovery recovery manifest mismatch")

    loaded: dict[str, Any] = {}
    for prefix in ("replacement", "reacquisition", "reacquisition_summary"):
        reference = str(manifest.get(f"{prefix}_reference") or "")
        path = (repo_root / reference).resolve()
        if not path.is_relative_to(repo_root.resolve()) or not path.is_file():
            raise ValueError("contract-discovery recovery path invalid")
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if digest != manifest.get(f"{prefix}_sha256"):
            raise ValueError("contract-discovery recovery hash mismatch")
        loaded[prefix] = json.loads(path.read_text(encoding="utf-8"))

    controls = manifest.get("controls") or {}
    if controls != {
        "semantic_equivalence_only": True,
        "account_requests_permitted": False,
        "market_data_requests_permitted": False,
        "orders_authorized": False,
        "trades_authorized": False,
    }:
        raise ValueError("contract-discovery recovery authority mismatch")
    return loaded["replacement"], {
        "manifest": manifest,
        "reacquisition": loaded["reacquisition"],
        "reacquisition_summary": loaded["reacquisition_summary"],
    }


def load_market_data_registry(
    path: Path,
    *,
    owner_profile_id: str,
    repo_root: Path,
    require_accepted: bool = True,
) -> tuple[dict[str, Any], dict[str, Any]]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if payload.get("schema_version") != "1.0":
        raise ValueError("unsupported market-data registry schema")
    if payload.get("owner_profile_id") != owner_profile_id:
        raise ValueError("instrument registry owner mismatch")
    if require_accepted and payload.get("status") != "owner_accepted_research_listings":
        raise ValueError("research listing registry requires owner acceptance")
    evidence = payload.get("evidence") or []
    roles = [item.get("role") for item in evidence]
    role_set = set(roles)
    has_governance_overlay = _DATA_GOVERNANCE_ROLES.issubset(role_set)
    if (
        len(roles) != len(role_set)
        or not _EVIDENCE_ROLES.issubset(role_set)
        or role_set - _EVIDENCE_ROLES not in (set(), _DATA_GOVERNANCE_ROLES)
    ):
        raise ValueError("complete market-data evidence roles required")
    evidence_payloads: dict[str, dict[str, Any]] = {}
    discovery_recovery: dict[str, Any] | None = None
    lineage = []
    for item in evidence:
        target = (repo_root / str(item.get("reference") or "")).resolve()
        if not target.is_relative_to(repo_root.resolve()) or not target.is_file():
            raise ValueError("market-data evidence path invalid")
        digest = hashlib.sha256(target.read_bytes()).hexdigest()
        lineage_digest = digest
        if digest != item.get("sha256"):
            if item.get("role") != "contract_discovery_private_payload":
                raise ValueError("market-data evidence hash mismatch")
            recovered, discovery_recovery = _load_discovery_semantic_recovery(
                target,
                expected_reference=str(item["reference"]),
                expected_sha256=str(item["sha256"]),
                repo_root=repo_root,
            )
            evidence_payloads[str(item["role"])] = recovered
            lineage_digest = str(item["sha256"])
        else:
            evidence_payloads[str(item["role"])] = json.loads(
                target.read_text(encoding="utf-8")
            )
        lineage.append({
            "role": str(item["role"]), "reference": str(item["reference"]),
            "sha256": lineage_digest,
        })
    raw = evidence_payloads["contract_discovery_private_payload"]
    summary = evidence_payloads["contract_discovery_summary"]
    execution_registry = evidence_payloads["execution_registry"]
    candidate_approval = evidence_payloads["candidate_approval"]
    raw_digest = next(
        item["sha256"] for item in lineage
        if item["role"] == "contract_discovery_private_payload"
    )
    if summary.get("private_payload_sha256") != raw_digest:
        raise ValueError("contract-discovery summary does not bind private payload")
    if discovery_recovery is not None:
        reacquired = discovery_recovery["reacquisition"]
        reacquired_summary = discovery_recovery["reacquisition_summary"]
        if any((
            reacquired_summary.get("private_payload_sha256")
            != discovery_recovery["manifest"]["reacquisition_sha256"],
            reacquired_summary.get("result_counts") != summary.get("result_counts"),
            reacquired_summary.get("lineage") != summary.get("lineage"),
        )):
            raise ValueError("contract-discovery recovery evidence differs")
        expected_replacement = json.loads(json.dumps(reacquired))
        expected_replacement["generated_at"] = summary.get("generated_at")
        expected_replacement.setdefault("read_only_attestation", {})["attested_at"] = (
            (evidence_payloads["gateway_owner_attestation"]).get("attested_at")
        )
        if raw != expected_replacement:
            raise ValueError("contract-discovery recovery transform differs")
    execution_digest = next(
        item["sha256"] for item in lineage if item["role"] == "execution_registry"
    )
    approval_lineage = next(
        item for item in lineage if item["role"] == "candidate_approval"
    )
    approval_digest = approval_lineage["sha256"]
    raw_lineage = raw.get("lineage") or {}
    if summary.get("lineage") != raw_lineage:
        raise ValueError("contract-discovery summary lineage mismatch")
    if raw_lineage.get("registry_sha256") != execution_digest:
        raise ValueError("private discovery does not bind execution registry")
    if raw_lineage.get("registry_evidence") != execution_registry.get("evidence"):
        raise ValueError("private discovery registry evidence mismatch")
    approval_links = [
        item for item in execution_registry.get("evidence") or []
        if item.get("reference") == approval_lineage["reference"]
    ]
    if len(approval_links) != 1 or approval_links[0].get("sha256") != approval_digest:
        raise ValueError("execution registry does not bind candidate approval")
    approval_controls = candidate_approval.get("controls") or {}
    if (
        execution_registry.get("owner_profile_id") != owner_profile_id
        or candidate_approval.get("owner_profile_id") != owner_profile_id
        or candidate_approval.get("approval_scope") != "read_only_contract_discovery_only"
        or any(approval_controls.get(key) is not False for key in (
            "market_data_authorized", "candidate_admission_granted",
            "capital_deployment_authorized", "trade_execution_authorized",
        ))
    ):
        raise ValueError("candidate approval governance scope invalid")
    execution_candidates = execution_registry.get("candidates") or []
    if (
        execution_candidates != (candidate_approval.get("approved_candidates") or [])
        or execution_candidates != (raw.get("requests") or [])
    ):
        raise ValueError("approved discovery candidates are not semantically identical")
    policy = evidence_payloads["personal_data_use_policy"]
    if has_governance_overlay:
        governance_policy = evidence_payloads["superseding_owner_data_governance_policy"]
        governance_direction = evidence_payloads["owner_data_governance_direction"]
        direction_lineage = next(
            item for item in lineage if item["role"] == "owner_data_governance_direction"
        )
        if any((
            governance_policy.get("owner_profile_id") != owner_profile_id,
            governance_direction.get("owner_profile_id") != owner_profile_id,
            governance_direction.get("status") != "accepted_and_implemented",
            (governance_policy.get("bindings") or {}).get("owner_direction_reference")
            != direction_lineage["reference"],
            (governance_policy.get("bindings") or {}).get("owner_direction_sha256")
            != direction_lineage["sha256"],
            (governance_policy.get("mandate_scope") or {}).get(
                "owner_is_data_subject_and_system_owner"
            ) is not True,
            (governance_policy.get("mandate_scope") or {}).get("commercial_distribution")
            is not False,
            (governance_direction.get("authority") or {}).get("allocation") is not False,
            (governance_direction.get("authority") or {}).get("deployment") is not False,
            (governance_direction.get("authority") or {}).get("orders") is not False,
            (governance_direction.get("authority") or {}).get("trades") is not False,
        )):
            raise ValueError("owner data-governance evidence invalid")
    attestation = evidence_payloads["gateway_owner_attestation"]
    proposal = evidence_payloads["listing_proposal"]
    acceptance = evidence_payloads["owner_listing_acceptance"]
    if any(document.get("owner_profile_id") != owner_profile_id for document in (policy, attestation)):
        raise ValueError("owner-bound market-data evidence required")
    if (
        attestation.get("read_only_enabled") is not True
        or attestation.get("host") != "127.0.0.1"
        or attestation.get("platform") not in {"TWS", "IB_GATEWAY"}
        or not attestation.get("approved_client_ids")
        or any((attestation.get("controls") or {}).get(key) is not False for key in (
            "orders_authorized", "trades_authorized",
            "capital_deployment_authorized", "broad_account_sync_authorized",
        ))
    ):
        raise ValueError("gateway read-only owner attestation invalid")
    if policy.get("permitted_use") != "private noncommercial research for this owner mandate":
        raise ValueError("personal market-data policy invalid")
    proposal_lineage = next(item for item in lineage if item["role"] == "listing_proposal")
    if any((
        proposal.get("owner_profile_id") != owner_profile_id,
        proposal.get("status") != "proposed_research_listings_pending_review_and_owner_acceptance",
        acceptance.get("owner_profile_id") != owner_profile_id,
        acceptance.get("accepted_proposal_reference") != proposal_lineage["reference"],
        acceptance.get("accepted_proposal_sha256") != proposal_lineage["sha256"],
        acceptance.get("owner_response") != "accepted",
        any((acceptance.get("controls") or {}).get(key) is not False for key in (
            "candidate_admission_granted", "allocation_approved",
            "capital_deployment_authorized", "orders_authorized", "trades_authorized",
        )),
    )):
        raise ValueError("owner listing acceptance invalid")
    proposal_roles = {item.get("role") for item in proposal.get("evidence") or []}
    base_evidence = [
        item for item in evidence
        if item.get("role") not in {
            "listing_proposal", "owner_listing_acceptance", *_DATA_GOVERNANCE_ROLES,
        }
    ]
    if (
        proposal_roles != _EVIDENCE_ROLES - {"listing_proposal", "owner_listing_acceptance"}
        or proposal.get("evidence") != base_evidence
        or any(proposal.get(key) != payload.get(key) for key in (
            "selection_policy", "instruments", "non_listed_research_candidates", "controls"
        ))
    ):
        raise ValueError("accepted listing registry differs from owner-approved proposal")
    review_target = (
        repo_root / str(acceptance.get("independent_review_reference") or "")
    ).resolve()
    if (
        not review_target.is_relative_to(repo_root.resolve())
        or not review_target.is_file()
        or hashlib.sha256(review_target.read_bytes()).hexdigest()
        != acceptance.get("independent_review_sha256")
    ):
        raise ValueError("owner acceptance independent review binding invalid")
    review = json.loads(review_target.read_text(encoding="utf-8"))
    reviewed_proposals = [
        item for item in review.get("reviewed_artifacts") or []
        if item.get("reference") == proposal_lineage["reference"]
    ]
    if (
        review.get("final_disposition") != "clean_no_remaining_actionable_findings"
        or len(reviewed_proposals) != 1
        or reviewed_proposals[0].get("sha256") != proposal_lineage["sha256"]
    ):
        raise ValueError("owner acceptance review scope invalid")
    raw_attestation = raw.get("read_only_attestation") or {}
    attestation_lineage = next(
        item for item in lineage if item["role"] == "gateway_owner_attestation"
    )
    if any((
        raw_attestation.get("evidence_reference") != attestation_lineage["reference"],
        raw_attestation.get("evidence_sha256") != attestation_lineage["sha256"],
        raw_attestation.get("platform") != attestation.get("platform"),
        raw_attestation.get("mode") != attestation.get("mode"),
        raw_attestation.get("host") != attestation.get("host"),
        raw_attestation.get("port") != attestation.get("port"),
        raw_attestation.get("attested_at") != attestation.get("attested_at"),
        raw_attestation.get("read_only_enabled") is not True,
        raw_attestation.get("client_id") not in attestation.get("approved_client_ids", []),
    )):
        raise ValueError("contract-discovery attestation is not owner-evidence-bound")
    adapter = ((summary.get("controls") or {}).get("adapter") or {})
    counts = adapter.get("request_counts") or {}
    expected_contract_requests = sum(
        len(item.get("security_types") or []) for item in raw.get("requests") or []
    )
    if any((
        counts.get("contract_details") != expected_contract_requests,
        counts.get("account_portfolio") != 0,
        counts.get("orders_executions") != 0,
        counts.get("market_data") != 0,
        adapter.get("contract_details_only_enforced") is not True,
        (summary.get("controls") or {}).get("orders_created") is not False,
        (summary.get("controls") or {}).get("account_portfolio_requests_issued") is not False,
        (summary.get("controls") or {}).get("market_data_requested") is not False,
    )):
        raise ValueError("contract-discovery safety controls invalid")
    requests = {item["instrument_id"]: item for item in raw.get("requests") or []}
    results = raw.get("results") or {}
    instruments = payload.get("instruments") or []
    if not instruments or len({item.get("instrument_id") for item in instruments}) != len(instruments):
        raise ValueError("unique selected market-data instruments required")
    identity_fields = (
        "con_id", "symbol", "local_symbol", "security_type", "exchange",
        "primary_exchange", "trading_class", "currency"
    )
    for item in instruments:
        instrument_id = item.get("instrument_id")
        request = requests.get(instrument_id)
        if not request or request.get("isin") != item.get("isin"):
            raise ValueError("selected listing is not bound to discovery request")
        matches = [
            row for row in results.get(instrument_id, [])
            if row.get("isin_verified") is True
            and all(row.get(field) == item.get(field) for field in identity_fields)
        ]
        if len(matches) != 1:
            raise ValueError("selected listing is not an exact discovered contract")
    return payload, {
        "registry_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "evidence": lineage,
        "data_use_policy_version": policy.get("policy_version"),
        "gateway_attestation": {
            key: attestation.get(key) for key in (
                "platform", "mode", "host", "port", "approved_client_ids",
                "read_only_enabled", "attested_at",
            )
        },
    }


def validate_runtime_gateway_attestation(
    runtime: Mapping[str, Any],
    registry_lineage: Mapping[str, Any],
    *,
    client_id: int,
) -> None:
    gateway_evidence = next(
        item for item in registry_lineage["evidence"]
        if item["role"] == "gateway_owner_attestation"
    )
    owner = registry_lineage["gateway_attestation"]
    try:
        runtime_attested = datetime.fromisoformat(str(runtime.get("attested_at")))
        owner_attested = datetime.fromisoformat(str(owner.get("attested_at")))
        if (
            runtime_attested.tzinfo is None
            or owner_attested.tzinfo is None
            or runtime_attested.astimezone(timezone.utc)
            < owner_attested.astimezone(timezone.utc)
        ):
            raise ValueError
    except (TypeError, ValueError):
        raise ValueError("runtime Gateway confirmation predates owner attestation") from None
    if any((
        runtime.get("evidence_reference") != gateway_evidence["reference"],
        runtime.get("evidence_sha256") != gateway_evidence["sha256"],
        runtime.get("platform") != owner.get("platform"),
        runtime.get("mode") != owner.get("mode"),
        runtime.get("host") != owner.get("host"),
        runtime.get("port") != owner.get("port"),
        client_id not in owner.get("approved_client_ids", []),
        owner.get("read_only_enabled") is not True,
    )):
        raise ValueError("runtime settings do not match owner Gateway attestation")


def validate_request(request: InstrumentRequest) -> None:
    if not _SAFE_ID.fullmatch(request.instrument_id):
        raise ValueError("instrument_id must be a safe lowercase identifier")
    if not _SAFE_ID.fullmatch(request.sleeve):
        raise ValueError("sleeve must be a safe lowercase identifier")
    if not re.fullmatch(r"[A-Z]{2}[A-Z0-9]{9}[0-9]", request.isin):
        raise ValueError("valid ISIN required")
    if int(request.con_id) <= 0:
        raise ValueError("positive IBKR contract ID required")
    if request.security_type not in {"STK", "FUND"}:
        raise ValueError("only listed funds, ETFs, and ETCs are supported")
    for value in (
        request.symbol,
        request.local_symbol,
        request.exchange,
        request.primary_exchange,
        request.trading_class,
        request.currency,
    ):
        if not str(value or "").strip():
            raise ValueError("complete IBKR contract identity required")


def qualify_exact_contract(
    ib: HistoricalDataAPI,
    contract: Any,
    *,
    request: InstrumentRequest,
) -> Any:
    qualified = list(ib.qualifyContracts(contract))
    if len(qualified) != 1:
        raise ValueError("IBKR contract must qualify uniquely")
    qualified_contract = qualified[0]
    _validate_qualified_identity(qualified_contract, request)
    return qualified_contract


def _validate_qualified_identity(
    qualified_contract: Any, request: InstrumentRequest
) -> None:
    expected_identity = {
        "conId": request.con_id, "symbol": request.symbol,
        "localSymbol": request.local_symbol,
        "secType": request.security_type, "exchange": request.exchange,
        "primaryExchange": request.primary_exchange,
        "tradingClass": request.trading_class, "currency": request.currency,
        "verifiedIsin": request.isin,
    }
    if any(getattr(qualified_contract, key, None) != value for key, value in expected_identity.items()):
        raise ValueError("qualified IBKR contract does not match approved exact listing")


def fetch_history(
    ib: HistoricalDataAPI,
    contract: Any,
    *,
    request: InstrumentRequest,
    series: str,
    duration: str = "10 Y",
    qualified_contract: Any | None = None,
) -> list[dict[str, Any]]:
    if series not in ALLOWED_SERIES:
        raise ValueError(f"unsupported read-only market-data series: {series}")
    if not re.fullmatch(r"(?:[1-9]|1[0-5]) Y", duration):
        raise ValueError("duration must be between 1 Y and 15 Y")
    qualified_contract = qualified_contract or qualify_exact_contract(
        ib, contract, request=request
    )
    _validate_qualified_identity(qualified_contract, request)
    bars = ib.reqHistoricalData(
        qualified_contract,
        endDateTime="",
        durationStr=duration,
        barSizeSetting="1 day",
        whatToShow=series,
        useRTH=True,
        formatDate=2,
        keepUpToDate=False,
    )
    rows = []
    for bar in bars:
        bar_date = getattr(bar, "date", None)
        if isinstance(bar_date, (date, datetime)):
            bar_date = bar_date.isoformat()
        row = {
            "date": str(bar_date or ""),
            "open": float(getattr(bar, "open")),
            "high": float(getattr(bar, "high")),
            "low": float(getattr(bar, "low")),
            "close": float(getattr(bar, "close")),
            "volume": float(getattr(bar, "volume", 0.0) or 0.0),
        }
        if not row["date"]:
            raise ValueError("IBKR historical bar date required")
        rows.append(row)
    if not rows:
        raise ValueError("IBKR returned no historical bars")
    if len({row["date"] for row in rows}) != len(rows):
        raise ValueError("duplicate IBKR historical bar dates")
    return sorted(rows, key=lambda row: row["date"])


def write_private_history(
    private_root: Path,
    request: InstrumentRequest,
    series_rows: dict[str, list[dict[str, Any]]],
    *,
    adapter_controls: Mapping[str, Any],
    attestation: Mapping[str, Any],
    lineage: Mapping[str, Any],
    acquisition: Mapping[str, Any],
    implementation_lineage: Mapping[str, Any],
    output_stem: str | None = None,
) -> dict[str, Any]:
    validate_request(request)
    expected_implementation_keys = {
        "restricted_adapter_version", "restricted_adapter_sha256",
        "market_data_policy_sha256", "fetch_script_sha256",
    }
    if (
        set(implementation_lineage) != expected_implementation_keys
        or not str(implementation_lineage.get("restricted_adapter_version") or "").strip()
        or any(
            not re.fullmatch(r"[0-9a-f]{64}", str(implementation_lineage.get(key) or ""))
            for key in expected_implementation_keys - {"restricted_adapter_version"}
        )
    ):
        raise ValueError("complete implementation lineage required")
    counts = adapter_controls.get("request_counts")
    if not isinstance(counts, Mapping) or any(
        int(counts.get(key, -1)) != 0 for key in (
            "streaming_market_data", "account_portfolio", "orders_executions"
        )
    ) or not adapter_controls.get("restricted_request_surface_observed"):
        raise ValueError("adapter audit does not establish restricted historical-data operation")
    if int(counts.get("historical_data", -1)) != len(series_rows):
        raise ValueError("historical-data request count does not match output series")
    if int(counts.get("contract_details", -1)) != 1:
        raise ValueError("exactly one contract-qualification request required")
    output_stem = output_stem or request.instrument_id
    if not _SAFE_ID.fullmatch(output_stem):
        raise ValueError("private history output stem must be a safe lowercase identifier")
    private_root.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(private_root, 0o700)
    outputs: dict[str, Any] = {}
    for series, rows in sorted(series_rows.items()):
        if series not in ALLOWED_SERIES or not rows:
            raise ValueError("only non-empty approved series may be written")
        target = private_root / f"{output_stem}-{series.lower()}.csv"
        with target.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(
                handle, fieldnames=("date", "open", "high", "low", "close", "volume")
            )
            writer.writeheader()
            writer.writerows(rows)
        os.chmod(target, 0o600)
        data = target.read_bytes()
        outputs[series] = {
            "path": target.name,
            "sha256": hashlib.sha256(data).hexdigest(),
            "row_count": len(rows),
            "first_date": rows[0]["date"],
            "last_date": rows[-1]["date"],
        }
    manifest = {
        "schema_version": "1.0",
        "artifact": "ibkr_personal_market_data_lineage",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "instrument": asdict(request),
        "series": outputs,
        "lineage": dict(lineage),
        "implementation_lineage": dict(implementation_lineage),
        "acquisition": dict(acquisition),
        "read_only_attestation_sha256": hashlib.sha256(
            json.dumps(dict(attestation), sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest(),
        "controls": {
            "adapter": dict(adapter_controls),
            "tws_gateway_read_only_attested_at": attestation["attested_at"],
            "gateway_read_only_is_hard_order_control": True,
            "personal_noncommercial_use_only": True,
            "database_mutation_performed": False,
            "orders_created": False,
            "trades_authorized": False,
            "capital_deployment_authorized": False,
        },
    }
    manifest_path = private_root / f"{output_stem}-lineage.json"
    manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    os.chmod(manifest_path, 0o600)
    return manifest

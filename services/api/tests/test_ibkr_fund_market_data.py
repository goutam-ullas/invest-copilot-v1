from __future__ import annotations

import hashlib
import json
from copy import deepcopy
from dataclasses import asdict
from datetime import date
from types import SimpleNamespace

import pytest

from app.integrations.ibkr.market_data import (
    InstrumentRequest,
    fetch_history,
    load_market_data_registry,
    validate_runtime_gateway_attestation,
    write_private_history,
)
from app.integrations.ibkr.restricted_market_data import RestrictedHistoricalDataClient


class FakeIB:
    def __init__(self):
        self.requests = []

    def qualifyContracts(self, contract):
        request = _request()
        contract.conId = request.con_id
        contract.symbol = request.symbol
        contract.localSymbol = request.local_symbol
        contract.secType = request.security_type
        contract.exchange = request.exchange
        contract.primaryExchange = request.primary_exchange
        contract.tradingClass = request.trading_class
        contract.currency = request.currency
        contract.verifiedIsin = request.isin
        return [contract]

    def reqHistoricalData(self, contract, **kwargs):
        self.requests.append(kwargs)
        return [
            SimpleNamespace(
                date=date(2026, 8, 3), open=100, high=102, low=99, close=101, volume=10
            )
        ]


def _request():
    return InstrumentRequest(
        instrument_id="global-equity-primary",
        sleeve="global_equity",
        isin="IE00B3YLTY66",
        con_id=123,
        symbol="SPYI",
        local_symbol="SPYI",
        security_type="STK",
        exchange="SMART",
        primary_exchange="IBIS2",
        trading_class="ETF",
        currency="EUR",
    )


def test_fetcher_exposes_only_approved_history_types():
    ib = FakeIB()
    contract = SimpleNamespace(conId=0)

    rows = fetch_history(ib, contract, request=_request(), series="ADJUSTED_LAST")

    assert rows[0]["close"] == 101.0
    assert ib.requests[0]["whatToShow"] == "ADJUSTED_LAST"
    assert ib.requests[0]["keepUpToDate"] is False
    with pytest.raises(ValueError, match="unsupported"):
        fetch_history(ib, contract, request=_request(), series="TRADES")


def test_fetcher_rejects_qualified_contract_identity_mismatch():
    class WrongContractIB(FakeIB):
        def qualifyContracts(self, contract):
            qualified = super().qualifyContracts(contract)
            qualified[0].conId = 999
            return qualified

    with pytest.raises(ValueError, match="approved exact listing"):
        fetch_history(
            WrongContractIB(), SimpleNamespace(conId=0),
            request=_request(), series="ADJUSTED_LAST",
        )
    supplied = SimpleNamespace(
        conId=999, symbol="SPYI", localSymbol="SPYI", secType="STK",
        exchange="SMART", primaryExchange="IBIS2", tradingClass="ETF",
        currency="EUR", verifiedIsin="IE00B3YLTY66",
    )
    with pytest.raises(ValueError, match="approved exact listing"):
        fetch_history(
            FakeIB(), SimpleNamespace(conId=0), request=_request(),
            series="ADJUSTED_LAST", qualified_contract=supplied,
        )


def test_private_writer_hashes_files_and_applies_restrictive_modes(tmp_path):
    rows = [{"date": "2026-08-03", "open": 100, "high": 102, "low": 99, "close": 101, "volume": 10}]

    manifest = write_private_history(
        tmp_path / "market-data", _request(), {"ADJUSTED_LAST": rows},
        adapter_controls={
            "request_counts": {
                "contract_details": 1, "historical_data": 1,
                "streaming_market_data": 0, "account_portfolio": 0,
                "orders_executions": 0,
            },
            "restricted_request_surface_observed": True,
        },
        attestation={"attested_at": "2026-08-05T15:34:56+02:00"},
        lineage={"registry_sha256": "abc"},
        acquisition={"duration": "10 Y", "series": ["ADJUSTED_LAST"]},
        implementation_lineage={
            "restricted_adapter_version": "1.0",
            "restricted_adapter_sha256": "a" * 64,
            "market_data_policy_sha256": "b" * 64,
            "fetch_script_sha256": "c" * 64,
        },
    )

    output = tmp_path / "market-data" / "global-equity-primary-adjusted_last.csv"
    lineage = tmp_path / "market-data" / "global-equity-primary-lineage.json"
    assert output.stat().st_mode & 0o777 == 0o600
    assert lineage.stat().st_mode & 0o777 == 0o600
    assert manifest["series"]["ADJUSTED_LAST"]["row_count"] == 1
    assert manifest["controls"]["orders_created"] is False


def test_private_writer_supports_versioned_history_output_names(tmp_path):
    rows = [{"date": "2026-08-03", "open": 100, "high": 102, "low": 99, "close": 101, "volume": 10}]

    manifest = write_private_history(
        tmp_path / "market-data", _request(), {"ADJUSTED_LAST": rows},
        adapter_controls={
            "request_counts": {
                "contract_details": 1, "historical_data": 1,
                "streaming_market_data": 0, "account_portfolio": 0,
                "orders_executions": 0,
            },
            "restricted_request_surface_observed": True,
        },
        attestation={"attested_at": "2026-08-05T15:34:56+02:00"},
        lineage={"registry_sha256": "abc"},
        acquisition={"duration": "10 Y", "series": ["ADJUSTED_LAST"]},
        implementation_lineage={
            "restricted_adapter_version": "1.0",
            "restricted_adapter_sha256": "a" * 64,
            "market_data_policy_sha256": "b" * 64,
            "fetch_script_sha256": "c" * 64,
        },
        output_stem="v22-spyi-benchmark-refresh",
    )

    output = tmp_path / "market-data" / "v22-spyi-benchmark-refresh-adjusted_last.csv"
    lineage = tmp_path / "market-data" / "v22-spyi-benchmark-refresh-lineage.json"
    assert output.is_file()
    assert lineage.is_file()
    assert not (tmp_path / "market-data" / "global-equity-primary-lineage.json").exists()
    assert manifest["series"]["ADJUSTED_LAST"]["path"] == output.name


def test_private_writer_rejects_unsafe_history_output_names(tmp_path):
    rows = [{"date": "2026-08-03", "open": 100, "high": 102, "low": 99, "close": 101, "volume": 10}]
    with pytest.raises(ValueError, match="safe lowercase"):
        write_private_history(
            tmp_path / "market-data", _request(), {"ADJUSTED_LAST": rows},
            adapter_controls={
                "request_counts": {
                    "contract_details": 1, "historical_data": 1,
                    "streaming_market_data": 0, "account_portfolio": 0,
                    "orders_executions": 0,
                },
                "restricted_request_surface_observed": True,
            },
            attestation={"attested_at": "2026-08-05T15:34:56+02:00"},
            lineage={"registry_sha256": "abc"},
            acquisition={"duration": "10 Y", "series": ["ADJUSTED_LAST"]},
            implementation_lineage={
                "restricted_adapter_version": "1.0",
                "restricted_adapter_sha256": "a" * 64,
                "market_data_policy_sha256": "b" * 64,
                "fetch_script_sha256": "c" * 64,
            },
            output_stem="../bad",
        )


class _HistoricalOnlyClient:
    last_instance = None

    def __init__(self, wrapper):
        type(self).last_instance = self
        self.wrapper = wrapper
        self.disconnected = False
        self.next_id = 10

    def connect(self, _host, _port, *, clientId, timeout):
        assert clientId == 72
        assert timeout == 2.0
        self.wrapper.managedAccounts("DISCARDED")

    def getReqId(self):
        self.next_id += 1
        return self.next_id

    def reqContractDetails(self, req_id, contract):
        contract.conId = 123
        self.wrapper.contractDetails(req_id, SimpleNamespace(
            contract=contract,
            secIdList=[SimpleNamespace(tag="ISIN", value="IE00B3YLTY66")],
        ))
        self.wrapper.contractDetailsEnd(req_id)

    def reqHistoricalData(self, req_id, _contract, *_args):
        self.wrapper.historicalData(
            req_id,
            SimpleNamespace(
                date=date(2026, 8, 3), open=100, high=102,
                low=99, close=101, volume=10,
            ),
        )
        self.wrapper.historicalDataEnd(req_id, "", "")

    def disconnect(self):
        self.disconnected = True


def test_restricted_historical_adapter_exposes_only_bounded_requests():
    client = RestrictedHistoricalDataClient(
        "127.0.0.1", 4001, 72, timeout=2.0,
        client_factory=_HistoricalOnlyClient,
    )
    contract = SimpleNamespace(conId=0)
    assert client.qualifyContracts(contract)[0].conId == 123
    bars = client.reqHistoricalData(
        contract, "", "1 Y", "1 day", "ADJUSTED_LAST", True, 2, False
    )
    assert bars[0].close == 101
    controls = client.audit_controls()
    assert controls["request_counts"] == {
        "contract_details": 1,
        "historical_data": 1,
        "streaming_market_data": 0,
        "account_portfolio": 0,
        "orders_executions": 0,
    }
    assert controls["restricted_request_surface_observed"] is True
    assert controls["transport_level_order_proof_claimed"] is False
    assert controls["handshake_managed_account_callbacks_discarded"] == 1
    with pytest.raises(ValueError, match="allowlist"):
        client.reqHistoricalData(
            contract, "", "1 Y", "1 day", "ADJUSTED_LAST", True, 2, True
        )
    client.disconnect()
    assert _HistoricalOnlyClient.last_instance.disconnected is True


def test_private_writer_rejects_unsafe_adapter_audit(tmp_path):
    rows = [{"date": "2026-08-03", "open": 100, "high": 102, "low": 99, "close": 101, "volume": 10}]
    with pytest.raises(ValueError, match="restricted historical-data"):
        write_private_history(
            tmp_path, _request(), {"ADJUSTED_LAST": rows},
            adapter_controls={
                "request_counts": {
                    "historical_data": 1, "streaming_market_data": 0,
                    "account_portfolio": 1, "orders_executions": 0,
                },
                "restricted_request_surface_observed": False,
            },
            attestation={"attested_at": "2026-08-05T15:34:56+02:00"},
            lineage={"registry_sha256": "abc"},
            acquisition={"duration": "10 Y", "series": ["ADJUSTED_LAST"]},
            implementation_lineage={
                "restricted_adapter_version": "1.0",
                "restricted_adapter_sha256": "a" * 64,
                "market_data_policy_sha256": "b" * 64,
                "fetch_script_sha256": "c" * 64,
            },
        )


def test_market_data_registry_verifies_hashes_and_discovered_listing(tmp_path):
    request = asdict(_request())
    candidate = {
        "instrument_id": request["instrument_id"], "sleeve": request["sleeve"],
        "isin": request["isin"], "security_types": ["STK"],
        "expected_currencies": ["EUR"], "name_tokens": ["SP"],
    }
    approval = {
        "owner_profile_id": "owner",
        "approval_scope": "read_only_contract_discovery_only",
        "approved_candidates": [candidate],
        "controls": {
            "market_data_authorized": False, "candidate_admission_granted": False,
            "capital_deployment_authorized": False, "trade_execution_authorized": False,
        },
    }
    approval_reference = "docs/fund/owner-specific-candidate-approval-v2.json"
    approval_path = tmp_path / approval_reference
    approval_path.parent.mkdir(parents=True)
    approval_path.write_text(json.dumps(approval))
    approval_digest = hashlib.sha256(approval_path.read_bytes()).hexdigest()
    execution = {
        "owner_profile_id": "owner",
        "evidence": [{
            "reference": approval_reference,
            "sha256": approval_digest,
        }],
        "candidates": [candidate],
    }
    execution_path = tmp_path / "execution_registry.json"
    execution_path.write_text(json.dumps(execution))
    execution_digest = hashlib.sha256(execution_path.read_bytes()).hexdigest()
    gateway_attestation = {
        "owner_profile_id": "owner", "read_only_enabled": True,
        "host": "127.0.0.1", "port": 4001,
        "platform": "IB_GATEWAY", "mode": "live",
        "approved_client_ids": [71, 72],
        "attested_at": "2026-08-05T15:34:56+02:00",
        "controls": {
            "orders_authorized": False, "trades_authorized": False,
            "capital_deployment_authorized": False,
            "broad_account_sync_authorized": False,
        },
    }
    attestation_path = tmp_path / "gateway_attestation.json"
    attestation_path.write_text(json.dumps(gateway_attestation))
    attestation_digest = hashlib.sha256(attestation_path.read_bytes()).hexdigest()
    raw = {
        "requests": [candidate],
        "lineage": {
            "registry_sha256": execution_digest,
            "registry_evidence": execution["evidence"],
        },
        "read_only_attestation": {
            "owner_profile_id": "owner", "host": "127.0.0.1", "port": 4001,
            "client_id": 71, "platform": "IB_GATEWAY", "mode": "live",
            "read_only_enabled": True, "attested_at": "2026-08-05T15:34:56+02:00",
            "evidence_reference": attestation_path.name,
            "evidence_sha256": attestation_digest,
        },
        "results": {request["instrument_id"]: [{
            **{key: request[key] for key in (
                "con_id", "symbol", "local_symbol", "security_type", "exchange",
                "primary_exchange", "trading_class", "currency",
            )},
            "isin_verified": True,
        }]},
    }
    raw_path = tmp_path / "raw.json"
    raw_path.write_text(json.dumps(raw))
    raw_digest = hashlib.sha256(raw_path.read_bytes()).hexdigest()
    evidence_payloads = {
        "contract_discovery_summary": {
            "private_payload_sha256": raw_digest,
            "lineage": raw["lineage"],
            "controls": {
                "adapter": {
                    "request_counts": {
                        "contract_details": 1, "account_portfolio": 0,
                        "orders_executions": 0, "market_data": 0,
                    },
                    "contract_details_only_enforced": True,
                },
                "orders_created": False,
                "account_portfolio_requests_issued": False,
                "market_data_requested": False,
            },
        },
        "personal_data_use_policy": {
            "owner_profile_id": "owner",
            "policy_version": "1",
            "permitted_use": "private noncommercial research for this owner mandate",
        },
    }
    evidence = [{
        "role": "contract_discovery_private_payload",
        "reference": raw_path.name,
        "sha256": raw_digest,
    }, {
        "role": "execution_registry", "reference": execution_path.name,
        "sha256": execution_digest,
        }, {
            "role": "candidate_approval",
            "reference": approval_reference,
        "sha256": approval_digest,
    }, {
        "role": "gateway_owner_attestation", "reference": attestation_path.name,
        "sha256": attestation_digest,
    }]
    for role, body in evidence_payloads.items():
        target = tmp_path / f"{role}.json"
        target.write_text(json.dumps(body))
        evidence.append({
            "role": role, "reference": target.name,
            "sha256": hashlib.sha256(target.read_bytes()).hexdigest(),
        })
    proposal = {
        "schema_version": "1.0", "owner_profile_id": "owner",
        "status": "proposed_research_listings_pending_review_and_owner_acceptance",
        "evidence": deepcopy(evidence), "instruments": [request],
    }
    proposal_path = tmp_path / "owner-listing-proposal.json"
    proposal_path.write_text(json.dumps(proposal))
    proposal_digest = hashlib.sha256(proposal_path.read_bytes()).hexdigest()
    review = {
        "final_disposition": "clean_no_remaining_actionable_findings",
        "reviewed_artifacts": [{
            "reference": proposal_path.name, "sha256": proposal_digest,
        }],
    }
    review_path = tmp_path / "independent-review.json"
    review_path.write_text(json.dumps(review))
    review_digest = hashlib.sha256(review_path.read_bytes()).hexdigest()
    acceptance = {
        "owner_profile_id": "owner",
        "accepted_proposal_reference": proposal_path.name,
        "accepted_proposal_sha256": proposal_digest,
        "independent_review_reference": review_path.name,
        "independent_review_sha256": review_digest,
        "owner_response": "accepted",
        "controls": {
            "candidate_admission_granted": False, "allocation_approved": False,
            "capital_deployment_authorized": False,
            "orders_authorized": False, "trades_authorized": False,
        },
    }
    acceptance_path = tmp_path / "owner-listing-acceptance.json"
    acceptance_path.write_text(json.dumps(acceptance))
    acceptance_digest = hashlib.sha256(acceptance_path.read_bytes()).hexdigest()
    evidence.extend([{
        "role": "listing_proposal", "reference": proposal_path.name,
        "sha256": proposal_digest,
    }, {
        "role": "owner_listing_acceptance", "reference": acceptance_path.name,
        "sha256": acceptance_digest,
    }])
    registry_path = tmp_path / "registry.json"
    registry_path.write_text(json.dumps({
        "schema_version": "1.0", "owner_profile_id": "owner",
        "status": "owner_accepted_research_listings",
        "evidence": evidence, "instruments": [request],
    }))

    registry, lineage = load_market_data_registry(
        registry_path, owner_profile_id="owner", repo_root=tmp_path
    )
    assert registry["instruments"][0]["con_id"] == 123
    assert lineage["data_use_policy_version"] == "1"

    runtime = {
        **gateway_attestation, "client_id": 72,
        "evidence_reference": attestation_path.name,
        "evidence_sha256": attestation_digest,
    }
    validate_runtime_gateway_attestation(runtime, lineage, client_id=72)
    validate_runtime_gateway_attestation(
        {**runtime, "attested_at": "2026-08-14T15:45:00+02:00"},
        lineage, client_id=72,
    )
    with pytest.raises(ValueError, match="owner Gateway attestation"):
        validate_runtime_gateway_attestation(
            {**runtime, "mode": "paper"},
            lineage, client_id=72,
        )
    with pytest.raises(ValueError, match="predates owner attestation"):
        validate_runtime_gateway_attestation(
            {**runtime, "attested_at": "2026-08-04T16:34:56+02:00"},
            lineage, client_id=72,
        )

    base_registry = json.loads(registry_path.read_text())
    duplicate = deepcopy(base_registry)
    duplicate["evidence"].append(deepcopy(duplicate["evidence"][0]))
    duplicate_path = tmp_path / "duplicate-registry.json"
    duplicate_path.write_text(json.dumps(duplicate))
    with pytest.raises(ValueError, match="complete market-data evidence roles"):
        load_market_data_registry(
            duplicate_path, owner_profile_id="owner", repo_root=tmp_path
        )

    wrong_listing = deepcopy(base_registry)
    wrong_listing["instruments"][0]["local_symbol"] = "WRONG"
    wrong_listing_path = tmp_path / "wrong-listing-registry.json"
    wrong_listing_path.write_text(json.dumps(wrong_listing))
    with pytest.raises(ValueError, match="owner-approved proposal"):
        load_market_data_registry(
            wrong_listing_path, owner_profile_id="owner", repo_root=tmp_path
        )

    def registry_with_replacements(name, replacements):
        variant = deepcopy(base_registry)
        for role, body in replacements.items():
            target = tmp_path / f"{name}-{role}.json"
            target.write_text(json.dumps(body))
            item = next(entry for entry in variant["evidence"] if entry["role"] == role)
            item["reference"] = target.name
            item["sha256"] = hashlib.sha256(target.read_bytes()).hexdigest()
        proposal_variant = deepcopy(proposal)
        proposal_variant["evidence"] = [
            deepcopy(item) for item in variant["evidence"]
            if item["role"] not in {"listing_proposal", "owner_listing_acceptance"}
        ]
        proposal_target = tmp_path / f"{name}-proposal.json"
        proposal_target.write_text(json.dumps(proposal_variant))
        proposal_variant_digest = hashlib.sha256(proposal_target.read_bytes()).hexdigest()
        proposal_item = next(
            item for item in variant["evidence"] if item["role"] == "listing_proposal"
        )
        proposal_item.update(
            reference=proposal_target.name, sha256=proposal_variant_digest
        )
        review_variant = {
            "final_disposition": "clean_no_remaining_actionable_findings",
            "reviewed_artifacts": [{
                "reference": proposal_target.name,
                "sha256": proposal_variant_digest,
            }],
        }
        review_target = tmp_path / f"{name}-review.json"
        review_target.write_text(json.dumps(review_variant))
        review_variant_digest = hashlib.sha256(review_target.read_bytes()).hexdigest()
        acceptance_variant = deepcopy(acceptance)
        acceptance_variant.update({
            "accepted_proposal_reference": proposal_target.name,
            "accepted_proposal_sha256": proposal_variant_digest,
            "independent_review_reference": review_target.name,
            "independent_review_sha256": review_variant_digest,
        })
        acceptance_target = tmp_path / f"{name}-acceptance.json"
        acceptance_target.write_text(json.dumps(acceptance_variant))
        acceptance_item = next(
            item for item in variant["evidence"]
            if item["role"] == "owner_listing_acceptance"
        )
        acceptance_item.update(
            reference=acceptance_target.name,
            sha256=hashlib.sha256(acceptance_target.read_bytes()).hexdigest(),
        )
        target = tmp_path / f"{name}-registry.json"
        target.write_text(json.dumps(variant))
        return target

    wrong_candidates_raw = deepcopy(raw)
    wrong_candidates_raw["requests"][0]["name_tokens"] = ["WRONG"]
    wrong_candidates_digest = hashlib.sha256(
        json.dumps(wrong_candidates_raw).encode()
    ).hexdigest()
    wrong_candidates_summary = deepcopy(evidence_payloads["contract_discovery_summary"])
    wrong_candidates_summary["private_payload_sha256"] = wrong_candidates_digest
    semantic_path = registry_with_replacements("semantic", {
        "contract_discovery_private_payload": wrong_candidates_raw,
        "contract_discovery_summary": wrong_candidates_summary,
    })
    with pytest.raises(ValueError, match="semantically identical"):
        load_market_data_registry(
            semantic_path, owner_profile_id="owner", repo_root=tmp_path
        )

    wrong_lineage_summary = deepcopy(evidence_payloads["contract_discovery_summary"])
    wrong_lineage_summary["lineage"]["registry_sha256"] = "wrong"
    lineage_path = registry_with_replacements(
        "lineage", {"contract_discovery_summary": wrong_lineage_summary}
    )
    with pytest.raises(ValueError, match="summary lineage mismatch"):
        load_market_data_registry(
            lineage_path, owner_profile_id="owner", repo_root=tmp_path
        )

    unsafe_summary = deepcopy(evidence_payloads["contract_discovery_summary"])
    unsafe_summary["controls"]["adapter"]["request_counts"]["orders_executions"] = 1
    unsafe_path = registry_with_replacements(
        "unsafe", {"contract_discovery_summary": unsafe_summary}
    )
    with pytest.raises(ValueError, match="safety controls invalid"):
        load_market_data_registry(
            unsafe_path, owner_profile_id="owner", repo_root=tmp_path
        )

    wrong_attestation_raw = deepcopy(raw)
    wrong_attestation_raw["read_only_attestation"]["attested_at"] = (
        "2026-08-05T16:34:56+02:00"
    )
    wrong_attestation_digest = hashlib.sha256(
        json.dumps(wrong_attestation_raw).encode()
    ).hexdigest()
    wrong_attestation_summary = deepcopy(evidence_payloads["contract_discovery_summary"])
    wrong_attestation_summary["private_payload_sha256"] = wrong_attestation_digest
    attestation_variant_path = registry_with_replacements("attestation", {
        "contract_discovery_private_payload": wrong_attestation_raw,
        "contract_discovery_summary": wrong_attestation_summary,
    })
    with pytest.raises(ValueError, match="attestation is not owner-evidence-bound"):
        load_market_data_registry(
            attestation_variant_path, owner_profile_id="owner", repo_root=tmp_path
        )

    raw_path.write_text("{}")
    with pytest.raises(ValueError, match="evidence hash mismatch"):
        load_market_data_registry(
            registry_path, owner_profile_id="owner", repo_root=tmp_path
        )


class _ImmediateErrorClient(_HistoricalOnlyClient):
    def reqContractDetails(self, req_id, _contract):
        self.wrapper.error(req_id, 200, "No security definition found")


def test_restricted_adapter_surfaces_broker_error_without_end_callback():
    client = RestrictedHistoricalDataClient(
        "127.0.0.1", 4001, 72, timeout=2.0,
        client_factory=_ImmediateErrorClient,
    )
    with pytest.raises(RuntimeError, match="No security definition"):
        client.qualifyContracts(SimpleNamespace(conId=0))

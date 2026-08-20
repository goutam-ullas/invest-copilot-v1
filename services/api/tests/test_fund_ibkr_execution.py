from __future__ import annotations

import json
import hashlib
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from app.fund_policy.ibkr_execution import (
    DiscoveryRequest,
    discover_contracts,
    load_execution_registry,
    validate_read_only_attestation,
    write_private_discovery,
)
from app.integrations.ibkr.contract_discovery import ContractDiscoveryClient


def test_execution_registry_is_owner_bound_and_validated(tmp_path):
    evidence = tmp_path / "evidence.json"
    candidate = {
        "instrument_id": "fund-one", "sleeve": "cash",
        "isin": "LU0290358497", "security_types": ["STK"],
        "expected_currencies": ["EUR"], "name_tokens": ["XTRACKERS"],
    }
    approval_document = {
        "owner_profile_id": "owner",
        "approval_scope": "read_only_contract_discovery_only",
        "approved_candidates": [candidate],
        "controls": {
            "market_data_authorized": False,
            "capital_deployment_authorized": False,
            "trade_execution_authorized": False,
            "candidate_admission_granted": False,
        },
    }
    evidence.write_text(json.dumps(approval_document))
    path = tmp_path / "registry.json"
    path.write_text(json.dumps({
        "schema_version": "1.0", "owner_profile_id": "owner",
        "evidence": [{
            "reference": "evidence.json",
            "sha256": hashlib.sha256(evidence.read_bytes()).hexdigest(),
        }],
        "candidates": [candidate],
    }))
    requests = load_execution_registry(
        path, owner_profile_id="owner", repo_root=tmp_path
    )
    assert requests[0].isin == "LU0290358497"

    evidence.write_text('{"changed": true}')
    with pytest.raises(ValueError, match="evidence hash mismatch"):
        load_execution_registry(path, owner_profile_id="owner", repo_root=tmp_path)


def test_execution_registry_rejects_broad_candidate_approval(tmp_path):
    candidate = {
        "instrument_id": "fund-one", "sleeve": "cash",
        "isin": "LU0290358497", "security_types": ["STK"],
        "expected_currencies": ["EUR"], "name_tokens": ["XTRACKERS"],
    }
    evidence = tmp_path / "approval.json"
    evidence.write_text(json.dumps({
        "owner_profile_id": "owner",
        "approval_scope": "read_only_contract_discovery_only",
        "approved_candidates": [candidate],
        "controls": {
            "market_data_authorized": True,
            "capital_deployment_authorized": False,
            "trade_execution_authorized": False,
            "candidate_admission_granted": False,
        },
    }))
    registry = tmp_path / "registry.json"
    registry.write_text(json.dumps({
        "schema_version": "1.0", "owner_profile_id": "owner",
        "evidence": [{
            "reference": "approval.json",
            "sha256": hashlib.sha256(evidence.read_bytes()).hexdigest(),
        }],
        "candidates": [candidate],
    }))
    with pytest.raises(ValueError, match="invalid governance scope"):
        load_execution_registry(registry, owner_profile_id="owner", repo_root=tmp_path)


class _API:
    def reqContractDetails(self, _contract):
        contract = SimpleNamespace(
            conId=123, symbol="XEON", localSymbol="XEON", secType="STK",
            currency="EUR", exchange="SMART", primaryExchange="IBIS",
            tradingClass="XEON",
        )
        return [SimpleNamespace(
            contract=contract, longName="Xtrackers EUR Overnight", validExchanges="IBIS,GETTEX",
            minTick=0.001, marketRuleIds="26",
            secIdList=[SimpleNamespace(tag="ISIN", value="LU0290358497")],
        )]


def test_contract_discovery_verifies_isin_and_normalizes_listing():
    request = DiscoveryRequest(
        "cash-xeon", "cash", "LU0290358497", ("STK",),
        ("EUR",), ("XTRACKERS", "OVERNIGHT"),
    )
    rows = discover_contracts(_API(), request)
    assert rows == [{
        "con_id": 123, "symbol": "XEON", "local_symbol": "XEON",
        "security_type": "STK", "currency": "EUR", "exchange": "SMART",
        "primary_exchange": "IBIS", "trading_class": "XEON",
        "long_name": "Xtrackers EUR Overnight", "valid_exchanges": "IBIS,GETTEX",
        "min_tick": 0.001, "market_rule_ids": "26", "isin_verified": True,
    }]


class _MissingIsinAPI(_API):
    def reqContractDetails(self, contract):
        details = super().reqContractDetails(contract)
        details[0].secIdList = []
        return details


def test_contract_discovery_rejects_unverified_isin():
    request = DiscoveryRequest(
        "cash-xeon", "cash", "LU0290358497", ("STK",),
        ("EUR",), ("XTRACKERS", "OVERNIGHT"),
    )
    assert discover_contracts(_MissingIsinAPI(), request) == []


class _WrongSecurityTypeAPI(_API):
    def reqContractDetails(self, contract):
        details = super().reqContractDetails(contract)
        details[0].contract.secType = "FUND"
        return details


def test_contract_discovery_rejects_wrong_returned_security_type():
    request = DiscoveryRequest(
        "cash-xeon", "cash", "LU0290358497", ("STK",),
        ("EUR",), ("XTRACKERS", "OVERNIGHT"),
    )
    assert discover_contracts(_WrongSecurityTypeAPI(), request) == []


class _ContractOnlyClient:
    last_instance = None

    def __init__(self, wrapper):
        type(self).last_instance = self
        self.wrapper = wrapper
        self.connected = False
        self.disconnected = False
        self.requested_contract = None

    def connect(self, _host, _port, *, clientId, timeout):
        assert clientId == 71
        assert timeout == 2.0
        self.connected = True

    def getReqId(self):
        return 17

    def reqContractDetails(self, req_id, contract):
        self.requested_contract = contract
        self.wrapper.contractDetails(req_id, SimpleNamespace(contract=contract))
        self.wrapper.contractDetailsEnd(req_id)

    def disconnect(self):
        self.disconnected = True


def test_restricted_adapter_issues_contract_details_only():
    client = ContractDiscoveryClient(
        "127.0.0.1", 7497, 71, timeout=2.0, client_factory=_ContractOnlyClient
    )
    contract = SimpleNamespace(secId="LU0290358497")
    details = client.reqContractDetails(contract)
    controls = client.audit_controls()

    assert details[0].contract is contract
    assert controls["request_counts"] == {
        "contract_details": 1,
        "account_portfolio": 0,
        "orders_executions": 0,
        "market_data": 0,
    }
    assert controls["contract_details_only_enforced"] is True
    client.disconnect()
    assert _ContractOnlyClient.last_instance.disconnected is True
    assert not hasattr(client, "client")


def test_restricted_adapter_discards_account_and_order_callbacks():
    client = ContractDiscoveryClient(
        "127.0.0.1", 7497, 71, timeout=2.0, client_factory=_ContractOnlyClient
    )
    client.wrapper.managedAccounts("ACCOUNT")
    client.wrapper.openOrder(1, object(), object(), object())
    controls = client.audit_controls()

    assert controls["handshake_managed_account_callbacks_discarded"] == 1
    assert controls["unsolicited_account_or_order_callbacks_discarded"] == 1


def test_attestation_must_be_recent_and_timezone_aware():
    now = datetime(2026, 8, 4, 18, 0, tzinfo=timezone.utc)
    assert validate_read_only_attestation(
        "2026-08-04T19:00:00+02:00", now=now
    ) == "2026-08-04T19:00:00+02:00"
    with pytest.raises(ValueError, match="timezone"):
        validate_read_only_attestation("2026-08-04T19:00:00", now=now)
    with pytest.raises(ValueError, match="within 24 hours"):
        validate_read_only_attestation(
            (now - timedelta(hours=25)).isoformat(), now=now
        )


def test_discovery_summary_separates_product_match_from_listing_selection(tmp_path):
    request = DiscoveryRequest(
        "cash-xeon", "cash", "LU0290358497", ("STK",),
        ("EUR",), ("XTRACKERS", "OVERNIGHT"),
    )
    results = {"cash-xeon": discover_contracts(_API(), request)}
    summary = write_private_discovery(
        tmp_path, [request], results,
        adapter_controls={
            "request_counts": {
                "contract_details": 1, "account_portfolio": 0,
                "orders_executions": 0, "market_data": 0,
            },
            "contract_details_only_enforced": True,
        },
        attestation={"attested_at": "2026-08-04T19:00:00+02:00"},
        lineage={"registry_sha256": "abc"},
    )

    assert summary["unique_product_contract_candidates"] == ["cash-xeon"]
    assert summary["listing_selection_required"] == ["cash-xeon"]
    assert summary["controls"]["orders_created"] is False


def test_discovery_summary_supports_versioned_private_payload_names(tmp_path):
    request = DiscoveryRequest(
        "cash-xeon", "cash", "LU0290358497", ("STK",),
        ("EUR",), ("XTRACKERS", "OVERNIGHT"),
    )
    summary = write_private_discovery(
        tmp_path, [request], {"cash-xeon": discover_contracts(_API(), request)},
        adapter_controls={
            "request_counts": {
                "contract_details": 1, "account_portfolio": 0,
                "orders_executions": 0, "market_data": 0,
            },
            "contract_details_only_enforced": True,
        },
        attestation={"attested_at": "2026-08-04T19:00:00+02:00"},
        lineage={"registry_sha256": "abc"},
        output_stem="v22-spyi-benchmark-discovery",
    )

    output = tmp_path / "v22-spyi-benchmark-discovery.json"
    assert output.is_file()
    assert not (tmp_path / "ibkr-contract-discovery.json").exists()
    assert summary["private_payload_sha256"] == hashlib.sha256(
        output.read_bytes()
    ).hexdigest()


def test_discovery_summary_rejects_unsafe_private_payload_names(tmp_path):
    request = DiscoveryRequest(
        "cash-xeon", "cash", "LU0290358497", ("STK",),
        ("EUR",), ("XTRACKERS", "OVERNIGHT"),
    )
    with pytest.raises(ValueError, match="safe lowercase"):
        write_private_discovery(
            tmp_path, [request], {"cash-xeon": discover_contracts(_API(), request)},
            adapter_controls={
                "request_counts": {
                    "contract_details": 1, "account_portfolio": 0,
                    "orders_executions": 0, "market_data": 0,
                },
                "contract_details_only_enforced": True,
            },
            attestation={"attested_at": "2026-08-04T19:00:00+02:00"},
            lineage={"registry_sha256": "abc"},
            output_stem="../bad",
        )


def test_discovery_summary_rejects_incomplete_or_unsafe_adapter_audit(tmp_path):
    request = DiscoveryRequest(
        "cash-xeon", "cash", "LU0290358497", ("STK",),
        ("EUR",), ("XTRACKERS", "OVERNIGHT"),
    )
    with pytest.raises(ValueError, match="complete adapter"):
        write_private_discovery(
            tmp_path, [request], {"cash-xeon": []},
            adapter_controls={"contract_details_only_enforced": True},
            attestation={"attested_at": "2026-08-04T19:00:00+02:00"},
            lineage={},
        )


def test_discovery_summary_requires_exact_result_and_request_counts(tmp_path):
    request = DiscoveryRequest(
        "cash-xeon", "cash", "LU0290358497", ("STK",),
        ("EUR",), ("XTRACKERS", "OVERNIGHT"),
    )
    controls = {
        "request_counts": {
            "contract_details": 0, "account_portfolio": 0,
            "orders_executions": 0, "market_data": 0,
        },
        "contract_details_only_enforced": True,
    }
    with pytest.raises(ValueError, match="request count"):
        write_private_discovery(
            tmp_path, [request], {"cash-xeon": []},
            adapter_controls=controls,
            attestation={"attested_at": "2026-08-04T19:00:00+02:00"},
            lineage={},
        )
    controls["request_counts"]["contract_details"] = 1
    with pytest.raises(ValueError, match="exactly match"):
        write_private_discovery(
            tmp_path, [request], {"unexpected": []},
            adapter_controls=controls,
            attestation={"attested_at": "2026-08-04T19:00:00+02:00"},
            lineage={},
        )


def test_multiple_contracts_always_require_listing_selection(tmp_path):
    request = DiscoveryRequest(
        "cash-xeon", "cash", "LU0290358497", ("STK",),
        ("EUR",), ("XTRACKERS", "OVERNIGHT"),
    )
    row = discover_contracts(_API(), request)[0]
    row["exchange"] = "IBIS"
    row["valid_exchanges"] = "IBIS"
    other = dict(row, con_id=456, exchange="GETTEX", valid_exchanges="GETTEX")
    summary = write_private_discovery(
        tmp_path, [request], {"cash-xeon": [row, other]},
        adapter_controls={
            "request_counts": {
                "contract_details": 1, "account_portfolio": 0,
                "orders_executions": 0, "market_data": 0,
            },
            "contract_details_only_enforced": True,
        },
        attestation={"attested_at": "2026-08-04T19:00:00+02:00"},
        lineage={},
    )
    assert summary["ambiguous_contract_candidates"] == ["cash-xeon"]
    assert summary["listing_selection_required"] == ["cash-xeon"]

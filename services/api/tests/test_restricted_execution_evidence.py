from __future__ import annotations

import asyncio
from types import SimpleNamespace

from ib_insync import Contract

from app.integrations.ibkr.restricted_execution_evidence import (
    RestrictedExecutionEvidenceClient,
    _ExecutionEvidenceWrapper,
)


class FakeClient:
    def __init__(self, wrapper):
        self.wrapper = wrapper
        self.next_id = 10
        self.cancelled = []
        self.tick_requests = []

    def connect(self, *_args, **_kwargs):
        self.wrapper.managedAccounts("discarded")

    def disconnect(self):
        return None

    def getReqId(self):
        self.next_id += 1
        return self.next_id

    def reqContractDetails(self, req_id, contract):
        detail = SimpleNamespace(
            contract=contract,
            secIdList=[SimpleNamespace(tag="ISIN", value="LU2951555403")],
            timeZoneId="Europe/Amsterdam",
            liquidHours="20260806:0900-20260806:1730",
        )
        self.wrapper.contractDetails(req_id, detail)
        self.wrapper.contractDetailsEnd(req_id)

    def reqTickByTickData(
        self, req_id, contract, tick_type, number_of_ticks, ignore_size,
    ):
        self.tick_requests.append(
            (req_id, contract, tick_type, number_of_ticks, ignore_size)
        )
        self.wrapper.tickByTickBidAsk(req_id, 1786014909, 9.99, 10.01, 100, 200, None)

    def reqMktDepth(self, req_id, _contract, _rows, smart_depth, _options):
        for position in range(_rows):
            self.wrapper.updateMktDepthL2(
                req_id, position, "MM1", 0, 1, 9.99 - position * 0.01,
                100 + position, smart_depth,
            )
            self.wrapper.updateMktDepthL2(
                req_id, position, "MM2", 0, 0, 10.01 + position * 0.01,
                200 + position, smart_depth,
            )

    def cancelTickByTickData(self, req_id):
        self.cancelled.append(("tick", req_id))

    def cancelMktDepth(self, req_id, smart_depth):
        self.cancelled.append(("depth", req_id, smart_depth))


def test_restricted_client_collects_only_quote_and_depth():
    client = RestrictedExecutionEvidenceClient(
        "127.0.0.1", 4001, 72, client_factory=FakeClient
    )
    contract = Contract(conId=772758995, secType="STK", exchange="SMART", currency="EUR")
    qualified = client.qualifyContracts(contract)
    assert len(qualified) == 1
    assert qualified[0].verifiedIsin == "LU2951555403"
    result = client.collect_quote_and_depth(qualified[0], depth_rows=5, smart_depth=True)
    assert result["quote"]["bid"] == 9.99
    assert client._RestrictedExecutionEvidenceClient__client.tick_requests[0][3:] == (0, False)
    assert {item["side"] for item in result["depth"]} == {"bid", "ask"}
    assert result["errors"] == []
    controls = client.audit_controls()
    assert controls["request_counts"] == {
        "contract_details": 1,
        "tick_by_tick_bid_ask": 1,
        "market_depth": 1,
        "account_portfolio": 0,
        "orders_executions": 0,
    }
    assert controls["restricted_request_surface_observed"] is True
    assert not hasattr(client, "reqMktData")
    assert not hasattr(client, "placeOrder")


def test_restricted_client_rejects_excessive_depth():
    client = RestrictedExecutionEvidenceClient(
        "127.0.0.1", 4001, 72, client_factory=FakeClient
    )
    try:
        client.collect_quote_and_depth(Contract(), depth_rows=11, smart_depth=False)
    except ValueError as exc:
        assert "between 1 and 10" in str(exc)
    else:
        raise AssertionError("excessive depth request should fail")


def test_depth_insert_and_delete_shift_positions():
    wrapper = _ExecutionEvidenceWrapper()
    wrapper.completed[1] = asyncio.Event()
    wrapper.updateMktDepth(1, 0, 0, 1, 9.99, 100)
    wrapper.updateMktDepth(1, 0, 0, 1, 10.00, 50)
    assert wrapper.depth[1]["bid"][0]["price"] == 10.00
    assert wrapper.depth[1]["bid"][1]["price"] == 9.99
    wrapper.updateMktDepth(1, 0, 2, 1, 0, 0)
    assert wrapper.depth[1]["bid"][0]["price"] == 9.99

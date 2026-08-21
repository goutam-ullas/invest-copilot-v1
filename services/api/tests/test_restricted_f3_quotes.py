from __future__ import annotations

from types import SimpleNamespace

from app.integrations.ibkr.restricted_f3_quotes import RestrictedF3QuoteClient


class FakeClient:
    def __init__(self, wrapper):
        self.wrapper = wrapper
        self.next_id = 1
        self.quote_requests = []

    def connect(self, *_args, **_kwargs):
        self.wrapper.managedAccounts("discarded")

    def getReqId(self):
        result = self.next_id
        self.next_id += 1
        return result

    def reqContractDetails(self, request_id, contract):
        detail = SimpleNamespace(
            contract=contract,
            secIdList=[SimpleNamespace(tag="ISIN", value=contract.secId)],
        )
        self.wrapper.contractDetails(request_id, detail)
        self.wrapper.contractDetailsEnd(request_id)

    def reqTickByTickData(
        self, request_id, contract, tick_type, number_of_ticks, ignore_size,
    ):
        self.quote_requests.append(
            (request_id, tick_type, number_of_ticks, ignore_size)
        )
        self.wrapper.tickByTickBidAsk(request_id, 1_787_000_000, 100, 101, 1, 1, None)

    def cancelTickByTickData(self, _request_id):
        return None

    def disconnect(self):
        return None


class IncompleteQuoteClient(FakeClient):
    def reqTickByTickData(
        self, request_id, contract, tick_type, number_of_ticks, ignore_size,
    ):
        self.quote_requests.append(
            (request_id, tick_type, number_of_ticks, ignore_size)
        )
        self.wrapper.completed[request_id].set()


def test_client_uses_only_contract_and_simultaneous_quote_surface():
    client = RestrictedF3QuoteClient("127.0.0.1", 4001, 71, client_factory=FakeClient)
    contracts = [SimpleNamespace(secId=f"ISIN{i}") for i in range(3)]
    qualified = client.qualify(contracts)
    quotes = client.collect_simultaneous_quotes(qualified)
    assert len(quotes) == 3
    assert all(row["bid"] == 100 for row in quotes)
    assert all(
        request[2:] == (0, False)
        for request in client._RestrictedF3QuoteClient__client.quote_requests
    )
    assert client.audit_controls()["request_counts"] == {
        "contract_details": 3, "tick_by_tick_bid_ask": 3,
        "account_portfolio": 0, "orders_executions": 0, "market_depth": 0,
    }
    assert client.audit_controls()["handshake_account_callbacks_discarded"] == 1


def test_incomplete_quotes_fail_and_all_requests_are_cancelled():
    client = RestrictedF3QuoteClient("127.0.0.1", 4001, 71, client_factory=IncompleteQuoteClient)
    contracts = [SimpleNamespace(secId=f"ISIN{i}") for i in range(3)]
    qualified = client.qualify(contracts)
    import pytest
    with pytest.raises(RuntimeError, match="incomplete"):
        client.collect_simultaneous_quotes(qualified)
    assert client.audit_controls()["request_counts"]["tick_by_tick_bid_ask"] == 3

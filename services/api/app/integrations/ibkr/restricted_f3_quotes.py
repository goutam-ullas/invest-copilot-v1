"""Restricted simultaneous bid/ask client for the F3 paper ledger."""

from __future__ import annotations

import asyncio
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any, Callable, Sequence

from ib_insync import util
from ib_insync.client import Client


INFORMATIONAL_CODES = {2104, 2106, 2107, 2108, 2119, 2157, 2158}


class _Wrapper:
    def __init__(self) -> None:
        self.completed: dict[int, asyncio.Event] = {}
        self.contract_details: dict[int, list[Any]] = defaultdict(list)
        self.quotes: dict[int, dict[str, Any]] = {}
        self.errors: dict[int, list[dict[str, Any]]] = defaultdict(list)
        self.global_errors: list[dict[str, Any]] = []
        self.handshake_account_callbacks_discarded = 0
        self.unsolicited_restricted_callbacks_discarded = 0

    def connectAck(self) -> None:
        return None

    def nextValidId(self, _order_id: int) -> None:
        return None

    def managedAccounts(self, _accounts: str) -> None:
        self.handshake_account_callbacks_discarded += 1

    def contractDetails(self, request_id: int, details: Any) -> None:
        self.contract_details[request_id].append(details)

    def contractDetailsEnd(self, request_id: int) -> None:
        self.completed[request_id].set()

    def tickByTickBidAsk(
        self, request_id: int, event_time: int, bid: float, ask: float,
        _bid_size: float, _ask_size: float, _attributes: Any,
    ) -> None:
        self.quotes[request_id] = {
            "exchange_at": datetime.fromtimestamp(event_time, tz=timezone.utc).isoformat(),
            "received_at": datetime.now(timezone.utc).isoformat(),
            "bid": float(bid),
            "ask": float(ask),
        }
        self.completed[request_id].set()

    def error(self, request_id: int, code: int, message: str, *_args: Any) -> None:
        row = {"request_id": request_id, "code": int(code), "message": str(message)}
        if code in INFORMATIONAL_CODES:
            self.global_errors.append(row)
        elif request_id in self.completed:
            self.errors[request_id].append(row)
            self.completed[request_id].set()
        else:
            self.global_errors.append(row)

    def connectionClosed(self) -> None:
        self.global_errors.append({"request_id": -1, "code": "connection_closed"})
        for event in self.completed.values():
            event.set()

    def __getattr__(self, name: str):
        if any(token in name.lower() for token in (
            "account", "portfolio", "position", "exec", "order", "commission",
        )):
            def discard(*_args: Any, **_kwargs: Any) -> None:
                self.unsolicited_restricted_callbacks_discarded += 1
            return discard
        return lambda *_args, **_kwargs: None


class RestrictedF3QuoteClient:
    """Expose contract details and simultaneous tick-by-tick bid/ask only."""

    def __init__(
        self, host: str, port: int, client_id: int, *, timeout: float = 10.0,
        client_factory: Callable[[Any], Any] = Client,
    ) -> None:
        self.wrapper = _Wrapper()
        self.__client = client_factory(self.wrapper)
        self.__client.connect(host, port, clientId=client_id, timeout=timeout)
        self.timeout = timeout
        self.request_counts = {
            "contract_details": 0, "tick_by_tick_bid_ask": 0,
            "account_portfolio": 0, "orders_executions": 0, "market_depth": 0,
        }

    def _wait(self, request_ids: Sequence[int]) -> None:
        async def wait_all() -> None:
            await asyncio.gather(*(self.wrapper.completed[item].wait() for item in request_ids))
        try:
            util.run(asyncio.wait_for(wait_all(), timeout=self.timeout))
        except (asyncio.TimeoutError, TimeoutError) as exc:
            raise TimeoutError("F3 quote request timed out") from exc

    def qualify(self, contracts: Sequence[Any]) -> list[Any]:
        qualified = []
        for contract in contracts:
            request_id = self.__client.getReqId()
            self.wrapper.completed[request_id] = asyncio.Event()
            self.request_counts["contract_details"] += 1
            self.__client.reqContractDetails(request_id, contract)
            self._wait([request_id])
            if self.wrapper.errors[request_id] or len(self.wrapper.contract_details[request_id]) != 1:
                raise RuntimeError("F3 contract did not qualify uniquely")
            details = self.wrapper.contract_details[request_id][0]
            sec_ids = {
                str(getattr(item, "tag", "")): str(getattr(item, "value", ""))
                for item in (getattr(details, "secIdList", None) or [])
            }
            setattr(details.contract, "verifiedIsin", sec_ids.get("ISIN"))
            qualified.append(details.contract)
        return qualified

    def collect_simultaneous_quotes(self, contracts: Sequence[Any]) -> list[dict[str, Any]]:
        request_ids = []
        for contract in contracts:
            request_id = self.__client.getReqId()
            request_ids.append(request_id)
            self.wrapper.completed[request_id] = asyncio.Event()
            self.request_counts["tick_by_tick_bid_ask"] += 1
            # Request live-only data so an old historical event cannot become a
            # prospective paper mark.
            self.__client.reqTickByTickData(request_id, contract, "BidAsk", 0, False)
        try:
            self._wait(request_ids)
        finally:
            for request_id in request_ids:
                self.__client.cancelTickByTickData(request_id)
        if any(self.wrapper.errors[request_id] for request_id in request_ids):
            raise RuntimeError("F3 quote request returned an error")
        if any(request_id not in self.wrapper.quotes for request_id in request_ids):
            raise RuntimeError("F3 quote response is incomplete")
        return [self.wrapper.quotes[request_id] for request_id in request_ids]

    def audit_controls(self) -> dict[str, Any]:
        return {
            "request_counts": dict(self.request_counts),
            "restricted_request_surface_observed": (
                self.request_counts["account_portfolio"] == 0
                and self.request_counts["orders_executions"] == 0
                and self.request_counts["market_depth"] == 0
            ),
            "handshake_account_callbacks_discarded": self.wrapper.handshake_account_callbacks_discarded,
            "unsolicited_restricted_callbacks_discarded": self.wrapper.unsolicited_restricted_callbacks_discarded,
            "global_errors": list(self.wrapper.global_errors),
        }

    def disconnect(self) -> None:
        self.__client.disconnect()

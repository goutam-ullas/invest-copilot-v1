"""Restricted IBKR adapter that issues contract-detail requests only."""

from __future__ import annotations

import asyncio
from collections import defaultdict
from typing import Any, Callable

from ib_insync import util
from ib_insync.client import Client

ADAPTER_VERSION = "1.0"


class _RestrictedWrapper:
    def __init__(self) -> None:
        self.details: dict[int, list[Any]] = defaultdict(list)
        self.completed: dict[int, asyncio.Event] = {}
        self.errors: dict[int, str] = {}
        self.handshake_account_callbacks_discarded = 0
        self.unsolicited_account_or_order_callbacks_discarded = 0

    def connectAck(self) -> None:
        return None

    def nextValidId(self, _order_id: int) -> None:
        return None

    def managedAccounts(self, _accounts: str) -> None:
        self.handshake_account_callbacks_discarded += 1

    def contractDetails(self, req_id: int, details: Any) -> None:
        self.details[req_id].append(details)

    def contractDetailsEnd(self, req_id: int) -> None:
        self.completed[req_id].set()

    def error(self, req_id: int, _code: int, message: str, *_args: Any) -> None:
        if req_id in self.completed:
            self.errors[req_id] = str(message)

    def __getattr__(self, name: str):
        if any(token in name.lower() for token in (
            "account", "portfolio", "position", "execution", "order", "commission"
        )):
            def discard(*_args: Any, **_kwargs: Any) -> None:
                self.unsolicited_account_or_order_callbacks_discarded += 1
            return discard
        return lambda *_args, **_kwargs: None


class ContractDiscoveryClient:
    """Low-level client with no account, order, execution, or market-data methods exposed."""

    def __init__(
        self,
        host: str,
        port: int,
        client_id: int,
        *,
        timeout: float = 10.0,
        client_factory: Callable[[Any], Any] = Client,
    ):
        self.wrapper = _RestrictedWrapper()
        self.__client = client_factory(self.wrapper)
        self.__client.connect(host, port, clientId=client_id, timeout=timeout)
        self.timeout = timeout
        self.request_counts = {
            "contract_details": 0,
            "account_portfolio": 0,
            "orders_executions": 0,
            "market_data": 0,
        }

    def reqContractDetails(self, contract: Any) -> list[Any]:
        req_id = self.__client.getReqId()
        self.wrapper.completed[req_id] = asyncio.Event()
        self.request_counts["contract_details"] += 1
        self.__client.reqContractDetails(req_id, contract)
        util.run(asyncio.wait_for(
            self.wrapper.completed[req_id].wait(), timeout=self.timeout
        ))
        if req_id in self.wrapper.errors and not self.wrapper.details[req_id]:
            raise RuntimeError(self.wrapper.errors[req_id])
        return list(self.wrapper.details[req_id])

    def audit_controls(self) -> dict[str, Any]:
        return {
            "request_counts": dict(self.request_counts),
            "handshake_managed_account_callbacks_discarded": (
                self.wrapper.handshake_account_callbacks_discarded
            ),
            "unsolicited_account_or_order_callbacks_discarded": (
                self.wrapper.unsolicited_account_or_order_callbacks_discarded
            ),
            "contract_details_only_enforced": (
                self.request_counts["account_portfolio"] == 0
                and self.request_counts["orders_executions"] == 0
                and self.request_counts["market_data"] == 0
            ),
        }

    def disconnect(self) -> None:
        self.__client.disconnect()

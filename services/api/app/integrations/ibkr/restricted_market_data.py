"""Restricted IBKR adapter for contract qualification and historical bars only."""

from __future__ import annotations

import asyncio
import re
from collections import defaultdict
from typing import Any, Callable

from ib_insync import util
from ib_insync.client import Client

ADAPTER_VERSION = "1.0"


class _RestrictedMarketDataWrapper:
    def __init__(self) -> None:
        self.contract_details: dict[int, list[Any]] = defaultdict(list)
        self.historical_bars: dict[int, list[Any]] = defaultdict(list)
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
        self.contract_details[req_id].append(details)

    def contractDetailsEnd(self, req_id: int) -> None:
        self.completed[req_id].set()

    def historicalData(self, req_id: int, bar: Any) -> None:
        self.historical_bars[req_id].append(bar)

    def historicalDataEnd(self, req_id: int, _start: str, _end: str) -> None:
        self.completed[req_id].set()

    def error(self, req_id: int, _code: int, message: str, *_args: Any) -> None:
        if req_id in self.completed:
            self.errors[req_id] = str(message)
            self.completed[req_id].set()

    def __getattr__(self, name: str):
        if any(token in name.lower() for token in (
            "account", "portfolio", "position", "execution", "order", "commission"
        )):
            def discard(*_args: Any, **_kwargs: Any) -> None:
                self.unsolicited_account_or_order_callbacks_discarded += 1
            return discard
        return lambda *_args, **_kwargs: None


class RestrictedHistoricalDataClient:
    """Low-level client exposing no account, order, execution, or streaming methods."""

    def __init__(
        self,
        host: str,
        port: int,
        client_id: int,
        *,
        timeout: float = 30.0,
        client_factory: Callable[[Any], Any] = Client,
    ) -> None:
        self.wrapper = _RestrictedMarketDataWrapper()
        self.__client = client_factory(self.wrapper)
        self.__client.connect(host, port, clientId=client_id, timeout=timeout)
        self.timeout = timeout
        self.request_counts = {
            "contract_details": 0,
            "historical_data": 0,
            "streaming_market_data": 0,
            "account_portfolio": 0,
            "orders_executions": 0,
        }

    def _wait(self, req_id: int) -> None:
        util.run(asyncio.wait_for(
            self.wrapper.completed[req_id].wait(), timeout=self.timeout
        ))
        if req_id in self.wrapper.errors:
            raise RuntimeError(self.wrapper.errors[req_id])

    def qualifyContracts(self, *contracts: Any) -> list[Any]:
        qualified = []
        for contract in contracts:
            req_id = self.__client.getReqId()
            self.wrapper.completed[req_id] = asyncio.Event()
            self.request_counts["contract_details"] += 1
            self.__client.reqContractDetails(req_id, contract)
            self._wait(req_id)
            for detail in self.wrapper.contract_details[req_id]:
                sec_ids = {
                    str(getattr(item, "tag", "")): str(getattr(item, "value", ""))
                    for item in (getattr(detail, "secIdList", None) or [])
                }
                setattr(detail.contract, "verifiedIsin", sec_ids.get("ISIN"))
                qualified.append(detail.contract)
        return qualified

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
    ) -> list[Any]:
        if any((
            endDateTime != "",
            not re.fullmatch(r"(?:[1-9]|1[0-5]) Y", durationStr),
            barSizeSetting != "1 day",
            whatToShow not in {"ADJUSTED_LAST", "BID", "ASK"},
            useRTH is not True,
            formatDate != 2,
            keepUpToDate is not False,
        )):
            raise ValueError("historical-data request is outside the approved allowlist")
        req_id = self.__client.getReqId()
        self.wrapper.completed[req_id] = asyncio.Event()
        self.request_counts["historical_data"] += 1
        self.__client.reqHistoricalData(
            req_id, contract, endDateTime, durationStr, barSizeSetting,
            whatToShow, useRTH, formatDate, False, [],
        )
        self._wait(req_id)
        return list(self.wrapper.historical_bars[req_id])

    def audit_controls(self) -> dict[str, Any]:
        return {
            "request_counts": dict(self.request_counts),
            "handshake_managed_account_callbacks_discarded": (
                self.wrapper.handshake_account_callbacks_discarded
            ),
            "unsolicited_account_or_order_callbacks_discarded": (
                self.wrapper.unsolicited_account_or_order_callbacks_discarded
            ),
            "restricted_request_surface_observed": (
                self.request_counts["streaming_market_data"] == 0
                and self.request_counts["account_portfolio"] == 0
                and self.request_counts["orders_executions"] == 0
            ),
            "account_order_methods_exposed_by_adapter": False,
            "transport_level_order_proof_claimed": False,
        }

    def disconnect(self) -> None:
        self.__client.disconnect()

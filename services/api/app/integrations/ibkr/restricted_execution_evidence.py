"""Restricted IBKR adapter for prospective quote and depth research only."""

from __future__ import annotations

import asyncio
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any, Callable

from ib_insync import util
from ib_insync.client import Client


ADAPTER_VERSION = "1.0"
INFORMATIONAL_GLOBAL_CODES = {2104, 2106, 2107, 2108, 2119, 2157, 2158}


class _ExecutionEvidenceWrapper:
    def __init__(self) -> None:
        self.contract_details: dict[int, list[Any]] = defaultdict(list)
        self.completed: dict[int, asyncio.Event] = {}
        self.quotes: dict[int, dict[str, Any]] = {}
        self.depth: dict[int, dict[str, dict[int, dict[str, Any]]]] = defaultdict(
            lambda: {"bid": {}, "ask": {}}
        )
        self.depth_rows_required: dict[int, int] = {}
        self.errors: dict[int, list[dict[str, Any]]] = defaultdict(list)
        self.global_errors: list[dict[str, Any]] = []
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

    def tickByTickBidAsk(
        self,
        req_id: int,
        event_time: int,
        bid_price: float,
        ask_price: float,
        bid_size: float,
        ask_size: float,
        _attributes: Any,
    ) -> None:
        self.quotes[req_id] = {
            "exchange_at": datetime.fromtimestamp(event_time, tz=timezone.utc).isoformat(),
            "received_at": datetime.now(timezone.utc).isoformat(),
            "bid": float(bid_price),
            "ask": float(ask_price),
            "bid_size": float(bid_size),
            "ask_size": float(ask_size),
        }
        self.completed[req_id].set()

    def _update_depth(
        self,
        req_id: int,
        position: int,
        operation: int,
        side: int,
        price: float,
        size: float,
        *,
        market_maker: str | None,
        is_smart_depth: bool,
    ) -> None:
        if side not in {0, 1} or operation not in {0, 1, 2} or position < 0:
            self.errors[req_id].append({
                "request_id": req_id,
                "code": "invalid_depth_update",
                "message": "IBKR depth update had an invalid side, operation, or position",
            })
            self.completed[req_id].set()
            return
        side_name = "bid" if side == 1 else "ask"
        book = self.depth[req_id][side_name]
        if (
            (operation == 0 and position > len(book))
            or (operation in {1, 2} and position not in book)
        ):
            self.errors[req_id].append({
                "request_id": req_id,
                "code": "invalid_depth_position_transition",
                "message": "IBKR depth operation referenced a noncontiguous position",
            })
            self.completed[req_id].set()
            return
        if operation == 2:
            book.pop(position, None)
            shifted = {
                current - 1 if current > position else current: row
                for current, row in book.items()
            }
            book.clear()
            book.update(shifted)
            for current, row in book.items():
                row["position"] = current
        else:
            if operation == 0:
                shifted = {
                    current + 1 if current >= position else current: row
                    for current, row in book.items()
                }
                book.clear()
                book.update(shifted)
                for current, row in book.items():
                    row["position"] = current
            book[position] = {
                "side": side_name,
                "position": int(position),
                "price": float(price),
                "size": float(size),
                "market_maker": market_maker,
                "is_smart_depth": bool(is_smart_depth),
                "received_at": datetime.now(timezone.utc).isoformat(),
            }
        required = self.depth_rows_required.get(req_id, 1)
        if all(len(self.depth[req_id][side]) >= required for side in ("bid", "ask")):
            self.completed[req_id].set()

    def updateMktDepth(
        self, req_id: int, position: int, operation: int, side: int,
        price: float, size: float,
    ) -> None:
        self._update_depth(
            req_id, position, operation, side, price, size,
            market_maker=None, is_smart_depth=False,
        )

    def updateMktDepthL2(
        self, req_id: int, position: int, market_maker: str, operation: int,
        side: int, price: float, size: float, is_smart_depth: bool = False,
    ) -> None:
        self._update_depth(
            req_id, position, operation, side, price, size,
            market_maker=str(market_maker), is_smart_depth=is_smart_depth,
        )

    def error(self, req_id: int, code: int, message: str, *_args: Any) -> None:
        if req_id in self.completed:
            self.errors[req_id].append({"request_id": req_id, "code": int(code), "message": str(message)})
            self.completed[req_id].set()
        else:
            self.global_errors.append({
                "request_id": req_id, "code": int(code), "message": str(message)
            })

    def connectionClosed(self) -> None:
        self.global_errors.append({
            "request_id": -1,
            "code": "connection_closed",
            "message": "IBKR connection closed during the evidence session",
        })
        for event in self.completed.values():
            event.set()

    def __getattr__(self, name: str):
        if any(token in name.lower() for token in (
            "account", "portfolio", "position", "exec", "order", "commission"
        )):
            def discard(*_args: Any, **_kwargs: Any) -> None:
                self.unsolicited_account_or_order_callbacks_discarded += 1
            return discard
        return lambda *_args, **_kwargs: None


class RestrictedExecutionEvidenceClient:
    """Expose only exact-contract, tick-by-tick bid/ask, and depth requests."""

    def __init__(
        self,
        host: str,
        port: int,
        client_id: int,
        *,
        timeout: float = 10.0,
        client_factory: Callable[[Any], Any] = Client,
    ) -> None:
        self.wrapper = _ExecutionEvidenceWrapper()
        self.__client = client_factory(self.wrapper)
        self.__client.connect(host, port, clientId=client_id, timeout=timeout)
        self.timeout = timeout
        self.request_counts = {
            "contract_details": 0,
            "tick_by_tick_bid_ask": 0,
            "market_depth": 0,
            "account_portfolio": 0,
            "orders_executions": 0,
        }

    def _wait(self, request_ids: list[int]) -> bool:
        async def wait_all() -> None:
            await asyncio.gather(*(self.wrapper.completed[item].wait() for item in request_ids))

        try:
            util.run(asyncio.wait_for(wait_all(), timeout=self.timeout))
            return True
        except (asyncio.TimeoutError, TimeoutError):
            return False

    def qualifyContracts(self, *contracts: Any) -> list[Any]:
        qualified = []
        for contract in contracts:
            req_id = self.__client.getReqId()
            self.wrapper.completed[req_id] = asyncio.Event()
            self.request_counts["contract_details"] += 1
            self.__client.reqContractDetails(req_id, contract)
            if not self._wait([req_id]):
                raise TimeoutError("IBKR contract-details request timed out")
            if self.wrapper.errors[req_id]:
                raise RuntimeError(str(self.wrapper.errors[req_id]))
            for detail in self.wrapper.contract_details[req_id]:
                sec_ids = {
                    str(getattr(item, "tag", "")): str(getattr(item, "value", ""))
                    for item in (getattr(detail, "secIdList", None) or [])
                }
                setattr(detail.contract, "verifiedIsin", sec_ids.get("ISIN"))
                setattr(detail.contract, "executionEvidenceDetails", detail)
                qualified.append(detail.contract)
        return qualified

    def collect_quote_and_depth(
        self, contract: Any, *, depth_rows: int, smart_depth: bool
    ) -> dict[str, Any]:
        if not 1 <= depth_rows <= 10:
            raise ValueError("depth rows must be between 1 and 10")
        tick_id, depth_id = self.__client.getReqId(), self.__client.getReqId()
        self.wrapper.completed[tick_id] = asyncio.Event()
        self.wrapper.completed[depth_id] = asyncio.Event()
        self.wrapper.depth_rows_required[depth_id] = depth_rows
        self.request_counts["tick_by_tick_bid_ask"] += 1
        self.request_counts["market_depth"] += 1
        started_at = datetime.now(timezone.utc)
        # A non-zero count returns a prior historical event before live data.
        # This collector needs the next prospective quote update instead.
        self.__client.reqTickByTickData(tick_id, contract, "BidAsk", 0, False)
        self.__client.reqMktDepth(depth_id, contract, depth_rows, smart_depth, [])
        completed = False
        try:
            completed = self._wait([tick_id, depth_id])
            if completed:
                util.run(asyncio.sleep(0.25))
        finally:
            self.__client.cancelTickByTickData(tick_id)
            self.__client.cancelMktDepth(depth_id, smart_depth)
        connection_events = list(self.wrapper.global_errors)
        fatal_global_errors = [
            item for item in connection_events
            if item.get("code") not in INFORMATIONAL_GLOBAL_CODES
        ]
        errors = self.wrapper.errors[tick_id] + self.wrapper.errors[depth_id] + fatal_global_errors
        if not completed:
            errors.append({
                "request_id": None,
                "code": "collection_timeout",
                "message": "simultaneous quote and two-sided depth did not complete before timeout",
            })
        depth = [
            row
            for side in ("bid", "ask")
            for _, row in sorted(self.wrapper.depth[depth_id][side].items())
        ]
        return {
            "started_at": started_at.isoformat(),
            "completed_at": datetime.now(timezone.utc).isoformat(),
            "quote": self.wrapper.quotes.get(tick_id),
            "depth": depth,
            "errors": errors,
            "connection_events": connection_events,
        }

    def audit_controls(self) -> dict[str, Any]:
        return {
            "request_counts": dict(self.request_counts),
            "handshake_managed_account_callbacks_discarded": (
                self.wrapper.handshake_account_callbacks_discarded
            ),
            "unsolicited_account_or_order_callbacks_discarded": (
                self.wrapper.unsolicited_account_or_order_callbacks_discarded
            ),
            "global_ibkr_errors_observed": len(self.wrapper.global_errors),
            "restricted_request_surface_observed": (
                self.request_counts["account_portfolio"] == 0
                and self.request_counts["orders_executions"] == 0
            ),
            "account_order_methods_exposed_by_adapter": False,
            "orders_or_executions_requested": False,
        }

    def disconnect(self) -> None:
        self.__client.disconnect()

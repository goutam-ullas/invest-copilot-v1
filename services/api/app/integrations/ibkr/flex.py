"""Read-only IBKR Flex Web Service client."""

from __future__ import annotations

import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Callable, Iterator

import requests


FLEX_BASE_URL = (
    "https://ndcdyn.interactivebrokers.com/AccountManagement/FlexWebService"
)
MAX_FLEX_WINDOW_DAYS = 365
RETRYABLE_STATEMENT_CODES = {"1001", "1003", "1004", "1009", "1019", "1021"}


class FlexServiceError(RuntimeError):
    """Sanitized provider error that never includes credentials or report data."""

    def __init__(self, operation: str, code: str | None = None) -> None:
        suffix = f" (IBKR code {code})" if code else ""
        super().__init__(f"IBKR Flex {operation} failed{suffix}")
        self.code = code


@dataclass(frozen=True)
class FlexWindow:
    start: date
    end: date

    def params(self) -> dict[str, str]:
        return {
            "fd": self.start.strftime("%Y%m%d"),
            "td": self.end.strftime("%Y%m%d"),
        }


def partition_flex_windows(start: date, end: date) -> Iterator[FlexWindow]:
    """Partition an inclusive range into IBKR's maximum 365-day requests."""
    if end < start:
        raise ValueError("Flex history end date precedes start date")
    cursor = start
    while cursor <= end:
        window_end = min(end, cursor + timedelta(days=MAX_FLEX_WINDOW_DAYS - 1))
        yield FlexWindow(cursor, window_end)
        cursor = window_end + timedelta(days=1)


def _response_status(payload: bytes) -> tuple[str | None, str | None, str | None]:
    try:
        root = ET.fromstring(payload)
    except ET.ParseError:
        return None, None, None
    values = {
        element.tag.rsplit("}", 1)[-1]: (element.text or "").strip()
        for element in root.iter()
    }
    return values.get("Status"), values.get("ReferenceCode"), values.get("ErrorCode")


def _is_flex_report(payload: bytes) -> bool:
    try:
        root = ET.fromstring(payload)
    except ET.ParseError:
        return False
    if root.tag.rsplit("}", 1)[-1] != "FlexQueryResponse":
        return False
    return any(
        child.tag.rsplit("}", 1)[-1] == "FlexStatements"
        for child in root
    )


class FlexClient:
    def __init__(
        self,
        *,
        token: str,
        query_id: str,
        session: requests.Session | None = None,
        timeout: float = 60.0,
        poll_attempts: int = 30,
        poll_interval_seconds: float = 2.0,
        request_interval_seconds: float = 6.1,
        sleep: Callable[[float], None] = time.sleep,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        if not token.strip() or not query_id.strip():
            raise ValueError("IBKR Flex token and query ID are required")
        if poll_attempts < 1:
            raise ValueError("poll_attempts must be at least 1")
        self._token = token.strip()
        self._query_id = query_id.strip()
        self._session = session or requests.Session()
        self._timeout = timeout
        self._poll_attempts = poll_attempts
        self._poll_interval_seconds = poll_interval_seconds
        self._request_interval_seconds = request_interval_seconds
        self._sleep = sleep
        self._monotonic = monotonic
        self._last_request_at: float | None = None
        self._headers = {"User-Agent": "invest-copilot-fund-evidence/1.0"}

    def fetch(self, window: FlexWindow) -> bytes:
        reference = self._generate(window)
        for attempt in range(self._poll_attempts):
            response = self._request(
                "GetStatement",
                {"t": self._token, "q": reference, "v": "3"},
            )
            status, _, code = _response_status(response.content)
            if status == "Fail" and code in RETRYABLE_STATEMENT_CODES:
                if attempt + 1 < self._poll_attempts:
                    self._sleep(min(
                        self._poll_interval_seconds * (attempt + 1), 15.0
                    ))
                    continue
                raise FlexServiceError("retrieval", code)
            if status == "Fail":
                raise FlexServiceError("retrieval", code)
            if _is_flex_report(response.content):
                return response.content
            if attempt + 1 < self._poll_attempts:
                self._sleep(min(
                    self._poll_interval_seconds * (attempt + 1), 15.0
                ))
                continue
            raise FlexServiceError("retrieval_non_report", code)
        raise FlexServiceError("retrieval")

    def _generate(self, window: FlexWindow) -> str:
        params = {
            "t": self._token,
            "q": self._query_id,
            "v": "3",
            **window.params(),
        }
        response = self._request("SendRequest", params)
        status, reference, code = _response_status(response.content)
        if status != "Success" or not reference:
            raise FlexServiceError("generation", code)
        return reference

    def _request(self, operation: str, params: dict[str, str]):
        if self._last_request_at is not None:
            elapsed = self._monotonic() - self._last_request_at
            if elapsed < self._request_interval_seconds:
                self._sleep(self._request_interval_seconds - elapsed)
        try:
            response = self._session.get(
                f"{FLEX_BASE_URL}/{operation}",
                params=params,
                headers=self._headers,
                timeout=self._timeout,
            )
            self._last_request_at = self._monotonic()
            response.raise_for_status()
            return response
        except requests.RequestException as exc:
            raise FlexServiceError(operation.lower()) from exc

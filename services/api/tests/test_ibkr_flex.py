from datetime import date

import pytest
import requests

from app.integrations.ibkr.flex import (
    FlexClient, FlexServiceError, FlexWindow, partition_flex_windows,
)
from scripts.fetch_ibkr_flex_history import _owner_output_dir


class _Response:
    def __init__(self, content: bytes, status_code: int = 200):
        self.content = content
        self.status_code = status_code

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(str(self.status_code))


class _Session:
    def __init__(self, responses):
        self.responses = iter(responses)
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return next(self.responses)


def test_partition_flex_windows_never_exceeds_365_inclusive_days():
    windows = list(partition_flex_windows(
        date(2023, 1, 1), date(2024, 12, 31)
    ))
    assert windows == [
        FlexWindow(date(2023, 1, 1), date(2023, 12, 31)),
        FlexWindow(date(2024, 1, 1), date(2024, 12, 30)),
        FlexWindow(date(2024, 12, 31), date(2024, 12, 31)),
    ]
    assert all((window.end - window.start).days + 1 <= 365 for window in windows)


def test_flex_private_output_rejects_owner_path_escape():
    with pytest.raises(ValueError, match="outside private evidence workspace"):
        _owner_output_dir("../../outside")


def test_flex_client_generates_and_retrieves_without_leaking_token():
    session = _Session([
        _Response(b"<FlexStatementResponse><Status>Success</Status>"
                  b"<ReferenceCode>456</ReferenceCode></FlexStatementResponse>"),
        _Response(b"<FlexQueryResponse queryName='account-truth'>"
                  b"<FlexStatements count='1'><FlexStatement/>"
                  b"</FlexStatements></FlexQueryResponse>")
    ])
    client = FlexClient(
        token="secret-token", query_id="123", session=session,
        poll_interval_seconds=0, request_interval_seconds=0, sleep=lambda _: None,
    )
    payload = client.fetch(FlexWindow(date(2026, 1, 1), date(2026, 8, 4)))
    assert payload.startswith(b"<FlexQueryResponse")
    assert session.calls[0][1]["params"] == {
        "t": "secret-token", "q": "123", "v": "3",
        "fd": "20260101", "td": "20260804",
    }
    assert session.calls[1][1]["params"]["q"] == "456"
    assert session.calls[0][1]["headers"]["User-Agent"]


def test_flex_client_retries_generation_in_progress_then_fails_safely():
    pending = _Response(
        b"<FlexStatementResponse><Status>Fail</Status><ErrorCode>1019</ErrorCode>"
        b"<ErrorMessage>Statement generation in progress</ErrorMessage>"
        b"</FlexStatementResponse>"
    )
    session = _Session([
        _Response(b"<FlexStatementResponse><Status>Success</Status>"
                  b"<ReferenceCode>456</ReferenceCode></FlexStatementResponse>"),
        pending, pending,
    ])
    client = FlexClient(
        token="do-not-leak", query_id="123", session=session,
        poll_attempts=2, poll_interval_seconds=0, request_interval_seconds=0,
        sleep=lambda _: None,
    )
    with pytest.raises(FlexServiceError, match="IBKR code 1019") as exc:
        client.fetch(FlexWindow(date(2026, 1, 1), date(2026, 1, 2)))
    assert "do-not-leak" not in str(exc.value)


def test_flex_client_reads_namespaced_error_envelopes():
    session = _Session([
        _Response(b"<FlexStatementResponse xmlns='urn:ibkr:flex'>"
                  b"<Status>Fail</Status><ErrorCode>1015</ErrorCode>"
                  b"</FlexStatementResponse>"),
    ])
    client = FlexClient(token="do-not-leak", query_id="123", session=session)
    with pytest.raises(FlexServiceError, match="IBKR code 1015"):
        client.fetch(FlexWindow(date(2026, 1, 1), date(2026, 1, 2)))


def test_flex_client_retries_undocumented_non_report_envelope():
    session = _Session([
        _Response(b"<FlexStatementResponse><Status>Success</Status>"
                  b"<ReferenceCode>456</ReferenceCode></FlexStatementResponse>"),
        _Response(b"<FlexQueryResponse type='AF'><Status/><ErrorCode/>"
                  b"</FlexQueryResponse>"),
        _Response(b"<FlexQueryResponse type='AF'><FlexStatements count='1'>"
                  b"<FlexStatement/></FlexStatements></FlexQueryResponse>"),
    ])
    client = FlexClient(
        token="do-not-leak", query_id="123", session=session,
        poll_attempts=2, poll_interval_seconds=0, request_interval_seconds=0,
        sleep=lambda _: None,
    )
    payload = client.fetch(FlexWindow(date(2026, 1, 1), date(2026, 1, 2)))
    assert b"FlexStatements" in payload

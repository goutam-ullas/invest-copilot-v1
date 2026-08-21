from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone

import pytest
import requests

from scripts.acquire_transition_market_lineage_v1 import (
    ENDPOINTS,
    MAX_RESPONSE_BYTES,
    SYMBOL_STARTS,
    _rows,
    run_acquisition,
)


class _Response:
    def __init__(self, payload, status_code=200):
        self.content = json.dumps(payload, separators=(",", ":")).encode()
        self.status_code = status_code
        self.headers = {"content-type": "application/json"}


class _Session:
    def __init__(self, status_code=200):
        self.calls = []
        self.status_code = status_code

    def get(self, url, *, params, timeout, allow_redirects):
        self.calls.append((url, dict(params), timeout, allow_redirects))
        endpoint = url.rsplit("/", 1)[-1]
        if endpoint == "splits":
            payload = [{"date": "2020-01-02", "numerator": 2, "denominator": 1}]
        elif endpoint == "dividends-company":
            payload = [{"date": "2020-01-03", "dividend": 0.5}]
        else:
            payload = [{"date": "2020-01-04", "close": 100.0}]
        return _Response(payload, self.status_code)


def test_bounded_acquisition_writes_twelve_hash_bound_raw_files(tmp_path):
    session = _Session()
    result = run_acquisition(
        session=session,
        api_key="secret",
        output_dir=tmp_path / "run",
        fetched_at=datetime(2026, 8, 16, 12, tzinfo=timezone.utc),
    )
    assert len(session.calls) == len(SYMBOL_STARTS) * len(ENDPOINTS) == 12
    expected = [
        (symbol, endpoint_id)
        for symbol in SYMBOL_STARTS
        for endpoint_id in ENDPOINTS
    ]
    actual = [
        (params["symbol"], next(key for key, path in ENDPOINTS.items() if url.endswith(path)))
        for url, params, _timeout, redirects in session.calls
        if redirects is False
    ]
    assert actual == expected
    for url, params, timeout, redirects in session.calls:
        assert url.startswith("https://financialmodelingprep.com/stable/")
        assert timeout == 30 and redirects is False and params["apikey"] == "secret"
        if url.endswith(ENDPOINTS["prices"]):
            assert params["from"] == SYMBOL_STARTS[params["symbol"]]
            assert params["to"] == "2026-08-16"
        else:
            assert set(params) == {"symbol", "apikey"}
    assert result["request_count"] == 12
    assert all(record["status"] == "ACQUIRED" for record in result["records"])
    assert all("apikey" not in record["parameters_without_api_key"] for record in result["records"])
    for record in result["records"]:
        raw = (tmp_path / "run" / record["raw_file"]).read_bytes()
        assert hashlib.sha256(raw).hexdigest() == record["raw_sha256"]
    manifest = json.loads((tmp_path / "run" / "manifest.json").read_text())
    supplied = manifest.pop("manifest_sha256")
    canonical = json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode("ascii")
    assert hashlib.sha256(canonical).hexdigest() == supplied


def test_entitlement_failure_is_preserved_and_not_called_empty(tmp_path):
    result = run_acquisition(
        session=_Session(status_code=403),
        api_key="secret",
        output_dir=tmp_path / "run",
        fetched_at=datetime(2026, 8, 16, tzinfo=timezone.utc),
    )
    assert {record["status"] for record in result["records"]} == {"ENTITLEMENT_BLOCKED"}


def test_requires_key_timezone_and_response_cap(tmp_path):
    with pytest.raises(ValueError, match="FMP_API_KEY"):
        run_acquisition(
            session=_Session(), api_key="", output_dir=tmp_path / "a",
            fetched_at=datetime(2026, 8, 16, tzinfo=timezone.utc),
        )
    with pytest.raises(ValueError, match="timezone"):
        run_acquisition(
            session=_Session(), api_key="x", output_dir=tmp_path / "b",
            fetched_at=datetime(2026, 8, 16),
        )

    class HugeSession(_Session):
        def get(self, url, *, params, timeout, allow_redirects):
            response = _Response([])
            response.content = b"x" * (MAX_RESPONSE_BYTES + 1)
            return response

    with pytest.raises(ValueError, match="exceeds cap"):
        run_acquisition(
            session=HugeSession(), api_key="x", output_dir=tmp_path / "c",
            fetched_at=datetime(2026, 8, 16, tzinfo=timezone.utc),
        )
    assert not (tmp_path / "c").exists()


def test_malformed_rows_redirects_network_failures_and_secret_echo_fail_closed(tmp_path):
    class Cases(_Session):
        def get(self, url, *, params, timeout, allow_redirects):
            assert allow_redirects is False
            symbol = params["symbol"]
            if symbol == "SPY":
                return _Response([{"error": "limit reached"}])
            if symbol == "GLD":
                return _Response([], status_code=302)
            if symbol == "DBC":
                raise requests.Timeout(f"https://example.invalid?apikey={params['apikey']}")
            return _Response({"echo": params["apikey"]})

    result = run_acquisition(
        session=Cases(), api_key="do-not-store", output_dir=tmp_path / "run",
        fetched_at=datetime(2026, 8, 16, tzinfo=timezone.utc),
    )
    statuses = {record["status"] for record in result["records"]}
    assert {"SCHEMA_INVALID", "REDIRECT_BLOCKED", "NETWORK_FAILED", "SECRET_ECHO_BLOCKED"} <= statuses
    assert "do-not-store" not in (tmp_path / "run" / "manifest.json").read_text()
    assert not any("efa-" in path.name for path in (tmp_path / "run").iterdir())


def test_existing_output_is_rejected_before_any_request(tmp_path):
    output = tmp_path / "run"
    output.mkdir()
    session = _Session()
    with pytest.raises(ValueError, match="already exists"):
        run_acquisition(
            session=session, api_key="x", output_dir=output,
            fetched_at=datetime(2026, 8, 16, tzinfo=timezone.utc),
        )
    assert session.calls == []


@pytest.mark.parametrize(
    ("endpoint", "row"),
    [
        ("prices", {"date": "not-a-date", "close": 1}),
        ("prices", {"date": "2020-01-01", "close": float("nan")}),
        ("prices", {"date": "2020-01-01", "close": float("inf")}),
        ("prices", {"date": "2020-01-01", "close": True}),
        ("distributions", {"date": "2020-01-01", "dividend": False}),
        ("splits", {"date": "2020-01-01", "numerator": 2, "denominator": float("inf")}),
    ],
)
def test_endpoint_schema_rejects_invalid_dates_nonfinite_and_boolean_values(endpoint, row):
    with pytest.raises(ValueError):
        _rows([row], endpoint)


def test_mixed_valid_and_invalid_rows_are_rejected():
    with pytest.raises(ValueError):
        _rows([
            {"date": "2020-01-01", "close": 1.0},
            {"date": "2020-01-02", "close": "nan"},
        ], "prices")


def test_invalid_json_and_http_500_are_classified(tmp_path):
    class BadResponse:
        content = b"not-json"
        status_code = 200
        headers = {"content-type": "text/plain"}

    class BadSession(_Session):
        def __init__(self):
            self.calls = []

        def get(self, url, *, params, timeout, allow_redirects):
            self.calls.append(url)
            if len(self.calls) == 1:
                return BadResponse()
            return _Response({"error": "failure"}, status_code=500)

    result = run_acquisition(
        session=BadSession(), api_key="x", output_dir=tmp_path / "run",
        fetched_at=datetime(2026, 8, 16, tzinfo=timezone.utc),
    )
    statuses = [record["status"] for record in result["records"]]
    assert statuses[0] == "INVALID_JSON"
    assert set(statuses[1:]) == {"HTTP_FAILED"}


def test_late_failure_removes_staging_and_publishes_no_namespace(tmp_path):
    class LateHuge(_Session):
        def get(self, url, *, params, timeout, allow_redirects):
            self.calls.append(url)
            if len(self.calls) == 5:
                response = _Response([])
                response.content = b"x" * (MAX_RESPONSE_BYTES + 1)
                return response
            return super().get(
                url, params=params, timeout=timeout, allow_redirects=allow_redirects
            )

    with pytest.raises(ValueError, match="exceeds cap"):
        run_acquisition(
            session=LateHuge(), api_key="x", output_dir=tmp_path / "run",
            fetched_at=datetime(2026, 8, 16, tzinfo=timezone.utc),
        )
    assert not (tmp_path / "run").exists()
    assert not list(tmp_path.glob(".run-*"))


def test_repeated_identical_inputs_have_identical_manifest_hashes(tmp_path):
    timestamp = datetime(2026, 8, 16, tzinfo=timezone.utc)
    first = run_acquisition(
        session=_Session(), api_key="x", output_dir=tmp_path / "one", fetched_at=timestamp,
    )
    second = run_acquisition(
        session=_Session(), api_key="x", output_dir=tmp_path / "two", fetched_at=timestamp,
    )
    assert first["manifest_sha256"] == second["manifest_sha256"]

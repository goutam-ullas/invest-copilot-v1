from __future__ import annotations

import hashlib
import json
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest

from scripts import acquire_pmo1_science_v1 as acquisition


def _transport(url: str, _timeout: float):
    parsed = urlparse(url)
    query = parse_qs(parsed.query)
    assert query.pop("api_key") == ["secret-test-key"]
    series = query["series_id"][0]
    if parsed.path.endswith("/series"):
        rows = [{"id": series, "title": f"Synthetic {series}"}]
        return 200, {"content-type": "application/json"}, json.dumps({"seriess": rows}).encode()
    offset = int(query["offset"][0])
    if parsed.path.endswith("/series/vintagedates"):
        rows = ["2020-01-01", "2020-02-01"]
        key = "vintage_dates"
    else:
        rows = [
            {"date": "2019-12-01", "value": "1", "realtime_start": "2020-01-01", "realtime_end": "9999-12-31"},
            {"date": "2020-01-01", "value": "2", "realtime_start": "2020-02-01", "realtime_end": "9999-12-31"},
        ]
        key = "observations"
    page = rows[offset:]
    return 200, {"content-type": "application/json"}, json.dumps({"count": len(rows), key: page}).encode()


def test_acquisition_writes_exactly_five_secret_free_data_files(tmp_path: Path):
    root = tmp_path / "run"
    result = acquisition.acquire_once(root, "secret-test-key", transport=_transport, minimum_interval=0)

    assert result["data_file_count"] == 5
    data_files = sorted(root.glob("[0-9][0-9]-*.json"))
    assert len(data_files) == 5
    assert [json.loads(path.read_text())["series_id"] for path in data_files] == list(acquisition.SERIES)
    assert "secret-test-key" not in "".join(path.read_text() for path in root.iterdir())
    for row in result["files"]:
        data = (root / row["path"]).read_bytes()
        assert row["bytes"] == len(data)
        assert row["sha256"] == hashlib.sha256(data).hexdigest()


def test_existing_attempt_directory_prevents_retry(tmp_path: Path):
    root = tmp_path / "run"
    acquisition.acquire_once(root, "secret-test-key", transport=_transport, minimum_interval=0)
    with pytest.raises(FileExistsError):
        acquisition.acquire_once(root, "secret-test-key", transport=_transport, minimum_interval=0)


def test_provider_failure_is_terminal_and_records_failure(tmp_path: Path):
    def broken(_url: str, _timeout: float):
        return 500, {}, b"failure"

    root = tmp_path / "run"
    with pytest.raises(acquisition.AcquisitionError, match="HTTP 500"):
        acquisition.acquire_once(root, "secret-test-key", transport=broken, minimum_interval=0)
    assert (root / "attempt.json").exists()
    failure = json.loads((root / "failure.json").read_text())
    assert failure["status"] == "failed_no_retry"
    assert failure["request_count"] == 1


def test_transport_failure_redacts_api_key(tmp_path: Path):
    def broken(url: str, _timeout: float):
        raise RuntimeError(f"failed request: {url}")

    root = tmp_path / "run"
    with pytest.raises(RuntimeError):
        acquisition.acquire_once(root, "secret-test-key", transport=broken, minimum_interval=0)
    failure_text = (root / "failure.json").read_text()
    assert "secret-test-key" not in failure_text
    assert "[REDACTED]" in failure_text
    assert json.loads(failure_text)["request_count"] == 1


def test_malformed_observation_row_fails_closed(tmp_path: Path):
    def malformed(url: str, timeout: float):
        status, headers, body = _transport(url, timeout)
        if urlparse(url).path.endswith("/series/observations"):
            body = json.dumps({"count": 1, "observations": [{"date": "2020-01-01"}]}).encode()
        return status, headers, body

    with pytest.raises(acquisition.AcquisitionError, match="observation schema"):
        acquisition.acquire_once(tmp_path / "run", "secret-test-key", transport=malformed, minimum_interval=0)

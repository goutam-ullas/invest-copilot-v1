"""Acquire the five preregistered PMO1 ALFRED vintage files exactly once."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import sys
import time
from typing import Any, Callable, Mapping
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.audit_starting_portfolio import _ensure_env  # noqa: E402


ROOT = Path(__file__).resolve().parents[3]
OUTPUT_DIR = ROOT / "services/api/private/pmo1-science-v1"
PREREGISTRATION = ROOT / "docs/fund/pmo1-science-preregistration-v1-2026-08-14.md"
FRED_BASE_URL = "https://api.stlouisfed.org/fred"
SERIES = ("BAMLH0A0HYM2", "CPIAUCSL", "DGS10", "INDPRO", "T10YIE")
REALTIME_START = "1776-07-04"
REALTIME_END = "2026-08-14"
OBSERVATION_START = "1900-01-01"
OBSERVATION_END = "2026-08-14"
MINIMUM_REQUEST_INTERVAL_SECONDS = 0.7


class AcquisitionError(RuntimeError):
    pass


Transport = Callable[[str, float], tuple[int, Mapping[str, str], bytes]]


def canonical_bytes(value: object) -> bytes:
    return json.dumps(
        value, allow_nan=False, ensure_ascii=True, sort_keys=True,
        separators=(",", ":"),
    ).encode("ascii") + b"\n"


def sha256(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def default_transport(url: str, timeout: float) -> tuple[int, Mapping[str, str], bytes]:
    request = Request(url, headers={"User-Agent": "invest-copilot-pmo1-science/1"})
    try:
        with urlopen(request, timeout=timeout) as response:  # noqa: S310
            return response.status, dict(response.headers.items()), response.read()
    except HTTPError as exc:
        body = exc.read(4096)
        raise AcquisitionError(f"FRED HTTP {exc.code}: {body[:200]!r}") from exc
    except URLError as exc:
        raise AcquisitionError(f"FRED transport failure: {exc.reason}") from exc


class Client:
    def __init__(
        self,
        api_key: str,
        *,
        transport: Transport = default_transport,
        timeout: float = 180.0,
        minimum_interval: float = MINIMUM_REQUEST_INTERVAL_SECONDS,
    ) -> None:
        if not api_key:
            raise AcquisitionError("FRED_API_KEY is required")
        self._api_key = api_key
        self._transport = transport
        self._timeout = timeout
        self._minimum_interval = minimum_interval
        self._last_request: float | None = None
        self.request_count = 0

    def _request(self, route: str, params: Mapping[str, object]) -> tuple[str, Mapping[str, Any]]:
        public = {key: value for key, value in params.items() if value is not None}
        public["file_type"] = "json"
        public_url = f"{FRED_BASE_URL}/{route}?{urlencode(sorted(public.items()))}"
        secret_url = f"{public_url}&api_key={self._api_key}"
        now = time.monotonic()
        if self._last_request is not None:
            time.sleep(max(0.0, self._minimum_interval - (now - self._last_request)))
        self.request_count += 1
        status, _headers, body = self._transport(secret_url, self._timeout)
        self._last_request = time.monotonic()
        if status != 200:
            raise AcquisitionError(f"FRED HTTP {status}")
        try:
            payload = json.loads(body)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise AcquisitionError("FRED returned invalid JSON") from exc
        if not isinstance(payload, Mapping) or "error_code" in payload:
            raise AcquisitionError("FRED returned an error payload")
        return public_url, payload

    def paginated(
        self,
        route: str,
        key: str,
        params: Mapping[str, object],
        *,
        limit: int,
    ) -> tuple[list[str], list[object]]:
        offset = 0
        expected_count: int | None = None
        urls: list[str] = []
        rows: list[object] = []
        while expected_count is None or offset < expected_count:
            url, payload = self._request(route, {**params, "limit": limit, "offset": offset})
            page = payload.get(key)
            count = payload.get("count")
            if not isinstance(page, list) or isinstance(count, bool):
                raise AcquisitionError(f"FRED {key} page schema differs")
            try:
                parsed_count = int(count)
            except (TypeError, ValueError) as exc:
                raise AcquisitionError(f"FRED {key} count differs") from exc
            if parsed_count < 0 or (expected_count is not None and parsed_count != expected_count):
                raise AcquisitionError(f"FRED {key} pagination count changed")
            expected_count = parsed_count
            urls.append(url)
            rows.extend(page)
            if not page:
                break
            offset += len(page)
        if expected_count is None or len(rows) != expected_count:
            raise AcquisitionError(f"FRED {key} pagination incomplete")
        return urls, rows


def _write_new(path: Path, value: object, *, mode: int = 0o600) -> dict[str, object]:
    data = canonical_bytes(value)
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
    except Exception:
        path.unlink(missing_ok=True)
        raise
    return {"path": path.name, "bytes": len(data), "sha256": sha256(data)}


def _series_file(client: Client, series_id: str) -> dict[str, object]:
    metadata_url, metadata_payload = client._request(
        "series",
        {"series_id": series_id, "realtime_start": REALTIME_START, "realtime_end": REALTIME_END},
    )
    metadata = metadata_payload.get("seriess")
    if not isinstance(metadata, list):
        raise AcquisitionError("FRED seriess schema differs")
    vintage_urls, vintages = client.paginated(
        "series/vintagedates", "vintage_dates",
        {"series_id": series_id, "realtime_start": REALTIME_START, "realtime_end": REALTIME_END, "sort_order": "asc"},
        limit=10_000,
    )
    observation_urls, observations = client.paginated(
        "series/observations", "observations",
        {
            "series_id": series_id,
            "realtime_start": REALTIME_START,
            "realtime_end": REALTIME_END,
            "observation_start": OBSERVATION_START,
            "observation_end": OBSERVATION_END,
            "output_type": 1,
            "sort_order": "asc",
        },
        limit=100_000,
    )
    if len(metadata) != 1 or not vintages or not observations:
        raise AcquisitionError(f"FRED returned incomplete evidence for {series_id}")
    required = {"date", "value", "realtime_start", "realtime_end"}
    if any(not isinstance(row, Mapping) or not required.issubset(row) for row in observations):
        raise AcquisitionError(f"FRED observation schema differs for {series_id}")
    return {
        "schema_version": "1.0",
        "series_id": series_id,
        "source": "ALFRED",
        "request_urls": [metadata_url] + vintage_urls + observation_urls,
        "metadata": metadata[0],
        "vintage_dates": vintages,
        "observations": observations,
    }


def acquire_once(
    output_dir: Path,
    api_key: str,
    *,
    transport: Transport = default_transport,
    minimum_interval: float = MINIMUM_REQUEST_INTERVAL_SECONDS,
) -> dict[str, object]:
    output_dir.mkdir(parents=True, mode=0o700, exist_ok=False)
    script_bytes = Path(__file__).read_bytes()
    preregistration_bytes = PREREGISTRATION.read_bytes()
    attempt = {
        "schema_version": "1.0",
        "status": "started",
        "series": list(SERIES),
        "parameters": {
            "realtime_start": REALTIME_START,
            "realtime_end": REALTIME_END,
            "observation_start": OBSERVATION_START,
            "observation_end": OBSERVATION_END,
            "output_type": 1,
        },
        "implementation_sha256": sha256(script_bytes),
        "preregistration_sha256": sha256(preregistration_bytes),
        "authority": "raw_ALFRED_acquisition_only_no_features_scoring_or_portfolio_action",
    }
    _write_new(output_dir / "attempt.json", attempt)
    client = Client(api_key, transport=transport, minimum_interval=minimum_interval)
    files: list[dict[str, object]] = []
    try:
        for ordinal, series_id in enumerate(SERIES, start=1):
            payload = _series_file(client, series_id)
            files.append(_write_new(output_dir / f"{ordinal:02d}-{series_id}.json", payload))
        manifest = {
            "schema_version": "1.0",
            "status": "complete",
            "series": list(SERIES),
            "data_file_count": len(files),
            "files": files,
            "request_count": client.request_count,
            "authority": "research_source_evidence_only",
        }
        _write_new(output_dir / "manifest.json", manifest)
        return manifest
    except Exception as exc:
        _write_new(
            output_dir / "failure.json",
            {
                "schema_version": "1.0",
                "status": "failed_no_retry",
                "completed_data_files": len(files),
                "request_count": client.request_count,
                "error_type": type(exc).__name__,
                "error": str(exc).replace(api_key, "[REDACTED]")[:500],
            },
        )
        raise


def main() -> None:
    _ensure_env()
    manifest = acquire_once(OUTPUT_DIR, os.getenv("FRED_API_KEY", "").strip())
    print(json.dumps(manifest, sort_keys=True))


if __name__ == "__main__":
    main()

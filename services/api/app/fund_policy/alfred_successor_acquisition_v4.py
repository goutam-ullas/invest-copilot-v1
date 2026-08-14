"""Bounded successor acquisition using verified v3 lineage and all-vintage states."""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence
from urllib.parse import urlencode

import requests
from sqlalchemy import text

from app.fund_policy.alfred_successor_reconstruction_v4 import (
    ACQUISITION_CUTOFF,
    APPROVED_SERIES,
    CONNECT_TIMEOUT_SECONDS,
    INITIAL_DGS10_VINTAGE_UNIT,
    MAXIMUM_ATTEMPTS,
    READ_TIMEOUT_SECONDS,
    RESPONSE_HARD_CAP_BYTES,
    RETRY_DELAYS_SECONDS,
    V3_BATCH_ID,
    V3_MANIFEST_HASH,
    V3_REPLAY_SHA256,
    ZERO_AUTHORITY,
    PrivateStagingStore,
    SuccessorReconstructionError,
    decade_partitions,
    deduplicate_output4_chunks,
    reconcile_series,
    sha256_bytes,
    sha256_file,
    split_observation_interval,
    split_vintage_dates,
    validate_vintage_universe,
)
from app.fund_policy.raw_source_archive import (
    build_raw_source_manifest,
    build_raw_source_package,
    canonical_archive_entry,
    canonical_bytes,
    verify_stored_raw_source_archive,
)


FRED_BASE_URL = "https://api.stlouisfed.org/fred"
RESEARCH_PROFILE_ID = "pilot_project_owner_personal_fund"
OBSERVATION_LIMIT = 100_000
MINIMUM_REQUEST_INTERVAL_SECONDS = 0.6
OUTPUT_CHUNK_SIZE = {2: 100, 3: 50, 4: 500}
OUTPUT_CHUNK_SIZE[1] = 500


class RetryableUnitError(RuntimeError):
    pass


class ResponseTooLargeError(RetryableUnitError):
    pass


@dataclass(frozen=True)
class AcquiredPayload:
    logical_name: str
    canonical_url: str
    retrieved_at: str
    content_type: str
    response_bytes: bytes
    response_metadata: Mapping[str, Any]


@dataclass(frozen=True)
class OutputChunk:
    vintage_group_index: int
    observation_partition_index: int
    vintage_dates: tuple[str, ...]
    observation_start: str
    observation_end: str
    rows: tuple[Mapping[str, Any], ...]


def _merge_dynamic_rows(
    rows: Sequence[Mapping[str, Any]], *, require_disjoint_dates: bool = False
) -> list[Mapping[str, Any]]:
    merged: dict[str, dict[str, Any]] = {}
    for supplied in rows:
        row = dict(supplied)
        observed = str(row.get("date") or "")
        if len(observed) != 10:
            raise SuccessorReconstructionError("dynamic row has invalid observation date")
        if require_disjoint_dates and observed in merged:
            raise SuccessorReconstructionError("observation partitions overlap")
        target = merged.setdefault(observed, {"date": observed})
        for key, value in row.items():
            if key == "date":
                continue
            if key in target and target[key] != value:
                raise SuccessorReconstructionError("dynamic overlap cells differ")
            target[key] = value
    return [merged[key] for key in sorted(merged)]


def _merge_interval_rows(rows: Sequence[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    merged: dict[tuple[str, str, str], dict[str, Any]] = {}
    for supplied in rows:
        row = dict(supplied)
        key = (
            str(row.get("date") or ""),
            str(row.get("realtime_start") or ""),
            str(row.get("realtime_end") or ""),
        )
        if key in merged and merged[key] != row:
            raise SuccessorReconstructionError("conflicting output-type-1 interval")
        merged[key] = row
    return [merged[key] for key in sorted(merged)]


def normalize_metadata_regimes(
    rows: Sequence[Mapping[str, Any]],
) -> tuple[list[dict[str, Any]], str, str]:
    if not rows:
        raise SuccessorReconstructionError("predecessor series metadata is empty")
    normalized = [dict(row) for row in rows]
    ordered = sorted(normalized, key=lambda row: str(row.get("realtime_start") or ""))
    if ordered != normalized:
        raise SuccessorReconstructionError("metadata regimes are out of order")
    previous_end: str | None = None
    observation_starts: list[str] = []
    observation_ends: list[str] = []
    for row in ordered:
        realtime_start = str(row.get("realtime_start") or "")
        realtime_end = str(row.get("realtime_end") or "")
        observation_start = str(row.get("observation_start") or "")
        observation_end = str(row.get("observation_end") or "")
        try:
            for supplied in (
                realtime_start,
                realtime_end,
                observation_start,
                observation_end,
            ):
                datetime.strptime(supplied, "%Y-%m-%d")
        except ValueError as exc:
            raise SuccessorReconstructionError("metadata regime has invalid date") from exc
        if realtime_end < realtime_start or observation_end < observation_start:
            raise SuccessorReconstructionError("metadata regime range is reversed")
        if previous_end is not None and realtime_start <= previous_end:
            raise SuccessorReconstructionError("metadata real-time regimes overlap")
        previous_end = realtime_end
        observation_starts.append(observation_start)
        observation_ends.append(observation_end)
    if ordered[-1].get("realtime_end") != ACQUISITION_CUTOFF:
        raise SuccessorReconstructionError("metadata regimes do not reach frozen cutoff")
    return ordered, min(observation_starts), min(max(observation_ends), ACQUISITION_CUTOFF)


def _canonical_url(route: str, params: Mapping[str, Any]) -> str:
    public = {key: value for key, value in params.items() if value is not None}
    public["file_type"] = "json"
    return f"{FRED_BASE_URL}/{route}?{urlencode(sorted(public.items()))}"


def _response_headers(response: requests.Response) -> dict[str, str]:
    return {
        key.lower(): value
        for key, value in response.headers.items()
        if key.lower()
        in {
            "content-type",
            "content-encoding",
            "content-length",
            "date",
            "etag",
            "last-modified",
            "retry-after",
        }
    }


class SuccessorHttpClient:
    def __init__(
        self,
        api_key: str,
        *,
        staging: PrivateStagingStore,
        session: requests.Session | None = None,
        sleep: Callable[[float], None] = time.sleep,
        now: Callable[[], datetime] | None = None,
        minimum_request_interval_seconds: float = MINIMUM_REQUEST_INTERVAL_SECONDS,
    ) -> None:
        if not api_key:
            raise SuccessorReconstructionError("FRED_API_KEY is required")
        self.api_key = api_key
        self.staging = staging
        self.session = session or requests.Session()
        self.sleep = sleep
        self.now = now or (lambda: datetime.now(timezone.utc))
        self.minimum_request_interval_seconds = minimum_request_interval_seconds
        self._last_request_monotonic: float | None = None
        self.captures: list[AcquiredPayload] = []

    def _pace(self) -> None:
        current = time.monotonic()
        if self._last_request_monotonic is not None:
            remaining = self.minimum_request_interval_seconds - (current - self._last_request_monotonic)
            if remaining > 0:
                self.sleep(remaining)

    def _capture(
        self,
        logical_name: str,
        canonical_url: str,
        response_bytes: bytes,
        metadata: Mapping[str, Any],
        content_type: str,
    ) -> None:
        staged = self.staging.load(logical_name, canonical_url=canonical_url)
        if staged is not None:
            stored_response, stored_sidecar = staged
            if stored_response != response_bytes:
                raise SuccessorReconstructionError("staged capture bytes differ")
            self.captures.append(
                AcquiredPayload(
                    logical_name=logical_name,
                    canonical_url=canonical_url,
                    retrieved_at=str(stored_sidecar.get("retrieved_at") or ""),
                    content_type=str(stored_sidecar.get("content_type") or content_type),
                    response_bytes=stored_response,
                    response_metadata=dict(stored_sidecar.get("response_metadata") or {}),
                )
            )
            return
        retrieved_at = self.now().astimezone(timezone.utc).isoformat()
        sidecar = {
            "logical_name": logical_name,
            "canonical_url": canonical_url,
            "retrieved_at": retrieved_at,
            "content_type": content_type,
            "response_metadata": dict(metadata),
        }
        self.staging.write_once(logical_name, response_bytes, sidecar)
        self.captures.append(
            AcquiredPayload(
                logical_name=logical_name,
                canonical_url=canonical_url,
                retrieved_at=retrieved_at,
                content_type=content_type,
                response_bytes=response_bytes,
                response_metadata=dict(metadata),
            )
        )

    def request_json(
        self, route: str, params: Mapping[str, Any], logical_name: str
    ) -> Mapping[str, Any]:
        public = {key: value for key, value in params.items() if value is not None}
        public["file_type"] = "json"
        canonical_url = _canonical_url(route, public)
        staged = self.staging.load(logical_name, canonical_url=canonical_url)
        if staged is not None:
            raw, sidecar = staged
            try:
                payload = json.loads(raw)
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise SuccessorReconstructionError("staged success response is not JSON") from exc
            metadata = sidecar.get("response_metadata") or {}
            if metadata.get("status_code") != 200 or payload.get("error_code"):
                raise SuccessorReconstructionError("staged unit is not a valid success response")
            self.captures.append(
                AcquiredPayload(
                    logical_name=logical_name,
                    canonical_url=canonical_url,
                    retrieved_at=str(sidecar.get("retrieved_at") or ""),
                    content_type=str(sidecar.get("content_type") or "application/json"),
                    response_bytes=raw,
                    response_metadata=dict(metadata),
                )
            )
            return payload
        last_error = "request_failed"
        for attempt in range(1, MAXIMUM_ATTEMPTS + 1):
            response: requests.Response | None = None
            try:
                self._pace()
                response = self.session.get(
                    f"{FRED_BASE_URL}/{route}",
                    params={**public, "api_key": self.api_key},
                    headers={"Accept-Encoding": "identity"},
                    timeout=(CONNECT_TIMEOUT_SECONDS, READ_TIMEOUT_SECONDS),
                )
                self._last_request_monotonic = time.monotonic()
                raw = bytes(response.content)
                headers = _response_headers(response)
                metadata = {
                    "status_code": response.status_code,
                    "attempt": attempt,
                    "headers": headers,
                    "content_sha256": sha256_bytes(raw),
                }
                if len(raw) > RESPONSE_HARD_CAP_BYTES:
                    self._capture(
                        f"{logical_name}.attempt-{attempt}.oversize-{sha256_bytes(raw)[:12]}",
                        canonical_url,
                        raw,
                        {**metadata, "oversize": True},
                        headers.get("content-type", "application/octet-stream"),
                    )
                    raise ResponseTooLargeError("response exceeded frozen hard cap")
                retryable_status = response.status_code == 429 or 500 <= response.status_code <= 599
                if retryable_status:
                    self._capture(
                        f"{logical_name}.attempt-{attempt}.http-{response.status_code}.{sha256_bytes(raw)[:12]}.error",
                        canonical_url,
                        raw,
                        {**metadata, "provider_error": True},
                        headers.get("content-type", "application/octet-stream"),
                    )
                    last_error = f"HTTP_{response.status_code}"
                    if attempt < MAXIMUM_ATTEMPTS:
                        retry_after = headers.get("retry-after")
                        try:
                            delay = min(max(float(retry_after), 0.0), 120.0) if retry_after else RETRY_DELAYS_SECONDS[attempt - 1]
                        except ValueError:
                            delay = RETRY_DELAYS_SECONDS[attempt - 1]
                        self.sleep(delay)
                        continue
                    raise RetryableUnitError(last_error)
                if response.status_code != 200:
                    self._capture(
                        f"{logical_name}.attempt-{attempt}.http-{response.status_code}.{sha256_bytes(raw)[:12]}.error",
                        canonical_url,
                        raw,
                        {**metadata, "provider_error": True},
                        headers.get("content-type", "application/octet-stream"),
                    )
                    raise SuccessorReconstructionError(f"nonretryable provider response:{response.status_code}")
                declared_length = headers.get("content-length")
                if declared_length is not None:
                    try:
                        length_matches = int(declared_length) == len(raw)
                    except ValueError:
                        length_matches = False
                    if not length_matches:
                        self._capture(
                            f"{logical_name}.attempt-{attempt}.content-length-rejected-{sha256_bytes(raw)[:12]}",
                            canonical_url,
                            raw,
                            {**metadata, "rejection_category": "content_length_mismatch"},
                            headers.get("content-type", "application/octet-stream"),
                        )
                        raise SuccessorReconstructionError("provider content length mismatch")
                if headers.get("content-encoding", "identity").lower() not in {"", "identity"}:
                    self._capture(
                        f"{logical_name}.attempt-{attempt}.compressed-rejected-{sha256_bytes(raw)[:12]}",
                        canonical_url,
                        raw,
                        {**metadata, "rejection_category": "compressed_success_response"},
                        headers.get("content-type", "application/octet-stream"),
                    )
                    raise SuccessorReconstructionError("compressed response violates exact-byte contract")
                try:
                    payload = json.loads(raw)
                except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                    self._capture(
                        f"{logical_name}.attempt-{attempt}.malformed-json-{sha256_bytes(raw)[:12]}",
                        canonical_url,
                        raw,
                        {**metadata, "rejection_category": "malformed_json_success_response"},
                        headers.get("content-type", "application/octet-stream"),
                    )
                    raise SuccessorReconstructionError("provider success response is not JSON") from exc
                if payload.get("error_code"):
                    self._capture(
                        f"{logical_name}.attempt-{attempt}.semantic-error-{sha256_bytes(raw)[:12]}",
                        canonical_url,
                        raw,
                        {**metadata, "rejection_category": "provider_semantic_error"},
                        headers.get("content-type", "application/json"),
                    )
                    raise SuccessorReconstructionError("provider returned semantic error")
                self._capture(
                    logical_name,
                    canonical_url,
                    raw,
                    metadata,
                    headers.get("content-type", "application/json"),
                )
                return payload
            except (requests.ConnectTimeout, requests.ReadTimeout, requests.ConnectionError) as exc:
                last_error = type(exc).__name__
                self._capture(
                    f"{logical_name}.attempt-{attempt}.transport-{last_error}.error",
                    canonical_url,
                    b"",
                    {
                        "status_code": None,
                        "attempt": attempt,
                        "transport_error_class": last_error,
                        "content_sha256": sha256_bytes(b""),
                    },
                    "application/octet-stream",
                )
                if attempt < MAXIMUM_ATTEMPTS:
                    self.sleep(RETRY_DELAYS_SECONDS[attempt - 1])
                    continue
                raise RetryableUnitError(last_error) from exc
        raise RetryableUnitError(last_error)


def _validate_observation_payload(
    payload: Mapping[str, Any],
    *,
    output_type: int,
    series_id: str,
    requested_vintages: Sequence[str],
    observation_start: str,
    observation_end: str,
) -> tuple[Mapping[str, Any], ...]:
    if not requested_vintages:
        raise SuccessorReconstructionError("response validation requires vintage dates")
    required_top_level = {
        "realtime_start",
        "realtime_end",
        "observation_start",
        "observation_end",
        "units",
        "output_type",
        "file_type",
        "order_by",
        "sort_order",
        "count",
        "offset",
        "limit",
        "observations",
    }
    if set(payload) != required_top_level:
        raise SuccessorReconstructionError("observation response top-level field set mismatch")
    expected_top_level = {
        "realtime_start": requested_vintages[0],
        "realtime_end": requested_vintages[-1],
        "observation_start": observation_start,
        "observation_end": observation_end,
        "units": "lin",
        "output_type": output_type,
        "file_type": "json",
        "sort_order": "asc",
    }
    for key, expected in expected_top_level.items():
        if payload[key] != expected:
            raise SuccessorReconstructionError(f"observation response contract mismatch:{key}")
    if payload["order_by"] != "observation_date":
        raise SuccessorReconstructionError("observation response order_by mismatch")
    if (
        isinstance(payload["count"], bool)
        or not isinstance(payload["count"], int)
        or isinstance(payload["offset"], bool)
        or not isinstance(payload["offset"], int)
        or isinstance(payload["limit"], bool)
        or not isinstance(payload["limit"], int)
    ):
        raise SuccessorReconstructionError("observation response pagination types are invalid")
    rows = payload["observations"]
    if not isinstance(rows, list):
        raise SuccessorReconstructionError("provider observations is not a list")
    if any(not isinstance(row, Mapping) for row in rows):
        raise SuccessorReconstructionError("provider observation row is not a mapping")
    count = payload["count"]
    limit = payload["limit"]
    offset = payload["offset"]
    if offset != 0 or count < 0 or count > limit or limit != OBSERVATION_LIMIT:
        raise SuccessorReconstructionError("observation response has invalid count, limit or offset")
    if output_type in (1, 2) and len(rows) != count:
        raise SuccessorReconstructionError("complete response row count differs from provider count")
    if output_type in (3, 4) and len(rows) > count:
        raise SuccessorReconstructionError("sparse row count exceeds provider observation universe")
    observed = [str(row.get("date") or "") for row in rows]
    if observed != sorted(observed):
        raise SuccessorReconstructionError("response observation dates are out of order")
    if output_type != 1 and len(observed) != len(set(observed)):
        raise SuccessorReconstructionError("response observation dates are duplicated")
    if any(item < observation_start or item > observation_end for item in observed):
        raise SuccessorReconstructionError("response observation date is outside request interval")
    if output_type in (2, 3):
        expected_columns = {
            f"{series_id}_{vintage.replace('-', '')}" for vintage in requested_vintages
        }
        for row in rows:
            supplied_columns = set(row) - {"date"}
            if supplied_columns - expected_columns:
                raise SuccessorReconstructionError("dynamic response contains unrequested column")
            if output_type == 2 and supplied_columns != expected_columns:
                raise SuccessorReconstructionError("output-type-2 row lacks requested vintage columns")
    elif output_type == 1:
        allowed_columns = {"date", "realtime_start", "realtime_end", "value"}
        normalized_rows: list[dict[str, Any]] = []
        interval_identities: set[tuple[str, str, str]] = set()
        for row in rows:
            if set(row) - allowed_columns:
                raise SuccessorReconstructionError("output-type-1 row has unexpected fields")
            if not {"date", "realtime_start", "realtime_end", "value"}.issubset(row):
                raise SuccessorReconstructionError("output-type-1 row lacks required fields")
            normalized = dict(row)
            if normalized["realtime_end"] in (None, "", ".", "#NA"):
                normalized["realtime_end"] = "9999-12-31"
            observed_date = str(normalized["date"])
            realtime_start = str(normalized["realtime_start"])
            realtime_end = str(normalized["realtime_end"])
            try:
                for supplied in (observed_date, realtime_start, realtime_end):
                    datetime.strptime(supplied, "%Y-%m-%d")
            except ValueError as exc:
                raise SuccessorReconstructionError("output-type-1 interval date is invalid") from exc
            if realtime_end < realtime_start:
                raise SuccessorReconstructionError("output-type-1 interval range is reversed")
            identity = (observed_date, realtime_start, realtime_end)
            if identity in interval_identities:
                raise SuccessorReconstructionError("output-type-1 interval identity is duplicated")
            interval_identities.add(identity)
            if not any(realtime_start <= vintage <= realtime_end for vintage in requested_vintages):
                raise SuccessorReconstructionError(
                    "output-type-1 interval contains no requested vintage"
                )
            normalized_rows.append(normalized)
        if [
            (str(row["date"]), str(row["realtime_start"]), str(row["realtime_end"]))
            for row in normalized_rows
        ] != sorted(
            (str(row["date"]), str(row["realtime_start"]), str(row["realtime_end"]))
            for row in normalized_rows
        ):
            raise SuccessorReconstructionError("output-type-1 intervals are out of order")
        rows = normalized_rows
    elif output_type == 4:
        allowed_columns = {"date", "realtime_start", "realtime_end", "value"}
        for row in rows:
            if set(row) - allowed_columns:
                raise SuccessorReconstructionError("output-type-4 row has unexpected fields")
            if not {"date", "realtime_start", "value"}.issubset(row):
                raise SuccessorReconstructionError("output-type-4 row lacks required fields")
    return tuple(dict(row) for row in rows)


def _unit_id(
    pass_name: str,
    series_id: str,
    output_type: int,
    vintages: Sequence[str],
    observation_start: str,
    observation_end: str,
) -> str:
    identity = canonical_bytes(
        {
            "pass": pass_name,
            "series": series_id,
            "output_type": output_type,
            "vintages": list(vintages),
            "observation_start": observation_start,
            "observation_end": observation_end,
        }
    )
    return f"{pass_name}.{series_id}.output-{output_type}.{sha256_bytes(identity)[:24]}"


def _request_output_unit(
    client: SuccessorHttpClient,
    *,
    pass_name: str,
    series_id: str,
    output_type: int,
    vintage_group_index: int,
    observation_partition_index: int,
    vintages: Sequence[str],
    observation_start: str,
    observation_end: str,
    adaptive: bool,
) -> list[OutputChunk]:
    supplied_vintages = tuple(vintages)
    logical_name = _unit_id(
        pass_name, series_id, output_type, supplied_vintages, observation_start, observation_end
    )
    params = {
        "series_id": series_id,
        "observation_start": observation_start,
        "observation_end": observation_end,
        "units": "lin",
        "sort_order": "asc",
        "output_type": output_type,
        "vintage_dates": ",".join(supplied_vintages),
        "limit": OBSERVATION_LIMIT,
        "offset": 0,
    }
    try:
        payload = client.request_json("series/observations", params, f"{logical_name}.json")
        rows = _validate_observation_payload(
            payload,
            output_type=output_type,
            series_id=series_id,
            requested_vintages=supplied_vintages,
            observation_start=observation_start,
            observation_end=observation_end,
        )
        return [
            OutputChunk(
                vintage_group_index,
                observation_partition_index,
                supplied_vintages,
                observation_start,
                observation_end,
                rows,
            )
        ]
    except (RetryableUnitError, ResponseTooLargeError):
        if not adaptive:
            raise
        if len(supplied_vintages) > 1:
            left, right = split_vintage_dates(supplied_vintages)
            return _request_output_unit(
                client,
                pass_name=pass_name,
                series_id=series_id,
                output_type=output_type,
                vintage_group_index=vintage_group_index,
                observation_partition_index=observation_partition_index,
                vintages=left,
                observation_start=observation_start,
                observation_end=observation_end,
                adaptive=True,
            ) + _request_output_unit(
                client,
                pass_name=pass_name,
                series_id=series_id,
                output_type=output_type,
                vintage_group_index=vintage_group_index,
                observation_partition_index=observation_partition_index,
                vintages=right,
                observation_start=observation_start,
                observation_end=observation_end,
                adaptive=True,
            )
        if observation_start < observation_end:
            left, right = split_observation_interval(observation_start, observation_end)
            return _request_output_unit(
                client,
                pass_name=pass_name,
                series_id=series_id,
                output_type=output_type,
                vintage_group_index=vintage_group_index,
                observation_partition_index=observation_partition_index,
                vintages=supplied_vintages,
                observation_start=left[0],
                observation_end=left[1],
                adaptive=True,
            ) + _request_output_unit(
                client,
                pass_name=pass_name,
                series_id=series_id,
                output_type=output_type,
                vintage_group_index=vintage_group_index,
                observation_partition_index=observation_partition_index,
                vintages=supplied_vintages,
                observation_start=right[0],
                observation_end=right[1],
                adaptive=True,
            )
        raise SuccessorReconstructionError("DGS10 minimum request unit failed")


def _overlap_chunks(vintages: Sequence[str], size: int) -> list[tuple[str, ...]]:
    output: list[tuple[str, ...]] = []
    for index, start in enumerate(range(0, len(vintages), size)):
        actual_start = max(0, start - (1 if index else 0))
        output.append(tuple(vintages[actual_start : start + size]))
    return output


def _merge_output4_group(chunks: Sequence[OutputChunk]) -> list[Mapping[str, Any]]:
    merged: dict[str, dict[str, Any]] = {}
    for chunk in chunks:
        for supplied in chunk.rows:
            row = dict(supplied)
            observed = str(row.get("date") or "")
            if observed in merged:
                raise SuccessorReconstructionError(
                    "duplicate output-type-4 row inside one vintage group"
                )
            merged[observed] = row
    return [merged[key] for key in sorted(merged)]


def _verify_vintage_group_overlap(
    series_id: str,
    output_type: int,
    groups: Sequence[Mapping[str, Any]],
) -> None:
    if output_type not in (1, 2, 3):
        return
    for left, right in zip(groups, groups[1:]):
        intersection = set(left["vintage_dates"]) & set(right["vintage_dates"])
        if len(intersection) != 1:
            raise SuccessorReconstructionError("adjacent vintage groups lack one shared boundary")
        boundary = next(iter(intersection))
        key = f"{series_id}_{boundary.replace('-', '')}"

        def projection(group: Mapping[str, Any]) -> dict[str, Any]:
            if output_type == 1:
                projected: dict[str, Any] = {}
                for row in group["rows"]:
                    end = str(row.get("realtime_end") or "")
                    if end in ("", ".", "#NA"):
                        end = "9999-12-31"
                    if (
                        str(row.get("date") or "") <= boundary
                        and str(row.get("realtime_start") or "") <= boundary <= end
                    ):
                        observed = str(row.get("date") or "")
                        if observed in projected:
                            raise SuccessorReconstructionError(
                                "ambiguous output-type-1 boundary state"
                            )
                        projected[observed] = row.get("value")
                return projected
            return {
                str(row.get("date")): row.get(key)
                for row in group["rows"]
                if str(row.get("date") or "") <= boundary and key in row
            }

        if projection(left) != projection(right):
            raise SuccessorReconstructionError("vintage group overlap projection differs")


def _combine_response_grid(
    series_id: str,
    output_type: int,
    requested_chunks: Sequence[tuple[str, ...]],
    response_chunks: Sequence[OutputChunk],
) -> list[Mapping[str, Any]]:
    groups: list[dict[str, Any]] = []
    for group_index, vintages in enumerate(requested_chunks):
        supplied = [chunk for chunk in response_chunks if chunk.vintage_group_index == group_index]
        if not supplied:
            raise SuccessorReconstructionError("vintage group produced no successful response")
        represented_vintages = set().union(*(set(chunk.vintage_dates) for chunk in supplied))
        if represented_vintages != set(vintages):
            raise SuccessorReconstructionError("adaptive vintage children do not cover parent group")
        partition_rows: list[list[Mapping[str, Any]]] = []
        for partition_index in sorted({chunk.observation_partition_index for chunk in supplied}):
            partition = [
                chunk for chunk in supplied if chunk.observation_partition_index == partition_index
            ]
            if output_type in (2, 3):
                partition_rows.append(
                    _merge_dynamic_rows([row for chunk in partition for row in chunk.rows])
                )
            elif output_type == 1:
                partition_rows.append(
                    _merge_interval_rows([row for chunk in partition for row in chunk.rows])
                )
            else:
                partition_rows.append(_merge_output4_group(partition))
        if output_type in (2, 3):
            rows = _merge_dynamic_rows(
                [row for partition in partition_rows for row in partition],
                require_disjoint_dates=True,
            )
        elif output_type == 1:
            rows = _merge_interval_rows(
                [row for partition in partition_rows for row in partition]
            )
        else:
            rows = _merge_output4_group(
                [
                    OutputChunk(
                        group_index,
                        partition_index,
                        tuple(vintages),
                        "1776-07-04",
                        ACQUISITION_CUTOFF,
                        tuple(partition),
                    )
                    for partition_index, partition in enumerate(partition_rows)
                ]
            )
        groups.append({"vintage_dates": list(vintages), "rows": rows})
    _verify_vintage_group_overlap(series_id, output_type, groups)
    if output_type in (2, 3):
        return _merge_dynamic_rows([row for group in groups for row in group["rows"]])
    if output_type == 1:
        return _merge_interval_rows([row for group in groups for row in group["rows"]])
    return deduplicate_output4_chunks(groups)


def acquire_outputs(
    client: SuccessorHttpClient,
    *,
    pass_name: str,
    series_id: str,
    vintage_dates: Sequence[str],
    observation_start: str,
    observation_end: str,
) -> dict[int, list[Mapping[str, Any]]]:
    vintages = validate_vintage_universe(vintage_dates)
    outputs: dict[int, list[Mapping[str, Any]]] = {}
    for output_type in (1, 2, 3, 4):
        chunk_size = INITIAL_DGS10_VINTAGE_UNIT if series_id == "DGS10" else OUTPUT_CHUNK_SIZE[output_type]
        requested_chunks = _overlap_chunks(vintages, chunk_size)
        response_chunks: list[OutputChunk] = []
        observation_ranges = (
            decade_partitions(observation_start, observation_end)
            if series_id == "DGS10"
            else [(observation_start, observation_end)]
        )
        for group_index, chunk in enumerate(requested_chunks):
            for partition_index, (range_start, range_end) in enumerate(observation_ranges):
                bounded_end = min(range_end, chunk[-1], observation_end)
                if bounded_end < range_start:
                    continue
                response_chunks.extend(
                    _request_output_unit(
                        client,
                        pass_name=pass_name,
                        series_id=series_id,
                        output_type=output_type,
                        vintage_group_index=group_index,
                        observation_partition_index=partition_index,
                        vintages=chunk,
                        observation_start=range_start,
                        observation_end=bounded_end,
                        adaptive=series_id == "DGS10",
                    )
                )
        outputs[output_type] = _combine_response_grid(
            series_id, output_type, requested_chunks, response_chunks
        )
    return outputs


def _validate_paged_payloads(
    named_payloads: Sequence[tuple[str, Mapping[str, Any]]], *, list_key: str
) -> list[Any]:
    if not named_payloads:
        raise SuccessorReconstructionError(f"missing paged predecessor class:{list_key}")
    grouped: dict[str, list[tuple[int, Mapping[str, Any]]]] = {}
    for name, payload in named_payloads:
        match = re.search(r"^(.*)\.offset-(\d{8})\.json$", name)
        if not match:
            raise SuccessorReconstructionError("predecessor page name is malformed")
        grouped.setdefault(match.group(1), []).append((int(match.group(2)), payload))
    combined: list[Any] = []
    for prefix in sorted(grouped):
        pages = sorted(grouped[prefix])
        expected_offset = 0
        expected_count: int | None = None
        group_rows: list[Any] = []
        for offset, payload in pages:
            rows = payload.get(list_key) or []
            if not isinstance(rows, list):
                raise SuccessorReconstructionError("predecessor page rows are not a list")
            try:
                count = int(payload.get("count", len(rows)))
                declared_offset = int(payload.get("offset", offset))
                limit = int(payload.get("limit", max(len(rows), 1)))
            except (TypeError, ValueError) as exc:
                raise SuccessorReconstructionError("predecessor pagination fields are malformed") from exc
            if offset != expected_offset or declared_offset != offset or count < 0 or limit <= 0:
                raise SuccessorReconstructionError("predecessor pagination offsets are incomplete")
            if expected_count is None:
                expected_count = count
            elif count != expected_count:
                raise SuccessorReconstructionError("predecessor page count changed")
            group_rows.extend(rows)
            expected_offset += len(rows)
        if expected_count is None or len(group_rows) != expected_count:
            raise SuccessorReconstructionError("predecessor pagination count is incomplete")
        combined.extend(group_rows)
    return combined


def load_v3_predecessor(conn, series_id: str, pass_number: int) -> dict[str, Any]:
    if series_id not in APPROVED_SERIES or pass_number not in (1, 2):
        raise SuccessorReconstructionError("invalid predecessor scope")
    prefix = f"pass-{pass_number}.{series_id}."
    rows = conn.execute(
        text(
            """
            SELECT logical_payload_name,payload_sha256,response_bytes
            FROM fund_raw_source_archive_payloads
            WHERE manifest_hash=:manifest AND retrieval_batch_id=:batch
              AND logical_payload_name LIKE :prefix
              AND logical_payload_name NOT LIKE '%.metadata.json'
            ORDER BY logical_payload_name
            """
        ),
        {"manifest": V3_MANIFEST_HASH, "batch": V3_BATCH_ID, "prefix": f"{prefix}%"},
    ).mappings().all()
    parsed: dict[str, Mapping[str, Any]] = {}
    payload_hashes: dict[str, str] = {}
    for row in rows:
        raw = bytes(row["response_bytes"])
        if sha256_bytes(raw) != row["payload_sha256"]:
            raise SuccessorReconstructionError("predecessor payload hash mismatch")
        name = str(row["logical_payload_name"])
        try:
            parsed[name] = json.loads(raw)
        except (UnicodeDecodeError, json.JSONDecodeError):
            continue
        payload_hashes[re.sub(r"^pass-[12]\.", "pass-N.", name)] = row["payload_sha256"]
    metadata_name = f"{prefix}series.json"
    release_name = f"{prefix}release.json"
    if metadata_name not in parsed or release_name not in parsed:
        raise SuccessorReconstructionError("predecessor metadata or release is missing")
    metadata_rows = parsed[metadata_name].get("seriess") or []
    metadata_regimes, complete_observation_start, complete_observation_end = (
        normalize_metadata_regimes(metadata_rows)
    )
    vintage_payloads = [
        (name, payload)
        for name, payload in parsed.items()
        if ".vintage-dates." in name and ".error" not in name
    ]
    vintages = validate_vintage_universe(
        [str(item) for item in _validate_paged_payloads(vintage_payloads, list_key="vintage_dates")]
    )
    output1_payloads = [
        (name, payload)
        for name, payload in parsed.items()
        if ".output-1." in name and ".error" not in name
    ]
    output1 = _merge_interval_rows(
        [dict(item) for item in _validate_paged_payloads(output1_payloads, list_key="observations")]
    )
    if not output1:
        raise SuccessorReconstructionError("predecessor output type 1 is empty")
    return {
        "series_id": series_id,
        "metadata": metadata_regimes,
        "release": parsed[release_name],
        "vintage_dates": list(vintages),
        "observation_start": complete_observation_start,
        "observation_end": complete_observation_end,
        "output1": output1,
        "predecessor_output1_coverage_end": max(
            str(row.get("date") or "") for row in output1
        ),
        "predecessor_output1_complete_for_successor_range": max(
            str(row.get("date") or "") for row in output1
        )
        >= complete_observation_end,
        "reused_payload_hashes": payload_hashes,
    }


def verify_predecessor_pair(left: Mapping[str, Any], right: Mapping[str, Any]) -> None:
    if left["vintage_dates"] != right["vintage_dates"]:
        raise SuccessorReconstructionError("predecessor vintage universes differ")
    required_prefixes = ("series.json", "release.json", "vintage-dates", "output-1.")
    left_hashes = left["reused_payload_hashes"]
    right_hashes = right["reused_payload_hashes"]
    selected_left = {
        name: digest
        for name, digest in left_hashes.items()
        if any(suffix in name for suffix in required_prefixes) and ".error" not in name
    }
    selected_right = {
        name: digest
        for name, digest in right_hashes.items()
        if any(suffix in name for suffix in required_prefixes) and ".error" not in name
    }
    for suffix in required_prefixes:
        if not any(suffix in name for name in selected_left):
            raise SuccessorReconstructionError(f"missing predecessor class:{suffix}")
    if selected_left != selected_right:
        raise SuccessorReconstructionError("predecessor request sets or payload hashes differ")


def _capture_entries(
    captures: Sequence[AcquiredPayload], *, retrieval_batch_id: str
) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    for capture in captures:
        entries.append(
            canonical_archive_entry(
                capture.response_bytes,
                source_id="fred_alfred",
                canonical_url=capture.canonical_url,
                retrieved_at=capture.retrieved_at,
                content_type=capture.content_type,
                logical_payload_name=capture.logical_name,
                retrieval_batch_id=retrieval_batch_id,
                research_profile_id=RESEARCH_PROFILE_ID,
            )
        )
        sidecar = canonical_bytes(
            {
                "logical_payload_name": capture.logical_name,
                "canonical_url": capture.canonical_url,
                "retrieved_at": capture.retrieved_at,
                "response_metadata": dict(capture.response_metadata),
            }
        )
        entries.append(
            canonical_archive_entry(
                sidecar,
                source_id="fred_alfred",
                canonical_url=capture.canonical_url,
                retrieved_at=capture.retrieved_at,
                content_type="application/json",
                logical_payload_name=f"{capture.logical_name}.metadata.json",
                retrieval_batch_id=retrieval_batch_id,
                research_profile_id=RESEARCH_PROFILE_ID,
            )
        )
    return entries


def _capture_fingerprint(captures: Sequence[AcquiredPayload]) -> tuple[str, int]:
    rows = [
        {
            "request_identity": re.sub(
                r"^successor-pass-[12]\.", "successor-pass-N.", capture.logical_name
            ),
            "canonical_url": capture.canonical_url,
            "response_sha256": sha256_bytes(capture.response_bytes),
            "status_code": capture.response_metadata.get("status_code"),
        }
        for capture in captures
    ]
    rows.sort(key=lambda item: canonical_bytes(item))
    return sha256_bytes(canonical_bytes(rows)), len(rows)


def per_series_duplicate_evidence(
    passes: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    if len(passes) != 2:
        raise SuccessorReconstructionError("exactly two baseline passes are required")
    evidence: list[dict[str, Any]] = []
    for series_id in APPROVED_SERIES:
        left = next(item for item in passes[0]["series"] if item["series_id"] == series_id)
        right = next(item for item in passes[1]["series"] if item["series_id"] == series_id)
        complete = all(
            item["status"] == "complete_pending_independent_reconstruction_review"
            for item in (left, right)
        )
        semantic_match = complete and left.get("semantic_sha256") == right.get("semantic_sha256")
        raw_match = (
            complete
            and left["raw_response_count"] > 0
            and left["raw_response_count"] == right["raw_response_count"]
            and left["raw_response_fingerprint_sha256"]
            == right["raw_response_fingerprint_sha256"]
        )
        evidence.append(
            {
                "series_id": series_id,
                "both_passes_complete": complete,
                "semantic_match": semantic_match,
                "exact_raw_response_match": raw_match,
                "eligible_for_independent_reconstruction_review": semantic_match and raw_match,
            }
        )
    return evidence


def verify_replay_artifact(path: Path) -> dict[str, Any]:
    source = path.expanduser().resolve()
    if sha256_file(source) != V3_REPLAY_SHA256:
        raise SuccessorReconstructionError("value-blind v3 replay artifact hash mismatch")
    raw = source.read_bytes()
    try:
        artifact = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise SuccessorReconstructionError("value-blind replay artifact is not JSON") from exc
    if raw != canonical_bytes(artifact) + b"\n":
        raise SuccessorReconstructionError("value-blind replay artifact is not canonical")
    diagnostic = artifact.get("diagnostic") or {}
    if (
        artifact.get("archive_verified") is not True
        or artifact.get("sealed_v3_manifest_hash") != V3_MANIFEST_HASH
        or artifact.get("accepted_design_sha256")
        != "5b09c6b8999db99c0c88c7599bc95e03f07800fdacd029ea5b640c81210082b3"
        or artifact.get("owner_acceptance_sha256")
        != "1df610d67f13fdb53963e78d28610ee97595d52ea2981c8e5d3b676941a598ad"
        or diagnostic.get("stored_payload_count") != 758
        or diagnostic.get("normalized_request_count") != 189
        or diagnostic.get("exact_two_pass_request_count") != 189
        or diagnostic.get("all_normalized_requests_have_exact_two_pass_match") is not True
        or diagnostic.get("economic_values_inspected_or_emitted") is not False
    ):
        raise SuccessorReconstructionError("value-blind replay completion gates are not satisfied")
    series_rows = diagnostic.get("series") or []
    if [row.get("series_id") for row in series_rows] != list(APPROVED_SERIES):
        raise SuccessorReconstructionError("value-blind replay series scope mismatch")
    required_classes = {"metadata", "release", "vintage_dates", "output_type_1"}
    if any(
        row.get("all_required_predecessor_classes_reusable") is not True
        or set(row.get("reusable_predecessor_classes") or ()) != required_classes
        for row in series_rows
    ):
        raise SuccessorReconstructionError("value-blind replay predecessor reuse gate failed")
    authority = artifact.get("authority") or {}
    if (
        authority.get("value_blind_replay_completed") is not True
        or authority.get("new_economic_value_retrieval") is not False
        or any(authority.get(key) is not False for key in ZERO_AUTHORITY)
    ):
        raise SuccessorReconstructionError("value-blind replay authority boundary is invalid")
    return artifact


def load_verified_predecessor(
    conn, replay_artifact_path: Path
) -> dict[str, tuple[dict[str, Any], dict[str, Any]]]:
    verify_replay_artifact(replay_artifact_path)
    stored_verification = verify_stored_raw_source_archive(conn, V3_MANIFEST_HASH)
    if not stored_verification.get("verified"):
        raise SuccessorReconstructionError("complete stored v3 manifest failed verification")
    predecessor = {
        series_id: (load_v3_predecessor(conn, series_id, 1), load_v3_predecessor(conn, series_id, 2))
        for series_id in APPROVED_SERIES
    }
    for pair in predecessor.values():
        verify_predecessor_pair(*pair)
    return predecessor


def acquire_successor(
    conn,
    api_key: str,
    *,
    retrieval_batch_id: str,
    staging_root: Path,
    replay_artifact_path: Path,
    duplicate_delay_seconds: int = 60,
    client_factory: Callable[..., SuccessorHttpClient] = SuccessorHttpClient,
    sleep: Callable[[float], None] = time.sleep,
    verified_predecessor: Mapping[
        str, tuple[Mapping[str, Any], Mapping[str, Any]]
    ]
    | None = None,
) -> tuple[dict[str, Any], list[dict[str, Any]], dict[str, Any]]:
    if verified_predecessor is None:
        predecessor = load_verified_predecessor(conn, replay_artifact_path)
    else:
        verify_replay_artifact(replay_artifact_path)
        if set(verified_predecessor) != set(APPROVED_SERIES):
            raise SuccessorReconstructionError("verified predecessor series scope mismatch")
        predecessor = dict(verified_predecessor)
        for pair in predecessor.values():
            verify_predecessor_pair(*pair)
    passes: list[dict[str, Any]] = []
    all_captures: list[AcquiredPayload] = []
    for pass_index in range(2):
        pass_name = f"successor-pass-{pass_index + 1}"
        client = client_factory(
            api_key,
            staging=PrivateStagingStore(staging_root / pass_name),
        )
        results: list[dict[str, Any]] = []
        for series_id in APPROVED_SERIES:
            source = predecessor[series_id][pass_index]
            capture_start = len(client.captures)
            try:
                acquired = acquire_outputs(
                    client,
                    pass_name=pass_name,
                    series_id=series_id,
                    vintage_dates=source["vintage_dates"],
                    observation_start=source["observation_start"],
                    observation_end=source["observation_end"],
                )
                outputs = {1: source["output1"], **acquired}
                reconciliation = reconcile_series(series_id, source["vintage_dates"], outputs)
                status = "complete_pending_independent_reconstruction_review" if reconciliation["passed"] else "blocked_reconciliation_failure"
                result = {
                    "series_id": series_id,
                    "status": status,
                    "semantic_sha256": sha256_bytes(
                            canonical_bytes(
                                {
                                    "series_id": series_id,
                                    "metadata": source["metadata"],
                                    "release": source["release"],
                                    "vintage_dates": source["vintage_dates"],
                                    "outputs": {str(key): outputs[key] for key in sorted(outputs)},
                                }
                            )
                        ),
                    "vintage_count": len(source["vintage_dates"]),
                    "output_row_counts": {str(key): len(outputs[key]) for key in sorted(outputs)},
                    "reconciliation": reconciliation,
                }
            except Exception as exc:
                result = {
                    "series_id": series_id,
                    "status": "blocked_provider_or_reconciliation_failure",
                    "error_category": type(exc).__name__,
                }
            series_fingerprint, series_capture_count = _capture_fingerprint(
                client.captures[capture_start:]
            )
            result["raw_response_fingerprint_sha256"] = series_fingerprint
            result["raw_response_count"] = series_capture_count
            results.append(result)
        pass_fingerprint, pass_capture_count = _capture_fingerprint(client.captures)
        passes.append(
            {
                "pass": pass_index + 1,
                "all_series_complete": all(item["status"] == "complete_pending_independent_reconstruction_review" for item in results),
                "semantic_sha256": sha256_bytes(canonical_bytes(results)),
                "raw_response_fingerprint_sha256": pass_fingerprint,
                "raw_response_count": pass_capture_count,
                "series": results,
            }
        )
        all_captures.extend(client.captures)
        if pass_index == 0:
            sleep(duplicate_delay_seconds)
    series_duplicate_evidence = per_series_duplicate_evidence(passes)
    duplicate_match = all(
        item["eligible_for_independent_reconstruction_review"]
        for item in series_duplicate_evidence
    )
    summary = {
        "schema_version": "1.0",
        "artifact": "stage4_alfred_successor_reconstruction_v4_private_summary",
        "retrieval_batch_id": retrieval_batch_id,
        "research_profile_id": RESEARCH_PROFILE_ID,
        "accepted_design_sha256": "5b09c6b8999db99c0c88c7599bc95e03f07800fdacd029ea5b640c81210082b3",
        "owner_acceptance_sha256": "1df610d67f13fdb53963e78d28610ee97595d52ea2981c8e5d3b676941a598ad",
        "reused_v3_manifest_hash": V3_MANIFEST_HASH,
        "approved_series": list(APPROVED_SERIES),
        "passes": passes,
        "series_duplicate_evidence": series_duplicate_evidence,
        "duplicate_semantic_match": duplicate_match,
        "duplicate_exact_raw_response_match": duplicate_match,
        "authority": {"research_only_reacquisition": True, **ZERO_AUTHORITY},
    }
    summary_bytes = canonical_bytes(summary)
    now = datetime.now(timezone.utc).isoformat()
    all_captures.append(
        AcquiredPayload(
            logical_name="successor-acquisition-summary.json",
            canonical_url="https://api.stlouisfed.org/fred/",
            retrieved_at=now,
            content_type="application/json",
            response_bytes=summary_bytes,
            response_metadata={"generated": True, "content_sha256": sha256_bytes(summary_bytes)},
        )
    )
    entries = _capture_entries(all_captures, retrieval_batch_id=retrieval_batch_id)
    manifest = build_raw_source_manifest(entries)
    package = build_raw_source_package(manifest, entries)
    return manifest, entries, {"summary": summary, "package": package}

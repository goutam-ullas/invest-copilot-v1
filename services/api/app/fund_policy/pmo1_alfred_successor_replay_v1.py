"""Offline, outcome-blind replay of the PMO1 ALFRED successor staging archive."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping, Sequence
from urllib.parse import parse_qs, urlsplit

from app.fund_policy import alfred_successor_acquisition_v4 as acquisition
from app.fund_policy.alfred_successor_reconstruction_v4 import (
    ACQUISITION_CUTOFF,
    INITIAL_DGS10_VINTAGE_UNIT,
    PrivateStagingStore,
    SuccessorReconstructionError,
    decade_partitions,
)


SERIES = ("BAMLH0A0HYM2", "CPIAUCSL", "DGS10", "INDPRO", "T10YIE")
PASS_NAMES = ("successor-pass-1", "successor-pass-2")
_SUCCESS_NAME = re.compile(
    r"^(successor-pass-[12])\.([A-Z0-9]+)\.output-1\.([0-9a-f]{24})\.json\.response$"
)
_HASH = re.compile(r"[0-9a-f]{64}")


@dataclass(frozen=True)
class StagingUniverse:
    pass_name: str
    series_id: str
    vintage_dates: tuple[str, ...]
    observation_start: str
    observation_end: str
    successful_response_count: int
    retryable_error_count: int
    response_fingerprint_sha256: str


def canonical_bytes(value: object) -> bytes:
    return json.dumps(
        value, allow_nan=False, ensure_ascii=True, sort_keys=True,
        separators=(",", ":"),
    ).encode("ascii") + b"\n"


def sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _query_identity(canonical_url: object, pass_name: str, series_id: str) -> dict[str, object]:
    if not isinstance(canonical_url, str) or len(canonical_url) > 200_000:
        raise SuccessorReconstructionError("staged canonical URL differs")
    parsed = urlsplit(canonical_url)
    query = parse_qs(parsed.query, keep_blank_values=True, strict_parsing=True)
    expected = {
        "file_type", "limit", "observation_end", "observation_start", "offset",
        "output_type", "series_id", "sort_order", "units", "vintage_dates",
    }
    if (
        parsed.scheme != "https" or parsed.netloc != "api.stlouisfed.org"
        or parsed.path != "/fred/series/observations" or parsed.fragment
        or set(query) != expected or any(len(values) != 1 for values in query.values())
        or query["file_type"] != ["json"] or query["limit"] != ["100000"]
        or query["offset"] != ["0"] or query["output_type"] != ["1"]
        or query["series_id"] != [series_id] or query["sort_order"] != ["asc"]
        or query["units"] != ["lin"]
    ):
        raise SuccessorReconstructionError("staged output-1 request identity differs")
    vintages = tuple(query["vintage_dates"][0].split(","))
    if not vintages or tuple(sorted(set(vintages))) != vintages:
        raise SuccessorReconstructionError("staged vintage request differs")
    start = query["observation_start"][0]
    end = query["observation_end"][0]
    if len(start) != 10 or len(end) != 10 or start > end or end > ACQUISITION_CUTOFF:
        raise SuccessorReconstructionError("staged observation range differs")
    return {
        "pass_name": pass_name,
        "series_id": series_id,
        "vintage_dates": vintages,
        "observation_start": start,
        "observation_end": end,
    }


def inspect_staging_universe(root: Path, pass_name: str, series_id: str) -> StagingUniverse:
    if pass_name not in PASS_NAMES or series_id not in SERIES:
        raise SuccessorReconstructionError("PMO1 staging identity differs")
    directory = root / pass_name
    prefix = f"{pass_name}.{series_id}.output-1."
    identities: list[tuple[str, str]] = []
    vintages: set[str] = set()
    starts: list[str] = []
    ends: list[str] = []
    successful_names: set[str] = set()
    for response_path in sorted(directory.glob(f"{prefix}*.json.response")):
        if ".attempt-" in response_path.name or ".error." in response_path.name:
            continue
        match = _SUCCESS_NAME.fullmatch(response_path.name)
        if match is None or match.group(1) != pass_name or match.group(2) != series_id:
            raise SuccessorReconstructionError("staged success filename differs")
        sidecar_path = response_path.with_suffix(".json")
        if not sidecar_path.is_file():
            raise SuccessorReconstructionError("staged success sidecar is missing")
        raw = response_path.read_bytes()
        sidecar_raw = sidecar_path.read_bytes()
        try:
            sidecar = json.loads(sidecar_raw)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise SuccessorReconstructionError("staged success sidecar is invalid") from exc
        expected_logical_name = response_path.name.removesuffix(".response")
        body_hash = sha256_bytes(raw)
        metadata = sidecar.get("response_metadata") if isinstance(sidecar, Mapping) else None
        if (
            not isinstance(sidecar, Mapping) or sidecar.get("logical_name") != expected_logical_name
            or sidecar.get("response_sha256") != body_hash
            or not isinstance(metadata, Mapping) or metadata.get("status_code") != 200
            or metadata.get("content_sha256") != body_hash
        ):
            raise SuccessorReconstructionError("staged success binding differs")
        identity = _query_identity(sidecar.get("canonical_url"), pass_name, series_id)
        canonical_url = str(sidecar["canonical_url"])
        if canonical_url in successful_names:
            raise SuccessorReconstructionError("staged success request is duplicated")
        successful_names.add(canonical_url)
        identities.append((canonical_url, body_hash))
        vintages.update(identity["vintage_dates"])
        starts.append(str(identity["observation_start"]))
        ends.append(str(identity["observation_end"]))
    if not identities:
        raise SuccessorReconstructionError("PMO1 staging universe is empty")
    error_count = 0
    for error_path in sorted(directory.glob(f"{prefix}*.attempt-*.error.response")):
        sidecar_path = error_path.with_suffix(".json")
        if not sidecar_path.is_file():
            raise SuccessorReconstructionError("staged error sidecar is missing")
        raw = error_path.read_bytes()
        sidecar = json.loads(sidecar_path.read_bytes())
        metadata = sidecar.get("response_metadata") if isinstance(sidecar, Mapping) else None
        body_hash = sha256_bytes(raw)
        if (
            not isinstance(metadata, Mapping)
            or metadata.get("status_code") not in {429, 500, 502, 503, 504}
            or metadata.get("content_sha256") != body_hash
            or sidecar.get("response_sha256") != body_hash
        ):
            raise SuccessorReconstructionError("staged retryable error binding differs")
        error_count += 1
    return StagingUniverse(
        pass_name=pass_name,
        series_id=series_id,
        vintage_dates=tuple(sorted(vintages)),
        observation_start=min(starts),
        observation_end=max(ends),
        successful_response_count=len(identities),
        retryable_error_count=error_count,
        response_fingerprint_sha256=sha256_bytes(canonical_bytes(sorted(identities))),
    )


class OfflineStagingClient(acquisition.SuccessorHttpClient):
    """Use authenticated staged successes and errors; never contact a provider."""

    def __init__(self, staging: PrivateStagingStore) -> None:
        super().__init__("offline-not-a-provider-key", staging=staging)

    def request_json(
        self, route: str, params: Mapping[str, Any], logical_name: str,
    ) -> Mapping[str, Any]:
        canonical_url = acquisition._canonical_url(route, params)
        if self.staging.load(logical_name, canonical_url=canonical_url) is not None:
            return super().request_json(route, params, logical_name)
        error_paths = tuple(self.staging.root.glob(f"{logical_name}.attempt-*.error.response"))
        if error_paths:
            for path in error_paths:
                sidecar = json.loads(path.with_suffix(".json").read_bytes())
                if sidecar.get("canonical_url") != canonical_url:
                    raise SuccessorReconstructionError("staged error request identity differs")
            raise acquisition.RetryableUnitError("authenticated staged retryable error")
        raise SuccessorReconstructionError("offline replay requires a missing staged unit")


def _merge_into(
    target: dict[tuple[str, str, str], dict[str, Any]], rows: Sequence[Mapping[str, Any]],
) -> None:
    for supplied in rows:
        row = dict(supplied)
        key = (str(row.get("date") or ""), str(row.get("realtime_start") or ""), str(row.get("realtime_end") or ""))
        if key in target and target[key] != row:
            raise SuccessorReconstructionError("conflicting replayed interval")
        target[key] = row


def replay_output1(root: Path, universe: StagingUniverse) -> tuple[dict[str, Any], ...]:
    directory = root / universe.pass_name
    client = OfflineStagingClient(PrivateStagingStore(directory))
    chunk_size = INITIAL_DGS10_VINTAGE_UNIT if universe.series_id == "DGS10" else acquisition.OUTPUT_CHUNK_SIZE[1]
    requested_chunks = acquisition._overlap_chunks(universe.vintage_dates, chunk_size)
    observation_ranges = (
        decade_partitions(universe.observation_start, universe.observation_end)
        if universe.series_id == "DGS10"
        else [(universe.observation_start, universe.observation_end)]
    )
    merged: dict[tuple[str, str, str], dict[str, Any]] = {}
    previous_group: dict[str, Any] | None = None
    for group_index, vintage_chunk in enumerate(requested_chunks):
        group_rows: list[Mapping[str, Any]] = []
        represented: set[str] = set()
        for partition_index, (range_start, range_end) in enumerate(observation_ranges):
            bounded_end = min(range_end, vintage_chunk[-1], universe.observation_end)
            if bounded_end < range_start:
                continue
            chunks = acquisition._request_output_unit(
                client,
                pass_name=universe.pass_name,
                series_id=universe.series_id,
                output_type=1,
                vintage_group_index=group_index,
                observation_partition_index=partition_index,
                vintages=vintage_chunk,
                observation_start=range_start,
                observation_end=bounded_end,
                adaptive=universe.series_id == "DGS10",
            )
            represented.update(*(set(item.vintage_dates) for item in chunks))
            partition_rows = acquisition._merge_interval_rows(
                [row for item in chunks for row in item.rows]
            )
            group_rows.extend(partition_rows)
        if represented != set(vintage_chunk):
            raise SuccessorReconstructionError("offline replay vintage coverage differs")
        normalized_group_rows = acquisition._merge_interval_rows(group_rows)
        current_group = {"vintage_dates": list(vintage_chunk), "rows": normalized_group_rows}
        if previous_group is not None:
            acquisition._verify_vintage_group_overlap(
                universe.series_id, 1, [previous_group, current_group]
            )
        previous_group = current_group
        _merge_into(merged, normalized_group_rows)
    if len(client.captures) != universe.successful_response_count:
        raise SuccessorReconstructionError("offline replay did not consume the exact success universe")
    return tuple(merged[key] for key in sorted(merged))


def replay_duplicate_pair(root: Path, series_id: str) -> dict[str, object]:
    first = inspect_staging_universe(root, PASS_NAMES[0], series_id)
    second = inspect_staging_universe(root, PASS_NAMES[1], series_id)
    neutral_first = (first.vintage_dates, first.observation_start, first.observation_end)
    neutral_second = (second.vintage_dates, second.observation_start, second.observation_end)
    if neutral_first != neutral_second:
        raise SuccessorReconstructionError("duplicate-pass request universe differs")
    first_rows = replay_output1(root, first)
    second_rows = replay_output1(root, second)
    first_hash = sha256_bytes(canonical_bytes(first_rows))
    second_hash = sha256_bytes(canonical_bytes(second_rows))
    if first_rows != second_rows or first_hash != second_hash:
        raise SuccessorReconstructionError("duplicate-pass interval history differs")
    return {
        "series_id": series_id,
        "vintage_date_count": len(first.vintage_dates),
        "observation_start": first.observation_start,
        "observation_end": first.observation_end,
        "interval_row_count": len(first_rows),
        "interval_rows_sha256": first_hash,
        "pass_1_successful_response_count": first.successful_response_count,
        "pass_2_successful_response_count": second.successful_response_count,
        "pass_1_retryable_error_count": first.retryable_error_count,
        "pass_2_retryable_error_count": second.retryable_error_count,
        "pass_1_response_fingerprint_sha256": first.response_fingerprint_sha256,
        "pass_2_response_fingerprint_sha256": second.response_fingerprint_sha256,
        "duplicate_interval_history_match": True,
        "rows": first_rows,
    }

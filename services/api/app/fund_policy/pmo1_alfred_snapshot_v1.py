"""Build a value-blind immutable inventory of PMO1 ALFRED staging files."""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
from datetime import date
from pathlib import Path
from typing import Mapping
from urllib.parse import parse_qs, urlsplit

from app.fund_policy import alfred_successor_acquisition_v4 as acquisition
from app.fund_policy.alfred_successor_reconstruction_v4 import (
    ACQUISITION_CUTOFF,
    SuccessorReconstructionError,
)


SERIES = ("BAMLH0A0HYM2", "CPIAUCSL", "DGS10", "INDPRO", "T10YIE")
PASSES = ("successor-pass-1", "successor-pass-2")
EXPECTED_VINTAGE_COUNTS = {
    "BAMLH0A0HYM2": 787,
    "CPIAUCSL": 667,
    "DGS10": 5083,
    "INDPRO": 1221,
    "T10YIE": 3099,
}
EXPECTED_SUCCESS_COUNTS = {
    "BAMLH0A0HYM2": 2,
    "CPIAUCSL": 2,
    "DGS10": 3021,
    "INDPRO": 3,
    "T10YIE": 7,
}
PROVENANCE_BUNDLE_SHA256 = "7b4042a0cd2949a78ad4a41a3aaadb72d3d8aa1a8151369ca49131a62a23c2aa"
_HASH = re.compile(r"[0-9a-f]{64}")
MAX_BUNDLE_BYTES = 20 * 1024 * 1024
MAX_SIDECAR_BYTES = 512 * 1024
MAX_RESPONSE_BYTES = 64 * 1024 * 1024
MAX_SELECTED_BYTES = 2 * 1024 * 1024 * 1024
MAX_RETRYABLE_ERRORS_PER_PASS_SERIES = 16


def canonical_bytes(value: object) -> bytes:
    return json.dumps(
        value, allow_nan=False, ensure_ascii=True, sort_keys=True,
        separators=(",", ":"),
    ).encode("ascii") + b"\n"


def _read_bound(path: Path, maximum: int, *, materialize: bool) -> tuple[bytes | None, int, str]:
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    try:
        descriptor = os.open(path, flags)
    except OSError as exc:
        raise SuccessorReconstructionError("snapshot input cannot be opened safely") from exc
    try:
        before = os.fstat(descriptor)
        if not stat.S_ISREG(before.st_mode) or before.st_size > maximum:
            raise SuccessorReconstructionError("snapshot input type or size differs")
        digest = hashlib.sha256()
        output = bytearray() if materialize else None
        total = 0
        while True:
            chunk = os.read(descriptor, min(1024 * 1024, maximum + 1 - total))
            if not chunk:
                break
            total += len(chunk)
            if total > maximum:
                raise SuccessorReconstructionError("snapshot input exceeds resource limit")
            digest.update(chunk)
            if output is not None:
                output.extend(chunk)
        after = os.fstat(descriptor)
        current = os.lstat(path)
        identity = lambda item: (item.st_dev, item.st_ino, item.st_size, item.st_mtime_ns)
        if total != before.st_size or identity(before) != identity(after) or identity(after) != identity(current):
            raise SuccessorReconstructionError("snapshot input changed during descriptor-bound read")
        return (bytes(output) if output is not None else None), total, digest.hexdigest()
    except OSError as exc:
        raise SuccessorReconstructionError("snapshot descriptor-bound read failed") from exc
    finally:
        os.close(descriptor)


def file_sha256(path: Path) -> str:
    return _read_bound(path, MAX_SELECTED_BYTES, materialize=False)[2]


def _accepted_vintage_counts(bundle_path: Path) -> dict[str, int]:
    raw, _size, digest = _read_bound(bundle_path, MAX_BUNDLE_BYTES, materialize=True)
    if digest != PROVENANCE_BUNDLE_SHA256 or raw is None:
        raise SuccessorReconstructionError("accepted provenance bundle hash differs")
    bundle = json.loads(raw)
    rows = bundle.get("series_evidence") if isinstance(bundle, Mapping) else None
    if not isinstance(rows, list):
        raise SuccessorReconstructionError("accepted provenance series evidence differs")
    counts = {}
    for row in rows:
        if not isinstance(row, Mapping) or row.get("series_id") not in SERIES:
            continue
        proof = row.get("pagination_proof")
        preimage = proof.get("preimage") if isinstance(proof, Mapping) else None
        if (
            not isinstance(preimage, Mapping)
            or preimage.get("pagination_complete") is not True
            or preimage.get("chunk_universe_complete") is not True
            or row.get("selected_pagination_pass_pair_match") is not True
            or not isinstance(preimage.get("vintage_date_count"), int)
        ):
            raise SuccessorReconstructionError("accepted vintage proof differs")
        counts[str(row["series_id"])] = int(preimage["vintage_date_count"])
    if counts != EXPECTED_VINTAGE_COUNTS:
        raise SuccessorReconstructionError("accepted vintage counts differ")
    return counts


def build_snapshot(staging_root: Path, provenance_bundle_path: Path) -> dict[str, object]:
    if staging_root.resolve(strict=True) != staging_root.absolute():
        raise SuccessorReconstructionError("snapshot staging root contains a symlink")
    accepted_counts = _accepted_vintage_counts(provenance_bundle_path)
    files = []
    evidence = []
    neutral_passes: dict[str, list[dict[str, object]]] = {item: [] for item in SERIES}
    selected_bytes = 0
    for pass_name in PASSES:
        directory = staging_root / pass_name
        if not directory.is_dir() or directory.is_symlink():
            raise SuccessorReconstructionError("snapshot pass directory differs")
        for series_id in SERIES:
            prefix = f"{pass_name}.{series_id}.output-1."
            response_paths = sorted(directory.glob(f"{prefix}*.response"))
            if not response_paths:
                raise SuccessorReconstructionError("snapshot response universe is empty")
            maximum_responses = EXPECTED_SUCCESS_COUNTS[series_id] + MAX_RETRYABLE_ERRORS_PER_PASS_SERIES
            if len(response_paths) > maximum_responses:
                raise SuccessorReconstructionError("snapshot response-count limit exceeded")
            expected_sidecars = {path.with_suffix(".json") for path in response_paths}
            observed_sidecars = set(directory.glob(f"{prefix}*.json"))
            if expected_sidecars != observed_sidecars:
                raise SuccessorReconstructionError("snapshot response-sidecar universe differs")
            success_count = 0
            retryable_error_count = 0
            vintages: set[str] = set()
            observation_starts: list[str] = []
            observation_ends: list[str] = []
            neutral = []
            for response_path in response_paths:
                sidecar_path = response_path.with_suffix(".json")
                response_raw, response_size, response_hash = _read_bound(
                    response_path, MAX_RESPONSE_BYTES, materialize=False
                )
                sidecar_raw, sidecar_size, sidecar_hash = _read_bound(
                    sidecar_path, MAX_SIDECAR_BYTES, materialize=True
                )
                assert response_raw is None and sidecar_raw is not None
                selected_bytes += response_size + sidecar_size
                if selected_bytes > MAX_SELECTED_BYTES:
                    raise SuccessorReconstructionError("snapshot selected-byte limit exceeded")
                try:
                    sidecar = json.loads(sidecar_raw)
                except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                    raise SuccessorReconstructionError("snapshot sidecar JSON differs") from exc
                metadata = sidecar.get("response_metadata") if isinstance(sidecar, Mapping) else None
                if (
                    not isinstance(metadata, Mapping)
                    or sidecar.get("response_sha256") != response_hash
                    or metadata.get("content_sha256") != response_hash
                ):
                    raise SuccessorReconstructionError("snapshot sidecar response binding differs")
                status = metadata.get("status_code")
                is_success = response_path.name.endswith(".json.response") and ".attempt-" not in response_path.name
                expected_logical_name = response_path.name.removesuffix(".response")
                if sidecar.get("logical_name") != expected_logical_name:
                    raise SuccessorReconstructionError("snapshot sidecar logical name differs")
                if is_success:
                    if status != 200:
                        raise SuccessorReconstructionError("snapshot success status differs")
                    success_count += 1
                else:
                    if status not in {429, 500, 502, 503, 504} or ".attempt-" not in response_path.name:
                        raise SuccessorReconstructionError("snapshot non-success artifact differs")
                    retryable_error_count += 1
                canonical_url = sidecar.get("canonical_url")
                if not isinstance(canonical_url, str):
                    raise SuccessorReconstructionError("snapshot canonical URL differs")
                parsed = urlsplit(canonical_url)
                query = parse_qs(parsed.query, keep_blank_values=True, strict_parsing=True)
                expected_query = {
                    "file_type", "limit", "observation_end", "observation_start", "offset",
                    "output_type", "series_id", "sort_order", "units", "vintage_dates",
                }
                if (
                    parsed.scheme != "https" or parsed.netloc != "api.stlouisfed.org"
                    or parsed.path != "/fred/series/observations" or parsed.fragment
                    or set(query) != expected_query or any(len(values) != 1 for values in query.values())
                    or query["file_type"] != ["json"] or query["limit"] != ["100000"]
                    or query["offset"] != ["0"] or query["output_type"] != ["1"]
                    or query["series_id"] != [series_id] or query["sort_order"] != ["asc"]
                    or query["units"] != ["lin"]
                ):
                    raise SuccessorReconstructionError("snapshot request identity differs")
                supplied_vintages = tuple(query.get("vintage_dates", [""])[0].split(","))
                try:
                    parsed_vintages = tuple(date.fromisoformat(item) for item in supplied_vintages)
                    observation_start = date.fromisoformat(query["observation_start"][0])
                    observation_end = date.fromisoformat(query["observation_end"][0])
                except ValueError as exc:
                    raise SuccessorReconstructionError("snapshot request date differs") from exc
                if (
                    not supplied_vintages or tuple(sorted(set(supplied_vintages))) != supplied_vintages
                    or observation_start > observation_end
                    or any(item.isoformat() != raw for item, raw in zip(parsed_vintages, supplied_vintages, strict=True))
                    or any(raw > ACQUISITION_CUTOFF for raw in supplied_vintages)
                    or query["observation_start"][0] > ACQUISITION_CUTOFF
                    or query["observation_end"][0] > ACQUISITION_CUTOFF
                ):
                    raise SuccessorReconstructionError("snapshot vintage grammar differs")
                unit_name = expected_logical_name.split(".json", 1)[0]
                expected_unit = acquisition._unit_id(
                    pass_name, series_id, 1, supplied_vintages,
                    query["observation_start"][0], query["observation_end"][0],
                )
                if unit_name != expected_unit:
                    raise SuccessorReconstructionError("snapshot filename unit identity differs")
                if is_success:
                    vintages.update(supplied_vintages)
                    observation_starts.extend(query.get("observation_start", []))
                    observation_ends.extend(query.get("observation_end", []))
                relative_response = response_path.relative_to(staging_root).as_posix()
                relative_sidecar = sidecar_path.relative_to(staging_root).as_posix()
                for relative, size, digest, kind in (
                    (relative_response, response_size, response_hash, "response"),
                    (relative_sidecar, sidecar_size, sidecar_hash, "sidecar"),
                ):
                    files.append({
                        "path": relative, "bytes": size, "sha256": digest,
                        "kind": kind, "pass": pass_name, "series_id": series_id,
                    })
                if is_success:
                    neutral.append({
                        "canonical_url": canonical_url,
                        "response_sha256": response_hash,
                    })
            if success_count != EXPECTED_SUCCESS_COUNTS[series_id]:
                raise SuccessorReconstructionError("snapshot success count differs")
            if len(vintages) != accepted_counts[series_id]:
                raise SuccessorReconstructionError("snapshot vintage universe is incomplete")
            if retryable_error_count > MAX_RETRYABLE_ERRORS_PER_PASS_SERIES:
                raise SuccessorReconstructionError("snapshot retryable-error limit exceeded")
            pass_evidence = {
                "pass": pass_name,
                "series_id": series_id,
                "successful_response_count": success_count,
                "retryable_error_count": retryable_error_count,
                "vintage_date_count": len(vintages),
                "vintage_universe_sha256": hashlib.sha256(canonical_bytes(sorted(vintages))).hexdigest(),
                "observation_start": min(observation_starts),
                "observation_end": max(observation_ends),
                "successful_request_response_sha256": hashlib.sha256(canonical_bytes(sorted(neutral, key=lambda item: (str(item["canonical_url"]), str(item["response_sha256"]))))).hexdigest(),
                "all_artifacts_sealed": True,
            }
            evidence.append(pass_evidence)
            neutral_passes[series_id].append({
                key: value for key, value in pass_evidence.items()
                if key not in {"pass", "retryable_error_count"}
            })
    for series_id, passes in neutral_passes.items():
        if len(passes) != 2 or passes[0] != passes[1]:
            raise SuccessorReconstructionError(f"snapshot duplicate passes differ:{series_id}")
    files.sort(key=lambda item: str(item["path"]).encode("utf-8"))
    if len(files) != len({item["path"] for item in files}):
        raise SuccessorReconstructionError("snapshot file path is duplicated")
    expected_paths = {staging_root / str(item["path"]) for item in files}
    observed_paths = set()
    for pass_name in PASSES:
        directory = staging_root / pass_name
        for series_id in SERIES:
            prefix = f"{pass_name}.{series_id}.output-1."
            observed_paths.update(directory.glob(f"{prefix}*.response"))
            observed_paths.update(directory.glob(f"{prefix}*.json"))
    if observed_paths != expected_paths:
        raise SuccessorReconstructionError("snapshot universe changed before publication")
    by_path = {staging_root / str(item["path"]): item for item in files}
    for path in sorted(expected_paths):
        item = by_path[path]
        maximum = MAX_RESPONSE_BYTES if item["kind"] == "response" else MAX_SIDECAR_BYTES
        _raw, size, digest = _read_bound(path, maximum, materialize=False)
        if size != item["bytes"] or digest != item["sha256"]:
            raise SuccessorReconstructionError("snapshot file changed before publication")
    return {
        "schema_version": "1.0",
        "artifact": "PMO1_ALFRED_successor_output1_snapshot_v1",
        "provenance_bundle_sha256": PROVENANCE_BUNDLE_SHA256,
        "accepted_vintage_counts": accepted_counts,
        "series_evidence": evidence,
        "files": files,
        "selected_bytes": selected_bytes,
        "authority": {
            "economic_values_read_or_emitted": False,
            "network_or_provider_calls": False,
            "portfolio_outcomes": False,
            "feature_construction": False,
            "calibration": False,
            "selection": False,
            "allocation": False,
            "deployment": False,
            "orders": False,
            "trades": False,
        },
    }

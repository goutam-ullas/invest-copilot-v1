"""Authenticated reader for the reviewed PMO1 ALFRED successor interval streams."""

from __future__ import annotations

import hashlib
import json
import os
import stat
from datetime import date, datetime, time, timezone
from pathlib import Path
from typing import Mapping

from app.fund_policy import pmo1_feature_stage0_v1 as features
from app.fund_policy import pmo1_alfred_snapshot_v1 as snapshot


PRIVATE_MANIFEST_SHA256 = "2eff85634109118fd009246fb1ee6c498279c4cb6e9916826af8b8c355c91447"
TERMINAL_REVIEW_SHA256 = "898c48fb5369a570c229cdb927f810279386a9afed3546ca7aa32ea87c1f3fb5"
SERIES = features.SERIES
MAX_CONTROL_FILE_BYTES = 2 * 1024 * 1024


def _file_identity(info: os.stat_result) -> tuple[int, int, int, int, int, int]:
    return (
        info.st_dev, info.st_ino, stat.S_IMODE(info.st_mode), info.st_size,
        info.st_mtime_ns, info.st_ctime_ns,
    )


def _read_bound_regular_file(
    path: Path,
    *,
    expected_mode: int,
    max_bytes: int,
    expected_sha256: str | None = None,
    expected_size: int | None = None,
) -> bytes:
    if not isinstance(max_bytes, int) or isinstance(max_bytes, bool) or max_bytes < 0:
        raise features.PMO1FeatureError("authenticated file bound differs")
    flags = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
    try:
        descriptor = os.open(path, flags)
    except OSError as exc:
        raise features.PMO1FeatureError("authenticated file open differs") from exc
    try:
        before = os.fstat(descriptor)
        if (
            not stat.S_ISREG(before.st_mode)
            or stat.S_IMODE(before.st_mode) != expected_mode
            or (expected_size is not None and before.st_size != expected_size)
            or before.st_size > max_bytes
        ):
            raise features.PMO1FeatureError("authenticated file identity differs")
        chunks = []
        remaining = max_bytes + 1
        while remaining:
            chunk = os.read(descriptor, min(1024 * 1024, remaining))
            if not chunk:
                break
            chunks.append(chunk)
            remaining -= len(chunk)
        raw = b"".join(chunks)
        after = os.fstat(descriptor)
        try:
            path_after = os.stat(path, follow_symlinks=False)
        except OSError as exc:
            raise features.PMO1FeatureError("authenticated file path changed") from exc
        if (
            len(raw) > max_bytes
            or _file_identity(before) != _file_identity(after)
            or _file_identity(after) != _file_identity(path_after)
            or (expected_size is not None and len(raw) != expected_size)
            or (expected_sha256 is not None and hashlib.sha256(raw).hexdigest() != expected_sha256)
        ):
            raise features.PMO1FeatureError("authenticated file evidence differs")
        return raw
    finally:
        os.close(descriptor)


def _parse_stream(raw: bytes, series_id: str) -> list[dict[str, object]]:
    rows = []
    previous: tuple[str, str, str] | None = None
    for ordinal, line in enumerate(raw.splitlines(), start=1):
        try:
            item = json.loads(line)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise features.PMO1FeatureError("successor interval JSONL differs") from exc
        if not isinstance(item, Mapping) or set(item) != {
            "observation_date", "realtime_start", "realtime_end", "value",
        }:
            raise features.PMO1FeatureError("successor interval schema differs")
        try:
            observed = date.fromisoformat(str(item["observation_date"]))
            start = date.fromisoformat(str(item["realtime_start"]))
            end = date.fromisoformat(str(item["realtime_end"]))
        except ValueError as exc:
            raise features.PMO1FeatureError("successor interval date differs") from exc
        identity = (observed.isoformat(), start.isoformat(), end.isoformat())
        if previous is not None and identity <= previous:
            raise features.PMO1FeatureError("successor interval order differs")
        if start > end:
            raise features.PMO1FeatureError("successor interval range differs")
        previous = identity
        raw_value = item["value"]
        if not isinstance(raw_value, str):
            raise features.PMO1FeatureError("successor interval value type differs")
        if raw_value == ".":
            continue
        revision_identity = {
            "series_id": series_id,
            "observation_date": observed.isoformat(),
            "realtime_start": start.isoformat(),
            "realtime_end": end.isoformat(),
            "stream_ordinal": ordinal,
            "value": raw_value,
        }
        rows.append({
            "series_id": series_id,
            "observation_date": observed.isoformat(),
            "realtime_start": datetime.combine(start, time.min, tzinfo=timezone.utc).isoformat(),
            "realtime_end": datetime.combine(end, time.max, tzinfo=timezone.utc).isoformat(),
            "revision_id": features.sha256(features.canonical_bytes(revision_identity)),
            "value": raw_value,
        })
    return rows


def load_production_rows(
    private_root: Path, manifest_path: Path, terminal_review_path: Path,
) -> tuple[features.VintageRow, ...]:
    manifest_raw = _read_bound_regular_file(
        manifest_path, expected_mode=0o600, max_bytes=MAX_CONTROL_FILE_BYTES,
        expected_sha256=PRIVATE_MANIFEST_SHA256,
    )
    review_raw = _read_bound_regular_file(
        terminal_review_path, expected_mode=0o644, max_bytes=MAX_CONTROL_FILE_BYTES,
        expected_sha256=TERMINAL_REVIEW_SHA256,
    )
    manifest = json.loads(manifest_raw)
    review = json.loads(review_raw)
    if (
        manifest_raw != snapshot.canonical_bytes(manifest)
        or review_raw != snapshot.canonical_bytes(review)
        or review.get("verdict") != "pass_as_immutable_input_to_separately_reviewed_freshness_gated_stage0_consumer"
        or review.get("private_manifest_sha256") != PRIVATE_MANIFEST_SHA256
    ):
        raise features.PMO1FeatureError("successor source review binding differs")
    summaries = manifest.get("series")
    if not isinstance(summaries, list) or [item.get("series_id") for item in summaries] != list(SERIES):
        raise features.PMO1FeatureError("successor source series universe differs")
    supplied = []
    for summary in summaries:
        series_id = str(summary["series_id"])
        path = private_root / f"{series_id}.jsonl"
        expected_size = summary.get("materialization_bytes")
        expected_sha = summary.get("materialization_sha256")
        if (
            not isinstance(expected_size, int) or isinstance(expected_size, bool)
            or expected_size < 0 or not isinstance(expected_sha, str)
        ):
            raise features.PMO1FeatureError("successor stream summary differs")
        review_summary = review.get("series", {}).get(series_id)
        if review_summary != {
            "bytes": expected_size,
            "rows": summary.get("interval_row_count"),
            "sha256": expected_sha,
        }:
            raise features.PMO1FeatureError("successor stream review differs")
        raw = _read_bound_regular_file(
            path, expected_mode=0o600, max_bytes=expected_size,
            expected_sha256=expected_sha, expected_size=expected_size,
        )
        if (
            summary.get("duplicate_pass_match") is not True
            or len(raw.splitlines()) != summary.get("interval_row_count")
        ):
            raise features.PMO1FeatureError("successor stream evidence differs")
        supplied.extend(_parse_stream(raw, series_id))
    return features.normalize_rows(supplied)

"""Manifest-bound, strictly offline streaming replay of ALFRED output type 1."""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import stat
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping, Sequence
from urllib.parse import parse_qs, urlsplit

from app.fund_policy import alfred_successor_acquisition_v4 as acquisition
from app.fund_policy import pmo1_alfred_snapshot_v1 as snapshot
from app.fund_policy.alfred_successor_reconstruction_v4 import (
    INITIAL_DGS10_VINTAGE_UNIT,
    SuccessorReconstructionError,
    decade_partitions,
    split_observation_interval,
    split_vintage_dates,
)


SNAPSHOT_SHA256 = "4de04a0a30da063229ded21bd8cedf3049776e71b33912fc40eb092cebf22ec9"
SNAPSHOT_TERMINAL_REVIEW_SHA256 = "e7b186c3604691fec6c594d4460f1dd78d9e0f1463f94d727d8ea63beb2cc394"
MAX_GROUP_ROWS = 500_000
MAX_INTERVAL_ROWS = 8_000_000
MAX_DATABASE_BYTES = 1024 * 1024 * 1024
MAX_MATERIALIZATION_BYTES = 2 * 1024 * 1024 * 1024
_VALUE = re.compile(r"\.|-?(0|[1-9][0-9]{0,31})(\.[0-9]{1,12})?")


@dataclass(frozen=True)
class Pair:
    response_path: str
    sidecar_path: str
    response_sha256: str
    response_bytes: int
    sidecar_sha256: str
    sidecar_bytes: int


class SnapshotIndex:
    @classmethod
    def production(
        cls, staging_root: Path, manifest_path: Path, terminal_review_path: Path,
    ) -> "SnapshotIndex":
        return cls(
            staging_root, manifest_path, SNAPSHOT_SHA256,
            terminal_review_path=terminal_review_path,
            expected_terminal_review_sha256=SNAPSHOT_TERMINAL_REVIEW_SHA256,
        )

    def __init__(
        self, staging_root: Path, manifest_path: Path,
        expected_sha256: str = SNAPSHOT_SHA256, *, expected_file_count: int = 12148,
        expected_vintage_counts: Mapping[str, int] = snapshot.EXPECTED_VINTAGE_COUNTS,
        terminal_review_path: Path | None = None,
        expected_terminal_review_sha256: str | None = SNAPSHOT_TERMINAL_REVIEW_SHA256,
    ) -> None:
        if expected_terminal_review_sha256 is not None:
            if terminal_review_path is None:
                raise SuccessorReconstructionError("offline replay terminal review is required")
            review_raw, _review_size, review_digest = snapshot._read_bound(
                terminal_review_path, snapshot.MAX_SIDECAR_BYTES, materialize=True
            )
            if review_raw is None or review_digest != expected_terminal_review_sha256:
                raise SuccessorReconstructionError("offline replay terminal review hash differs")
            review = json.loads(review_raw)
            if (
                review.get("verdict") != "pass_as_immutable_input_to_separately_reviewed_offline_streaming_consumer"
                or review.get("severity_counts") != {"P0": 0, "P1": 0, "P2": 0, "P3": 0}
                or review.get("manifest", {}).get("sha256") != expected_sha256
            ):
                raise SuccessorReconstructionError("offline replay terminal review verdict differs")
        raw, _size, digest = snapshot._read_bound(
            manifest_path, snapshot.MAX_BUNDLE_BYTES, materialize=True
        )
        if raw is None or digest != expected_sha256:
            raise SuccessorReconstructionError("offline replay snapshot hash differs")
        try:
            manifest = json.loads(raw)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise SuccessorReconstructionError("offline replay snapshot JSON differs") from exc
        if raw != snapshot.canonical_bytes(manifest):
            raise SuccessorReconstructionError("offline replay snapshot is noncanonical")
        if (
            not isinstance(manifest, Mapping)
            or manifest.get("artifact") != "PMO1_ALFRED_successor_output1_snapshot_v1"
            or manifest.get("accepted_vintage_counts") != dict(expected_vintage_counts)
            or manifest.get("authority") != {
                "allocation": False, "calibration": False, "deployment": False,
                "economic_values_read_or_emitted": False, "feature_construction": False,
                "network_or_provider_calls": False, "orders": False,
                "portfolio_outcomes": False, "selection": False, "trades": False,
            }
        ):
            raise SuccessorReconstructionError("offline replay snapshot schema differs")
        files = manifest.get("files")
        if not isinstance(files, list) or len(files) != expected_file_count:
            raise SuccessorReconstructionError("offline replay snapshot file universe differs")
        self.staging_root = staging_root
        self.manifest = manifest
        self.entries: dict[str, Mapping[str, object]] = {}
        for item in files:
            if (
                not isinstance(item, Mapping)
                or set(item) != {"path", "bytes", "sha256", "kind", "pass", "series_id"}
                or not isinstance(item.get("path"), str)
                or item["path"] in self.entries
            ):
                raise SuccessorReconstructionError("offline replay snapshot entry differs")
            self.entries[str(item["path"])] = item
        self.consumed: set[str] = set()

    def evidence(self, pass_name: str, series_id: str) -> Mapping[str, object]:
        matches = [
            item for item in self.manifest["series_evidence"]
            if item.get("pass") == pass_name and item.get("series_id") == series_id
        ]
        if len(matches) != 1:
            raise SuccessorReconstructionError("offline replay series evidence differs")
        return matches[0]

    def _read(self, relative: str, maximum: int, *, materialize: bool) -> bytes | None:
        entry = self.entries.get(relative)
        if entry is None:
            raise SuccessorReconstructionError("offline replay file is outside snapshot")
        raw, size, digest = snapshot._read_bound(
            self.staging_root / relative, maximum, materialize=materialize
        )
        if size != entry["bytes"] or digest != entry["sha256"]:
            raise SuccessorReconstructionError("offline replay file differs from snapshot")
        self.consumed.add(relative)
        return raw

    def pairs_for_unit(self, pass_name: str, series_id: str, logical_unit: str) -> tuple[Pair, ...]:
        prefix = f"{pass_name}/{logical_unit}.json"
        response_names = sorted(
            name for name, item in self.entries.items()
            if name.startswith(prefix) and item["kind"] == "response"
        )
        pairs = []
        for response_name in response_names:
            sidecar_name = str(Path(response_name).with_suffix(".json"))
            response = self.entries[response_name]
            sidecar = self.entries.get(sidecar_name)
            if sidecar is None or sidecar["kind"] != "sidecar":
                raise SuccessorReconstructionError("offline replay pair differs")
            pairs.append(Pair(
                response_name, sidecar_name, str(response["sha256"]), int(response["bytes"]),
                str(sidecar["sha256"]), int(sidecar["bytes"]),
            ))
        return tuple(pairs)

    def load_unit(
        self, pass_name: str, series_id: str, logical_unit: str, canonical_url: str,
    ) -> Mapping[str, Any]:
        pairs = self.pairs_for_unit(pass_name, series_id, logical_unit)
        successes = []
        for pair in pairs:
            sidecar_raw = self._read(pair.sidecar_path, snapshot.MAX_SIDECAR_BYTES, materialize=True)
            assert sidecar_raw is not None
            sidecar = json.loads(sidecar_raw)
            response_raw = self._read(pair.response_path, snapshot.MAX_RESPONSE_BYTES, materialize=True)
            assert response_raw is not None
            metadata = sidecar.get("response_metadata") if isinstance(sidecar, Mapping) else None
            if sidecar.get("canonical_url") != canonical_url or not isinstance(metadata, Mapping):
                raise SuccessorReconstructionError("offline replay sidecar request differs")
            if pair.response_path.endswith(".json.response"):
                if metadata.get("status_code") != 200:
                    raise SuccessorReconstructionError("offline replay success status differs")
                successes.append(response_raw)
            elif metadata.get("status_code") not in {429, 500, 502, 503, 504}:
                raise SuccessorReconstructionError("offline replay retry status differs")
        if not successes and pairs:
            raise acquisition.RetryableUnitError("snapshot contains retry-only request unit")
        if len(successes) != 1:
            raise SuccessorReconstructionError("offline replay requires exactly one staged success")
        try:
            payload = json.loads(successes[0])
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise SuccessorReconstructionError("offline replay response JSON differs") from exc
        if not isinstance(payload, Mapping):
            raise SuccessorReconstructionError("offline replay response object differs")
        return payload

    def require_exact_consumption(self, pass_name: str, series_id: str) -> None:
        expected = {
            name for name, item in self.entries.items()
            if item["pass"] == pass_name and item["series_id"] == series_id
        }
        if self.consumed.intersection(expected) != expected:
            raise SuccessorReconstructionError("offline replay did not consume exact snapshot partition")


def _universe(index: SnapshotIndex, pass_name: str, series_id: str) -> tuple[tuple[str, ...], str, str]:
    evidence = index.evidence(pass_name, series_id)
    vintages: set[str] = set()
    starts = []
    ends = []
    for name, item in index.entries.items():
        if (
            item["pass"] != pass_name or item["series_id"] != series_id
            or item["kind"] != "sidecar" or ".attempt-" in name
        ):
            continue
        raw = index._read(name, snapshot.MAX_SIDECAR_BYTES, materialize=True)
        assert raw is not None
        sidecar = json.loads(raw)
        query = parse_qs(urlsplit(sidecar["canonical_url"]).query, strict_parsing=True)
        vintages.update(query["vintage_dates"][0].split(","))
        starts.append(query["observation_start"][0])
        ends.append(query["observation_end"][0])
    ordered = tuple(sorted(vintages))
    vintage_hash = hashlib.sha256(snapshot.canonical_bytes(list(ordered))).hexdigest()
    if (
        len(ordered) != evidence["vintage_date_count"]
        or vintage_hash != evidence["vintage_universe_sha256"]
        or min(starts) != evidence["observation_start"]
        or max(ends) != evidence["observation_end"]
    ):
        raise SuccessorReconstructionError("offline replay universe differs from snapshot")
    return ordered, min(starts), max(ends)


def _valid_value(value: object) -> str:
    if not isinstance(value, str) or len(value) > 64 or not value.isascii() or _VALUE.fullmatch(value) is None:
        raise SuccessorReconstructionError("offline replay value grammar differs")
    return value


def _database_bytes(connection: sqlite3.Connection) -> int:
    page_count = int(connection.execute("PRAGMA page_count").fetchone()[0])
    page_size = int(connection.execute("PRAGMA page_size").fetchone()[0])
    return page_count * page_size


def _insert_rows(
    connection: sqlite3.Connection, rows: Sequence[Mapping[str, Any]], inserted: int,
) -> int:
    for row in rows:
        identity = (str(row["date"]), str(row["realtime_start"]), str(row["realtime_end"]))
        value = _valid_value(row["value"])
        existing = connection.execute(
            "SELECT value FROM intervals WHERE observation_date=? AND realtime_start=? AND realtime_end=?",
            identity,
        ).fetchone()
        if existing is not None and existing[0] != value:
            raise SuccessorReconstructionError("offline replay interval conflict")
        if existing is None:
            if inserted >= MAX_INTERVAL_ROWS:
                raise SuccessorReconstructionError("offline replay interval-row limit exceeded")
            connection.execute("INSERT INTO intervals VALUES (?,?,?,?)", (*identity, value))
            inserted += 1
            if _database_bytes(connection) > MAX_DATABASE_BYTES:
                raise SuccessorReconstructionError("offline replay database-byte limit exceeded")
    return inserted


def _coalesce_rows(rows: Sequence[Mapping[str, Any]]) -> list[dict[str, str]]:
    normalized: list[dict[str, str]] = []
    for supplied in sorted(
        rows,
        key=lambda row: (
            str(row["date"]), str(row["realtime_start"]), str(row["realtime_end"]),
        ),
    ):
        current = {
            "date": str(supplied["date"]),
            "realtime_start": str(supplied["realtime_start"]),
            "realtime_end": str(supplied["realtime_end"]),
            "value": _valid_value(supplied["value"]),
        }
        previous = normalized[-1] if normalized and normalized[-1]["date"] == current["date"] else None
        if previous is None:
            normalized.append(current)
            continue
        if previous["realtime_end"] > current["realtime_start"]:
            raise SuccessorReconstructionError("offline replay realtime intervals overlap")
        if previous["realtime_end"] == current["realtime_start"]:
            if previous["value"] != current["value"]:
                raise SuccessorReconstructionError("offline replay realtime intervals overlap")
            previous["realtime_end"] = max(previous["realtime_end"], current["realtime_end"])
            continue
        normalized.append(current)
    return normalized


def _validate_interval_chains(connection: sqlite3.Connection) -> None:
    observations = connection.execute(
        "SELECT DISTINCT observation_date FROM intervals ORDER BY observation_date"
    ).fetchall()
    for (observed,) in observations:
        supplied = [{
            "date": row[0], "realtime_start": row[1], "realtime_end": row[2], "value": row[3],
        } for row in connection.execute(
            "SELECT observation_date,realtime_start,realtime_end,value FROM intervals "
            "WHERE observation_date=? ORDER BY realtime_start,realtime_end",
            (observed,),
        )]
        normalized = _coalesce_rows(supplied)
        if normalized != supplied:
            connection.execute("DELETE FROM intervals WHERE observation_date=?", (observed,))
            connection.executemany(
                "INSERT INTO intervals VALUES (?,?,?,?)",
                [(
                    item["date"], item["realtime_start"], item["realtime_end"], item["value"],
                ) for item in normalized],
            )
        if _database_bytes(connection) > MAX_DATABASE_BYTES:
            raise SuccessorReconstructionError("offline replay database-byte limit exceeded")


def _create_private_database(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if path.parent.resolve(strict=True) != path.parent.absolute():
        raise SuccessorReconstructionError("offline replay database parent contains a symlink")
    parent_mode = stat.S_IMODE(os.stat(path.parent).st_mode)
    if parent_mode & 0o077:
        raise SuccessorReconstructionError("offline replay database parent is not private")
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    os.close(descriptor)
    connection = sqlite3.connect(f"file:{path}?mode=rw", uri=True)
    journal_mode = str(connection.execute("PRAGMA journal_mode=MEMORY").fetchone()[0]).lower()
    if journal_mode != "memory":
        connection.close()
        raise SuccessorReconstructionError("offline replay memory journal was not accepted")
    connection.execute("PRAGMA temp_store=MEMORY")
    if int(connection.execute("PRAGMA temp_store").fetchone()[0]) != 2:
        connection.close()
        raise SuccessorReconstructionError("offline replay memory temp store was not accepted")
    connection.execute("PRAGMA synchronous=OFF")
    return connection


def _consume_unit(
    index: SnapshotIndex, pass_name: str, series_id: str, vintages: tuple[str, ...],
    observation_start: str, observation_end: str, *, adaptive: bool,
) -> tuple[Mapping[str, Any], ...]:
    logical = acquisition._unit_id(
        pass_name, series_id, 1, vintages, observation_start, observation_end
    )
    params = {
        "series_id": series_id, "observation_start": observation_start,
        "observation_end": observation_end, "units": "lin", "sort_order": "asc",
        "output_type": 1, "vintage_dates": ",".join(vintages), "limit": 100000, "offset": 0,
    }
    canonical_url = acquisition._canonical_url("series/observations", params)
    try:
        payload = index.load_unit(pass_name, series_id, logical, canonical_url)
        rows = acquisition._validate_observation_payload(
            payload, output_type=1, series_id=series_id, requested_vintages=vintages,
            observation_start=observation_start, observation_end=observation_end,
        )
        if len(rows) > MAX_GROUP_ROWS:
            raise SuccessorReconstructionError("offline replay unit-row limit exceeded")
        return rows
    except (acquisition.RetryableUnitError, acquisition.ResponseTooLargeError):
        if not adaptive:
            raise
        if len(vintages) > 1:
            left, right = split_vintage_dates(vintages)
            left_rows = _consume_unit(index, pass_name, series_id, left, observation_start, observation_end, adaptive=True)
            right_rows = _consume_unit(index, pass_name, series_id, right, observation_start, observation_end, adaptive=True)
            if len(left_rows) + len(right_rows) > MAX_GROUP_ROWS:
                raise SuccessorReconstructionError("offline replay recursive-row limit exceeded")
            return left_rows + right_rows
        if observation_start < observation_end:
            left, right = split_observation_interval(observation_start, observation_end)
            left_rows = _consume_unit(index, pass_name, series_id, vintages, left[0], left[1], adaptive=True)
            right_rows = _consume_unit(index, pass_name, series_id, vintages, right[0], right[1], adaptive=True)
            if len(left_rows) + len(right_rows) > MAX_GROUP_ROWS:
                raise SuccessorReconstructionError("offline replay recursive-row limit exceeded")
            return left_rows + right_rows
        raise


def replay_series(
    index: SnapshotIndex, pass_name: str, series_id: str, database_path: Path,
) -> dict[str, object]:
    vintages, observation_start, observation_end = _universe(index, pass_name, series_id)
    connection = _create_private_database(database_path)
    try:
        connection.execute("CREATE TABLE intervals (observation_date TEXT, realtime_start TEXT, realtime_end TEXT, value TEXT, PRIMARY KEY(observation_date,realtime_start,realtime_end)) WITHOUT ROWID")
        chunk_size = INITIAL_DGS10_VINTAGE_UNIT if series_id == "DGS10" else acquisition.OUTPUT_CHUNK_SIZE[1]
        groups = acquisition._overlap_chunks(vintages, chunk_size)
        ranges = decade_partitions(observation_start, observation_end) if series_id == "DGS10" else [(observation_start, observation_end)]
        inserted = 0
        previous_group: dict[str, object] | None = None
        for vintage_group in groups:
            group_rows: list[Mapping[str, Any]] = []
            for range_start, range_end in ranges:
                bounded_end = min(range_end, vintage_group[-1], observation_end)
                if bounded_end < range_start:
                    continue
                rows = _consume_unit(
                    index, pass_name, series_id, vintage_group, range_start, bounded_end,
                    adaptive=series_id == "DGS10",
                )
                group_rows.extend(rows)
                if len(group_rows) > MAX_GROUP_ROWS:
                    raise SuccessorReconstructionError("offline replay group-row limit exceeded")
                inserted = _insert_rows(connection, rows, inserted)
            normalized_rows = _coalesce_rows(
                acquisition._merge_interval_rows(group_rows)
            )
            current_group = {"vintage_dates": list(vintage_group), "rows": normalized_rows}
            if previous_group is not None:
                acquisition._verify_vintage_group_overlap(
                    series_id, 1, [previous_group, current_group]
                )
            previous_group = current_group
        _validate_interval_chains(connection)
        if _database_bytes(connection) > MAX_DATABASE_BYTES:
            raise SuccessorReconstructionError("offline replay database-byte limit exceeded")
        connection.commit()
        index.require_exact_consumption(pass_name, series_id)
        digest = hashlib.sha256()
        count = 0
        for row in connection.execute("SELECT observation_date,realtime_start,realtime_end,value FROM intervals ORDER BY observation_date,realtime_start,realtime_end"):
            digest.update(snapshot.canonical_bytes({
                "observation_date": row[0], "realtime_start": row[1],
                "realtime_end": row[2], "value": row[3],
            }))
            count += 1
        return {
            "pass": pass_name, "series_id": series_id,
            "interval_row_count": count,
            "interval_stream_sha256": digest.hexdigest(),
            "vintage_date_count": len(vintages),
            "observation_start": observation_start,
            "observation_end": observation_end,
        }
    finally:
        connection.close()


def replay_duplicate_pair(
    index: SnapshotIndex, series_id: str, private_directory: Path,
    output_path: Path | None = None,
) -> dict[str, object]:
    paths = [
        private_directory / f"{series_id}.pass-1.sqlite",
        private_directory / f"{series_id}.pass-2.sqlite",
    ]
    try:
        first = replay_series(index, "successor-pass-1", series_id, paths[0])
        second = replay_series(index, "successor-pass-2", series_id, paths[1])
        compared = (
            "series_id", "interval_row_count", "interval_stream_sha256",
            "vintage_date_count", "observation_start", "observation_end",
        )
        if any(first[key] != second[key] for key in compared):
            raise SuccessorReconstructionError("offline replay duplicate passes differ")
        result = {
            key: first[key] for key in compared
        } | {"duplicate_pass_match": True}
        if output_path is not None:
            descriptor = os.open(output_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            digest = hashlib.sha256()
            total = 0
            connection = sqlite3.connect(f"file:{paths[0]}?mode=ro", uri=True)
            try:
                with os.fdopen(descriptor, "wb", closefd=False) as handle:
                    for row in connection.execute(
                        "SELECT observation_date,realtime_start,realtime_end,value FROM intervals "
                        "ORDER BY observation_date,realtime_start,realtime_end"
                    ):
                        payload = snapshot.canonical_bytes({
                            "observation_date": row[0], "realtime_start": row[1],
                            "realtime_end": row[2], "value": row[3],
                        })
                        handle.write(payload)
                        digest.update(payload)
                        total += len(payload)
                    handle.flush()
                    os.fsync(handle.fileno())
            finally:
                connection.close()
                os.close(descriptor)
            if digest.hexdigest() != first["interval_stream_sha256"]:
                output_path.unlink(missing_ok=True)
                raise SuccessorReconstructionError("offline replay materialization hash differs")
            result.update({
                "materialization_bytes": total,
                "materialization_sha256": digest.hexdigest(),
            })
        return result
    finally:
        for path in paths:
            path.unlink(missing_ok=True)
            for suffix in ("-journal", "-wal", "-shm"):
                Path(str(path) + suffix).unlink(missing_ok=True)

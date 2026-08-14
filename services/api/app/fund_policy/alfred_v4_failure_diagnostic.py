"""Bounded value-blind structural diagnosis of the sealed ALFRED v4 package."""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import os
import re
import time
import tracemalloc
from dataclasses import dataclass
from pathlib import Path
from typing import Any, BinaryIO, Mapping
from urllib.parse import parse_qs, urlsplit

from app.fund_policy.raw_source_archive import AUTHORITY, canonical_bytes, content_hash


DESIGN_SHA256 = "62fbd9a86ae6104e93881c8a25af4378e9a4c6e12ddc7053509c2bab09a9ffd1"
DESIGN_REVIEW_SHA256 = "f0b95d75b3a5e415b6c9771e5e72b15b67a02bbe6a02fa0e49b856b0ab13c924"
OWNER_ACCEPTANCE_SHA256 = "2b1b227fb0a79932b79e67c95fb81066ea54b876fe6a5662f195dc1cb9b25267"
PACKAGE_FILE_SHA256 = "b80e4ec18a30312a8f552531ae778684005fcb0cc787ed603de8e3071ded3cc8"
PACKAGE_FILE_BYTES = 2_153_804_834
MANIFEST_HASH = "0c60357cbdaedb10220a0771dd7e49a0acd2ef35f5aaff711c1b5162913eebbd"
MANIFEST_PAYLOAD_COUNT = 12_294
MANIFEST_CONTENT_BYTES = 1_597_612_566
PACKAGE_PAYLOAD_HASH_PATTERN = re.compile(r"[0-9a-f]{64}")
APPROVED_SERIES = (
    "BAA10Y",
    "BAMLH0A0HYM2",
    "CPIAUCSL",
    "DEXUSEU",
    "DGS10",
    "FEDFUNDS",
    "INDPRO",
    "T10Y2Y",
    "T10YIE",
    "VIXCLS",
)
MAX_DECODED_PAYLOAD_BYTES = 134_217_728
MAX_RESPONSE_ROWS = 100_000
MAX_JSON_DEPTH = 16
MAX_FIELD_NAME_BYTES = 512
MAX_NONPAYLOAD_SCALAR_BYTES = 1_048_576
MAX_WALL_CLOCK_SECONDS = 21_600
MAX_APPLICATION_MEMORY_BYTES = 268_435_456
BASE64_CHUNK_BYTES = 1_048_576
MANIFEST_CAPTURE_BYTES = 128 * 1024 * 1024
ZERO_AUTHORITY = {
    "provider_calls": False,
    "new_economic_value_acquisition": False,
    "bundle_consumer_use": False,
    "successor_v5": False,
    "historical_point_in_time_admission": False,
    "feature_construction": False,
    "calibration": False,
    "timing_ranking_or_selection": False,
    "allocation_deployment_orders_or_trades": False,
}


class DiagnosticError(RuntimeError):
    """Fail-closed structural diagnostic error with no provider-value detail."""


class ResourceGuard:
    def __init__(self, maximum_seconds: int = MAX_WALL_CLOCK_SECONDS) -> None:
        self.deadline = time.monotonic() + maximum_seconds
        if not tracemalloc.is_tracing():
            tracemalloc.start()

    def check(self) -> None:
        if time.monotonic() > self.deadline:
            raise DiagnosticError("wall-clock resource limit exceeded")
        current, _peak = tracemalloc.get_traced_memory()
        if current > MAX_APPLICATION_MEMORY_BYTES:
            raise DiagnosticError("application-memory resource limit exceeded")


def sha256_file(
    path: Path, chunk_size: int = 1_048_576, guard: ResourceGuard | None = None
) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        while chunk := source.read(chunk_size):
            digest.update(chunk)
            if guard is not None:
                guard.check()
    return digest.hexdigest()


def require_governance(root: Path) -> None:
    bindings = (
        (
            root / "docs/fund/stage4-alfred-v4-failure-diagnostic-and-provenance-proposal-v4-2026-08-09.json",
            DESIGN_SHA256,
        ),
        (
            root / "docs/fund/stage4-alfred-v4-failure-diagnostic-and-provenance-proposal-v4-independent-review-2026-08-09.json",
            DESIGN_REVIEW_SHA256,
        ),
        (
            root / "docs/fund/stage4-alfred-v4-failure-diagnostic-and-provenance-owner-acceptance-2026-08-09.json",
            OWNER_ACCEPTANCE_SHA256,
        ),
    )
    for path, expected in bindings:
        if sha256_file(path) != expected:
            raise DiagnosticError("governance binding mismatch")


class FileJSONReader:
    """Small canonical-JSON reader that never materializes package payload strings."""

    def __init__(self, source: BinaryIO, guard: ResourceGuard | None = None) -> None:
        self.source = source
        self.pending: int | None = None
        self.guard = guard
        self.bytes_read = 0
        self.buffer = b""
        self.buffer_position = 0

    def _fill(self) -> bool:
        self.buffer = self.source.read(1_048_576)
        self.buffer_position = 0
        self.bytes_read += len(self.buffer)
        if self.guard is not None:
            self.guard.check()
        return bool(self.buffer)

    def read_byte(self) -> int | None:
        if self.pending is not None:
            value, self.pending = self.pending, None
            return value
        if self.buffer_position >= len(self.buffer) and not self._fill():
            return None
        value = self.buffer[self.buffer_position]
        self.buffer_position += 1
        return value

    def peek(self) -> int | None:
        if self.pending is None:
            self.pending = self.read_byte()
        return self.pending

    def expect(self, expected: bytes) -> None:
        supplied = bytes(self.read_byte() or 0 for _ in expected)
        if supplied != expected:
            raise DiagnosticError("package canonical structure mismatch")

    def read_string(self, maximum: int = MAX_NONPAYLOAD_SCALAR_BYTES) -> str:
        self.expect(b'"')
        raw = bytearray(b'"')
        escaped = False
        while True:
            value = self.read_byte()
            if value is None:
                raise DiagnosticError("unterminated JSON string")
            raw.append(value)
            if len(raw) > maximum + 2:
                raise DiagnosticError("JSON scalar resource limit exceeded")
            if escaped:
                escaped = False
            elif value == 92:
                escaped = True
            elif value == 34:
                break
        try:
            parsed = json.loads(bytes(raw))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise DiagnosticError("invalid JSON string") from exc
        if not isinstance(parsed, str):
            raise DiagnosticError("JSON string type mismatch")
        return parsed

    def capture_value(self, maximum: int = MAX_NONPAYLOAD_SCALAR_BYTES) -> bytes:
        first = self.peek()
        if first is None:
            raise DiagnosticError("missing JSON value")
        output = bytearray()
        if first not in (91, 123):
            if first == 34:
                value = self.read_string(maximum)
                encoded = canonical_bytes(value)
                if len(encoded) > maximum:
                    raise DiagnosticError("JSON scalar resource limit exceeded")
                return encoded
            while True:
                value = self.peek()
                if value is None or value in (44, 93, 125):
                    break
                output.append(self.read_byte())
                if len(output) > maximum:
                    raise DiagnosticError("JSON scalar resource limit exceeded")
            return bytes(output)
        depth = 0
        in_string = False
        escaped = False
        while True:
            value = self.read_byte()
            if value is None:
                raise DiagnosticError("unterminated JSON container")
            output.append(value)
            if len(output) > maximum:
                raise DiagnosticError("JSON container resource limit exceeded")
            if in_string:
                if escaped:
                    escaped = False
                elif value == 92:
                    escaped = True
                elif value == 34:
                    in_string = False
                continue
            if value == 34:
                in_string = True
            elif value in (91, 123):
                depth += 1
                if depth > MAX_JSON_DEPTH:
                    raise DiagnosticError("JSON depth resource limit exceeded")
            elif value in (93, 125):
                depth -= 1
                if depth == 0:
                    break
        return bytes(output)

    def read_value(self, maximum: int = MAX_NONPAYLOAD_SCALAR_BYTES) -> Any:
        try:
            return json.loads(self.capture_value(maximum))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise DiagnosticError("invalid bounded JSON value") from exc

    def read_base64_chunk(self, maximum: int) -> tuple[bytes, bool]:
        if self.pending is not None:
            raise DiagnosticError("base64 reader has pending JSON state")
        output = bytearray()
        while len(output) < maximum:
            if self.buffer_position >= len(self.buffer) and not self._fill():
                raise DiagnosticError("unterminated base64 payload")
            available = min(maximum - len(output), len(self.buffer) - self.buffer_position)
            end = self.buffer.find(b'"', self.buffer_position, self.buffer_position + available)
            if end >= 0:
                output.extend(self.buffer[self.buffer_position:end])
                self.buffer_position = end + 1
                return bytes(output), True
            output.extend(
                self.buffer[self.buffer_position : self.buffer_position + available]
            )
            self.buffer_position += available
        return bytes(output), False


class Base64DecodedStream:
    """Incrementally decode one package response_base64 string."""

    def __init__(self, reader: FileJSONReader) -> None:
        self.reader = reader
        self.buffer = bytearray()
        self.position = 0
        self.finished = False
        self.digest = hashlib.sha256()
        self.decoded_bytes = 0
        reader.expect(b'"')

    def _fill(self) -> None:
        if self.finished:
            return
        encoded, self.finished = self.reader.read_base64_chunk(BASE64_CHUNK_BYTES)
        if re.fullmatch(rb"[A-Za-z0-9+/=]*", encoded) is None:
            raise DiagnosticError("invalid base64 payload character")
        if not self.finished and len(encoded) % 4:
            raise DiagnosticError("base64 chunk alignment failure")
        if self.finished and len(encoded) % 4:
            raise DiagnosticError("base64 terminal alignment failure")
        try:
            decoded = base64.b64decode(encoded, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise DiagnosticError("invalid base64 payload") from exc
        self.decoded_bytes += len(decoded)
        if self.decoded_bytes > MAX_DECODED_PAYLOAD_BYTES:
            raise DiagnosticError("decoded payload resource limit exceeded")
        self.digest.update(decoded)
        self.buffer = bytearray(decoded)
        self.position = 0

    def read_byte(self) -> int | None:
        while self.position >= len(self.buffer):
            if self.finished:
                return None
            self._fill()
            if self.finished and not self.buffer:
                return None
        value = self.buffer[self.position]
        self.position += 1
        return value

    def read_all(self, maximum: int) -> bytes:
        output = bytearray()
        while (value := self.read_byte()) is not None:
            output.append(value)
            if len(output) > maximum:
                raise DiagnosticError("bounded payload materialization limit exceeded")
        return bytes(output)

    def drain(self) -> None:
        self.position = len(self.buffer)
        while not self.finished:
            self._fill()
            self.position = len(self.buffer)


class ResponseJSONReader:
    """Token reader that can skip economic scalar values without materializing them."""

    def __init__(self, source: Base64DecodedStream) -> None:
        self.source = source
        self.pending: int | None = None

    def read_byte(self) -> int | None:
        if self.pending is not None:
            value, self.pending = self.pending, None
            return value
        return self.source.read_byte()

    def peek(self) -> int | None:
        if self.pending is None:
            self.pending = self.read_byte()
        return self.pending

    def whitespace(self) -> None:
        while self.peek() in (9, 10, 13, 32):
            self.read_byte()

    def expect(self, expected: int) -> None:
        self.whitespace()
        if self.read_byte() != expected:
            raise DiagnosticError("provider JSON structure mismatch")

    def string(self, *, materialize: bool, maximum: int = MAX_FIELD_NAME_BYTES) -> str | None:
        self.whitespace()
        if self.read_byte() != 34:
            raise DiagnosticError("provider JSON string expected")
        raw = bytearray(b'"') if materialize else None
        count = 0
        escaped = False
        while True:
            value = self.read_byte()
            if value is None:
                raise DiagnosticError("unterminated provider JSON string")
            count += 1
            if count > maximum:
                raise DiagnosticError("provider JSON field limit exceeded")
            if raw is not None:
                raw.append(value)
            if escaped:
                escaped = False
            elif value == 92:
                escaped = True
            elif value == 34:
                break
        if raw is None:
            return None
        try:
            value = json.loads(bytes(raw))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise DiagnosticError("invalid provider JSON string") from exc
        if not isinstance(value, str):
            raise DiagnosticError("provider JSON string type mismatch")
        return value

    def scalar(self, maximum: int = MAX_NONPAYLOAD_SCALAR_BYTES) -> str:
        self.whitespace()
        output = bytearray()
        while True:
            value = self.peek()
            if value is None or value in (9, 10, 13, 32, 44, 93, 125):
                break
            output.append(self.read_byte())
            if len(output) > maximum:
                raise DiagnosticError("provider scalar resource limit exceeded")
        if not output:
            raise DiagnosticError("provider scalar expected")
        try:
            return output.decode("ascii")
        except UnicodeDecodeError as exc:
            raise DiagnosticError("provider scalar is not ASCII") from exc

    def skip_value(self, depth: int = 0) -> None:
        if depth > MAX_JSON_DEPTH:
            raise DiagnosticError("provider JSON depth resource limit exceeded")
        self.whitespace()
        value = self.peek()
        if value == 34:
            self.string(materialize=False, maximum=MAX_NONPAYLOAD_SCALAR_BYTES)
            return
        if value == 123:
            self.expect(123)
            if self.peek() == 125:
                self.read_byte()
                return
            while True:
                self.string(materialize=False)
                self.expect(58)
                self.skip_value(depth + 1)
                self.whitespace()
                marker = self.read_byte()
                if marker == 125:
                    return
                if marker != 44:
                    raise DiagnosticError("provider object delimiter mismatch")
        elif value == 91:
            self.expect(91)
            self.whitespace()
            if self.peek() == 93:
                self.read_byte()
                return
            while True:
                self.skip_value(depth + 1)
                self.whitespace()
                marker = self.read_byte()
                if marker == 93:
                    return
                if marker != 44:
                    raise DiagnosticError("provider array delimiter mismatch")
        else:
            self.scalar()


@dataclass(frozen=True)
class Output2Diagnostic:
    row_count: int
    declared_count: int
    expected_column_count: int
    sparse_row_count: int
    complete_row_count: int
    minimum_missing_columns: int
    maximum_missing_columns: int
    missing_column_histogram: Mapping[str, int]
    unexpected_column_count: int
    rows_without_date_field: int
    duplicate_observation_date_count: int
    sparse_envelope: Mapping[str, bool]
    exact_requested_column_set: bool
    subset_requested_column_set: bool
    requested_column_coverage: bool
    top_level_field_count: int
    top_level_contract_exact: bool


EXPECTED_TOP_LEVEL_FIELDS = {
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


def inspect_output2(
    source: Base64DecodedStream, *, series_id: str, expected_columns: set[str]
) -> Output2Diagnostic:
    reader = ResponseJSONReader(source)
    reader.expect(123)
    top_fields: set[str] = set()
    declared_count: int | None = None
    row_count = 0
    sparse_positions: list[int] = []
    complete_rows = 0
    missing_histogram: dict[str, int] = {}
    unexpected_columns = 0
    missing_date = 0
    duplicate_dates = 0
    seen_dates: set[str] = set()
    covered_columns: set[str] = set()
    while True:
        reader.whitespace()
        if reader.peek() == 125:
            reader.read_byte()
            break
        key = reader.string(materialize=True)
        assert key is not None
        if key == "error_code":
            raise DiagnosticError("terminal provider body contains top-level error code")
        if key in top_fields:
            raise DiagnosticError("duplicate provider top-level field")
        top_fields.add(key)
        reader.expect(58)
        if key == "count":
            try:
                declared_count = int(reader.scalar())
            except ValueError as exc:
                raise DiagnosticError("invalid provider declared count") from exc
        elif key == "observations":
            reader.expect(91)
            reader.whitespace()
            if reader.peek() != 93:
                while True:
                    if row_count >= MAX_RESPONSE_ROWS:
                        raise DiagnosticError("provider row resource limit exceeded")
                    reader.expect(123)
                    row_keys: set[str] = set()
                    supplied: set[str] = set()
                    observation_date: str | None = None
                    reader.whitespace()
                    if reader.peek() != 125:
                        while True:
                            row_key = reader.string(materialize=True)
                            assert row_key is not None
                            if row_key in row_keys:
                                raise DiagnosticError("duplicate provider row field")
                            row_keys.add(row_key)
                            reader.expect(58)
                            if row_key == "date":
                                observation_date = reader.string(materialize=True, maximum=64)
                            else:
                                if row_key in expected_columns:
                                    supplied.add(row_key)
                                    covered_columns.add(row_key)
                                else:
                                    unexpected_columns += 1
                                reader.skip_value()
                            reader.whitespace()
                            marker = reader.read_byte()
                            if marker == 125:
                                break
                            if marker != 44:
                                raise DiagnosticError("provider row delimiter mismatch")
                    else:
                        reader.read_byte()
                    if observation_date is None:
                        missing_date += 1
                    elif observation_date in seen_dates:
                        duplicate_dates += 1
                    else:
                        seen_dates.add(observation_date)
                    missing = len(expected_columns - supplied)
                    missing_histogram[str(missing)] = missing_histogram.get(str(missing), 0) + 1
                    if missing:
                        sparse_positions.append(row_count)
                    else:
                        complete_rows += 1
                    row_count += 1
                    reader.whitespace()
                    marker = reader.read_byte()
                    if marker == 93:
                        break
                    if marker != 44:
                        raise DiagnosticError("provider observations delimiter mismatch")
            else:
                reader.read_byte()
        else:
            reader.skip_value()
        reader.whitespace()
        marker = reader.read_byte()
        if marker == 125:
            break
        if marker != 44:
            raise DiagnosticError("provider top-level delimiter mismatch")
    reader.whitespace()
    if reader.read_byte() is not None:
        raise DiagnosticError("provider JSON has trailing bytes")
    if declared_count is None:
        raise DiagnosticError("provider declared count is absent")
    sparse = len(sparse_positions)
    minimum = min((int(key) for key in missing_histogram), default=0)
    maximum = max((int(key) for key in missing_histogram), default=0)
    leading = bool(sparse_positions and sparse_positions[0] == 0)
    trailing = bool(sparse_positions and sparse_positions[-1] == row_count - 1)
    interior = any(position not in {0, row_count - 1} for position in sparse_positions)
    return Output2Diagnostic(
        row_count=row_count,
        declared_count=declared_count,
        expected_column_count=len(expected_columns),
        sparse_row_count=sparse,
        complete_row_count=complete_rows,
        minimum_missing_columns=minimum,
        maximum_missing_columns=maximum,
        missing_column_histogram=dict(sorted(missing_histogram.items(), key=lambda item: int(item[0]))),
        unexpected_column_count=unexpected_columns,
        rows_without_date_field=missing_date,
        duplicate_observation_date_count=duplicate_dates,
        sparse_envelope={"leading": leading, "interior": interior, "trailing": trailing},
        exact_requested_column_set=(sparse == 0 and unexpected_columns == 0 and missing_date == 0),
        subset_requested_column_set=(unexpected_columns == 0 and missing_date == 0),
        requested_column_coverage=(covered_columns == expected_columns),
        top_level_field_count=len(top_fields),
        top_level_contract_exact=(top_fields == EXPECTED_TOP_LEVEL_FIELDS),
    )


def validate_terminal_json(source: Base64DecodedStream) -> None:
    """Parse a bounded terminal JSON object without materializing its values."""

    reader = ResponseJSONReader(source)
    reader.expect(123)
    seen: set[str] = set()
    reader.whitespace()
    if reader.peek() == 125:
        reader.read_byte()
    else:
        while True:
            key = reader.string(materialize=True)
            assert key is not None
            if key in seen:
                raise DiagnosticError("terminal provider body has duplicate field")
            seen.add(key)
            if key == "error_code":
                raise DiagnosticError("terminal provider body contains top-level error code")
            reader.expect(58)
            reader.skip_value()
            reader.whitespace()
            marker = reader.read_byte()
            if marker == 125:
                break
            if marker != 44:
                raise DiagnosticError("terminal provider body delimiter mismatch")
    reader.whitespace()
    if reader.read_byte() is not None:
        raise DiagnosticError("terminal provider body has trailing bytes")


ENTRY_METADATA_KEYS = {
    "archive_entry_hash",
    "source_id",
    "canonical_url",
    "retrieved_at",
    "content_type",
    "content_length",
    "logical_payload_name",
    "retrieval_batch_id",
    "research_profile_id",
    "payload_sha256",
}
PAYLOAD_KEY_ORDER = (
    "archive_entry_hash",
    "canonical_url",
    "content_length",
    "content_type",
    "logical_payload_name",
    "payload_sha256",
    "research_profile_id",
    "response_base64",
    "retrieval_batch_id",
    "retrieved_at",
    "source_id",
)
REQUEST_BASE_PATTERN = (
    r"successor-pass-([12])\.([A-Z0-9]+)\.output-([1-4])\.([0-9a-f]{24})\.json"
)
TERMINAL_RE = re.compile(r"^" + REQUEST_BASE_PATTERN + r"$")
REJECTION_CATEGORIES = {
    "content_length_mismatch",
    "compressed_success_response",
    "malformed_json_success_response",
    "provider_semantic_error",
}
TRANSPORT_CLASSES = {"ConnectTimeout", "ReadTimeout", "ConnectionError"}


@dataclass
class ScannedEntry:
    metadata: dict[str, Any]
    sidecar: dict[str, Any] | None = None
    output2: Output2Diagnostic | None = None
    generated: dict[str, Any] | None = None


def _entry_metadata_hash(metadata: Mapping[str, Any]) -> str:
    body = {key: metadata[key] for key in ENTRY_METADATA_KEYS if key != "archive_entry_hash"}
    return content_hash(body)


def _expected_output2_columns(url: str, series_id: str) -> set[str]:
    query = parse_qs(urlsplit(url).query, strict_parsing=True)
    if query.get("series_id") != [series_id] or query.get("output_type") != ["2"]:
        raise DiagnosticError("output-2 request identity mismatch")
    vintages = query.get("vintage_dates", [""])[0].split(",")
    if not vintages or any(not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", item) for item in vintages):
        raise DiagnosticError("output-2 request vintage structure mismatch")
    return {f"{series_id}_{item.replace('-', '')}" for item in vintages}


def _read_package_payload(
    reader: FileJSONReader,
    expected_metadata: Mapping[str, Any],
) -> ScannedEntry:
    reader.expect(b"{")
    metadata: dict[str, Any] = {}
    sidecar: dict[str, Any] | None = None
    output2: Output2Diagnostic | None = None
    generated: dict[str, Any] | None = None
    stream: Base64DecodedStream | None = None
    for index, expected_key in enumerate(PAYLOAD_KEY_ORDER):
        if index:
            reader.expect(b",")
        key = reader.read_string(MAX_FIELD_NAME_BYTES)
        if key != expected_key:
            raise DiagnosticError("package payload key order mismatch")
        reader.expect(b":")
        if key == "response_base64":
            logical_name = str(metadata.get("logical_payload_name") or "")
            stream = Base64DecodedStream(reader)
            terminal = TERMINAL_RE.fullmatch(logical_name)
            if logical_name == "successor-acquisition-summary.json":
                raw = stream.read_all(MAX_NONPAYLOAD_SCALAR_BYTES)
                try:
                    parsed = json.loads(raw)
                except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                    raise DiagnosticError("generated acquisition summary is not JSON") from exc
                if not isinstance(parsed, dict):
                    raise DiagnosticError("generated acquisition summary is not an object")
                generated = parsed
            elif logical_name.endswith(".metadata.json"):
                raw = stream.read_all(MAX_NONPAYLOAD_SCALAR_BYTES)
                try:
                    parsed = json.loads(raw)
                except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                    raise DiagnosticError("capture sidecar is not bounded JSON") from exc
                if not isinstance(parsed, dict):
                    raise DiagnosticError("capture sidecar is not an object")
                sidecar = parsed
            elif terminal:
                series_id = terminal.group(2)
                if series_id not in APPROVED_SERIES:
                    raise DiagnosticError("terminal series is outside approved scope")
                if int(terminal.group(3)) == 2:
                    expected_columns = _expected_output2_columns(
                        str(metadata.get("canonical_url") or ""), series_id
                    )
                    output2 = inspect_output2(
                        stream, series_id=series_id, expected_columns=expected_columns
                    )
                else:
                    validate_terminal_json(stream)
            else:
                stream.drain()
            if stream.read_byte() is not None:
                raise DiagnosticError("decoded payload was not fully consumed")
        else:
            metadata[key] = reader.read_value()
    reader.expect(b"}")
    if stream is None:
        raise DiagnosticError("package payload body is absent")
    if set(metadata) != ENTRY_METADATA_KEYS:
        raise DiagnosticError("package entry metadata key mismatch")
    if dict(expected_metadata) != metadata:
        raise DiagnosticError("package entry differs from manifest metadata")
    if metadata["content_length"] != stream.decoded_bytes:
        raise DiagnosticError("decoded payload length mismatch")
    if metadata["payload_sha256"] != stream.digest.hexdigest():
        raise DiagnosticError("decoded payload hash mismatch")
    if metadata["archive_entry_hash"] != _entry_metadata_hash(metadata):
        raise DiagnosticError("archive entry metadata hash mismatch")
    return ScannedEntry(
        metadata=metadata, sidecar=sidecar, output2=output2, generated=generated
    )


def _verify_manifest(manifest: Mapping[str, Any]) -> None:
    if manifest.get("manifest_hash") != MANIFEST_HASH:
        raise DiagnosticError("sealed manifest hash mismatch")
    unsigned = {key: value for key, value in manifest.items() if key != "manifest_hash"}
    if content_hash(unsigned) != MANIFEST_HASH:
        raise DiagnosticError("manifest canonical hash mismatch")
    if (
        manifest.get("payload_count") != MANIFEST_PAYLOAD_COUNT
        or manifest.get("total_content_length") != MANIFEST_CONTENT_BYTES
        or manifest.get("historical_pit_authority") is not False
        or manifest.get("authority") != AUTHORITY
    ):
        raise DiagnosticError("manifest frozen contract mismatch")
    payloads = manifest.get("payloads")
    if not isinstance(payloads, list) or len(payloads) != MANIFEST_PAYLOAD_COUNT:
        raise DiagnosticError("manifest payload list mismatch")


def _wrapper_hash_without_package_hash(
    path: Path, package_payload_hash: str, guard: ResourceGuard
) -> str:
    marker = b',"package_payload_hash":"' + package_payload_hash.encode("ascii") + b'"'
    scan_limit = min(path.stat().st_size, MANIFEST_CAPTURE_BYTES)
    offset = -1
    consumed = 0
    overlap = b""
    with path.open("rb") as source:
        while consumed < scan_limit:
            chunk = source.read(min(1_048_576, scan_limit - consumed))
            if not chunk:
                break
            searchable = overlap + chunk
            found = searchable.find(marker)
            if found >= 0:
                candidate = consumed - len(overlap) + found
                if offset >= 0 and candidate != offset:
                    raise DiagnosticError("duplicate package payload-hash marker")
                offset = candidate
            overlap = searchable[-(len(marker) - 1) :]
            consumed += len(chunk)
            guard.check()
    if offset < 0:
        raise DiagnosticError("package payload-hash marker mismatch")
    digest = hashlib.sha256()
    with path.open("rb") as source:
        remaining = offset
        while remaining:
            chunk = source.read(min(1_048_576, remaining))
            if not chunk:
                raise DiagnosticError("truncated package before payload hash")
            digest.update(chunk)
            guard.check()
            remaining -= len(chunk)
        source.seek(len(marker), os.SEEK_CUR)
        remaining = path.stat().st_size - offset - len(marker) - 1
        while remaining:
            chunk = source.read(min(1_048_576, remaining))
            if not chunk:
                raise DiagnosticError("truncated package after payload hash")
            digest.update(chunk)
            guard.check()
            remaining -= len(chunk)
        if source.read(1) != b"\n" or source.read(1):
            raise DiagnosticError("package terminal newline mismatch")
    return digest.hexdigest()


def _rejected_name_kind(
    name: str,
) -> tuple[str, int, int | None, str | None, int, str, int] | None:
    patterns = (
        (
            "oversize",
            re.compile(
                r"^" + REQUEST_BASE_PATTERN + r"\.attempt-([1-4])\.oversize-([0-9a-f]{12})$"
            ),
        ),
        (
            "http",
            re.compile(
                r"^"
                + REQUEST_BASE_PATTERN
                + r"\.attempt-([1-4])\.http-([0-9]+)\.([0-9a-f]{12})\.error$"
            ),
        ),
        (
            "content_length_mismatch",
            re.compile(
                r"^"
                + REQUEST_BASE_PATTERN
                + r"\.attempt-([1-4])\.content-length-rejected-([0-9a-f]{12})$"
            ),
        ),
        (
            "compressed_success_response",
            re.compile(
                r"^"
                + REQUEST_BASE_PATTERN
                + r"\.attempt-([1-4])\.compressed-rejected-([0-9a-f]{12})$"
            ),
        ),
        (
            "malformed_json_success_response",
            re.compile(
                r"^"
                + REQUEST_BASE_PATTERN
                + r"\.attempt-([1-4])\.malformed-json-([0-9a-f]{12})$"
            ),
        ),
        (
            "provider_semantic_error",
            re.compile(
                r"^"
                + REQUEST_BASE_PATTERN
                + r"\.attempt-([1-4])\.semantic-error-([0-9a-f]{12})$"
            ),
        ),
        (
            "transport",
            re.compile(
                r"^"
                + REQUEST_BASE_PATTERN
                + r"\.attempt-([1-4])\.transport-(ConnectTimeout|ReadTimeout|ConnectionError)\.error$"
            ),
        ),
    )
    matched = []
    for kind, pattern in patterns:
        result = pattern.search(name)
        if result:
            if kind == "http":
                matched.append(
                    (
                        kind,
                        int(result.group(5)),
                        int(result.group(6)),
                        result.group(7),
                        int(result.group(1)),
                        result.group(2),
                        int(result.group(3)),
                    )
                )
            elif kind == "transport":
                matched.append(
                    (
                        f"transport:{result.group(6)}",
                        int(result.group(5)),
                        None,
                        None,
                        int(result.group(1)),
                        result.group(2),
                        int(result.group(3)),
                    )
                )
            else:
                matched.append(
                    (
                        kind,
                        int(result.group(5)),
                        None,
                        result.group(6),
                        int(result.group(1)),
                        result.group(2),
                        int(result.group(3)),
                    )
                )
    if len(matched) > 1:
        raise DiagnosticError("rejected capture name matches multiple classes")
    return matched[0] if matched else None


def _sidecar_rejection_kind(
    metadata: Mapping[str, Any],
) -> tuple[str, int, int | None] | None:
    response = metadata.get("response_metadata")
    if not isinstance(response, Mapping):
        return None
    try:
        attempt = int(response.get("attempt"))
    except (TypeError, ValueError):
        raise DiagnosticError("capture sidecar attempt is invalid")
    markers: list[tuple[str, int, int | None]] = []
    if response.get("oversize") is True:
        markers.append(("oversize", attempt, None))
    if response.get("provider_error") is True:
        try:
            status = int(response.get("status_code"))
        except (TypeError, ValueError):
            raise DiagnosticError("provider-error sidecar status is invalid")
        markers.append(("http", attempt, status))
    category = response.get("rejection_category")
    if category in REJECTION_CATEGORIES:
        markers.append((str(category), attempt, None))
    transport = response.get("transport_error_class")
    if transport in TRANSPORT_CLASSES:
        markers.append((f"transport:{transport}", attempt, None))
    if len(markers) > 1:
        raise DiagnosticError("capture sidecar has multiple rejection markers")
    return markers[0] if markers else None


def _validate_pair(body: ScannedEntry, sidecar_entry: ScannedEntry) -> Mapping[str, Any]:
    sidecar = sidecar_entry.sidecar
    if sidecar is None:
        raise DiagnosticError("capture sidecar payload is absent")
    name = body.metadata["logical_payload_name"]
    if (
        sidecar.get("logical_payload_name") != name
        or sidecar.get("canonical_url") != body.metadata["canonical_url"]
    ):
        raise DiagnosticError("capture sidecar identity mismatch")
    response = sidecar.get("response_metadata")
    if not isinstance(response, Mapping) or response.get("content_sha256") != body.metadata["payload_sha256"]:
        raise DiagnosticError("capture sidecar payload binding mismatch")
    return sidecar


def _normalized_identity(
    body: ScannedEntry,
    response_class: str,
    *,
    response_subclass: str,
    attempt: int,
) -> str:
    name = str(body.metadata["logical_payload_name"])
    terminal = TERMINAL_RE.fullmatch(name)
    output_type = None
    series = None
    if terminal:
        series = terminal.group(2)
        output_type = int(terminal.group(3))
    else:
        base = re.match(r"^successor-pass-[12]\.([A-Z0-9]+)\.output-([1-4])\.", name)
        if base:
            series, output_type = base.group(1), int(base.group(2))
    return hashlib.sha256(
        canonical_bytes(
            {
                "canonical_url": body.metadata["canonical_url"],
                "response_class": response_class,
                "response_subclass": response_subclass,
                "series_id": series,
                "output_type": output_type,
                "attempt": attempt,
            }
        )
    ).hexdigest()


def classify_and_report(entries: list[ScannedEntry]) -> dict[str, Any]:
    by_name = {str(item.metadata["logical_payload_name"]): item for item in entries}
    if len(by_name) != MANIFEST_PAYLOAD_COUNT:
        raise DiagnosticError("duplicate or missing package logical identity")
    classes = {
        "generated_acquisition_artifact": 0,
        "capture_sidecar": 0,
        "rejected_provider_attempt": 0,
        "terminal_provider_body": 0,
    }
    pass_bodies: dict[int, dict[str, dict[str, Any]]] = {1: {}, 2: {}}
    pass_raw: dict[int, dict[str, str]] = {1: {}, 2: {}}
    pass_terminal_raw: dict[int, dict[str, str]] = {1: {}, 2: {}}
    private_lineage: dict[int, list[dict[str, Any]]] = {1: [], 2: []}
    request_presence = {
        series: {"1": False, "2": False, "3": False, "4": False}
        for series in APPROVED_SERIES
    }
    output_availability = {
        series: {"1": False, "2": False, "3": False, "4": False}
        for series in APPROVED_SERIES
    }
    classified: set[str] = set()
    generated_body = "successor-acquisition-summary.json"
    generated_sidecar = generated_body + ".metadata.json"
    for generated in (generated_body, generated_sidecar):
        if generated not in by_name:
            raise DiagnosticError("generated acquisition artifact is absent")
        classes["generated_acquisition_artifact"] += 1
        classified.add(generated)
    generated_entry = by_name[generated_body]
    generated_metadata = by_name[generated_sidecar]
    generated_pair = _validate_pair(generated_entry, generated_metadata)
    if (
        generated_entry.generated is None
        or generated_entry.generated.get("artifact")
        != "stage4_alfred_successor_reconstruction_v4_private_summary"
        or generated_pair.get("response_metadata", {}).get("generated") is not True
    ):
        raise DiagnosticError("generated acquisition pair contract mismatch")
    for name, entry in by_name.items():
        if name in classified:
            continue
        if name.endswith(".metadata.json"):
            body_name = name[: -len(".metadata.json")]
            if body_name not in by_name or body_name == generated_body:
                raise DiagnosticError("orphan or invalid capture sidecar")
            classes["capture_sidecar"] += 1
            classified.add(name)
            continue
        sidecar_name = name + ".metadata.json"
        if sidecar_name not in by_name:
            raise DiagnosticError("captured body lacks sidecar")
        sidecar = _validate_pair(entry, by_name[sidecar_name])
        rejected_name = _rejected_name_kind(name)
        rejected_marker = _sidecar_rejection_kind(sidecar)
        terminal = TERMINAL_RE.fullmatch(name)
        if (rejected_name is None) != (rejected_marker is None):
            raise DiagnosticError("rejected capture name-marker disagreement")
        if rejected_name is not None:
            assert rejected_marker is not None
            (
                name_kind,
                name_attempt,
                name_status,
                name_hash,
                pass_number,
                series,
                output_type,
            ) = rejected_name
            marker_kind, marker_attempt, marker_status = rejected_marker
            if (
                name_kind != marker_kind
                or name_attempt != marker_attempt
                or name_status != marker_status
                or (name_hash is not None and name_hash != str(entry.metadata["payload_sha256"])[:12])
            ):
                raise DiagnosticError("rejected capture name-marker evidence differs")
            response_class = "rejected_provider_attempt"
            response_subclass = name_kind
            attempt = name_attempt
        elif terminal:
            response = sidecar["response_metadata"]
            if response.get("status_code") != 200 or any(
                key in response for key in ("oversize", "provider_error", "rejection_category", "transport_error_class")
            ):
                raise DiagnosticError("normal terminal capture has rejected metadata")
            response_class = "terminal_provider_body"
            response_subclass = "terminal"
            try:
                attempt = int(response.get("attempt"))
            except (TypeError, ValueError) as exc:
                raise DiagnosticError("terminal capture attempt is invalid") from exc
            if attempt not in (1, 2, 3, 4):
                raise DiagnosticError("terminal capture attempt is out of range")
            pass_number = int(terminal.group(1))
            series = terminal.group(2)
            output_type = int(terminal.group(3))
        else:
            raise DiagnosticError("unmatched captured body identity")
        classes[response_class] += 1
        classified.add(name)
        if series not in APPROVED_SERIES:
            raise DiagnosticError("captured body series is outside approved scope")
        request_presence[series][str(output_type)] = True
        normalized = _normalized_identity(
            entry,
            response_class,
            response_subclass=response_subclass,
            attempt=attempt,
        )
        if normalized in pass_raw[pass_number]:
            raise DiagnosticError("normalized request identity collision")
        pass_raw[pass_number][normalized] = str(entry.metadata["payload_sha256"])
        if response_class == "terminal_provider_body":
            pass_terminal_raw[pass_number][normalized] = str(entry.metadata["payload_sha256"])
        private_lineage[pass_number].append(
            {
                "normalized_request_identity_sha256": normalized,
                "logical_payload_name": name,
                "sidecar_logical_payload_name": sidecar_name,
                "response_class": response_class,
                "response_subclass": response_subclass,
                "attempt": attempt,
                "payload_sha256": entry.metadata["payload_sha256"],
                "sidecar_payload_sha256": by_name[sidecar_name].metadata["payload_sha256"],
                "retrieval_metadata_sha256": hashlib.sha256(
                    canonical_bytes(sidecar)
                ).hexdigest(),
                "series_id": series,
                "output_type": output_type,
            }
        )
        if terminal:
            series = terminal.group(2)
            output_type = int(terminal.group(3))
            output_availability[series][str(output_type)] = True
            if output_type == 2:
                if entry.output2 is None:
                    raise DiagnosticError("terminal output-2 body lacks diagnostic")
                pass_bodies[pass_number][normalized] = {
                    "normalized_request_identity_sha256": normalized,
                    "series_id": series,
                    "output_type": 2,
                    **entry.output2.__dict__,
                }
    if len(classified) != MANIFEST_PAYLOAD_COUNT or sum(classes.values()) != MANIFEST_PAYLOAD_COUNT:
        raise DiagnosticError("manifest exactly-once classification failed")
    left = canonical_bytes([pass_bodies[1][key] for key in sorted(pass_bodies[1])])
    right = canonical_bytes([pass_bodies[2][key] for key in sorted(pass_bodies[2])])
    lineage_equal = set(pass_raw[1]) == set(pass_raw[2])
    terminal_lineage_equal = set(pass_terminal_raw[1]) == set(pass_terminal_raw[2])
    raw_equal = terminal_lineage_equal and all(
        pass_terminal_raw[1][key] == pass_terminal_raw[2][key]
        for key in pass_terminal_raw[1]
    )
    series_rows = []
    for series in APPROVED_SERIES:
        pass_one = [row for row in pass_bodies[1].values() if row["series_id"] == series]
        pass_two = [row for row in pass_bodies[2].values() if row["series_id"] == series]
        series_terminal_left = {
            key: value
            for key, value in pass_terminal_raw[1].items()
            if any(
                item["normalized_request_identity_sha256"] == key
                and item["series_id"] == series
                for item in private_lineage[1]
            )
        }
        series_terminal_right = {
            key: value
            for key, value in pass_terminal_raw[2].items()
            if any(
                item["normalized_request_identity_sha256"] == key
                and item["series_id"] == series
                for item in private_lineage[2]
            )
        }
        outputs_3_and_4_absent = not request_presence[series]["3"] and not request_presence[series]["4"]
        series_rows.append(
            {
                "series_id": series,
                "output_type_2_request_count_per_pass": [len(pass_one), len(pass_two)],
                "exact_column_invariant_passed": bool(pass_one)
                and all(row["exact_requested_column_set"] for row in pass_one + pass_two),
                "subset_column_invariant_passed": bool(pass_one)
                and all(row["subset_requested_column_set"] for row in pass_one + pass_two),
                "requested_column_coverage_passed": bool(pass_one)
                and all(row["requested_column_coverage"] for row in pass_one + pass_two),
                "sparse_row_count_per_pass": [
                    sum(row["sparse_row_count"] for row in pass_one),
                    sum(row["sparse_row_count"] for row in pass_two),
                ],
                "raw_terminal_byte_equality": set(series_terminal_left)
                == set(series_terminal_right)
                and all(
                    series_terminal_left[key] == series_terminal_right[key]
                    for key in series_terminal_left
                ),
                "outputs_3_and_4": (
                    "not_acquired_after_output_2_fail_fast"
                    if outputs_3_and_4_absent
                    else "request_present_in_sealed_archive"
                ),
            }
        )
    return {
        "entry_classification_counts": classes,
        "exactly_once_entry_classification": True,
        "pass_neutral_diagnostic_sha256": [hashlib.sha256(left).hexdigest(), hashlib.sha256(right).hexdigest()],
        "pass_neutral_structural_equality": left == right,
        "normalized_request_lineage_equality": lineage_equal,
        "raw_provider_byte_equality": raw_equal,
        "output_availability": output_availability,
        "series": series_rows,
        "private_pass_neutral_bodies": {
            "pass_1": json.loads(left),
            "pass_2": json.loads(right),
        },
        "private_per_pass_lineage": {
            "pass_1": sorted(
                private_lineage[1],
                key=lambda item: item["normalized_request_identity_sha256"],
            ),
            "pass_2": sorted(
                private_lineage[2],
                key=lambda item: item["normalized_request_identity_sha256"],
            ),
        },
    }


def scan_successor_package(path: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    source_path = path.expanduser().resolve()
    guard = ResourceGuard()
    if source_path.stat().st_size != PACKAGE_FILE_BYTES:
        raise DiagnosticError("package file size mismatch")
    if sha256_file(source_path, guard=guard) != PACKAGE_FILE_SHA256:
        raise DiagnosticError("package file hash mismatch")
    with source_path.open("rb") as source:
        reader = FileJSONReader(source, guard=guard)
        reader.expect(b"{")
        if reader.read_string() != "artifact":
            raise DiagnosticError("package artifact key mismatch")
        reader.expect(b":")
        if reader.read_value() != "fund_raw_source_archive_package":
            raise DiagnosticError("package artifact mismatch")
        reader.expect(b",")
        if reader.read_string() != "manifest":
            raise DiagnosticError("package manifest key mismatch")
        reader.expect(b":")
        try:
            manifest = json.loads(reader.capture_value(MANIFEST_CAPTURE_BYTES))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise DiagnosticError("package manifest is invalid JSON") from exc
        if not isinstance(manifest, dict):
            raise DiagnosticError("package manifest is not an object")
        _verify_manifest(manifest)
        reader.expect(b',"package_payload_hash":')
        package_payload_hash = reader.read_value()
        if not isinstance(package_payload_hash, str) or not PACKAGE_PAYLOAD_HASH_PATTERN.fullmatch(package_payload_hash):
            raise DiagnosticError("package payload hash is invalid")
        reader.expect(b',"package_version":')
        if reader.read_value() != "fund-raw-source-archive-package:v1":
            raise DiagnosticError("package version mismatch")
        reader.expect(b',"payloads":[')
        manifest_payloads = manifest["payloads"]
        entries: list[ScannedEntry] = []
        for index, expected in enumerate(manifest_payloads):
            if index:
                reader.expect(b",")
            entries.append(_read_package_payload(reader, expected))
        reader.expect(b']')
        reader.expect(b',"schema_version":')
        if reader.read_value() != "1.0":
            raise DiagnosticError("package schema version mismatch")
        reader.expect(b"}\n")
        if reader.read_byte() is not None:
            raise DiagnosticError("package has trailing bytes")
    guard.check()
    if _wrapper_hash_without_package_hash(source_path, package_payload_hash, guard) != package_payload_hash:
        raise DiagnosticError("package payload hash mismatch")
    diagnostic = classify_and_report(entries)
    report = {
        "schema_version": "1.0",
        "artifact": "stage4_alfred_v4_value_blind_failure_diagnostic_private_report",
        "owner_profile_id": "pilot_project_owner_personal_fund",
        "input": {
            "package_file_sha256": PACKAGE_FILE_SHA256,
            "package_file_bytes": PACKAGE_FILE_BYTES,
            "manifest_hash": MANIFEST_HASH,
            "payload_count": MANIFEST_PAYLOAD_COUNT,
            "raw_content_bytes": MANIFEST_CONTENT_BYTES,
        },
        "diagnostic": diagnostic,
        "economic_values_materialized_compared_or_emitted": False,
        "dynamic_names_or_dates_emitted": False,
        "authority": {"value_blind_offline_diagnostic_completed": True, **ZERO_AUTHORITY},
    }
    return manifest, report

"""Canonical predecessor-provenance bundle for the ALFRED v4 diagnostic gate."""

from __future__ import annotations

import hashlib
import json
import math
import re
from datetime import date, datetime, timezone
from typing import Any, Mapping
from urllib.parse import urlencode

from sqlalchemy import text

from app.fund_policy.alfred_v4_failure_diagnostic import (
    APPROVED_SERIES,
    DESIGN_REVIEW_SHA256,
    DESIGN_SHA256,
    DiagnosticError,
    MAX_DECODED_PAYLOAD_BYTES,
    MAX_NONPAYLOAD_SCALAR_BYTES,
    MAX_RESPONSE_ROWS,
    OWNER_ACCEPTANCE_SHA256,
    ResourceGuard,
    ResponseJSONReader,
    ZERO_AUTHORITY,
)
from app.fund_policy.raw_source_archive import AUTHORITY, canonical_bytes, content_hash


V3_MANIFEST_HASH = "634d61831a4f2fb0fbd75c84cf6c1357ab6130dab2becc730a4655f64ab1c546"
V3_PAYLOAD_COUNT = 758
V3_CONTENT_BYTES = 504_655_767
V3_REPLAY_SHA256 = "853325f01ceda6c5061d5f0f6787f9f3f46d7a08dac00e7a951b6f089fe3cb22"
V4_PACKAGE_SHA256 = "b80e4ec18a30312a8f552531ae778684005fcb0cc787ed603de8e3071ded3cc8"
V4_MANIFEST_HASH = "0c60357cbdaedb10220a0771dd7e49a0acd2ef35f5aaff711c1b5162913eebbd"
V4_RECEIPT_SHA256 = "716391fc0d43cc47ad780a2c231a452d25c9d7ff232005ef9b2d4434638d5ee2"
V4_SUMMARY_SHA256 = "7d5bafe978178265331a9bab97bdaa93d8e690f636efa646bb3b7b38e8611155"
PARTIAL_RUN_STATE_SHA256 = "80753ea74612d3e03f5249104679d5c75f25d23c57d784af9910dbb33336c8ba"
CONTINUATION_DESIGN_CHAIN = {
    "v1_design_sha256": "583091f94ae56d2fdaa1eeeca9a88f9b390fd9a4667b0f3eb7f67e56e0ce175f",
    "v1_review_sha256": "465dcfd54c2eb8141c4b2ca5157ca4d91dfb0f9eb2100b194ada8cbe70e3a487",
    "v2_design_sha256": "62d92eb45a5b174b7e5a5d52b4605503bbd02ff5aaa307ca05f30a9f0e233942",
    "v2_review_sha256": "687a90221dcfe6a939ea4998f57a11b676b83934bbcf6b1ba1bd99b95dda8f80",
    "v3_design_sha256": "ac98eb8a8bf28c08d9441bc16603ca00fe79b5fef8ac4407e36bf3e815f1a1ee",
    "v3_review_sha256": "ef28629834754a75a5f7a83266926e8d29cd855b497b70275c68d4c6ed62eb86",
    "v4_design_sha256": "181e921db5c8f26101706e8e9cf36d70f350b65a86fdcf25f9f91b7e9ac50f61",
    "v4_review_sha256": "f65dabcc884fd67028575c7cae3919f64f38940c3c034b3312030d2d476ad7af",
}
CONTINUATION_OWNER_ACCEPTANCE_SHA256 = (
    "0a3afb3467ec62c55cc6cb346b384446c132c7db2a131ba0e1febe15e33fce1c"
)
CONTINUATION_IMPLEMENTATION_BINDING = {
    "cli_sha256": "54504eefe12f5ef506516915b4eaa55b79c0318d7675cd9712eff492fb487d49",
    "diagnostic_module_sha256": "d702bd0e9c26596c57ff930b9b9c351209213986a418a137121374a2287ce774",
    "diagnostic_tests_sha256": "a9b04f22c6a870d7f0643ea4bee5f55c8da0e6acc011a32cf4bf872e19efb0eb",
    "provenance_module_sha256": "c59944148912744c9b597823c0a97ccbb71a0df7e05a41ee3fe9bbc8a4769cc2",
    "provenance_tests_sha256": "dce46527a3bd2e8809d40ef9dd4e35eba6a8e5151b0885adb134398dc4bbbfb5",
}
CONTINUATION_IMPLEMENTATION_REVIEW_SHA256 = (
    "3d9870ad37882acacca2a82afd83b7aedfcc00ac60806cf9eaf96136e151775b"
)
PAGINATION_DESIGN_CHAIN = {
    "v1_design_sha256": "e0c08083c8f24d0488fa4800b3d209f7f8576ccf9405721878e5ffa0a6f7bbbd",
    "v1_review_sha256": "72086626574a8234b989a172dd03c5f84057bb362b7ab6a132a8ba3288e37aa8",
    "v2_design_sha256": "20092dbd151d756642fad5a6c2d45e0a9c90e2df29d198d05c17c4a69d142e7f",
    "v2_review_sha256": "60b946ceae9bee183943a66a654151a2114bd3cf046d30d4e90463fe736b2da4",
    "v3_design_sha256": "5985d083f651bfa68d401f1ba80dfee372cf5ae0ef30cffe4612fd0fbff5571b",
    "v3_review_sha256": "89dd71653b8a8d97c82ee882c2b5ce97fd99f655e461607bacea1ddaef8320b8",
    "v4_design_sha256": "a740669e6c5bb294da2b42009f0a0a540ea583eefe81f2d2ba6404be7e92ff75",
    "v4_review_sha256": "e7d4a5dbfe2b37665b156d965ce21741a81e606dac0162d243db49341dd0b0ab",
    "v4_owner_acceptance_sha256": "b57c45bd5df4ab7bd0f1df1a1a6fd53f7efc47713f17b5dc3ef80a7474fd1c4d",
    "preimplementation_audit_sha256": "fcea905b4bae91fb24cc194b275c63abd4e875142201eb455b2abd8aca7eca4b",
    "v5_design_sha256": "876ea82e46d4b4f5931e05c1282b7871bdfd99e13ccdca765ee086c203e38ace",
    "v5_review_sha256": "d52ce6675c2198afb386052f70425180268813bfd7271c5dd15516764856d6b2",
}
PAGINATION_OWNER_ACCEPTANCE_SHA256 = (
    "ba18fc3baacbd115eb95cbb7a5ab4bd0af68dfe8f97f8e6768bf374eb0abe28a"
)
PAGINATION_SOURCE_STATE_SHA256 = (
    "1fc18266b90a8ce061a2e50e3a3493ccbd273dc28383073772371c083236a1c6"
)
PREDECESSOR_PRODUCER_CHAIN = {
    "acquisition_module_sha256": "182c6c686700957cdad3d4af09525890a79ee0b131688bc055eecfce2c1e30ae",
    "acquisition_cli_sha256": "0a32b567b8a6513afadf44e307899644bcf6c3203e850018df08fdc1783a4e75",
    "acquisition_tests_sha256": "96bfc49330d56708eeb8dcfd737e54c5c0b60e736aa92b4061483c954d885a26",
    "v3_receipt_sha256": "6f32d238a7eda5e5e368e4ddb55faa4376fa54520b33fa377ec259fdcdc34779",
    "v3_construction_sha256": "5a6cda5c67ee2b8376faabdb887eddf1e470af279f5aa6f9b64ddb210d8c6634",
    "v3_independent_review_sha256": "eb08dcda379c36b82b108c5efb4dd892d32f1e78261f74c91deae21d58d5ab31",
}
FRED_BASE_URL = "https://api.stlouisfed.org/fred"
REALTIME_START = "1776-07-04"
REALTIME_END = "2026-08-08"
OBSERVATION_START = "1776-07-04"
OBSERVATION_END = "2026-08-08"
ACQUISITION_CUTOFF_DATE = "2026-08-08"
OUTPUT1_CHUNK_SIZE = 1900
VINTAGE_CHUNK_OVERLAP = 1
VINTAGE_PAGE_LIMIT = 10_000
OBSERVATION_PAGE_LIMIT = 100_000
ALLOWED_SUCCESS_HEADER_KEYS = {
    "content-type",
    "content-encoding",
    "content-length",
    "date",
    "etag",
    "last-modified",
}
HASH_RE = re.compile(r"[0-9a-f]{64}")
SELECTED_PATTERNS = {
    "metadata": re.compile(r"^pass-([12])\.([A-Z0-9]+)\.series\.json$"),
    "release": re.compile(r"^pass-([12])\.([A-Z0-9]+)\.release\.json$"),
    "vintage_dates": re.compile(
        r"^pass-([12])\.([A-Z0-9]+)\.vintage-dates\.offset-([0-9]{8})\.json$"
    ),
    "output_type_1": re.compile(
        r"^pass-([12])\.([A-Z0-9]+)\.output-1\.chunk-([0-9]{4})\.offset-([0-9]{8})\.json$"
    ),
}


class BytesStream:
    def __init__(self, payload: bytes) -> None:
        self.payload = payload
        self.position = 0

    def read_byte(self) -> int | None:
        if self.position >= len(self.payload):
            return None
        value = self.payload[self.position]
        self.position += 1
        return value


class DatabasePayloadStream:
    """Read one immutable BYTEA payload in bounded database chunks."""

    def __init__(
        self,
        conn,
        archive_entry_hash: str,
        content_length: int,
        guard: ResourceGuard,
    ) -> None:
        self.conn = conn
        self.archive_entry_hash = archive_entry_hash
        self.content_length = content_length
        self.offset = 0
        self.buffer = b""
        self.position = 0
        self.digest = hashlib.sha256()
        self.bytes_read = 0
        self.guard = guard

    def _fill(self) -> bool:
        if self.offset >= self.content_length:
            return False
        size = min(1_048_576, self.content_length - self.offset)
        chunk = self.conn.execute(
            text(
                "SELECT substr(response_bytes,:offset,:size) "
                "FROM fund_raw_source_archive_payloads WHERE archive_entry_hash=:entry"
            ),
            {"offset": self.offset + 1, "size": size, "entry": self.archive_entry_hash},
        ).scalar()
        if chunk is None:
            raise DiagnosticError("stored archive chunk is absent")
        supplied = bytes(chunk)
        if len(supplied) != size:
            raise DiagnosticError("stored archive chunk length mismatch")
        self.buffer = supplied
        self.position = 0
        self.offset += len(supplied)
        self.bytes_read += len(supplied)
        self.digest.update(supplied)
        self.guard.check()
        return True

    def read_byte(self) -> int | None:
        if self.position >= len(self.buffer) and not self._fill():
            return None
        value = self.buffer[self.position]
        self.position += 1
        return value

    def read_all(self, maximum: int) -> bytes:
        output = bytearray()
        while (value := self.read_byte()) is not None:
            output.append(value)
            if len(output) > maximum:
                raise DiagnosticError("stored sidecar resource limit exceeded")
        return bytes(output)

    def drain(self) -> None:
        self.position = len(self.buffer)
        while self._fill():
            self.position = len(self.buffer)

    def verify(self, expected_sha256: str) -> None:
        if self.read_byte() is not None:
            raise DiagnosticError("stored archive stream was not fully consumed")
        if self.bytes_read != self.content_length or self.digest.hexdigest() != expected_sha256:
            raise DiagnosticError("stored archive stream verification failed")


def _normalized_timestamp(value: Any) -> str:
    if isinstance(value, str):
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    elif isinstance(value, datetime):
        parsed = value
    else:
        raise DiagnosticError("stored archive timestamp type mismatch")
    if parsed.tzinfo is None:
        raise DiagnosticError("stored archive timestamp lacks timezone")
    return parsed.astimezone(timezone.utc).isoformat(timespec="microseconds").replace(
        "+00:00", "Z"
    )


def _read_small_json_value(reader: ResponseJSONReader) -> Any:
    reader.whitespace()
    if reader.peek() == 34:
        return reader.string(materialize=True, maximum=256)
    raw = reader.scalar(maximum=256)
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise DiagnosticError("predecessor bounded scalar is invalid") from exc


def inspect_page_structure(payload: bytes | DatabasePayloadStream, list_key: str) -> dict[str, int]:
    if isinstance(payload, bytes):
        if len(payload) > MAX_DECODED_PAYLOAD_BYTES:
            raise DiagnosticError("predecessor payload resource limit exceeded")
        source = BytesStream(payload)
    else:
        if payload.content_length > MAX_DECODED_PAYLOAD_BYTES:
            raise DiagnosticError("predecessor payload resource limit exceeded")
        source = payload
    reader = ResponseJSONReader(source)
    reader.expect(123)
    fields: dict[str, int] = {}
    list_count: int | None = None
    seen: set[str] = set()
    while True:
        reader.whitespace()
        if reader.peek() == 125:
            reader.read_byte()
            break
        key = reader.string(materialize=True)
        assert key is not None
        if key in seen:
            raise DiagnosticError("predecessor page has duplicate field")
        seen.add(key)
        reader.expect(58)
        if key in {"count", "offset", "limit"}:
            try:
                fields[key] = int(reader.scalar())
            except ValueError as exc:
                raise DiagnosticError("predecessor page integer is invalid") from exc
        elif key == list_key:
            reader.expect(91)
            count = 0
            reader.whitespace()
            if reader.peek() != 93:
                while True:
                    if count >= MAX_RESPONSE_ROWS:
                        raise DiagnosticError("predecessor page row limit exceeded")
                    reader.skip_value()
                    count += 1
                    reader.whitespace()
                    marker = reader.read_byte()
                    if marker == 93:
                        break
                    if marker != 44:
                        raise DiagnosticError("predecessor page array delimiter mismatch")
            else:
                reader.read_byte()
            list_count = count
        elif key == "error_code":
            if _read_small_json_value(reader):
                raise DiagnosticError("selected successful body contains provider error")
        else:
            reader.skip_value()
        reader.whitespace()
        marker = reader.read_byte()
        if marker == 125:
            break
        if marker != 44:
            raise DiagnosticError("predecessor page delimiter mismatch")
    reader.whitespace()
    if reader.read_byte() is not None:
        raise DiagnosticError("predecessor page has trailing bytes")
    if set(fields) != {"count", "offset", "limit"} or list_count is None:
        raise DiagnosticError("predecessor pagination fields are incomplete")
    if any(value < 0 for value in fields.values()) or fields["limit"] <= 0:
        raise DiagnosticError("predecessor pagination field is out of range")
    return {**fields, "row_count": list_count}


def _require_success_object(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise DiagnosticError("selected predecessor response is not an object")
    if value.get("error_code"):
        raise DiagnosticError("selected successful body contains provider error")
    return value


def _load_bounded_object(stream: DatabasePayloadStream) -> dict[str, Any]:
    try:
        value = json.loads(stream.read_all(MAX_DECODED_PAYLOAD_BYTES))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise DiagnosticError("selected predecessor response is invalid JSON") from exc
    return _require_success_object(value)


def _metadata_bounds(payload: Mapping[str, Any]) -> tuple[str, str]:
    records = payload.get("seriess") or [{}]
    if not isinstance(records, list) or not records or not isinstance(records[0], Mapping):
        raise DiagnosticError("predecessor metadata first-record semantics are invalid")
    first = records[0]
    start = str(first.get("observation_start") or OBSERVATION_START)
    end = str(first.get("observation_end") or OBSERVATION_END)
    for value in (start, end):
        try:
            if date.fromisoformat(value).isoformat() != value:
                raise ValueError
        except ValueError as exc:
            raise DiagnosticError("predecessor metadata observation bound is invalid") from exc
    return start, end


def _vintage_page(payload: Mapping[str, Any]) -> tuple[dict[str, int], list[str]]:
    raw_rows = payload.get("vintage_dates") or []
    if not isinstance(raw_rows, list):
        raise DiagnosticError("predecessor vintage_dates is not a list")
    try:
        page = {
            "count": int(payload["count"]),
            "offset": int(payload["offset"]),
            "limit": int(payload["limit"]),
            "row_count": len(raw_rows),
        }
    except (KeyError, TypeError, ValueError) as exc:
        raise DiagnosticError("predecessor vintage pagination fields are invalid") from exc
    if any(isinstance(value, bool) or value < 0 for value in page.values()):
        raise DiagnosticError("predecessor vintage pagination field is out of range")
    return page, [str(value) for value in raw_rows]


def _expected_url(route: str, parameters: Mapping[str, Any]) -> str:
    return f"{FRED_BASE_URL}/{route}?{urlencode(sorted(parameters.items()))}"


def _require_url(item: Mapping[str, Any], route: str, parameters: Mapping[str, Any]) -> None:
    if item.get("canonical_url") != _expected_url(route, parameters):
        raise DiagnosticError("predecessor canonical request URL differs from producer")


def _verify_pages(
    pages: list[dict[str, Any]], *, expected_limit: int, class_name: str
) -> None:
    if not pages:
        raise DiagnosticError("required predecessor class is empty")
    pages.sort(key=lambda item: item["page"]["offset"])
    expected_offset = 0
    expected_count: int | None = None
    rows = 0
    for item in pages:
        name = item["logical_payload_name"]
        offset_match = re.search(r"\.offset-([0-9]{8})\.json$", name)
        if offset_match is None or int(offset_match.group(1)) != item["page"]["offset"]:
            raise DiagnosticError("predecessor filename and payload offsets differ")
        page = item["page"]
        if page["limit"] != expected_limit:
            raise DiagnosticError("predecessor response limit differs from request")
        if page["offset"] != expected_offset:
            raise DiagnosticError("predecessor pagination has a gap or overlap")
        if expected_count is None:
            expected_count = page["count"]
        elif page["count"] != expected_count:
            raise DiagnosticError("predecessor pagination count changed")
        expected_offset += page["row_count"]
        rows += page["row_count"]
    if expected_count is None or rows != expected_count:
        raise DiagnosticError(f"predecessor {class_name} pagination is incomplete")


def _verify_singleton(rows: list[dict[str, Any]]) -> None:
    if len(rows) != 1:
        raise DiagnosticError("singleton predecessor class cardinality mismatch")


def _producer_facts(
    classes: Mapping[str, list[dict[str, Any]]], series: str
) -> dict[str, Any]:
    _verify_singleton(classes["metadata"])
    _verify_singleton(classes["release"])
    metadata = classes["metadata"][0]
    _require_url(
        metadata,
        "series",
        {
            "series_id": series,
            "realtime_start": REALTIME_START,
            "realtime_end": REALTIME_END,
            "file_type": "json",
        },
    )
    observation_start, observation_end = metadata["_observation_bounds"]

    vintage_pages = classes["vintage_dates"]
    _verify_pages(
        vintage_pages, expected_limit=VINTAGE_PAGE_LIMIT, class_name="vintage"
    )
    supplied_dates: list[str] = []
    for item in vintage_pages:
        offset = item["page"]["offset"]
        _require_url(
            item,
            "series/vintagedates",
            {
                "series_id": series,
                "realtime_start": REALTIME_START,
                "realtime_end": REALTIME_END,
                "sort_order": "asc",
                "limit": VINTAGE_PAGE_LIMIT,
                "offset": offset,
                "file_type": "json",
            },
        )
        supplied_dates.extend(item["_vintage_dates"])
    if len(supplied_dates) != len(set(supplied_dates)) or supplied_dates != sorted(
        supplied_dates
    ):
        raise DiagnosticError("predecessor vintage dates are duplicated or out of order")
    retained_dates = [value for value in supplied_dates if value <= ACQUISITION_CUTOFF_DATE]
    if not retained_dates:
        raise DiagnosticError("predecessor has no vintage dates inside cutoff")
    for value in retained_dates:
        try:
            if date.fromisoformat(value).isoformat() != value:
                raise ValueError
        except ValueError as exc:
            raise DiagnosticError("retained predecessor vintage date is invalid") from exc

    expected_chunks = math.ceil(len(retained_dates) / OUTPUT1_CHUNK_SIZE)
    output_rows = classes["output_type_1"]
    chunks: dict[int, list[dict[str, Any]]] = {}
    for item in output_rows:
        matched = re.search(r"\.chunk-([0-9]{4})\.offset-", item["logical_payload_name"])
        if matched is None:
            raise DiagnosticError("predecessor output-1 chunk identity is invalid")
        chunks.setdefault(int(matched.group(1)), []).append(item)
    if set(chunks) != set(range(expected_chunks)):
        raise DiagnosticError("predecessor output-1 chunk universe is incomplete")
    for chunk_number in range(expected_chunks):
        pages = chunks[chunk_number]
        _verify_pages(
            pages, expected_limit=OBSERVATION_PAGE_LIMIT, class_name="output-1"
        )
        start = (
            0
            if chunk_number == 0
            else max(0, OUTPUT1_CHUNK_SIZE * chunk_number - VINTAGE_CHUNK_OVERLAP)
        )
        end = min(len(retained_dates), OUTPUT1_CHUNK_SIZE * (chunk_number + 1))
        realtime_start = retained_dates[start]
        realtime_end = retained_dates[end - 1]
        chunk_observation_end = min(observation_end, realtime_end)
        for item in pages:
            offset = item["page"]["offset"]
            _require_url(
                item,
                "series/observations",
                {
                    "series_id": series,
                    "observation_start": observation_start,
                    "units": "lin",
                    "sort_order": "asc",
                    "observation_end": chunk_observation_end,
                    "output_type": 1,
                    "realtime_start": realtime_start,
                    "realtime_end": realtime_end,
                    "limit": OBSERVATION_PAGE_LIMIT,
                    "offset": offset,
                    "file_type": "json",
                },
            )
    return {
        "vintage_date_count": len(retained_dates),
        "expected_chunk_count": expected_chunks,
        "page_count": len(vintage_pages) + len(output_rows),
        "row_count": sum(
            item["page"]["row_count"] for item in vintage_pages + output_rows
        ),
    }


def _match_selected(name: str) -> tuple[str, int, str] | None:
    if name.endswith(".metadata.json") or ".error" in name:
        return None
    matches = []
    for class_name, pattern in SELECTED_PATTERNS.items():
        match = pattern.fullmatch(name)
        if match:
            matches.append((class_name, int(match.group(1)), match.group(2)))
    if len(matches) > 1:
        raise DiagnosticError("predecessor class selector overlap")
    return matches[0] if matches else None


def _manifest_from_database(conn) -> dict[str, Any]:
    stored = conn.execute(
        text(
            "SELECT manifest_json FROM fund_raw_source_archive_manifests "
            "WHERE manifest_hash=:manifest"
        ),
        {"manifest": V3_MANIFEST_HASH},
    ).scalar()
    if stored is None:
        raise DiagnosticError("v3 stored manifest is absent")
    manifest = json.loads(stored) if isinstance(stored, str) else dict(stored)
    unsigned = {key: value for key, value in manifest.items() if key != "manifest_hash"}
    if (
        manifest.get("manifest_hash") != V3_MANIFEST_HASH
        or content_hash(unsigned) != V3_MANIFEST_HASH
        or manifest.get("payload_count") != V3_PAYLOAD_COUNT
        or manifest.get("total_content_length") != V3_CONTENT_BYTES
        or manifest.get("historical_pit_authority") is not False
        or manifest.get("authority") != AUTHORITY
    ):
        raise DiagnosticError("v3 stored manifest contract mismatch")
    payloads = manifest.get("payloads")
    if not isinstance(payloads, list) or len(payloads) != V3_PAYLOAD_COUNT:
        raise DiagnosticError("v3 stored manifest payload list mismatch")
    return manifest


def valid_predecessor_success_sidecar(
    sidecar: Mapping[str, Any], body_metadata: Mapping[str, Any]
) -> bool:
    if set(sidecar) != {
        "logical_payload_name",
        "canonical_url",
        "retrieved_at",
        "response_metadata",
    }:
        return False
    retrieved_at = sidecar.get("retrieved_at")
    if (
        not isinstance(retrieved_at, str)
        or not retrieved_at.isascii()
        or len(retrieved_at.encode("ascii")) > 128
    ):
        return False
    try:
        if _normalized_timestamp(retrieved_at) != body_metadata["retrieved_at"]:
            return False
    except (DiagnosticError, ValueError, KeyError):
        return False
    response_metadata = sidecar.get("response_metadata")
    if (
        not isinstance(response_metadata, Mapping)
        or set(response_metadata) != {"status_code", "headers", "content_sha256"}
        or response_metadata.get("status_code") != 200
        or response_metadata.get("content_sha256")
        != body_metadata.get("payload_sha256")
    ):
        return False
    headers = response_metadata.get("headers")
    content_encoding = (
        headers.get("content-encoding", "") if isinstance(headers, Mapping) else None
    )
    return (
        sidecar.get("logical_payload_name") == body_metadata.get("logical_payload_name")
        and sidecar.get("canonical_url") == body_metadata.get("canonical_url")
        and isinstance(headers, Mapping)
        and len(headers) <= 6
        and set(headers).issubset(ALLOWED_SUCCESS_HEADER_KEYS)
        and isinstance(content_encoding, str)
        and content_encoding.lower() in {"", "identity"}
        and all(
            isinstance(value, str) and len(value.encode("utf-8")) <= 8192
            for value in headers.values()
        )
    )


def construct_predecessor_bundle(
    conn,
    *,
    diagnostic_report_sha256: str,
    diagnostic_receipt_sha256: str,
    diagnostic_implementation_binding: Mapping[str, str],
    diagnostic_implementation_review_sha256: str,
    continuation_implementation_binding: Mapping[str, str],
    continuation_implementation_review_sha256: str,
    pagination_implementation_binding: Mapping[str, str],
    pagination_implementation_review_sha256: str,
) -> dict[str, Any]:
    guard = ResourceGuard()
    for digest in (
        diagnostic_report_sha256,
        diagnostic_receipt_sha256,
        diagnostic_implementation_review_sha256,
        continuation_implementation_review_sha256,
        pagination_implementation_review_sha256,
        *diagnostic_implementation_binding.values(),
        *continuation_implementation_binding.values(),
        *pagination_implementation_binding.values(),
    ):
        if not isinstance(digest, str) or not HASH_RE.fullmatch(digest):
            raise DiagnosticError("provenance implementation binding is invalid")
    manifest = _manifest_from_database(conn)
    expected_by_name = {item["logical_payload_name"]: item for item in manifest["payloads"]}
    selected: dict[str, dict[int, dict[str, list[dict[str, Any]]]]] = {
        series: {
            1: {key: [] for key in SELECTED_PATTERNS},
            2: {key: [] for key in SELECTED_PATTERNS},
        }
        for series in APPROVED_SERIES
    }
    seen: set[str] = set()
    query = text(
        """
        SELECT archive_entry_hash,logical_payload_name,source_id,canonical_url,
               retrieved_at,content_type,content_length,payload_sha256,
               retrieval_batch_id,research_profile_id
        FROM fund_raw_source_archive_payloads
        WHERE manifest_hash=:manifest
        ORDER BY logical_payload_name
        """
    )
    rows = list(conn.execute(query, {"manifest": V3_MANIFEST_HASH}).mappings())
    for row in rows:
        guard.check()
        name = str(row["logical_payload_name"])
        if name in seen or name not in expected_by_name:
            raise DiagnosticError("v3 stored payload identity mismatch")
        seen.add(name)
        expected = expected_by_name[name]
        stored_metadata = {
            "archive_entry_hash": row["archive_entry_hash"],
            "source_id": row["source_id"],
            "canonical_url": row["canonical_url"],
            "retrieved_at": _normalized_timestamp(row["retrieved_at"]),
            "content_type": row["content_type"],
            "content_length": row["content_length"],
            "logical_payload_name": name,
            "retrieval_batch_id": row["retrieval_batch_id"],
            "research_profile_id": row["research_profile_id"],
            "payload_sha256": row["payload_sha256"],
        }
        if stored_metadata != expected:
            raise DiagnosticError("v3 stored payload verification failed")
    if seen != set(expected_by_name) or len(seen) != V3_PAYLOAD_COUNT:
        raise DiagnosticError("complete v3 archive metadata verification failed")
    selected_body_names = {
        name for name in expected_by_name if _match_selected(name) is not None
    }
    selected_sidecar_names = {name + ".metadata.json" for name in selected_body_names}
    if not selected_sidecar_names.issubset(expected_by_name):
        raise DiagnosticError("selected predecessor body lacks a sidecar")
    parsed_sidecars: dict[str, Mapping[str, Any]] = {}
    total_bytes = 0
    for name in sorted(expected_by_name):
        expected = expected_by_name[name]
        stream = DatabasePayloadStream(
            conn,
            str(expected["archive_entry_hash"]),
            int(expected["content_length"]),
            guard,
        )
        match = _match_selected(name)
        if match:
            class_name, pass_number, series = match
            if series not in selected:
                raise DiagnosticError("v3 selected series is outside approved scope")
            item: dict[str, Any] = {
                "logical_payload_name": name,
                "archive_entry_hash": expected["archive_entry_hash"],
                "payload_sha256": expected["payload_sha256"],
                "content_length": expected["content_length"],
                "canonical_url": expected["canonical_url"],
            }
            if class_name == "metadata":
                item["_observation_bounds"] = _metadata_bounds(
                    _load_bounded_object(stream)
                )
            elif class_name == "vintage_dates":
                page, dates = _vintage_page(_load_bounded_object(stream))
                item["page"] = page
                item["_vintage_dates"] = dates
            elif class_name == "output_type_1":
                item["page"] = inspect_page_structure(
                    stream, "observations"
                )
            else:
                _load_bounded_object(stream)
            selected[series][pass_number][class_name].append(item)
        elif name in selected_sidecar_names:
            try:
                sidecar = json.loads(stream.read_all(MAX_NONPAYLOAD_SCALAR_BYTES))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise DiagnosticError("selected predecessor sidecar is invalid") from exc
            if not isinstance(sidecar, Mapping):
                raise DiagnosticError("selected predecessor sidecar is not an object")
            parsed_sidecars[name] = sidecar
        else:
            stream.drain()
        stream.verify(str(expected["payload_sha256"]))
        total_bytes += stream.bytes_read
    if total_bytes != V3_CONTENT_BYTES:
        raise DiagnosticError("complete v3 archive verification failed")
    for series in APPROVED_SERIES:
        for pass_number in (1, 2):
            for class_rows in selected[series][pass_number].values():
                for item in class_rows:
                    body_name = item["logical_payload_name"]
                    sidecar_name = body_name + ".metadata.json"
                    sidecar = parsed_sidecars.get(sidecar_name)
                    sidecar_metadata = expected_by_name[sidecar_name]
                    body_metadata = expected_by_name[body_name]
                    if (
                        sidecar is None
                        or not valid_predecessor_success_sidecar(
                            sidecar, body_metadata
                        )
                    ):
                        raise DiagnosticError("selected predecessor sidecar success proof failed")
                    item.update(
                        {
                            "sidecar_logical_payload_name": sidecar_name,
                            "sidecar_archive_entry_hash": sidecar_metadata[
                                "archive_entry_hash"
                            ],
                            "sidecar_payload_sha256": sidecar_metadata["payload_sha256"],
                        }
                    )
    series_evidence = []
    for series in APPROVED_SERIES:
        pass_rows = []
        normalized_pairs = []
        pass_facts = []
        for pass_number in (1, 2):
            classes = selected[series][pass_number]
            facts = _producer_facts(classes, series)
            serialized = {
                class_name: [
                    {
                        key: value
                        for key, value in item.items()
                        if key != "canonical_url" and not key.startswith("_")
                    }
                    for item in rows
                ]
                for class_name, rows in classes.items()
            }
            normalized = _normalized_pass_classes(serialized)
            normalized_pairs.append(normalized)
            pass_facts.append(facts)
            pass_rows.append(
                {
                    "pass": pass_number,
                    "classes": serialized,
                }
            )
        if normalized_pairs[0] != normalized_pairs[1] or pass_facts[0] != pass_facts[1]:
            raise DiagnosticError("predecessor pass-pair evidence differs")
        facts = pass_facts[0]
        proof_preimage = {
            "schema_version": "1.0",
            "series_id": series,
            "class_id": "selected_pagination_provenance",
            "pass_neutral_logical_role": "metadata_vintage_output1",
            "chunk_ordinal": 0,
            "page_ordinal": 0,
            "page_count": facts["page_count"],
            "row_count": facts["row_count"],
            "expected_chunk_count": facts["expected_chunk_count"],
            "vintage_date_count": facts["vintage_date_count"],
            "pagination_complete": True,
            "chunk_universe_complete": True,
            "raw_body_equality": True,
        }
        series_evidence.append(
            {
                "series_id": series,
                "passes": pass_rows,
                "selected_pagination_pass_pair_match": True,
                "pagination_proof": {
                    "preimage": proof_preimage,
                    "aggregate_proof_sha256": hashlib.sha256(
                        canonical_bytes(proof_preimage)
                    ).hexdigest(),
                },
            }
        )
    bundle = {
        "schema_version": "2.0",
        "artifact": "stage4_alfred_v4_predecessor_provenance_bundle",
        "owner_profile_id": "pilot_project_owner_personal_fund",
        "governance": {
            "v1_design_sha256": "e113ada580c101dc5fb1ac3494f53ac00e275553c9bb013e728832447e42b67c",
            "v1_review_sha256": "b25cedf8d318775245a4826809ee56b338f9010232367e74bfe6f35b999df81d",
            "v2_design_sha256": "925085d7c3fcdd2d79194404c5f3ec7c597dca8431efc2378a34b74f11eb8f7c",
            "v2_review_sha256": "d209c8ee3b4a0e5dd68346c01a6c93bb217ca939de42cdbe7345cc13a564f4aa",
            "v3_design_sha256": "7ee74d75e7ece5b71e603f5a66cce47f7a9c868b0f9a7c0262263dbd08db715a",
            "v3_review_sha256": "338ce93868083f017796f51a6b7ae35ffd95a05cfe46ecb1152a7a3304989342",
            "v4_design_sha256": DESIGN_SHA256,
            "v4_review_sha256": DESIGN_REVIEW_SHA256,
            "v4_owner_acceptance_sha256": OWNER_ACCEPTANCE_SHA256,
            "diagnostic_execution": {
                "implementation": dict(
                    sorted(diagnostic_implementation_binding.items())
                ),
                "implementation_review_sha256": diagnostic_implementation_review_sha256,
            },
            "provenance_continuation": {
                "design_chain": CONTINUATION_DESIGN_CHAIN,
                "owner_acceptance_sha256": CONTINUATION_OWNER_ACCEPTANCE_SHA256,
                "implementation": dict(
                    sorted(continuation_implementation_binding.items())
                ),
                "implementation_review_sha256": continuation_implementation_review_sha256,
            },
            "pagination_remediation": {
                "design_chain": PAGINATION_DESIGN_CHAIN,
                "owner_acceptance_sha256": PAGINATION_OWNER_ACCEPTANCE_SHA256,
                "implementation": dict(
                    sorted(pagination_implementation_binding.items())
                ),
                "implementation_review_sha256": pagination_implementation_review_sha256,
            },
            "predecessor_producer_chain": PREDECESSOR_PRODUCER_CHAIN,
        },
        "sealed_evidence": {
            "v3_value_blind_replay_sha256": V3_REPLAY_SHA256,
            "v3_manifest_hash": V3_MANIFEST_HASH,
            "v3_payload_count": V3_PAYLOAD_COUNT,
            "v3_content_bytes": V3_CONTENT_BYTES,
            "v3_database_archive_verified": True,
            "v4_package_sha256": V4_PACKAGE_SHA256,
            "v4_manifest_hash": V4_MANIFEST_HASH,
            "v4_public_receipt_sha256": V4_RECEIPT_SHA256,
            "v4_private_summary_sha256": V4_SUMMARY_SHA256,
            "diagnostic_private_report_sha256": diagnostic_report_sha256,
            "diagnostic_public_receipt_sha256": diagnostic_receipt_sha256,
            "partial_run_state_sha256": PARTIAL_RUN_STATE_SHA256,
            "pagination_source_state_sha256": PAGINATION_SOURCE_STATE_SHA256,
        },
        "approved_series": list(APPROVED_SERIES),
        "series_evidence": series_evidence,
        "complete_v3_archive_verified": True,
        "consumer_authority": False,
        "economic_values_materialized_compared_or_emitted": False,
        "authority": {"provenance_bundle_constructed": True, **ZERO_AUTHORITY},
    }
    internal_hash = hashlib.sha256(canonical_bytes(bundle)).hexdigest()
    return {**bundle, "internal_bundle_sha256": internal_hash}


def _normalized_pass_classes(classes: Mapping[str, Any]) -> dict[str, Any]:
    normalized: dict[str, Any] = {}
    if set(classes) != set(SELECTED_PATTERNS):
        raise DiagnosticError("constructed predecessor classes are invalid")
    for class_name, rows in classes.items():
        if not isinstance(rows, list) or not rows:
            raise DiagnosticError("constructed predecessor class is empty")
        if class_name in {"metadata", "release"}:
            _verify_singleton(rows)
        elif class_name == "vintage_dates":
            _verify_pages(rows, expected_limit=VINTAGE_PAGE_LIMIT, class_name="vintage")
        else:
            chunk_pages: dict[int, list[dict[str, Any]]] = {}
            for item in rows:
                match = re.search(r"\.chunk-([0-9]{4})\.offset-", item["logical_payload_name"])
                if match is None:
                    raise DiagnosticError("constructed predecessor chunk identity is invalid")
                chunk_pages.setdefault(int(match.group(1)), []).append(item)
            for pages in chunk_pages.values():
                _verify_pages(
                    pages,
                    expected_limit=OBSERVATION_PAGE_LIMIT,
                    class_name="output-1",
                )
        normalized_rows = []
        for item in rows:
            expected_keys = {
                "logical_payload_name",
                "archive_entry_hash",
                "payload_sha256",
                "content_length",
                "sidecar_logical_payload_name",
                "sidecar_archive_entry_hash",
                "sidecar_payload_sha256",
            }
            if class_name in {"vintage_dates", "output_type_1"}:
                expected_keys.add("page")
            if not isinstance(item, Mapping) or set(item) != expected_keys:
                raise DiagnosticError("constructed predecessor item schema is invalid")
            for key in (
                "archive_entry_hash",
                "payload_sha256",
                "sidecar_archive_entry_hash",
                "sidecar_payload_sha256",
            ):
                if not isinstance(item[key], str) or HASH_RE.fullmatch(item[key]) is None:
                    raise DiagnosticError("constructed predecessor item hash is invalid")
            if (
                isinstance(item["content_length"], bool)
                or not isinstance(item["content_length"], int)
                or item["content_length"] < 0
                or item["sidecar_logical_payload_name"]
                != item["logical_payload_name"] + ".metadata.json"
            ):
                raise DiagnosticError("constructed predecessor item binding is invalid")
            if "page" in item and (
                not isinstance(item["page"], Mapping)
                or set(item["page"]) != {"count", "offset", "limit", "row_count"}
                or any(
                    isinstance(value, bool) or not isinstance(value, int) or value < 0
                    for value in item["page"].values()
                )
                or item["page"]["limit"] <= 0
            ):
                raise DiagnosticError("constructed predecessor page is invalid")
            normalized_rows.append(
                {
                    **{
                        key: value
                        for key, value in item.items()
                        if key
                        not in {
                            "logical_payload_name",
                            "archive_entry_hash",
                            "sidecar_logical_payload_name",
                            "sidecar_archive_entry_hash",
                            "sidecar_payload_sha256",
                        }
                    },
                    "logical_payload_name": re.sub(
                        r"^pass-[12]\.", "pass-N.", item["logical_payload_name"]
                    ),
                }
            )
        normalized[class_name] = normalized_rows
    return normalized


def validate_constructed_predecessor_bundle(
    bundle: Mapping[str, Any],
    *,
    diagnostic_report_sha256: str,
    diagnostic_receipt_sha256: str,
    diagnostic_implementation_binding: Mapping[str, str],
    diagnostic_implementation_review_sha256: str,
    continuation_implementation_binding: Mapping[str, str],
    continuation_implementation_review_sha256: str,
    pagination_implementation_binding: Mapping[str, str],
    pagination_implementation_review_sha256: str,
) -> bool:
    """Validate construction output only; this grants no bundle-consumer authority."""

    expected_top_keys = {
        "schema_version",
        "artifact",
        "owner_profile_id",
        "governance",
        "sealed_evidence",
        "approved_series",
        "series_evidence",
        "complete_v3_archive_verified",
        "consumer_authority",
        "economic_values_materialized_compared_or_emitted",
        "authority",
        "internal_bundle_sha256",
    }
    if not isinstance(bundle, Mapping) or set(bundle) != expected_top_keys:
        raise DiagnosticError("constructed predecessor bundle schema is invalid")
    supplied = dict(bundle)
    internal = supplied.pop("internal_bundle_sha256")
    if (
        not isinstance(internal, str)
        or HASH_RE.fullmatch(internal) is None
        or hashlib.sha256(canonical_bytes(supplied)).hexdigest() != internal
    ):
        raise DiagnosticError("constructed predecessor internal hash is invalid")
    expected_governance = {
        "v1_design_sha256": "e113ada580c101dc5fb1ac3494f53ac00e275553c9bb013e728832447e42b67c",
        "v1_review_sha256": "b25cedf8d318775245a4826809ee56b338f9010232367e74bfe6f35b999df81d",
        "v2_design_sha256": "925085d7c3fcdd2d79194404c5f3ec7c597dca8431efc2378a34b74f11eb8f7c",
        "v2_review_sha256": "d209c8ee3b4a0e5dd68346c01a6c93bb217ca939de42cdbe7345cc13a564f4aa",
        "v3_design_sha256": "7ee74d75e7ece5b71e603f5a66cce47f7a9c868b0f9a7c0262263dbd08db715a",
        "v3_review_sha256": "338ce93868083f017796f51a6b7ae35ffd95a05cfe46ecb1152a7a3304989342",
        "v4_design_sha256": DESIGN_SHA256,
        "v4_review_sha256": DESIGN_REVIEW_SHA256,
        "v4_owner_acceptance_sha256": OWNER_ACCEPTANCE_SHA256,
        "diagnostic_execution": {
            "implementation": dict(sorted(diagnostic_implementation_binding.items())),
            "implementation_review_sha256": diagnostic_implementation_review_sha256,
        },
        "provenance_continuation": {
            "design_chain": CONTINUATION_DESIGN_CHAIN,
            "owner_acceptance_sha256": CONTINUATION_OWNER_ACCEPTANCE_SHA256,
            "implementation": dict(sorted(continuation_implementation_binding.items())),
            "implementation_review_sha256": continuation_implementation_review_sha256,
        },
        "pagination_remediation": {
            "design_chain": PAGINATION_DESIGN_CHAIN,
            "owner_acceptance_sha256": PAGINATION_OWNER_ACCEPTANCE_SHA256,
            "implementation": dict(sorted(pagination_implementation_binding.items())),
            "implementation_review_sha256": pagination_implementation_review_sha256,
        },
        "predecessor_producer_chain": PREDECESSOR_PRODUCER_CHAIN,
    }
    expected_evidence = {
        "v3_value_blind_replay_sha256": V3_REPLAY_SHA256,
        "v3_manifest_hash": V3_MANIFEST_HASH,
        "v3_payload_count": V3_PAYLOAD_COUNT,
        "v3_content_bytes": V3_CONTENT_BYTES,
        "v3_database_archive_verified": True,
        "v4_package_sha256": V4_PACKAGE_SHA256,
        "v4_manifest_hash": V4_MANIFEST_HASH,
        "v4_public_receipt_sha256": V4_RECEIPT_SHA256,
        "v4_private_summary_sha256": V4_SUMMARY_SHA256,
        "diagnostic_private_report_sha256": diagnostic_report_sha256,
        "diagnostic_public_receipt_sha256": diagnostic_receipt_sha256,
        "partial_run_state_sha256": PARTIAL_RUN_STATE_SHA256,
        "pagination_source_state_sha256": PAGINATION_SOURCE_STATE_SHA256,
    }
    if (
        supplied["schema_version"] != "2.0"
        or supplied["artifact"]
        != "stage4_alfred_v4_predecessor_provenance_bundle"
        or supplied["owner_profile_id"] != "pilot_project_owner_personal_fund"
        or supplied["governance"] != expected_governance
        or supplied["sealed_evidence"] != expected_evidence
        or supplied["approved_series"] != list(APPROVED_SERIES)
        or supplied["complete_v3_archive_verified"] is not True
        or supplied["consumer_authority"] is not False
        or supplied["economic_values_materialized_compared_or_emitted"] is not False
        or supplied["authority"] != {"provenance_bundle_constructed": True, **ZERO_AUTHORITY}
    ):
        raise DiagnosticError("constructed predecessor bundle binding is invalid")
    evidence = supplied["series_evidence"]
    if not isinstance(evidence, list) or len(evidence) != len(APPROVED_SERIES):
        raise DiagnosticError("constructed predecessor series inventory is invalid")
    for expected_series, row in zip(APPROVED_SERIES, evidence, strict=True):
        if (
            not isinstance(row, Mapping)
            or set(row)
            != {
                "series_id",
                "passes",
                "selected_pagination_pass_pair_match",
                "pagination_proof",
            }
            or row["series_id"] != expected_series
            or row["selected_pagination_pass_pair_match"] is not True
            or not isinstance(row["passes"], list)
            or len(row["passes"]) != 2
        ):
            raise DiagnosticError("constructed predecessor series evidence is invalid")
        normalized_pairs = []
        for expected_pass, pass_row in zip((1, 2), row["passes"], strict=True):
            if (
                not isinstance(pass_row, Mapping)
                or set(pass_row) != {"pass", "classes"}
                or pass_row["pass"] != expected_pass
            ):
                raise DiagnosticError("constructed predecessor pass evidence is invalid")
            normalized = _normalized_pass_classes(pass_row["classes"])
            for class_name, items in pass_row["classes"].items():
                for item in items:
                    matched = _match_selected(item["logical_payload_name"])
                    if matched != (class_name, expected_pass, expected_series):
                        raise DiagnosticError("constructed predecessor identity is invalid")
            normalized_pairs.append(normalized)
        if normalized_pairs[0] != normalized_pairs[1]:
            raise DiagnosticError("constructed predecessor pass-pair evidence differs")
        proof = row["pagination_proof"]
        if not isinstance(proof, Mapping) or set(proof) != {
            "preimage",
            "aggregate_proof_sha256",
        }:
            raise DiagnosticError("constructed predecessor pagination proof is invalid")
        preimage = proof["preimage"]
        permitted_keys = {
            "schema_version",
            "series_id",
            "class_id",
            "pass_neutral_logical_role",
            "chunk_ordinal",
            "page_ordinal",
            "page_count",
            "row_count",
            "expected_chunk_count",
            "vintage_date_count",
            "pagination_complete",
            "chunk_universe_complete",
            "raw_body_equality",
        }
        if (
            not isinstance(preimage, Mapping)
            or set(preimage) != permitted_keys
            or preimage.get("schema_version") != "1.0"
            or preimage.get("series_id") != expected_series
            or preimage.get("class_id") != "selected_pagination_provenance"
            or preimage.get("pass_neutral_logical_role")
            != "metadata_vintage_output1"
            or preimage.get("chunk_ordinal") != 0
            or preimage.get("page_ordinal") != 0
            or any(
                isinstance(preimage.get(key), bool)
                or not isinstance(preimage.get(key), int)
                or preimage[key] < 0
                for key in (
                    "page_count",
                    "row_count",
                    "expected_chunk_count",
                    "vintage_date_count",
                )
            )
            or any(
                preimage.get(key) is not True
                for key in (
                    "pagination_complete",
                    "chunk_universe_complete",
                    "raw_body_equality",
                )
            )
            or preimage.get("vintage_date_count", 0) <= 0
            or preimage.get("expected_chunk_count")
            != math.ceil(preimage.get("vintage_date_count", 0) / OUTPUT1_CHUNK_SIZE)
            or proof.get("aggregate_proof_sha256")
            != hashlib.sha256(canonical_bytes(preimage)).hexdigest()
        ):
            raise DiagnosticError("constructed predecessor aggregate proof is invalid")
        first_classes = row["passes"][0]["classes"]
        if (
            preimage["page_count"]
            != len(first_classes["vintage_dates"])
            + len(first_classes["output_type_1"])
            or preimage["row_count"]
            != sum(
                item["page"]["row_count"]
                for item in first_classes["vintage_dates"]
                + first_classes["output_type_1"]
            )
        ):
            raise DiagnosticError("constructed predecessor proof cardinality is invalid")
        chunks = {
            int(re.search(r"\.chunk-([0-9]{4})\.", item["logical_payload_name"]).group(1))
            for item in first_classes["output_type_1"]
        }
        if chunks != set(range(preimage["expected_chunk_count"])):
            raise DiagnosticError("constructed predecessor proof chunk count is invalid")
    return True

from __future__ import annotations

import copy
import hashlib
import re
from dataclasses import dataclass
from datetime import date, timedelta

import pytest

from app.fund_policy import alfred_v4_predecessor_provenance as provenance
from app.fund_policy.raw_source_archive import (
    build_raw_source_manifest,
    canonical_archive_entry,
    canonical_bytes,
)


def _fixture_url(name: str) -> str:
    if name.endswith(".metadata.json"):
        name = name[: -len(".metadata.json")]
    match = re.match(r"pass-[12]\.([A-Z0-9]+)\.(.+)", name)
    assert match
    series, role = match.groups()
    base = {
        "series_id": series,
        "realtime_start": provenance.REALTIME_START,
        "realtime_end": provenance.REALTIME_END,
        "file_type": "json",
    }
    if role == "series.json":
        return provenance._expected_url("series", base)
    if role == "release.json":
        return provenance._expected_url("series/release", base)
    if role.startswith("vintage-dates"):
        offset = int(re.search(r"offset-([0-9]{8})", role).group(1))
        return provenance._expected_url(
            "series/vintagedates",
            {**base, "sort_order": "asc", "limit": 10000, "offset": offset},
        )
    offset = int(re.search(r"offset-([0-9]{8})", role).group(1))
    return provenance._expected_url(
        "series/observations",
        {
            "series_id": series,
            "observation_start": provenance.OBSERVATION_START,
            "units": "lin",
            "sort_order": "asc",
            "observation_end": "2020-01-01",
            "output_type": 1,
            "realtime_start": "2020-01-01",
            "realtime_end": "2020-01-01",
            "limit": 100000,
            "offset": offset,
            "file_type": "json",
        },
    )


def _archive_entry(name: str, payload: bytes, *, canonical_url: str | None = None):
    return canonical_archive_entry(
        payload,
        source_id="fred_alfred",
        canonical_url=canonical_url or _fixture_url(name),
        retrieved_at="2026-08-08T00:00:00+00:00",
        content_type="application/json",
        logical_payload_name=name,
        retrieval_batch_id="test-v3",
        research_profile_id="pilot_project_owner_personal_fund",
    )


def _page(list_key: str) -> bytes:
    row = "SECRET_ECONOMIC_VALUE" if list_key == "observations" else "2020-01-01"
    return canonical_bytes(
        {
            "count": 1,
            "offset": 0,
            "limit": 10000 if list_key == "vintage_dates" else 100000,
            list_key: [{"date": "2020-01-01", "value": row}]
            if list_key == "observations"
            else [row],
        }
    )


def _fixture_entries():
    entries = []
    for series in provenance.APPROVED_SERIES:
        for pass_number in (1, 2):
            prefix = f"pass-{pass_number}.{series}"
            bodies = (
                (f"{prefix}.series.json", canonical_bytes({"seriess": []})),
                (f"{prefix}.release.json", canonical_bytes({"releases": []})),
                (f"{prefix}.vintage-dates.offset-00000000.json", _page("vintage_dates")),
                (f"{prefix}.output-1.chunk-0000.offset-00000000.json", _page("observations")),
            )
            for name, payload in bodies:
                body = _archive_entry(name, payload)
                entries.append(body)
                sidecar = {
                    "logical_payload_name": name,
                    "canonical_url": body["canonical_url"],
                    "retrieved_at": body["retrieved_at"],
                    "response_metadata": {
                        "status_code": 200,
                        "headers": {"content-type": "application/json"},
                        "content_sha256": body["payload_sha256"],
                    },
                }
                entries.append(
                    _archive_entry(name + ".metadata.json", canonical_bytes(sidecar))
                )
    return entries


def _producer_classes(
    vintage_dates: list[str], *, overlap: int = 1
) -> dict[str, list[dict]]:
    series = "BAA10Y"
    base = {
        "series_id": series,
        "realtime_start": provenance.REALTIME_START,
        "realtime_end": provenance.REALTIME_END,
        "file_type": "json",
    }
    retained = [value for value in vintage_dates if value <= provenance.ACQUISITION_CUTOFF_DATE]
    output = []
    for chunk_number, start in enumerate(
        range(0, len(retained), provenance.OUTPUT1_CHUNK_SIZE)
    ):
        chunk_start = max(0, start - (overlap if chunk_number else 0))
        chunk = retained[chunk_start : start + provenance.OUTPUT1_CHUNK_SIZE]
        output.append(
            {
                "logical_payload_name": (
                    f"pass-1.{series}.output-1.chunk-{chunk_number:04d}.offset-00000000.json"
                ),
                "canonical_url": provenance._expected_url(
                    "series/observations",
                    {
                        "series_id": series,
                        "observation_start": provenance.OBSERVATION_START,
                        "units": "lin",
                        "sort_order": "asc",
                        "observation_end": chunk[-1],
                        "output_type": 1,
                        "realtime_start": chunk[0],
                        "realtime_end": chunk[-1],
                        "limit": provenance.OBSERVATION_PAGE_LIMIT,
                        "offset": 0,
                        "file_type": "json",
                    },
                ),
                "page": {
                    "count": 1,
                    "offset": 0,
                    "limit": provenance.OBSERVATION_PAGE_LIMIT,
                    "row_count": 1,
                },
            }
        )
    return {
        "metadata": [
            {
                "logical_payload_name": f"pass-1.{series}.series.json",
                "canonical_url": provenance._expected_url("series", base),
                "_observation_bounds": (
                    provenance.OBSERVATION_START,
                    provenance.OBSERVATION_END,
                ),
            }
        ],
        "release": [{"logical_payload_name": f"pass-1.{series}.release.json"}],
        "vintage_dates": [
            {
                "logical_payload_name": (
                    f"pass-1.{series}.vintage-dates.offset-00000000.json"
                ),
                "canonical_url": provenance._expected_url(
                    "series/vintagedates",
                    {
                        **base,
                        "sort_order": "asc",
                        "limit": provenance.VINTAGE_PAGE_LIMIT,
                        "offset": 0,
                    },
                ),
                "page": {
                    "count": len(vintage_dates),
                    "offset": 0,
                    "limit": provenance.VINTAGE_PAGE_LIMIT,
                    "row_count": len(vintage_dates),
                },
                "_vintage_dates": vintage_dates,
            }
        ],
        "output_type_1": output,
    }


@dataclass
class _ScalarResult:
    value: object

    def scalar(self):
        return self.value


class _RowsResult:
    def __init__(self, rows):
        self.rows = rows

    def mappings(self):
        return iter(self.rows)


class _Connection:
    def __init__(self, manifest, entries):
        self.manifest = manifest
        self.payloads = {
            entry["archive_entry_hash"]: entry["response_bytes"] for entry in entries
        }
        self.rows = []
        for entry in sorted(entries, key=lambda item: item["logical_payload_name"]):
            self.rows.append(
                {
                    key: entry[key]
                    for key in (
                        "archive_entry_hash",
                        "logical_payload_name",
                        "source_id",
                        "canonical_url",
                        "retrieved_at",
                        "content_type",
                        "content_length",
                        "payload_sha256",
                        "retrieval_batch_id",
                        "research_profile_id",
                    )
                }
            )

    def execution_options(self, **_kwargs):
        return self

    def execute(self, statement, parameters):
        sql = str(statement)
        if "manifest_json" in sql:
            return _ScalarResult(self.manifest)
        if "substr(response_bytes" in sql:
            payload = self.payloads[parameters["entry"]]
            start = parameters["offset"] - 1
            return _ScalarResult(payload[start : start + parameters["size"]])
        return _RowsResult(self.rows)


def test_page_inspection_counts_without_value_output():
    result = provenance.inspect_page_structure(_page("observations"), "observations")
    assert result == {"count": 1, "offset": 0, "limit": 100000, "row_count": 1}
    assert "SECRET" not in str(result)


def test_exact_predecessor_success_sidecar_rejects_type_confusion_and_attempt():
    body = {
        "logical_payload_name": "pass-1.BAA10Y.series.json",
        "canonical_url": "https://api.stlouisfed.org/fred/test",
        "retrieved_at": "2026-08-08T00:00:00.000000Z",
        "payload_sha256": "a" * 64,
    }
    valid = {
        "logical_payload_name": body["logical_payload_name"],
        "canonical_url": body["canonical_url"],
        "retrieved_at": "2026-08-08T00:00:00+00:00",
        "response_metadata": {
            "status_code": 200,
            "headers": {"content-type": "application/json"},
            "content_sha256": "a" * 64,
        },
    }
    assert provenance.valid_predecessor_success_sidecar(valid, body)
    for encoding in ("", "identity", "Identity", "IDENTITY"):
        identity = copy.deepcopy(valid)
        identity["response_metadata"]["headers"]["content-encoding"] = encoding
        assert provenance.valid_predecessor_success_sidecar(identity, body)
    mutations = []
    for value in (None, True, 3, [], {}, "x" * 8193):
        candidate = copy.deepcopy(valid)
        candidate["response_metadata"]["headers"]["content-type"] = value
        mutations.append(candidate)
    for retrieved in (None, True, 3, [], {}, "2026-08-08T00:00:00", "x" * 129):
        candidate = copy.deepcopy(valid)
        candidate["retrieved_at"] = retrieved
        mutations.append(candidate)
    for extra_key in (
        "attempt",
        "oversize",
        "provider_error",
        "rejection_category",
        "transport_error_class",
    ):
        candidate = copy.deepcopy(valid)
        candidate["response_metadata"][extra_key] = 1
        mutations.append(candidate)
    candidate = copy.deepcopy(valid)
    candidate["response_metadata"]["headers"]["x-invalid"] = "value"
    mutations.append(candidate)
    candidate = copy.deepcopy(valid)
    candidate["response_metadata"]["headers"]["content-encoding"] = "gzip"
    mutations.append(candidate)
    candidate = copy.deepcopy(valid)
    candidate["response_metadata"].pop("status_code")
    mutations.append(candidate)
    candidate = copy.deepcopy(valid)
    candidate["response_metadata"]["status_code"] = 204
    mutations.append(candidate)
    candidate = copy.deepcopy(valid)
    candidate["logical_payload_name"] = "pass-1.BAA10Y.release.json"
    mutations.append(candidate)
    candidate = copy.deepcopy(valid)
    candidate["canonical_url"] += "/different"
    mutations.append(candidate)
    candidate = copy.deepcopy(valid)
    candidate["response_metadata"]["content_sha256"] = "b" * 64
    mutations.append(candidate)
    candidate = copy.deepcopy(valid)
    candidate["retrieved_at"] = "2026-08-08T00:00:01+00:00"
    mutations.append(candidate)
    for candidate in mutations:
        assert not provenance.valid_predecessor_success_sidecar(candidate, body)


def test_output1_pagination_is_contiguous_within_each_chunk():
    pages = [
        {
            "logical_payload_name": "pass-1.BAA10Y.output-1.chunk-0000.offset-00000000.json",
            "page": {"count": 2, "offset": 0, "limit": 1, "row_count": 1},
        },
        {
            "logical_payload_name": "pass-1.BAA10Y.output-1.chunk-0000.offset-00000001.json",
            "page": {"count": 2, "offset": 1, "limit": 1, "row_count": 1},
        },
    ]
    provenance._verify_pages(pages, expected_limit=1, class_name="output-1")
    pages[1]["logical_payload_name"] = (
        "pass-1.BAA10Y.output-1.chunk-0000.offset-00000002.json"
    )
    with pytest.raises(provenance.DiagnosticError, match="offsets differ"):
        provenance._verify_pages(pages, expected_limit=1, class_name="output-1")


def test_producer_chunk_universe_uses_one_overlap_and_cutoff():
    start = date(2020, 1, 1)
    dates = [(start + timedelta(days=index)).isoformat() for index in range(1901)]
    facts = provenance._producer_facts(_producer_classes(dates), "BAA10Y")
    assert facts["vintage_date_count"] == 1901
    assert facts["expected_chunk_count"] == 2
    with pytest.raises(provenance.DiagnosticError, match="request URL"):
        provenance._producer_facts(
            _producer_classes(dates, overlap=2), "BAA10Y"
        )
    after_cutoff = _producer_classes(["2020-01-01", "2026-08-09"])
    assert provenance._producer_facts(after_cutoff, "BAA10Y")[
        "vintage_date_count"
    ] == 1


def test_producer_chunk_universe_rejects_missing_terminal_and_wrong_limit():
    start = date(2020, 1, 1)
    dates = [(start + timedelta(days=index)).isoformat() for index in range(1901)]
    classes = _producer_classes(dates)
    classes["output_type_1"].pop()
    with pytest.raises(provenance.DiagnosticError, match="universe"):
        provenance._producer_facts(classes, "BAA10Y")
    classes = _producer_classes(["2020-01-01"])
    classes["output_type_1"][0]["page"]["limit"] = 99999
    with pytest.raises(provenance.DiagnosticError, match="limit"):
        provenance._producer_facts(classes, "BAA10Y")


def test_metadata_first_record_fallback_and_success_body_guards():
    for payload in ({}, {"seriess": []}, {"seriess": False}, {"seriess": 0}, {"seriess": ""}):
        assert provenance._metadata_bounds(payload) == (
            provenance.OBSERVATION_START,
            provenance.OBSERVATION_END,
        )
    assert provenance._metadata_bounds(
        {
            "seriess": [
                {"observation_start": "2000-01-01", "observation_end": "2020-01-01"},
                {"observation_start": "1990-01-01", "observation_end": "2025-01-01"},
            ]
        }
    ) == ("2000-01-01", "2020-01-01")
    payload = canonical_bytes(
        {
            "count": 0,
            "offset": 0,
            "limit": 100000,
            "error_code": 400,
            "observations": [],
        }
    )
    with pytest.raises(provenance.DiagnosticError, match="provider error"):
        provenance.inspect_page_structure(payload, "observations")
    for role in ("metadata", "vintage", "release"):
        with pytest.raises(provenance.DiagnosticError, match="provider error"):
            provenance._require_success_object(
                {"error_code": 400, "role": role}
            )


def test_exact_canonical_urls_reject_independent_request_mutations():
    classes = _producer_classes(["2020-01-01"])
    expected_output_url = (
        "https://api.stlouisfed.org/fred/series/observations?file_type=json&limit=100000&"
        "observation_end=2020-01-01&observation_start=1776-07-04&offset=0&output_type=1&"
        "realtime_end=2020-01-01&realtime_start=2020-01-01&series_id=BAA10Y&"
        "sort_order=asc&units=lin"
    )
    assert classes["output_type_1"][0]["canonical_url"] == expected_output_url
    assert "api_key" not in expected_output_url
    mutations = (
        ("metadata", "https://api.stlouisfed.org", "https://example.com"),
        ("metadata", "/fred/series?", "/fred/series/release?"),
        ("metadata", "series_id=BAA10Y", "series_id=DGS10"),
        ("metadata", "realtime_start=1776-07-04", "realtime_start=1900-01-01"),
        ("metadata", "realtime_end=2026-08-08", "realtime_end=2026-08-07"),
        ("vintage_dates", "https://api.stlouisfed.org", "https://example.com"),
        ("vintage_dates", "/fred/series/vintagedates?", "/fred/series?"),
        ("vintage_dates", "series_id=BAA10Y", "series_id=DGS10"),
        ("vintage_dates", "sort_order=asc", "sort_order=desc"),
        ("vintage_dates", "offset=0", "offset=1"),
        ("vintage_dates", "realtime_start=1776-07-04", "realtime_start=1900-01-01"),
        ("vintage_dates", "realtime_end=2026-08-08", "realtime_end=2026-08-07"),
    )
    for class_name, old, new in mutations:
        forged = copy.deepcopy(classes)
        forged[class_name][0]["canonical_url"] = forged[class_name][0][
            "canonical_url"
        ].replace(old, new)
        with pytest.raises(provenance.DiagnosticError, match="request URL"):
            provenance._producer_facts(forged, "BAA10Y")
    for suffix in ("&extra=1", "&series_id=BAA10Y"):
        forged = copy.deepcopy(classes)
        forged["vintage_dates"][0]["canonical_url"] += suffix
        with pytest.raises(provenance.DiagnosticError, match="request URL"):
            provenance._producer_facts(forged, "BAA10Y")


def test_chunk_identity_range_gap_duplicate_and_observation_bound_fail():
    start = date(2020, 1, 1)
    dates = [(start + timedelta(days=index)).isoformat() for index in range(1901)]
    base = _producer_classes(dates)
    mutations = []
    wrong_id = copy.deepcopy(base)
    wrong_id["output_type_1"][1]["logical_payload_name"] = wrong_id[
        "output_type_1"
    ][1]["logical_payload_name"].replace("chunk-0001", "chunk-0002")
    mutations.append((wrong_id, "universe"))
    duplicate_range = copy.deepcopy(base)
    duplicate_range["output_type_1"][1]["canonical_url"] = duplicate_range[
        "output_type_1"
    ][0]["canonical_url"]
    mutations.append((duplicate_range, "request URL"))
    range_gap = copy.deepcopy(base)
    range_gap["output_type_1"][1]["canonical_url"] = range_gap[
        "output_type_1"
    ][1]["canonical_url"].replace(
        f"realtime_start={dates[1899]}", f"realtime_start={dates[1900]}"
    )
    mutations.append((range_gap, "request URL"))
    wrong_observation = copy.deepcopy(base)
    wrong_observation["output_type_1"][1]["canonical_url"] = wrong_observation[
        "output_type_1"
    ][1]["canonical_url"].replace(
        f"observation_end={dates[1900]}", f"observation_end={dates[1899]}"
    )
    mutations.append((wrong_observation, "request URL"))
    for forged, message in mutations:
        with pytest.raises(provenance.DiagnosticError, match=message):
            provenance._producer_facts(forged, "BAA10Y")


def test_complete_archive_constructs_nonconsumer_bundle(monkeypatch):
    entries = _fixture_entries()
    manifest = build_raw_source_manifest(entries)
    monkeypatch.setattr(provenance, "V3_MANIFEST_HASH", manifest["manifest_hash"])
    monkeypatch.setattr(provenance, "V3_PAYLOAD_COUNT", manifest["payload_count"])
    monkeypatch.setattr(
        provenance, "V3_CONTENT_BYTES", manifest["total_content_length"]
    )
    binding = {"module_sha256": "a" * 64, "tests_sha256": "b" * 64}
    bundle = provenance.construct_predecessor_bundle(
        _Connection(manifest, entries),
        diagnostic_report_sha256="e" * 64,
        diagnostic_receipt_sha256="c" * 64,
        diagnostic_implementation_binding={"old": "f" * 64},
        diagnostic_implementation_review_sha256="9" * 64,
        continuation_implementation_binding=binding,
        continuation_implementation_review_sha256="d" * 64,
        pagination_implementation_binding=binding,
        pagination_implementation_review_sha256="8" * 64,
    )
    assert provenance.validate_constructed_predecessor_bundle(
        bundle,
        diagnostic_report_sha256="e" * 64,
        diagnostic_receipt_sha256="c" * 64,
        diagnostic_implementation_binding={"old": "f" * 64},
        diagnostic_implementation_review_sha256="9" * 64,
        continuation_implementation_binding=binding,
        continuation_implementation_review_sha256="d" * 64,
        pagination_implementation_binding=binding,
        pagination_implementation_review_sha256="8" * 64,
    )
    assert bundle["consumer_authority"] is False
    assert bundle["complete_v3_archive_verified"] is True
    assert all(
        row["selected_pagination_pass_pair_match"]
        for row in bundle["series_evidence"]
    )
    assert "SECRET_ECONOMIC_VALUE" not in str(bundle)


def test_bundle_internal_hash_rejects_forgery(monkeypatch):
    entries = _fixture_entries()
    manifest = build_raw_source_manifest(entries)
    monkeypatch.setattr(provenance, "V3_MANIFEST_HASH", manifest["manifest_hash"])
    monkeypatch.setattr(provenance, "V3_PAYLOAD_COUNT", manifest["payload_count"])
    monkeypatch.setattr(
        provenance, "V3_CONTENT_BYTES", manifest["total_content_length"]
    )
    binding = {"module_sha256": "a" * 64}
    bundle = provenance.construct_predecessor_bundle(
        _Connection(manifest, entries),
        diagnostic_report_sha256="e" * 64,
        diagnostic_receipt_sha256="c" * 64,
        diagnostic_implementation_binding={"old": "f" * 64},
        diagnostic_implementation_review_sha256="9" * 64,
        continuation_implementation_binding=binding,
        continuation_implementation_review_sha256="d" * 64,
        pagination_implementation_binding=binding,
        pagination_implementation_review_sha256="8" * 64,
    )
    forged = copy.deepcopy(bundle)
    forged["consumer_authority"] = True
    with pytest.raises(provenance.DiagnosticError):
        provenance.validate_constructed_predecessor_bundle(
            forged,
            diagnostic_report_sha256="e" * 64,
            diagnostic_receipt_sha256="c" * 64,
            diagnostic_implementation_binding={"old": "f" * 64},
            diagnostic_implementation_review_sha256="9" * 64,
            continuation_implementation_binding=binding,
            continuation_implementation_review_sha256="d" * 64,
            pagination_implementation_binding=binding,
            pagination_implementation_review_sha256="8" * 64,
        )
    forged = copy.deepcopy(bundle)
    forged["authority"]["bundle_consumer_use"] = True
    unsigned = dict(forged)
    unsigned.pop("internal_bundle_sha256")
    forged["internal_bundle_sha256"] = hashlib.sha256(canonical_bytes(unsigned)).hexdigest()
    with pytest.raises(provenance.DiagnosticError):
        provenance.validate_constructed_predecessor_bundle(
            forged,
            diagnostic_report_sha256="e" * 64,
            diagnostic_receipt_sha256="c" * 64,
            diagnostic_implementation_binding={"old": "f" * 64},
            diagnostic_implementation_review_sha256="9" * 64,
            continuation_implementation_binding=binding,
            continuation_implementation_review_sha256="d" * 64,
            pagination_implementation_binding=binding,
            pagination_implementation_review_sha256="8" * 64,
        )


def test_self_consistent_evidence_forgery_is_rejected(monkeypatch):
    entries = _fixture_entries()
    manifest = build_raw_source_manifest(entries)
    monkeypatch.setattr(provenance, "V3_MANIFEST_HASH", manifest["manifest_hash"])
    monkeypatch.setattr(provenance, "V3_PAYLOAD_COUNT", manifest["payload_count"])
    monkeypatch.setattr(provenance, "V3_CONTENT_BYTES", manifest["total_content_length"])
    binding = {"module_sha256": "a" * 64}
    kwargs = {
        "diagnostic_report_sha256": "e" * 64,
        "diagnostic_receipt_sha256": "c" * 64,
        "diagnostic_implementation_binding": {"old": "f" * 64},
        "diagnostic_implementation_review_sha256": "9" * 64,
        "continuation_implementation_binding": binding,
        "continuation_implementation_review_sha256": "d" * 64,
        "pagination_implementation_binding": binding,
        "pagination_implementation_review_sha256": "8" * 64,
    }
    bundle = provenance.construct_predecessor_bundle(_Connection(manifest, entries), **kwargs)
    forged = copy.deepcopy(bundle)
    item = forged["series_evidence"][0]["passes"][0]["classes"]["metadata"][0]
    item["logical_payload_name"] = item["logical_payload_name"].replace("BAA10Y", "AAA10Y")
    item["sidecar_logical_payload_name"] = item["logical_payload_name"] + ".metadata.json"
    unsigned = dict(forged)
    unsigned.pop("internal_bundle_sha256")
    forged["internal_bundle_sha256"] = hashlib.sha256(canonical_bytes(unsigned)).hexdigest()
    with pytest.raises(provenance.DiagnosticError, match="identity"):
        provenance.validate_constructed_predecessor_bundle(forged, **kwargs)
    forged = copy.deepcopy(bundle)
    forged["governance"]["provenance_continuation"][
        "owner_acceptance_sha256"
    ] = "0" * 64
    unsigned = dict(forged)
    unsigned.pop("internal_bundle_sha256")
    forged["internal_bundle_sha256"] = hashlib.sha256(
        canonical_bytes(unsigned)
    ).hexdigest()
    with pytest.raises(provenance.DiagnosticError, match="binding"):
        provenance.validate_constructed_predecessor_bundle(forged, **kwargs)
    prohibited = {
        "date": "2020-01-01",
        "url": "https://example.invalid",
        "query_parameter": "offset=0",
        "payload_sha256": "1" * 64,
        "sidecar_sha256": "2" * 64,
        "retrieved_at": "2026-08-08T00:00:00Z",
        "payload_field": "observations",
        "archive_entry_hash": "3" * 64,
        "economic_value": "123.45",
        "dynamic_field_name": "BAA10Y_20200101",
        "encoded_date": "MjAyMC0wMS0wMQ==",
        "hashed_date": hashlib.sha256(b"2020-01-01").hexdigest(),
    }
    for key, value in prohibited.items():
        forged = copy.deepcopy(bundle)
        proof = forged["series_evidence"][0]["pagination_proof"]
        proof["preimage"][key] = value
        proof["aggregate_proof_sha256"] = hashlib.sha256(
            canonical_bytes(proof["preimage"])
        ).hexdigest()
        unsigned = dict(forged)
        unsigned.pop("internal_bundle_sha256")
        forged["internal_bundle_sha256"] = hashlib.sha256(
            canonical_bytes(unsigned)
        ).hexdigest()
        with pytest.raises(provenance.DiagnosticError, match="aggregate proof"):
            provenance.validate_constructed_predecessor_bundle(forged, **kwargs)
    forged = copy.deepcopy(bundle)
    proof = forged["series_evidence"][0]["pagination_proof"]
    proof["preimage"]["expected_chunk_count"] = 2
    proof["aggregate_proof_sha256"] = hashlib.sha256(
        canonical_bytes(proof["preimage"])
    ).hexdigest()
    unsigned = dict(forged)
    unsigned.pop("internal_bundle_sha256")
    forged["internal_bundle_sha256"] = hashlib.sha256(
        canonical_bytes(unsigned)
    ).hexdigest()
    with pytest.raises(provenance.DiagnosticError, match="aggregate proof"):
        provenance.validate_constructed_predecessor_bundle(forged, **kwargs)

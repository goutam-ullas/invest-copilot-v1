from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest
import requests

from app.fund_policy import alfred_successor_acquisition_v4 as acquisition
from app.fund_policy.alfred_successor_reconstruction_v4 import PrivateStagingStore


ROOT = Path(__file__).resolve().parents[3]
REPLAY_ARTIFACT = ROOT / "docs/fund/stage4-alfred-successor-v4-value-blind-v3-replay-2026-08-08.json"


class Response:
    def __init__(self, status_code, payload, headers=None):
        self.status_code = status_code
        self.content = json.dumps(payload, sort_keys=True).encode()
        self.headers = headers or {"content-type": "application/json"}


class RawResponse:
    def __init__(self, status_code, content, headers=None):
        self.status_code = status_code
        self.content = content
        self.headers = headers or {"content-type": "application/json"}


class SequenceSession:
    def __init__(self, responses):
        self.responses = iter(responses)
        self.calls = []

    def get(self, *args, **kwargs):
        self.calls.append((args, kwargs))
        item = next(self.responses)
        if isinstance(item, Exception):
            raise item
        return item


def _client(tmp_path, session, delays):
    return acquisition.SuccessorHttpClient(
        "secret",
        staging=PrivateStagingStore(tmp_path / "stage"),
        session=session,
        sleep=delays.append,
        now=lambda: datetime(2026, 8, 8, tzinfo=timezone.utc),
        minimum_request_interval_seconds=0,
    )


def _observation_payload(
    observations,
    *,
    output_type=2,
    vintages=("2025-01-01",),
    observation_start="2024-01-01",
    observation_end="2025-01-01",
    count=None,
):
    return {
        "realtime_start": vintages[0],
        "realtime_end": vintages[-1],
        "observation_start": observation_start,
        "observation_end": observation_end,
        "units": "lin",
        "output_type": output_type,
        "file_type": "json",
        "order_by": "observation_date",
        "sort_order": "asc",
        "count": len(observations) if count is None else count,
        "offset": 0,
        "limit": 100000,
        "observations": observations,
    }


def test_retry_policy_archives_http_error_and_uses_frozen_timeout(tmp_path):
    delays = []
    session = SequenceSession(
        [Response(504, {"error": "unavailable"}), Response(200, {"count": 0, "observations": []})]
    )
    client = _client(tmp_path, session, delays)
    payload = client.request_json(
        "series/observations", {"series_id": "DGS10"}, "unit.json"
    )
    assert payload["count"] == 0
    assert delays == [2]
    assert session.calls[0][1]["timeout"] == (15, 120)
    assert [capture.response_metadata["status_code"] for capture in client.captures] == [504, 200]


def test_transport_failure_is_archived_before_retry(tmp_path):
    delays = []
    session = SequenceSession(
        [requests.ReadTimeout("private detail"), Response(200, {"count": 0, "observations": []})]
    )
    client = _client(tmp_path, session, delays)
    client.request_json("series/observations", {"series_id": "DGS10"}, "unit.json")
    assert client.captures[0].response_bytes == b""
    assert client.captures[0].response_metadata["transport_error_class"] == "ReadTimeout"
    assert "private detail" not in json.dumps(client.captures[0].response_metadata)


def test_staged_success_resumes_without_network(tmp_path):
    first_session = SequenceSession([Response(200, {"count": 0, "observations": []})])
    first = _client(tmp_path, first_session, [])
    expected = first.request_json("series/observations", {"series_id": "DGS10"}, "unit.json")
    second_session = SequenceSession([])
    second = _client(tmp_path, second_session, [])
    actual = second.request_json("series/observations", {"series_id": "DGS10"}, "unit.json")
    assert actual == expected
    assert second_session.calls == []
    assert second.captures[0].response_bytes == first.captures[-1].response_bytes


def test_resume_rejects_wrong_logical_identity(tmp_path):
    store = PrivateStagingStore(tmp_path / "stage")
    canonical_url = acquisition._canonical_url(
        "series/observations", {"series_id": "DGS10", "file_type": "json"}
    )
    store.write_once(
        "unit.json",
        b'{"count":0,"observations":[]}',
        {
            "logical_name": "different.json",
            "canonical_url": canonical_url,
            "retrieved_at": "2026-08-08T00:00:00+00:00",
            "content_type": "application/json",
            "response_metadata": {"status_code": 200},
        },
    )
    with pytest.raises(Exception, match="logical request identity"):
        store.load("unit.json", canonical_url=canonical_url)


def test_sparse_count_is_empirical_bound_not_returned_row_equality():
    payload = _observation_payload([], output_type=3, count=8025)
    kwargs = {
        "series_id": "DGS10",
        "requested_vintages": ["2025-01-01"],
        "observation_start": "2024-01-01",
        "observation_end": "2025-01-01",
    }
    assert acquisition._validate_observation_payload(payload, output_type=3, **kwargs) == ()
    with pytest.raises(Exception, match="complete response row count"):
        acquisition._validate_observation_payload(
            _observation_payload([], output_type=2, count=8025),
            output_type=2,
            **kwargs,
        )


def test_response_contract_rejects_unrequested_columns_ranges_and_wrong_output():
    kwargs = {
        "output_type": 2,
        "series_id": "DGS10",
        "requested_vintages": ["2025-01-01"],
        "observation_start": "2024-01-01",
        "observation_end": "2025-01-01",
    }
    extra_column = _observation_payload(
        [
            {
                "date": "2024-01-01",
                "DGS10_20250101": "1",
                "DGS10_20990101": "2",
            }
        ]
    )
    with pytest.raises(Exception, match="unrequested column"):
        acquisition._validate_observation_payload(extra_column, **kwargs)
    out_of_range = _observation_payload(
        [{"date": "2023-12-31", "DGS10_20250101": "."}]
    )
    with pytest.raises(Exception, match="outside request interval"):
        acquisition._validate_observation_payload(out_of_range, **kwargs)
    missing_column = _observation_payload([{"date": "2024-01-01"}])
    with pytest.raises(Exception, match="lacks requested vintage"):
        acquisition._validate_observation_payload(missing_column, **kwargs)
    wrong_output = _observation_payload([], output_type=3)
    with pytest.raises(Exception, match="output_type"):
        acquisition._validate_observation_payload(wrong_output, **kwargs)

    complete = _observation_payload([], output_type=2)
    for field in tuple(complete):
        missing = dict(complete)
        missing.pop(field)
        with pytest.raises(Exception, match="top-level field set"):
            acquisition._validate_observation_payload(missing, **kwargs)
    for malformed in ({}, "", 0, False, None, "not-a-list"):
        wrong_type = dict(complete)
        wrong_type["observations"] = malformed
        with pytest.raises(Exception, match="not a list"):
            acquisition._validate_observation_payload(wrong_type, **kwargs)
    scalar_row = dict(complete)
    scalar_row["observations"] = [1]
    scalar_row["count"] = 1
    with pytest.raises(Exception, match="not a mapping"):
        acquisition._validate_observation_payload(scalar_row, **kwargs)


def test_core_acquisition_verifies_replay_artifact_bytes_and_gates(tmp_path):
    artifact = acquisition.verify_replay_artifact(REPLAY_ARTIFACT)
    assert artifact["archive_verified"] is True
    tampered = tmp_path / "replay.json"
    tampered.write_bytes(REPLAY_ARTIFACT.read_bytes() + b" ")
    with pytest.raises(Exception, match="hash mismatch"):
        acquisition.verify_replay_artifact(tampered)


def test_metadata_regimes_define_complete_observation_union():
    rows = [
        {
            "realtime_start": "2014-01-01",
            "realtime_end": "2019-12-31",
            "observation_start": "1980-01-01",
            "observation_end": "2019-12-30",
        },
        {
            "realtime_start": "2020-01-01",
            "realtime_end": "2026-08-08",
            "observation_start": "1970-01-01",
            "observation_end": "2026-08-07",
        },
    ]
    normalized, start, end = acquisition.normalize_metadata_regimes(rows)
    assert normalized == rows
    assert start == "1970-01-01"
    assert end == "2026-08-07"
    overlapping = json.loads(json.dumps(rows))
    overlapping[1]["realtime_start"] = "2019-12-31"
    with pytest.raises(Exception, match="overlap"):
        acquisition.normalize_metadata_regimes(overlapping)


def test_output1_response_contract_requires_complete_interval_rows():
    payload = _observation_payload(
        [
            {
                "date": "2024-01-01",
                "realtime_start": "2025-01-01",
                "realtime_end": "2025-01-01",
                "value": "1",
            }
        ],
        output_type=1,
    )
    rows = acquisition._validate_observation_payload(
        payload,
        output_type=1,
        series_id="DGS10",
        requested_vintages=["2025-01-01"],
        observation_start="2024-01-01",
        observation_end="2025-01-01",
    )
    assert len(rows) == 1
    malformed = json.loads(json.dumps(payload))
    malformed["observations"][0].pop("realtime_end")
    with pytest.raises(Exception, match="lacks required"):
        acquisition._validate_observation_payload(
            malformed,
            output_type=1,
            series_id="DGS10",
            requested_vintages=["2025-01-01"],
            observation_start="2024-01-01",
            observation_end="2025-01-01",
        )


def test_output1_allows_revisions_and_normalizes_open_interval():
    vintages = ("2025-01-01", "2025-02-01")
    payload = _observation_payload(
        [
            {
                "date": "2024-01-01",
                "realtime_start": "2025-01-01",
                "realtime_end": "2025-01-31",
                "value": "1",
            },
            {
                "date": "2024-01-01",
                "realtime_start": "2025-02-01",
                "realtime_end": ".",
                "value": "2",
            },
        ],
        output_type=1,
        vintages=vintages,
    )
    rows = acquisition._validate_observation_payload(
        payload,
        output_type=1,
        series_id="DGS10",
        requested_vintages=vintages,
        observation_start="2024-01-01",
        observation_end="2025-01-01",
    )
    assert len(rows) == 2
    assert rows[-1]["realtime_end"] == "9999-12-31"


def test_output1_open_interval_overlap_is_exact_and_unambiguous():
    boundary = "2025-02-01"
    requested = [("2025-01-01", boundary), (boundary, "2025-03-01")]
    row = {
        "date": "2024-01-01",
        "realtime_start": boundary,
        "realtime_end": ".",
        "value": "2",
    }
    chunks = [
        acquisition.OutputChunk(0, 0, requested[0], "2024-01-01", boundary, (row,)),
        acquisition.OutputChunk(1, 0, requested[1], "2024-01-01", "2025-03-01", (dict(row),)),
    ]
    merged = acquisition._combine_response_grid("DGS10", 1, requested, chunks)
    assert len(merged) == 1
    changed = json.loads(json.dumps([dict(row), dict(row)]))
    changed[1]["value"] = "3"
    mismatching = [
        acquisition.OutputChunk(0, 0, requested[0], "2024-01-01", boundary, (changed[0],)),
        acquisition.OutputChunk(1, 0, requested[1], "2024-01-01", "2025-03-01", (changed[1],)),
    ]
    with pytest.raises(Exception, match="overlap projection"):
        acquisition._combine_response_grid("DGS10", 1, requested, mismatching)
    missing = [
        chunks[0],
        acquisition.OutputChunk(1, 0, requested[1], "2024-01-01", "2025-03-01", ()),
    ]
    with pytest.raises(Exception, match="overlap projection"):
        acquisition._combine_response_grid("DGS10", 1, requested, missing)
    ambiguous_left = [
        dict(row),
        {
            "date": "2024-01-01",
            "realtime_start": "2025-01-15",
            "realtime_end": "9999-12-31",
            "value": "1.5",
        },
    ]
    ambiguous = [
        acquisition.OutputChunk(0, 0, requested[0], "2024-01-01", boundary, tuple(ambiguous_left)),
        chunks[1],
    ]
    with pytest.raises(Exception, match="ambiguous"):
        acquisition._combine_response_grid("DGS10", 1, requested, ambiguous)


def test_rejected_success_payloads_are_archived_before_failure(tmp_path):
    cases = [
        RawResponse(200, b"not-json"),
        RawResponse(200, b'{"error_code":400,"error_message":"private"}'),
        RawResponse(
            200,
            b'{"count":0,"observations":[]}',
            {"content-type": "application/json", "content-encoding": "gzip"},
        ),
    ]
    for index, response in enumerate(cases):
        client = _client(tmp_path / str(index), SequenceSession([response]), [])
        with pytest.raises(Exception):
            client.request_json(
                "series/observations", {"series_id": "DGS10"}, f"unit-{index}.json"
            )
        assert len(client.captures) == 1
        assert client.captures[0].response_bytes == response.content
        assert "private" not in json.dumps(client.captures[0].response_metadata)


class AdaptiveClient:
    def __init__(self):
        self.calls = []

    def request_json(self, _route, params, _logical_name):
        vintages = params["vintage_dates"].split(",")
        self.calls.append(tuple(vintages))
        if len(vintages) > 1:
            raise acquisition.RetryableUnitError("simulated")
        return _observation_payload(
            [],
            output_type=params["output_type"],
            vintages=tuple(vintages),
            observation_start=params["observation_start"],
            observation_end=params["observation_end"],
        )


def test_dgs_adaptive_unit_bisects_vintages_before_observations():
    client = AdaptiveClient()
    chunks = acquisition._request_output_unit(
        client,
        pass_name="successor-pass-1",
        series_id="DGS10",
        output_type=3,
        vintage_group_index=0,
        observation_partition_index=0,
        vintages=["2025-01-01", "2025-02-01", "2025-03-01", "2025-04-01"],
        observation_start="2024-01-01",
        observation_end="2024-12-31",
        adaptive=True,
    )
    assert [chunk.vintage_dates for chunk in chunks] == [
        ("2025-01-01",),
        ("2025-02-01",),
        ("2025-03-01",),
        ("2025-04-01",),
    ]
    assert client.calls[0] == (
        "2025-01-01",
        "2025-02-01",
        "2025-03-01",
        "2025-04-01",
    )


def test_missing_vintage_overlap_projection_fails_before_merge():
    chunks = [
        acquisition.OutputChunk(
            0,
            0,
            ("2025-01-01", "2025-02-01"),
            "2024-01-01",
            "2025-02-01",
            ({"date": "2024-01-01", "BAA10Y_20250201": "1"},),
        ),
        acquisition.OutputChunk(
            1,
            0,
            ("2025-02-01", "2025-03-01"),
            "2024-01-01",
            "2025-03-01",
            ({"date": "2024-01-01", "BAA10Y_20250301": "2"},),
        ),
    ]
    with pytest.raises(Exception, match="overlap projection"):
        acquisition._combine_response_grid(
            "BAA10Y",
            2,
            [chunks[0].vintage_dates, chunks[1].vintage_dates],
            chunks,
        )


def test_dgs_output4_deduplicates_adjacent_vintage_groups_after_partition_merge():
    boundary = "2025-02-01"
    requested = [("2025-01-01", boundary), (boundary, "2025-03-01")]
    chunks = []
    for group_index, vintages in enumerate(requested):
        chunks.extend(
            [
                acquisition.OutputChunk(
                    group_index,
                    0,
                    vintages,
                    "2000-01-01",
                    "2009-12-31",
                    ({"date": "2001-01-01", "realtime_start": boundary, "value": "1"},),
                ),
                acquisition.OutputChunk(
                    group_index,
                    1,
                    vintages,
                    "2010-01-01",
                    "2019-12-31",
                    ({"date": "2011-01-01", "realtime_start": boundary, "value": "2"},),
                ),
            ]
        )
    rows = acquisition._combine_response_grid("DGS10", 4, requested, chunks)
    assert [row["date"] for row in rows] == ["2001-01-01", "2011-01-01"]


def test_per_series_duplicate_evidence_allows_partial_success():
    passes = []
    for pass_number in (1, 2):
        series = []
        for series_id in acquisition.APPROVED_SERIES:
            complete = series_id != "DGS10"
            series.append(
                {
                    "series_id": series_id,
                    "status": (
                        "complete_pending_independent_reconstruction_review"
                        if complete
                        else "blocked_provider_or_reconciliation_failure"
                    ),
                    "semantic_sha256": "a" * 64 if complete else None,
                    "raw_response_fingerprint_sha256": "b" * 64,
                    "raw_response_count": 2,
                }
            )
        passes.append({"pass": pass_number, "series": series})
    evidence = acquisition.per_series_duplicate_evidence(passes)
    assert next(item for item in evidence if item["series_id"] == "BAA10Y")[
        "eligible_for_independent_reconstruction_review"
    ] is True
    assert next(item for item in evidence if item["series_id"] == "DGS10")[
        "eligible_for_independent_reconstruction_review"
    ] is False


def test_unexpected_per_series_failure_is_normalized_and_package_is_sealed(
    monkeypatch, tmp_path
):
    monkeypatch.setattr(
        acquisition, "verify_stored_raw_source_archive", lambda *_args: {"verified": True}
    )
    source = {
        "metadata": {},
        "release": {},
        "vintage_dates": ["2025-01-01"],
        "observation_start": "2024-01-01",
        "observation_end": "2025-01-01",
        "output1": [{"date": "2024-01-01", "value": "1"}],
        "reused_payload_hashes": {"pass-N.series.json": "a" * 64},
    }
    monkeypatch.setattr(
        acquisition, "load_v3_predecessor", lambda *_args: dict(source)
    )
    monkeypatch.setattr(acquisition, "verify_predecessor_pair", lambda *_args: None)

    def fake_outputs(_client, *, series_id, **_kwargs):
        if series_id == "DGS10":
            raise ValueError("private provider detail")
        return {2: [{"date": "2024-01-01"}], 3: [{"date": "2024-01-01"}], 4: [{"date": "2024-01-01"}]}

    monkeypatch.setattr(acquisition, "acquire_outputs", fake_outputs)
    monkeypatch.setattr(
        acquisition,
        "reconcile_series",
        lambda *_args, **_kwargs: {"passed": True, "authority": {"trades": False}},
    )

    class Client:
        def __init__(self, *_args, **_kwargs):
            self.captures = []

    manifest, _entries, result = acquisition.acquire_successor(
        object(),
        "secret",
        retrieval_batch_id="test-successor-failure",
        staging_root=tmp_path / "stage",
        replay_artifact_path=REPLAY_ARTIFACT,
        duplicate_delay_seconds=0,
        client_factory=Client,
        sleep=lambda _seconds: None,
    )
    dgs = next(
        item for item in result["summary"]["passes"][0]["series"] if item["series_id"] == "DGS10"
    )
    assert dgs["status"] == "blocked_provider_or_reconciliation_failure"
    assert dgs["error_category"] == "ValueError"
    assert "private provider detail" not in json.dumps(result["summary"])
    assert manifest["historical_pit_authority"] is False

    class ClosedConnection:
        def execute(self, *_args, **_kwargs):
            raise AssertionError("prepared acquisition must not use the closed database connection")

    prepared = {
        series_id: (dict(source), dict(source))
        for series_id in acquisition.APPROVED_SERIES
    }
    _manifest, _entries, prepared_result = acquisition.acquire_successor(
        ClosedConnection(),
        "secret",
        retrieval_batch_id="test-successor-prepared-inputs",
        staging_root=tmp_path / "prepared-stage",
        replay_artifact_path=REPLAY_ARTIFACT,
        duplicate_delay_seconds=0,
        client_factory=Client,
        sleep=lambda _seconds: None,
        verified_predecessor=prepared,
    )
    assert len(prepared_result["summary"]["passes"]) == 2

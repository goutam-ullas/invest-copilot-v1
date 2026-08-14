from __future__ import annotations

import hashlib
import json
from pathlib import Path
from urllib.parse import urlencode

import pytest

from app.fund_policy import alfred_successor_acquisition_v4 as acquisition
from app.fund_policy import pmo1_alfred_snapshot_v1 as snapshot
from app.fund_policy import pmo1_alfred_successor_replay_v2 as replay
from app.fund_policy.alfred_successor_reconstruction_v4 import SuccessorReconstructionError


def _source(root: Path, pass_name: str, value: str = "100") -> tuple[list[dict[str, object]], dict[str, object]]:
    series = "TEST1"
    vintages = ("2020-01-01", "2020-01-02")
    start, end = "2000-01-01", "2020-01-02"
    unit = acquisition._unit_id(pass_name, series, 1, vintages, start, end)
    params = {
        "file_type": "json", "limit": 100000, "observation_end": end,
        "observation_start": start, "offset": 0, "output_type": 1,
        "series_id": series, "sort_order": "asc", "units": "lin",
        "vintage_dates": ",".join(vintages),
    }
    url = f"https://api.stlouisfed.org/fred/series/observations?{urlencode(sorted(params.items()))}"
    body = snapshot.canonical_bytes({
        "realtime_start": vintages[0], "realtime_end": vintages[-1],
        "observation_start": start, "observation_end": end, "units": "lin",
        "output_type": 1, "file_type": "json", "order_by": "observation_date",
        "sort_order": "asc", "count": 1, "offset": 0, "limit": 100000,
        "observations": [{
            "date": "2020-01-01", "realtime_start": "2020-01-01",
            "realtime_end": "2020-01-02", "value": value,
        }],
    })
    digest = hashlib.sha256(body).hexdigest()
    directory = root / pass_name
    directory.mkdir(mode=0o700, exist_ok=True)
    response = directory / f"{unit}.json.response"
    response.write_bytes(body)
    sidecar = response.with_suffix(".json")
    sidecar_body = snapshot.canonical_bytes({
        "canonical_url": url, "logical_name": f"{unit}.json",
        "response_sha256": digest, "retrieved_at": "2026-08-08T00:00:00+00:00",
        "content_type": "application/json",
        "response_metadata": {"status_code": 200, "content_sha256": digest},
    })
    sidecar.write_bytes(sidecar_body)
    files = []
    for path, kind in ((response, "response"), (sidecar, "sidecar")):
        raw = path.read_bytes()
        files.append({
            "path": path.relative_to(root).as_posix(), "bytes": len(raw),
            "sha256": hashlib.sha256(raw).hexdigest(), "kind": kind,
            "pass": pass_name, "series_id": series,
        })
    evidence = {
        "pass": pass_name, "series_id": series, "successful_response_count": 1,
        "retryable_error_count": 0, "vintage_date_count": 2,
        "vintage_universe_sha256": hashlib.sha256(snapshot.canonical_bytes(list(vintages))).hexdigest(),
        "observation_start": start, "observation_end": end,
        "successful_request_response_sha256": "a" * 64, "all_artifacts_sealed": True,
    }
    return files, evidence


def _index(tmp_path: Path, second_value: str = "100") -> replay.SnapshotIndex:
    first_files, first_evidence = _source(tmp_path, "successor-pass-1")
    second_files, second_evidence = _source(tmp_path, "successor-pass-2", second_value)
    manifest = {
        "schema_version": "1.0", "artifact": "PMO1_ALFRED_successor_output1_snapshot_v1",
        "provenance_bundle_sha256": "a" * 64, "accepted_vintage_counts": {"TEST1": 2},
        "series_evidence": [first_evidence, second_evidence],
        "files": sorted(first_files + second_files, key=lambda item: item["path"]),
        "selected_bytes": sum(item["bytes"] for item in first_files + second_files),
        "authority": {
            "allocation": False, "calibration": False, "deployment": False,
            "economic_values_read_or_emitted": False, "feature_construction": False,
            "network_or_provider_calls": False, "orders": False,
            "portfolio_outcomes": False, "selection": False, "trades": False,
        },
    }
    manifest_path = tmp_path / "manifest.json"
    raw = snapshot.canonical_bytes(manifest)
    manifest_path.write_bytes(raw)
    return replay.SnapshotIndex(
        tmp_path, manifest_path, hashlib.sha256(raw).hexdigest(),
        expected_file_count=4, expected_vintage_counts={"TEST1": 2},
        expected_terminal_review_sha256=None,
    )


def test_streaming_replay_consumes_exact_snapshot(tmp_path: Path):
    index = _index(tmp_path)
    first = replay.replay_series(index, "successor-pass-1", "TEST1", tmp_path / "first.sqlite")
    second = replay.replay_series(index, "successor-pass-2", "TEST1", tmp_path / "second.sqlite")
    assert first["interval_row_count"] == 1
    assert first["interval_stream_sha256"] == second["interval_stream_sha256"]


def test_value_grammar_fails_closed():
    with pytest.raises(SuccessorReconstructionError, match="value grammar"):
        replay._valid_value("NaN")
    assert replay._valid_value(".") == "."
    assert replay._valid_value("-1.25") == "-1.25"


def test_snapshot_tamper_is_detected_before_parse(tmp_path: Path):
    index = _index(tmp_path)
    response = next((tmp_path / "successor-pass-1").glob("*.response"))
    response.write_bytes(response.read_bytes() + b" ")
    with pytest.raises(SuccessorReconstructionError, match="differs from snapshot"):
        replay.replay_series(index, "successor-pass-1", "TEST1", tmp_path / "bad.sqlite")


def test_duplicate_pass_divergence_is_visible(tmp_path: Path):
    index = _index(tmp_path, second_value="101")
    private = tmp_path / "private"
    private.mkdir(mode=0o700)
    with pytest.raises(SuccessorReconstructionError, match="duplicate passes differ"):
        replay.replay_duplicate_pair(index, "TEST1", private)
    assert not list(private.iterdir())


def test_duplicate_pair_passes_and_cleans_value_databases(tmp_path: Path):
    index = _index(tmp_path)
    private = tmp_path / "private"
    private.mkdir(mode=0o700)
    output = private / "TEST1.jsonl"
    result = replay.replay_duplicate_pair(index, "TEST1", private, output)
    assert result["duplicate_pass_match"] is True
    assert result["materialization_sha256"] == result["interval_stream_sha256"]
    assert output.read_bytes().endswith(b"\n")
    assert list(private.iterdir()) == [output]


def test_interval_chain_rejects_nonidentical_overlap(tmp_path: Path):
    database = tmp_path / "chain.sqlite"
    connection = replay._create_private_database(database)
    try:
        connection.execute("CREATE TABLE intervals (observation_date TEXT, realtime_start TEXT, realtime_end TEXT, value TEXT, PRIMARY KEY(observation_date,realtime_start,realtime_end)) WITHOUT ROWID")
        connection.execute("INSERT INTO intervals VALUES ('2020-01-01','2020-01-01','2020-02-01','1')")
        connection.execute("INSERT INTO intervals VALUES ('2020-01-01','2020-01-15','2020-03-01','2')")
        with pytest.raises(SuccessorReconstructionError, match="intervals overlap"):
            replay._validate_interval_chains(connection)
    finally:
        connection.close()
        database.unlink(missing_ok=True)


def test_interval_chain_coalesces_equal_value_inclusive_boundary(tmp_path: Path):
    database = tmp_path / "coalesce.sqlite"
    connection = replay._create_private_database(database)
    try:
        connection.execute("CREATE TABLE intervals (observation_date TEXT, realtime_start TEXT, realtime_end TEXT, value TEXT, PRIMARY KEY(observation_date,realtime_start,realtime_end)) WITHOUT ROWID")
        connection.execute("INSERT INTO intervals VALUES ('2020-01-01','2020-01-01','2020-02-01','1')")
        connection.execute("INSERT INTO intervals VALUES ('2020-01-01','2020-02-01','2020-03-01','1')")
        replay._validate_interval_chains(connection)
        assert connection.execute("SELECT * FROM intervals").fetchall() == [
            ("2020-01-01", "2020-01-01", "2020-03-01", "1")
        ]
    finally:
        connection.close()
        database.unlink(missing_ok=True)


def test_interval_chain_rejects_different_values_at_inclusive_boundary(tmp_path: Path):
    database = tmp_path / "boundary.sqlite"
    connection = replay._create_private_database(database)
    try:
        connection.execute("CREATE TABLE intervals (observation_date TEXT, realtime_start TEXT, realtime_end TEXT, value TEXT, PRIMARY KEY(observation_date,realtime_start,realtime_end)) WITHOUT ROWID")
        connection.execute("INSERT INTO intervals VALUES ('2020-01-01','2020-01-01','2020-02-01','1')")
        connection.execute("INSERT INTO intervals VALUES ('2020-01-01','2020-02-01','2020-03-01','2')")
        with pytest.raises(SuccessorReconstructionError, match="intervals overlap"):
            replay._validate_interval_chains(connection)
    finally:
        connection.close()
        database.unlink(missing_ok=True)


def test_group_rows_are_coalesced_before_boundary_projection():
    rows = [
        {"date": "2020-01-01", "realtime_start": "2020-01-01", "realtime_end": "2020-02-01", "value": "1"},
        {"date": "2020-01-01", "realtime_start": "2020-02-01", "realtime_end": "2020-03-01", "value": "1"},
    ]
    assert replay._coalesce_rows(rows) == [{
        "date": "2020-01-01", "realtime_start": "2020-01-01",
        "realtime_end": "2020-03-01", "value": "1",
    }]


def test_private_database_refuses_existing_path(tmp_path: Path):
    database = tmp_path / "existing.sqlite"
    database.write_bytes(b"do-not-touch")
    with pytest.raises(FileExistsError):
        replay._create_private_database(database)
    assert database.read_bytes() == b"do-not-touch"

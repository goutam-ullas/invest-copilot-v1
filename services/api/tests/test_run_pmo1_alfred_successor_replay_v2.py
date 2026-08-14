import hashlib
from pathlib import Path

import pytest

from app.fund_policy import pmo1_alfred_snapshot_v1 as snapshot
from scripts import run_pmo1_alfred_successor_replay_v2 as runner
from scripts.run_pmo1_alfred_snapshot_v1 import write_once


def test_public_receipt_closes_downstream_authority():
    results = [{
        "series_id": "TEST1", "interval_row_count": 1,
        "interval_stream_sha256": "a" * 64, "vintage_date_count": 2,
        "observation_start": "2020-01-01", "observation_end": "2020-01-02",
        "duplicate_pass_match": True, "materialization_bytes": 100,
        "materialization_sha256": "a" * 64,
    }]
    receipt = runner.build_receipt(results, "b" * 64, {"file": "c" * 64}, "d" * 64)
    assert receipt["duplicate_passes_match"] is True
    assert all(value is False for value in receipt["authority"].values())
    assert "value" not in receipt
    assert receipt["execution_contract_sha256"] == runner.CONTRACT_SHA256


def _completed_temp(monkeypatch, tmp_path: Path):
    monkeypatch.setattr(runner, "PRIVATE_TEMP", tmp_path)
    monkeypatch.setattr(snapshot, "SERIES", ("TEST1",))
    files = {"implementation": "c" * 64}
    review_hash = "d" * 64
    stream = b'{"observation_date":"2020-01-01","realtime_end":"2020-01-02","realtime_start":"2020-01-01","value":"1"}\n'
    stream_hash = hashlib.sha256(stream).hexdigest()
    output = tmp_path / "TEST1.jsonl"
    write_once(output, stream)
    results = [{
        "series_id": "TEST1", "interval_row_count": 1,
        "interval_stream_sha256": stream_hash, "vintage_date_count": 2,
        "observation_start": "2020-01-01", "observation_end": "2020-01-02",
        "duplicate_pass_match": True, "materialization_bytes": len(stream),
        "materialization_sha256": stream_hash,
    }]
    manifest = {
        "schema_version": "1.0", "artifact": "PMO1_ALFRED_successor_replay_v2_private_manifest",
        "snapshot_sha256": runner.replay.SNAPSHOT_SHA256,
        "snapshot_terminal_review_sha256": runner.replay.SNAPSHOT_TERMINAL_REVIEW_SHA256,
        "execution_contract_sha256": runner.CONTRACT_SHA256,
        "implementation_files": files, "implementation_review_sha256": review_hash,
        "series": results,
    }
    manifest_raw = snapshot.canonical_bytes(manifest)
    write_once(tmp_path / "materialization-manifest.json", manifest_raw)
    receipt = runner.build_receipt(
        results, hashlib.sha256(manifest_raw).hexdigest(), files, review_hash
    )
    write_once(tmp_path / runner.PUBLIC_CANDIDATE_NAME, snapshot.canonical_bytes(receipt))
    return files, review_hash, output


def test_completed_temp_authentication_and_tamper_rejection(monkeypatch, tmp_path: Path):
    files, review_hash, output = _completed_temp(monkeypatch, tmp_path)
    runner.validate_completed_temp(files, review_hash)
    output.write_bytes(output.read_bytes() + b" ")
    with pytest.raises(RuntimeError, match="materialization differs"):
        runner.validate_completed_temp(files, review_hash)


def test_completed_temp_rejects_receipt_authority_tamper(monkeypatch, tmp_path: Path):
    files, review_hash, _output = _completed_temp(monkeypatch, tmp_path)
    receipt_path = tmp_path / runner.PUBLIC_CANDIDATE_NAME
    receipt = __import__("json").loads(receipt_path.read_bytes())
    receipt["authority"]["selection"] = True
    receipt_path.write_bytes(snapshot.canonical_bytes(receipt))
    with pytest.raises(RuntimeError, match="binding differs"):
        runner.validate_completed_temp(files, review_hash)


def test_completed_temp_rejects_extra_result_field(monkeypatch, tmp_path: Path):
    files, review_hash, _output = _completed_temp(monkeypatch, tmp_path)
    manifest_path = tmp_path / "materialization-manifest.json"
    manifest = __import__("json").loads(manifest_path.read_bytes())
    manifest["series"][0]["economic_value"] = "not-public"
    manifest_path.write_bytes(snapshot.canonical_bytes(manifest))
    with pytest.raises(RuntimeError, match="result schema differs"):
        runner.validate_completed_temp(files, review_hash)


def test_completed_temp_rejects_boolean_count(monkeypatch, tmp_path: Path):
    files, review_hash, _output = _completed_temp(monkeypatch, tmp_path)
    manifest_path = tmp_path / "materialization-manifest.json"
    manifest = __import__("json").loads(manifest_path.read_bytes())
    manifest["series"][0]["interval_row_count"] = True
    manifest_path.write_bytes(snapshot.canonical_bytes(manifest))
    with pytest.raises(RuntimeError, match="result schema differs"):
        runner.validate_completed_temp(files, review_hash)

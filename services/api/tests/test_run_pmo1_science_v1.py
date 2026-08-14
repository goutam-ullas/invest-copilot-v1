from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from scripts import run_pmo1_science_v1 as runner


def canonical(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode() + b"\n"


def archive(tmp_path: Path) -> Path:
    root = tmp_path / "source"
    root.mkdir()
    entries = []
    for series_id in runner.science.SERIES:
        path = root / f"{series_id}.jsonl"
        path.write_bytes(canonical({
            "observation_date": "2020-01-01",
            "realtime_end": "9999-12-31",
            "realtime_start": "2020-02-01",
            "value": "1.0",
        }))
        raw = path.read_bytes()
        entries.append({"series_id": series_id, "materialization_bytes": len(raw), "materialization_sha256": hashlib.sha256(raw).hexdigest()})
    (root / "materialization-manifest.json").write_bytes(canonical({"schema_version": "1.0", "series": entries}))
    return root


def review(tmp_path: Path) -> Path:
    path = tmp_path / "review.json"
    path.write_bytes(canonical({
        "classification": "substantive",
        "verdict": "pass",
        "reviewed_files": runner.reviewed_files(),
    }))
    return path


def test_archive_binding_and_parser(tmp_path: Path):
    root = archive(tmp_path)
    manifest = runner.validate_archive(root)
    assert len(manifest["series"]) == 5
    rows = runner.parse_series(root / "INDPRO.jsonl", "INDPRO")
    assert len(rows) == 1 and rows[0].value == 1.0


def test_archive_hash_mismatch_fails_closed(tmp_path: Path):
    root = archive(tmp_path)
    with (root / "INDPRO.jsonl").open("ab") as stream:
        stream.write(b"corruption")
    with pytest.raises(runner.PMO1ScienceRunnerError, match="binding"):
        runner.validate_archive(root)


def test_archive_manifest_binding_fails_closed(tmp_path: Path):
    root = archive(tmp_path)
    with pytest.raises(runner.PMO1ScienceRunnerError, match="manifest binding"):
        runner.validate_archive(root, "0" * 64)


def test_parser_rejects_extra_fields_and_nonfinite_values(tmp_path: Path):
    path = tmp_path / "rows.jsonl"
    path.write_bytes(canonical({"observation_date": "2020-01-01", "realtime_end": "9999-12-31", "realtime_start": "2020-02-01", "value": "NaN", "extra": 1}))
    with pytest.raises(runner.PMO1ScienceRunnerError, match="schema"):
        runner.parse_series(path, "INDPRO")


def test_run_is_one_shot_and_writes_research_only_receipt(tmp_path: Path, monkeypatch):
    source = archive(tmp_path)
    manifest_hash = hashlib.sha256((source / "materialization-manifest.json").read_bytes()).hexdigest()
    monkeypatch.setattr(runner, "SOURCE_MANIFEST_SHA256", manifest_hash)
    monkeypatch.setattr(runner.science, "evaluate", lambda _rows: {
        "schema_version": "1.0",
        "status": "research_only",
        "claims": [{
            "claim": "growth_lower", "observation_count": 1,
            "candidate_log_loss": 0.5, "climatology_log_loss": 0.6,
            "paired_difference": 0.1, "bootstrap_fwer_95_lower": 0.01,
            "bootstrap_fwer_95_upper": 0.2, "decision": "candidate_pass",
            "forecasts": [{"private": True}],
        }],
        "portfolio_authority": "none",
    })
    output = tmp_path / "output"
    public = tmp_path / "receipt.json"
    receipt = runner.run_once(source, output, public, review(tmp_path))
    assert receipt["portfolio_authority"] == "none"
    assert receipt["allocation_deployment_orders_trades_authorized"] is False
    assert "forecasts" not in receipt["claims"][0]
    with pytest.raises(FileExistsError):
        runner.run_once(source, output, public, review(tmp_path))


def test_bound_source_failure_records_terminal_state(tmp_path: Path, monkeypatch):
    source = archive(tmp_path)
    monkeypatch.setattr(runner, "SOURCE_MANIFEST_SHA256", "0" * 64)
    output = tmp_path / "output"
    public = tmp_path / "receipt.json"
    with pytest.raises(runner.PMO1ScienceRunnerError, match="manifest binding"):
        runner.run_once(source, output, public, review(tmp_path))
    failure = json.loads((output / "failure.json").read_text())
    assert failure["status"] == "failed_no_retry"
    assert json.loads(public.read_text())["status"] == "failed_no_retry"


def test_review_gate_rejects_failure_and_post_review_change(tmp_path: Path, monkeypatch):
    source = archive(tmp_path)
    manifest_hash = hashlib.sha256((source / "materialization-manifest.json").read_bytes()).hexdigest()
    monkeypatch.setattr(runner, "SOURCE_MANIFEST_SHA256", manifest_hash)
    bad_review = tmp_path / "bad-review.json"
    bad_review.write_bytes(canonical({
        "classification": "substantive", "verdict": "fail",
        "reviewed_files": runner.reviewed_files(),
    }))
    with pytest.raises(runner.PMO1ScienceRunnerError, match="review binding"):
        runner.run_once(source, tmp_path / "output", tmp_path / "receipt.json", bad_review)

    stale = review(tmp_path)
    payload = json.loads(stale.read_text())
    payload["reviewed_files"]["services/api/app/fund_policy/pmo1_science_v1.py"] = "0" * 64
    stale.write_bytes(canonical(payload))
    with pytest.raises(runner.PMO1ScienceRunnerError, match="review binding"):
        runner.run_once(source, tmp_path / "output-2", tmp_path / "receipt-2.json", stale)

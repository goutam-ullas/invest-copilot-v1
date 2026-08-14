from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts import run_pmo1_science_v2 as runner


def canonical(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode() + b"\n"


def test_review_gate_accepts_only_exact_substantive_pass(tmp_path: Path):
    review = tmp_path / "review.json"
    review.write_bytes(canonical({
        "classification": "substantive",
        "verdict": "pass",
        "reviewed_files": runner.reviewed_files(),
    }))
    assert runner.require_review(review)["verdict"] == "pass"
    payload = json.loads(review.read_text())
    payload["reviewed_files"]["services/api/app/fund_policy/pmo1_science_v2.py"] = "0" * 64
    review.write_bytes(canonical(payload))
    with pytest.raises(runner.v1_runner.PMO1ScienceRunnerError, match="review binding"):
        runner.require_review(review)


def test_review_binding_includes_reused_v1_runner(tmp_path: Path):
    files = runner.reviewed_files()
    key = "services/api/scripts/run_pmo1_science_v1.py"
    assert key in files
    review = tmp_path / "review.json"
    files[key] = "0" * 64
    review.write_bytes(canonical({
        "classification": "substantive",
        "verdict": "pass",
        "reviewed_files": files,
    }))
    with pytest.raises(runner.v1_runner.PMO1ScienceRunnerError, match="review binding"):
        runner.require_review(review)


def test_missing_review_fails_before_attempt_directory(tmp_path: Path):
    output = tmp_path / "output"
    with pytest.raises(runner.v1_runner.PMO1ScienceRunnerError, match="review is unavailable"):
        runner.run_once(tmp_path / "source", output, tmp_path / "public.json", tmp_path / "missing.json")
    assert not output.exists()

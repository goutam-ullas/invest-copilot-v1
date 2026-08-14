from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from scripts import run_strategic_risk_completion_d1b as runner


def test_review_gate_closes_local_execution_and_hashes_one_snapshot(tmp_path: Path):
    files = runner.reviewed_files()
    for required in (
        "services/api/app/__init__.py",
        "services/api/app/fund_policy/__init__.py",
        "services/api/app/fund_policy/pmo1_science_v1.py",
        "services/api/scripts/__init__.py",
    ):
        assert required in files
    payload = {"classification": "substantive", "verdict": "pass", "reviewed_files": files}
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    path = tmp_path / "review.json"
    path.write_bytes(raw)
    digest, accepted = runner.require_review(path)
    assert digest == hashlib.sha256(raw).hexdigest()
    assert accepted == files


def configure(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    ledger_raw = b"ledger\n"
    ledger = tmp_path / "ledger"
    ledger.write_bytes(ledger_raw)
    attempt = tmp_path / "attempt.json"
    result = tmp_path / "result.json"
    output = tmp_path / "private"
    accepted = {"reviewed.py": "a" * 64}
    monkeypatch.setattr(runner, "LEDGER", ledger)
    monkeypatch.setattr(runner, "LEDGER_SHA256", hashlib.sha256(ledger_raw).hexdigest())
    monkeypatch.setattr(runner, "PUBLIC_ATTEMPT", attempt)
    monkeypatch.setattr(runner, "PUBLIC_RECEIPT", result)
    monkeypatch.setattr(runner, "OUTPUT_ROOT", output)
    monkeypatch.setattr(runner, "require_review", lambda: ("b" * 64, accepted))
    monkeypatch.setattr(runner, "EXPECTED_RUNTIME", runner.runtime_identity())
    return attempt, result, output, accepted


def test_runtime_mismatch_fails_before_public_attempt(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    attempt, _result, _output, _accepted = configure(monkeypatch, tmp_path)
    monkeypatch.setattr(runner, "EXPECTED_RUNTIME", {"implementation": "different"})
    with pytest.raises(runner.d1b.StrategicRiskUncertaintyError, match="runtime"):
        runner.run_once()
    assert not attempt.exists()


def test_success_starts_before_ledger_read_and_preserves_identity(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    attempt, result_path, _output, accepted = configure(monkeypatch, tmp_path)

    def parse(raw: bytes):
        assert raw == b"ledger\n"
        assert attempt.exists()
        return object()

    result = {"status": "research_only_d1b_conditional_sensitivity", "candidate_results": [], "portfolio_authority": "none"}
    monkeypatch.setattr(runner.ledger_api, "parse_canonical_ledger_bytes", parse)
    monkeypatch.setattr(runner.d1b, "build_uncertainty", lambda _ledger: result)
    receipt = runner.run_once()
    published = json.loads(result_path.read_bytes())
    assert published["reviewed_files"] == accepted
    assert published["runtime_identity"] == runner.runtime_identity()
    assert published["allocation_deployment_orders_trades_authorized"] is False
    assert receipt["status"] == "research_only_d1b_conditional_sensitivity"


def test_hash_mismatch_is_terminal_and_private_failure_is_best_effort(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    attempt, result_path, output, accepted = configure(monkeypatch, tmp_path)
    monkeypatch.setattr(runner, "LEDGER_SHA256", "0" * 64)
    write_new = runner.helpers.write_new

    def fail_private(path: Path, payload: dict[str, object]):
        if path == output / "failure.json":
            assert result_path.exists()
            raise OSError("private failure")
        return write_new(path, payload)

    monkeypatch.setattr(runner.helpers, "write_new", fail_private)
    with pytest.raises(runner.d1b.StrategicRiskUncertaintyError, match="ledger"):
        runner.run_once()
    failure = json.loads(result_path.read_bytes())
    assert attempt.exists()
    assert failure["status"] == "failed_no_retry"
    assert failure["reviewed_files"] == accepted
    assert failure["runtime_identity"] == runner.runtime_identity()

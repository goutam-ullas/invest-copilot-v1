from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from scripts import run_strategic_risk_completion_d1a as runner


def test_review_gate_hashes_and_accepts_one_exact_snapshot(tmp_path: Path):
    files = runner.reviewed_files()
    assert "services/api/app/fund_policy/pmo1_science_v1.py" in files
    assert "services/api/app/__init__.py" in files
    assert "services/api/app/fund_policy/__init__.py" in files
    assert "services/api/scripts/__init__.py" in files
    payload = {"classification": "substantive", "verdict": "pass", "reviewed_files": files}
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    path = tmp_path / "review.json"
    path.write_bytes(raw)
    digest, accepted = runner.require_review(path)
    assert digest == hashlib.sha256(raw).hexdigest()
    assert accepted == files
    payload["reviewed_files"][next(iter(files))] = "0" * 64
    path.write_text(json.dumps(payload))
    with pytest.raises(runner.d1a.StrategicRiskCompletionError, match="binding"):
        runner.require_review(path)


def configure(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    ledger_raw = b"ledger\n"
    stress_raw = json.dumps({"stress_contract": {}}).encode()
    ledger = tmp_path / "ledger"
    stress = tmp_path / "stress.json"
    ledger.write_bytes(ledger_raw)
    stress.write_bytes(stress_raw)
    public_attempt = tmp_path / "attempt.json"
    public_result = tmp_path / "result.json"
    output = tmp_path / "private"
    accepted = {"reviewed.py": "a" * 64}
    monkeypatch.setattr(runner, "LEDGER", ledger)
    monkeypatch.setattr(runner, "LEDGER_SHA256", hashlib.sha256(ledger_raw).hexdigest())
    monkeypatch.setattr(runner, "STRESS_SOURCE", stress)
    monkeypatch.setattr(runner, "STRESS_SOURCE_SHA256", hashlib.sha256(stress_raw).hexdigest())
    monkeypatch.setattr(runner, "PUBLIC_ATTEMPT", public_attempt)
    monkeypatch.setattr(runner, "PUBLIC_RECEIPT", public_result)
    monkeypatch.setattr(runner, "OUTPUT_ROOT", output)
    monkeypatch.setattr(runner, "require_review", lambda: ("b" * 64, accepted))
    return public_attempt, public_result, output, accepted


def test_success_starts_publicly_before_reads_and_preserves_lineage(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    attempt_path, result_path, _output, accepted = configure(monkeypatch, tmp_path)

    def parse(raw: bytes):
        assert raw == b"ledger\n"
        assert attempt_path.exists()
        return object()

    result = {"status": "research_only_d1a_deterministic", "candidate_results": [], "portfolio_authority": "none"}
    monkeypatch.setattr(runner.ledger_api, "parse_canonical_ledger_bytes", parse)
    monkeypatch.setattr(runner.d1a, "build_risk_completion", lambda _ledger, _stress: result)
    receipt = runner.run_once()
    published = json.loads(result_path.read_bytes())
    assert published["reviewed_files"] == accepted
    assert published["independent_review_sha256"] == "b" * 64
    assert published["allocation_deployment_orders_trades_authorized"] is False
    assert receipt["status"] == "research_only_d1a_deterministic"


def test_failure_is_public_even_when_private_failure_write_fails(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    attempt_path, result_path, output, accepted = configure(monkeypatch, tmp_path)
    monkeypatch.setattr(runner.ledger_api, "parse_canonical_ledger_bytes", lambda _raw: (_ for _ in ()).throw(ValueError("synthetic failure")))
    write_new = runner.helpers.write_new

    def fail_private(path: Path, payload: dict[str, object]):
        if path == output / "failure.json":
            assert result_path.exists()
            raise OSError("private failure")
        return write_new(path, payload)

    monkeypatch.setattr(runner.helpers, "write_new", fail_private)
    with pytest.raises(ValueError, match="synthetic failure"):
        runner.run_once()
    failure = json.loads(result_path.read_bytes())
    assert attempt_path.exists()
    assert failure["status"] == "failed_no_retry"
    assert failure["reviewed_files"] == accepted
    assert failure["allocation_deployment_orders_trades_authorized"] is False

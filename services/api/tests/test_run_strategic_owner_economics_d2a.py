from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from scripts import run_strategic_owner_economics_d2a as runner


def test_review_gate_binds_exact_complete_snapshot(tmp_path: Path):
    files = runner.reviewed_files()
    assert "docs/fund/strategic-owner-economics-d2a-preregistration-2026-08-14.md" in files
    assert "services/api/app/fund_policy/canonical_strategic_static_optimizer_executor_v2.py" in files
    assert "services/api/app/fund_policy/pmo1_science_v1.py" in files
    payload = {"classification": "substantive", "verdict": "pass", "reviewed_files": files}
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    path = tmp_path / "review.json"
    path.write_bytes(raw)
    digest, accepted = runner.require_review(path)
    assert digest == hashlib.sha256(raw).hexdigest()
    assert accepted == files
    payload["reviewed_files"][next(iter(files))] = "0" * 64
    path.write_text(json.dumps(payload))
    with pytest.raises(runner.d2a.StrategicOwnerEconomicsD2AError, match="binding"):
        runner.require_review(path)


def test_runtime_gate_is_exact_and_precedes_attempt(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    assert runner.require_runtime() == {
        "python_implementation": "CPython",
        "python_version": "3.12.13",
        "numpy_version": "2.1.3",
    }
    marker = tmp_path / "attempt.json"
    monkeypatch.setattr(runner, "PUBLIC_ATTEMPT", marker)
    monkeypatch.setattr(runner, "require_runtime", lambda: (_ for _ in ()).throw(runner.d2a.StrategicOwnerEconomicsD2AError("authenticated runtime identity differs")))
    with pytest.raises(runner.d2a.StrategicOwnerEconomicsD2AError, match="runtime identity"):
        runner.run_once()
    assert not marker.exists()


def configure(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    ledger_raw = b"ledger\n"
    hicp_raw = b"{}"
    ledger = tmp_path / "ledger"
    hicp = tmp_path / "hicp.json"
    ledger.write_bytes(ledger_raw)
    hicp.write_bytes(hicp_raw)
    public_attempt = tmp_path / "attempt.json"
    public_result = tmp_path / "result.json"
    output = tmp_path / "private"
    accepted = {"reviewed.py": "a" * 64}
    monkeypatch.setattr(runner, "LEDGER", ledger)
    monkeypatch.setattr(runner, "LEDGER_SHA256", hashlib.sha256(ledger_raw).hexdigest())
    monkeypatch.setattr(runner, "HICP_PANEL", hicp)
    monkeypatch.setattr(runner, "HICP_PANEL_SHA256", hashlib.sha256(hicp_raw).hexdigest())
    monkeypatch.setattr(runner, "PUBLIC_ATTEMPT", public_attempt)
    monkeypatch.setattr(runner, "PUBLIC_RECEIPT", public_result)
    monkeypatch.setattr(runner, "OUTPUT_ROOT", output)
    monkeypatch.setattr(runner, "require_review", lambda: ("b" * 64, accepted))
    monkeypatch.setattr(runner, "require_runtime", lambda: {
        "python_implementation": "CPython", "python_version": "3.12.13", "numpy_version": "2.1.3",
    })
    return public_attempt, public_result, output, accepted


def test_success_publishes_attempt_before_private_reads(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    attempt_path, result_path, _output, accepted = configure(monkeypatch, tmp_path)

    def parse(raw: bytes):
        assert raw == b"ledger\n"
        assert attempt_path.exists()
        return object()

    result = {"status": "research_only_d2a_real_return_completion", "candidate_results": [], "portfolio_authority": "none"}
    monkeypatch.setattr(runner.ledger_api, "parse_canonical_ledger_bytes", parse)
    monkeypatch.setattr(runner.d2a, "build_owner_economics", lambda _ledger, _panel: result)
    receipt = runner.run_once()
    published = json.loads(result_path.read_bytes())
    assert published["reviewed_files"] == accepted
    assert published["independent_review_sha256"] == "b" * 64
    assert published["allocation_deployment_orders_trades_authorized"] is False
    assert receipt["status"] == "research_only_d2a_real_return_completion"


def test_failure_is_public_and_retry_is_closed(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    attempt_path, result_path, _output, accepted = configure(monkeypatch, tmp_path)
    monkeypatch.setattr(runner.ledger_api, "parse_canonical_ledger_bytes", lambda _raw: (_ for _ in ()).throw(ValueError("synthetic failure")))
    with pytest.raises(ValueError, match="synthetic failure"):
        runner.run_once()
    failure = json.loads(result_path.read_bytes())
    assert attempt_path.exists()
    assert failure["status"] == "failed_no_retry"
    assert failure["reviewed_files"] == accepted
    assert failure["allocation_deployment_orders_trades_authorized"] is False
    with pytest.raises(FileExistsError, match="receipt exists"):
        runner.run_once()

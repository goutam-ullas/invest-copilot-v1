from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from scripts import run_strategic_owner_economics_d2b as runner


def test_review_gate_and_runtime_are_exact(tmp_path: Path):
    files = runner.reviewed_files()
    assert "services/api/app/fund_policy/pmo1_science_v1.py" in files
    assert "services/api/app/fund_policy/strategic_owner_economics_d2a.py" in files
    assert "services/api/tests/test_run_strategic_owner_economics_d2b.py" in files
    payload = {"classification": "substantive", "verdict": "pass", "reviewed_files": files}
    raw = json.dumps(payload).encode()
    path = tmp_path / "review.json"
    path.write_bytes(raw)
    assert runner.require_review(path)[0] == hashlib.sha256(raw).hexdigest()
    assert runner.require_runtime()["python_version"] == "3.12.13"


def test_runtime_failure_precedes_attempt(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    marker = tmp_path / "attempt.json"
    monkeypatch.setattr(runner, "PUBLIC_ATTEMPT", marker)
    monkeypatch.setattr(runner, "require_runtime", lambda: (_ for _ in ()).throw(runner.d2b.StrategicOwnerEconomicsD2BError("authenticated runtime identity differs")))
    with pytest.raises(runner.d2b.StrategicOwnerEconomicsD2BError, match="runtime"):
        runner.run_once()
    assert not marker.exists()


def configure(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    files = {}
    for name, raw in (("ledger", b"ledger\n"), ("eonia", b"eonia\n"), ("estr", b"estr\n")):
        path = tmp_path / name
        path.write_bytes(raw)
        files[name] = (path, raw)
    attempt, result, output = tmp_path / "attempt.json", tmp_path / "result.json", tmp_path / "private"
    monkeypatch.setattr(runner, "LEDGER", files["ledger"][0])
    monkeypatch.setattr(runner, "LEDGER_SHA256", hashlib.sha256(files["ledger"][1]).hexdigest())
    monkeypatch.setattr(runner, "EONIA", files["eonia"][0])
    monkeypatch.setattr(runner, "EONIA_SHA256", hashlib.sha256(files["eonia"][1]).hexdigest())
    monkeypatch.setattr(runner, "ESTR", files["estr"][0])
    monkeypatch.setattr(runner, "ESTR_SHA256", hashlib.sha256(files["estr"][1]).hexdigest())
    monkeypatch.setattr(runner, "PUBLIC_ATTEMPT", attempt)
    monkeypatch.setattr(runner, "PUBLIC_RECEIPT", result)
    monkeypatch.setattr(runner, "OUTPUT_ROOT", output)
    monkeypatch.setattr(runner, "require_runtime", lambda: {"python_implementation": "CPython", "python_version": "3.12.13", "numpy_version": "2.1.3"})
    monkeypatch.setattr(runner, "require_review", lambda: ("a" * 64, {"reviewed.py": "b" * 64}))
    return attempt, result, output


def test_success_attempt_precedes_bound_input_reads(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    attempt, result, _output = configure(monkeypatch, tmp_path)
    original_bound = runner.bound

    def observed_bound(path, digest, label):
        assert attempt.exists()
        return original_bound(path, digest, label)

    monkeypatch.setattr(runner, "bound", observed_bound)
    monkeypatch.setattr(runner.ledger_api, "parse_canonical_ledger_bytes", lambda raw: raw)
    built = {"status": "research_only_d2b_cash_hurdle_completion", "candidate_results": [], "portfolio_authority": "none"}
    monkeypatch.setattr(runner.d2b, "build_owner_economics", lambda ledger, eonia, estr: built)
    receipt = runner.run_once()
    assert receipt["status"] == built["status"]
    assert json.loads(result.read_bytes())["allocation_deployment_orders_trades_authorized"] is False


def test_failure_is_public_and_retry_is_closed(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    attempt, result, _output = configure(monkeypatch, tmp_path)
    monkeypatch.setattr(runner.ledger_api, "parse_canonical_ledger_bytes", lambda raw: (_ for _ in ()).throw(ValueError("synthetic failure")))
    with pytest.raises(ValueError, match="synthetic failure"):
        runner.run_once()
    assert attempt.exists()
    assert json.loads(result.read_bytes())["status"] == "failed_no_retry"
    with pytest.raises(FileExistsError, match="receipt exists"):
        runner.run_once()


def test_bound_reads_and_hashes_the_same_bytes(tmp_path: Path):
    path = tmp_path / "input"
    path.write_bytes(b"first")
    assert runner.bound(path, hashlib.sha256(b"first").hexdigest(), "input") == b"first"
    path.write_bytes(b"second")
    with pytest.raises(runner.d2b.StrategicOwnerEconomicsD2BError, match="binding"):
        runner.bound(path, hashlib.sha256(b"first").hexdigest(), "input")

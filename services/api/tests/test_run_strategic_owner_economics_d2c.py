from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from scripts import run_strategic_owner_economics_d2c as runner


def test_review_gate_binds_complete_snapshot(tmp_path: Path):
    files = runner.reviewed_files()
    assert "services/api/tests/test_run_strategic_owner_economics_d2c.py" in files
    assert "services/api/app/fund_policy/strategic_owner_economics_d2b.py" in files
    payload = {"classification": "substantive", "verdict": "pass", "reviewed_files": files}
    raw = json.dumps(payload).encode()
    path = tmp_path / "review.json"
    path.write_bytes(raw)
    assert runner.require_review(path)[0] == hashlib.sha256(raw).hexdigest()


def test_runtime_failure_precedes_attempt(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    marker = tmp_path / "attempt"
    monkeypatch.setattr(runner, "PUBLIC_ATTEMPT", marker)
    monkeypatch.setattr(runner, "require_runtime", lambda: (_ for _ in ()).throw(runner.d2c.StrategicOwnerEconomicsD2CError("authenticated runtime identity differs")))
    with pytest.raises(runner.d2c.StrategicOwnerEconomicsD2CError, match="runtime"):
        runner.run_once()
    assert not marker.exists()


def test_bound_hashes_same_bytes(tmp_path: Path):
    path = tmp_path / "input"
    path.write_bytes(b"value")
    assert runner.bound(path, hashlib.sha256(b"value").hexdigest(), "input") == b"value"
    with pytest.raises(runner.d2c.StrategicOwnerEconomicsD2CError, match="binding"):
        runner.bound(path, "0" * 64, "input")


def configure(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    bindings = (
        ("LEDGER", "LEDGER_SHA256", b"ledger"), ("EONIA", "EONIA_SHA256", b"eonia"),
        ("ESTR", "ESTR_SHA256", b"estr"), ("TAX", "TAX_SHA256", b"{}"),
        ("DEPLOYABLE", "DEPLOYABLE_SHA256", b"{}"), ("SIGNED", "SIGNED_SHA256", b"{}"),
        ("ACCEPTANCE", "ACCEPTANCE_SHA256", b"{}"),
        ("D2B_RESULT", "D2B_RESULT_SHA256", b'{"status":"research_only_d2b_cash_hurdle_completion"}'),
    )
    for path_name, hash_name, raw in bindings:
        path = tmp_path / path_name.lower()
        path.write_bytes(raw)
        monkeypatch.setattr(runner, path_name, path)
        monkeypatch.setattr(runner, hash_name, hashlib.sha256(raw).hexdigest())
    attempt, result, output = tmp_path / "attempt.json", tmp_path / "result.json", tmp_path / "private"
    monkeypatch.setattr(runner, "PUBLIC_ATTEMPT", attempt)
    monkeypatch.setattr(runner, "PUBLIC_RECEIPT", result)
    monkeypatch.setattr(runner, "OUTPUT_ROOT", output)
    monkeypatch.setattr(runner, "require_runtime", lambda: {"python_implementation": "CPython", "python_version": "3.12.13", "numpy_version": "2.1.3"})
    monkeypatch.setattr(runner, "require_review", lambda: ("a" * 64, {"reviewed.py": "b" * 64}))
    return attempt, result


def test_success_attempt_precedes_evidence_reads_and_wiring_is_fixed(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    attempt, result = configure(monkeypatch, tmp_path)
    original = runner.bound
    def observed(path, digest, label):
        assert attempt.exists()
        return original(path, digest, label)
    monkeypatch.setattr(runner, "bound", observed)
    monkeypatch.setattr(runner.ledger_api, "parse_canonical_ledger_bytes", lambda raw: raw)
    built = {"status": "research_only_d2c_provisional_tax_reserve_sensitivity", "candidate_results": [], "portfolio_authority": "none"}
    def build(ledger, eonia, estr, tax, deployable, signed, acceptance):
        assert (ledger, eonia, estr, tax, deployable, signed, acceptance) == (b"ledger", b"eonia", b"estr", {}, {}, {}, {})
        return built
    monkeypatch.setattr(runner.d2c, "build_owner_economics", build)
    receipt = runner.run_once()
    assert receipt["status"] == built["status"]
    published = json.loads(result.read_bytes())
    assert published["d2b_result_sha256"] == runner.D2B_RESULT_SHA256
    assert published["allocation_deployment_orders_trades_authorized"] is False


def test_failure_is_public_and_retry_closed(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    attempt, result = configure(monkeypatch, tmp_path)
    monkeypatch.setattr(runner.ledger_api, "parse_canonical_ledger_bytes", lambda raw: (_ for _ in ()).throw(ValueError("synthetic failure")))
    with pytest.raises(ValueError, match="synthetic failure"):
        runner.run_once()
    assert attempt.exists() and json.loads(result.read_bytes())["status"] == "failed_no_retry"
    with pytest.raises(FileExistsError, match="receipt exists"):
        runner.run_once()

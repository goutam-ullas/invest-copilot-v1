from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from scripts import run_strategic_owner_options_v1 as runner


def test_review_gate_is_exact_and_includes_transitive_executors(tmp_path: Path):
    payload = {"classification": "substantive", "verdict": "pass", "reviewed_files": runner.reviewed_files()}
    path = tmp_path / "review.json"
    raw = json.dumps(payload, separators=(",", ":")).encode()
    path.write_bytes(raw)
    accepted_review, review_sha256, accepted_files = runner.require_review(path)
    assert accepted_review == payload
    assert review_sha256 == hashlib.sha256(raw).hexdigest()
    assert accepted_files == payload["reviewed_files"]
    assert "services/api/app/fund_policy/canonical_strategic_static_optimizer_executor_v1.py" in accepted_files
    payload["reviewed_files"]["services/api/app/fund_policy/canonical_strategic_runtime_v5.py"] = "0" * 64
    path.write_text(json.dumps(payload))
    with pytest.raises(runner.options.StrategicOwnerOptionsError, match="binding"):
        runner.require_review(path)


def test_missing_review_fails_closed(tmp_path: Path):
    with pytest.raises(runner.options.StrategicOwnerOptionsError, match="unavailable"):
        runner.require_review(tmp_path / "missing.json")


def configure_synthetic_run(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> tuple[Path, Path, Path, dict[str, str]]:
    public_attempt = tmp_path / "public-attempt.json"
    public_receipt = tmp_path / "public-result.json"
    output_root = tmp_path / "private-output"
    ledger = tmp_path / "ledger.jsonl"
    ledger_raw = b"synthetic-ledger\n"
    ledger.write_bytes(ledger_raw)
    accepted_files = {"reviewed.py": "a" * 64}
    monkeypatch.setattr(runner, "PUBLIC_ATTEMPT", public_attempt)
    monkeypatch.setattr(runner, "PUBLIC_RECEIPT", public_receipt)
    monkeypatch.setattr(runner, "OUTPUT_ROOT", output_root)
    monkeypatch.setattr(runner, "LEDGER", ledger)
    monkeypatch.setattr(runner, "LEDGER_SHA256", hashlib.sha256(ledger_raw).hexdigest())
    monkeypatch.setattr(runner, "require_review", lambda: ({"verdict": "pass"}, "b" * 64, accepted_files))
    return public_attempt, public_receipt, output_root, accepted_files


def test_success_publishes_attempt_first_and_preserves_accepted_lineage(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    public_attempt, public_receipt, output_root, accepted_files = configure_synthetic_run(monkeypatch, tmp_path)

    def parse_after_attempt(_raw: bytes):
        assert public_attempt.exists()
        assert json.loads(public_attempt.read_bytes())["status"] == "started"
        return object()

    result = {
        "candidate_summaries": [
            {"candidate_id": "a", "mandate_bucket": "within_current_mandate"},
            {"candidate_id": "b", "mandate_bucket": "mandate_amendment_required"},
        ],
        "portfolio_authority": "none",
    }
    monkeypatch.setattr(runner.ledger_api, "parse_canonical_ledger_bytes", parse_after_attempt)
    monkeypatch.setattr(runner, "extract", lambda _ledger: result)

    receipt = runner.run_once()

    attempt = json.loads(public_attempt.read_bytes())
    published = json.loads(public_receipt.read_bytes())
    assert attempt["reviewed_files"] == accepted_files
    assert published["reviewed_files"] == accepted_files
    assert published["independent_review_sha256"] == "b" * 64
    assert receipt["candidate_summaries"] == result["candidate_summaries"]
    assert all("mandate_bucket" in row for row in published["candidate_summaries"])


def test_failure_preserves_accepted_lineage_without_retry(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    public_attempt, public_receipt, output_root, accepted_files = configure_synthetic_run(monkeypatch, tmp_path)
    monkeypatch.setattr(
        runner.ledger_api,
        "parse_canonical_ledger_bytes",
        lambda _raw: (_ for _ in ()).throw(ValueError("synthetic failure")),
    )
    write_new = runner.helpers.write_new

    def fail_private_failure_write(path: Path, payload: dict[str, object]):
        if path == output_root / "failure.json":
            assert public_receipt.exists()
            raise OSError("synthetic private write failure")
        return write_new(path, payload)

    monkeypatch.setattr(runner.helpers, "write_new", fail_private_failure_write)

    with pytest.raises(ValueError, match="synthetic failure"):
        runner.run_once()

    assert public_attempt.exists()
    failure = json.loads(public_receipt.read_bytes())
    assert failure["status"] == "failed_no_retry"
    assert failure["reviewed_files"] == accepted_files
    assert failure["independent_review_sha256"] == "b" * 64

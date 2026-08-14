from __future__ import annotations

import pytest

from app.fund_policy import private_execution_gate_v2 as gate


def test_future_gate_is_closed_before_claim_creation(monkeypatch, tmp_path):
    monkeypatch.setattr(gate, "GATE_PATH", tmp_path / "missing-gate.json")
    monkeypatch.setattr(gate, "REVIEW_PATH", tmp_path / "missing-review.json")
    monkeypatch.setattr(gate, "ACCEPTANCE_PATH", tmp_path / "missing-acceptance.json")
    monkeypatch.setattr(gate, "CLAIM_PATH", tmp_path / "claim.json")

    with pytest.raises(gate.PrivateExecutionGateV2Error, match="required gate document is absent"):
        gate.claim_or_recover_execution()
    assert not gate.CLAIM_PATH.exists()


def test_exact_executable_key_set_is_fixed():
    assert gate.EXPECTED_EXECUTABLE_KEYS == {
        "gate_validator", "reader_parser", "candidate_kernel", "executor",
        "private_result_schema", "public_receipt_schema",
    }
    assert gate.__all__ == ["claim_or_recover_execution", "validate_accepted_private_access_gate"]


def test_binding_rejects_absolute_and_parent_traversal_paths():
    for path in ("/tmp/file.json", "docs/fund/../../outside.json"):
        with pytest.raises(gate.PrivateExecutionGateV2Error, match="canonical relative"):
            gate._verify_binding({"path": path, "sha256": "0" * 64})


def test_claim_is_single_create_then_recovery_only(monkeypatch, tmp_path):
    claim = tmp_path / "claim.json"
    monkeypatch.setattr(gate, "CLAIM_PATH", claim)
    monkeypatch.setattr(gate, "COMMIT_PATH", tmp_path / "missing-commit.json")
    validated = {
        "gate_sha256": "a" * 64,
        "review_sha256": "b" * 64,
        "acceptance_sha256": "c" * 64,
        "executable_files": {},
    }
    monkeypatch.setattr(gate, "validate_accepted_private_access_gate", lambda: validated)
    assert gate.claim_or_recover_execution()["recovery_only"] is False
    assert gate.claim_or_recover_execution()["recovery_only"] is True

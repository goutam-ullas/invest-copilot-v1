from __future__ import annotations

import pytest

from app.fund_policy import private_execution_authority_v1 as authority


def test_mint_fails_before_claim_when_future_gate_is_absent(monkeypatch, tmp_path):
    claim = tmp_path / "claim.lock"
    monkeypatch.setattr(authority, "GATE_REVIEW_PATH", tmp_path / "missing-review.json")
    monkeypatch.setattr(authority, "OWNER_ACCEPTANCE_PATH", tmp_path / "missing-acceptance.json")
    monkeypatch.setattr(authority, "EXECUTION_CLAIM_PATH", claim)

    with pytest.raises(authority.PrivateExecutionAuthorityError, match="gate is absent"):
        authority.mint_private_execution_authority()

    assert not claim.exists()


def test_forged_capability_is_rejected_without_gate_document_access():
    forged = authority.PrivateExecutionAuthority("0" * 64, "1" * 64, "2" * 64, object())
    with pytest.raises(authority.PrivateExecutionAuthorityError, match="capability differs"):
        authority.validate_private_execution_authority(forged)


def test_valid_gate_can_be_claimed_exactly_once(monkeypatch, tmp_path):
    claim = tmp_path / "claim.lock"
    monkeypatch.setattr(authority, "EXECUTION_CLAIM_PATH", claim)
    monkeypatch.setattr(authority, "_validate_gate_documents", lambda: ("a" * 64, "b" * 64))

    minted = authority.mint_private_execution_authority()
    authority.validate_private_execution_authority(minted)
    assert claim.is_file()
    with pytest.raises(authority.PrivateExecutionAuthorityError, match="already been claimed"):
        authority.mint_private_execution_authority()


def test_execution_claim_path_is_public_and_fixed():
    assert authority.EXECUTION_CLAIM_PATH == authority.REPO_ROOT / "docs/fund/stage4-private-access-execution-claim-v1.lock"
    assert authority.EXPECTED_INPUT_SHA256 == "55b23421e81940bf6966fcc59cb9df0c36f6617c3a0e296f5d929372587fec0f"

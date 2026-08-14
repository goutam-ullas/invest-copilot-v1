from __future__ import annotations

import base64
import hashlib
import json
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from app.fund_policy import private_execution_permit_v4 as permit


def _raw(payload: dict) -> bytes:
    return (json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True) + "\n").encode("ascii")


def _binding(root: Path, relative: str, raw: bytes) -> dict:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(raw)
    return {"path": relative, "sha256": hashlib.sha256(raw).hexdigest()}


def _signed(payload: dict, key: Ed25519PrivateKey) -> dict:
    return {**payload, "signature": base64.b64encode(key.sign(permit._canonical_unsigned(payload))).decode("ascii")}


def _fixture(monkeypatch, tmp_path: Path, nonce: bytes = b"n" * 32, executable_overrides: dict[str, bytes] | None = None, owner_key: Ed25519PrivateKey | None = None, reviewer_key: Ed25519PrivateKey | None = None):
    owner_key = owner_key or Ed25519PrivateKey.generate()
    reviewer_key = reviewer_key or Ed25519PrivateKey.generate()
    trust = {
        "owner_profile_id": "pilot_project_owner_personal_fund",
        "owner": {"identity": "contact@example.com", "key_id": "owner-key", "ed25519_public_key_b64": base64.b64encode(owner_key.public_key().public_bytes_raw()).decode("ascii")},
        "reviewer": {"identity": "reviewer", "key_id": "reviewer-key", "ed25519_public_key_b64": base64.b64encode(reviewer_key.public_key().public_bytes_raw()).decode("ascii")},
    }
    trust_binding = _binding(tmp_path, "services/api/config/fund_execution/pilot_project_owner_macro_signing_trust.json", _raw(trust))
    files = {}
    for key, relative in permit.EXPECTED_EXECUTABLE_PATHS.items():
        content = (executable_overrides or {}).get(key, f"{key}\n".encode("ascii"))
        files[key] = _binding(tmp_path, relative, content)
    construction = _binding(tmp_path, "docs/fund/construction-v3.json", _raw({"artifact": "construction"}))
    construction_review_payload = {"artifact": "construction_review", "verdict": {"executor_construction_accepted": True}}
    construction_review = _binding(tmp_path, "docs/fund/construction-v3-review.json", _raw(construction_review_payload))
    gate_payload = {
        "artifact": "stage4_private_access_gate_v4",
        "signing_trust_SHA256": trust_binding["sha256"],
        "executable_files": files,
        "accepted_executor_construction": construction,
        "accepted_executor_construction_review": construction_review,
    }
    gate_binding = _binding(tmp_path, "docs/fund/stage4-private-access-gate-v4-2026-08-08.json", _raw(gate_payload))
    review_payload = {
        "artifact": "stage4_private_access_gate_v4_independent_review",
        "reviewer": {"identity": "reviewer", "key_id": "reviewer-key"},
        "severity_counts": {"P0": 0, "P1": 0, "P2": 0, "P3": 0},
        "verdict": {"one_exact_private_execution_may_proceed": True, "result_use_may_proceed": False, "selection_or_Pareto_may_proceed": False, "allocation_capital_orders_or_trades_may_proceed": False},
        "reviewed_gate": gate_binding,
        "accepted_executor_construction": construction,
        "accepted_executor_construction_review": construction_review,
    }
    review_binding = _binding(tmp_path, "docs/fund/stage4-private-access-gate-v4-independent-review-2026-08-08.json", _raw(_signed(review_payload, reviewer_key)))
    acceptance_payload = {
        "artifact": "stage4_private_access_owner_acceptance_v4",
        "decision": "accepted_one_exact_private_execution",
        "signer": {"identity": "contact@example.com", "key_id": "owner-key"},
        "accepted_gate": gate_binding,
        "accepted_review": review_binding,
        "execution_nonce_SHA256": hashlib.sha256(nonce).hexdigest(),
        "exact_private_input_SHA256": permit.EXPECTED_INPUT_SHA256,
        "executable_files": files,
        "accepted_scope": {
            "one_exact_private_read_and_ten_candidate_nominal_execution": True,
            "quarantined_private_result_and_hash_only_public_receipt": True,
            "post_execution_independent_review_required": True,
            "result_use_before_post_review": False,
            "candidate_selection_or_Pareto": False,
            "allocation_capital_orders_or_trades": False,
        },
    }
    _binding(tmp_path, "docs/fund/stage4-private-access-owner-acceptance-v4-2026-08-08.json", _raw(_signed(acceptance_payload, owner_key)))
    monkeypatch.setattr(permit, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(permit, "EXPECTED_TRUST_SHA256", trust_binding["sha256"])
    monkeypatch.setattr(permit, "TRUST_PATH", tmp_path / "services/api/config/fund_execution/pilot_project_owner_macro_signing_trust.json")
    monkeypatch.setattr(permit, "GATE_PATH", tmp_path / "docs/fund/stage4-private-access-gate-v4-2026-08-08.json")
    monkeypatch.setattr(permit, "REVIEW_PATH", tmp_path / "docs/fund/stage4-private-access-gate-v4-independent-review-2026-08-08.json")
    monkeypatch.setattr(permit, "ACCEPTANCE_PATH", tmp_path / "docs/fund/stage4-private-access-owner-acceptance-v4-2026-08-08.json")
    return files


def test_valid_signed_nonce_bound_permit(monkeypatch, tmp_path):
    files = _fixture(monkeypatch, tmp_path)
    result = permit.validate_signed_execution_permit(b"n" * 32)
    assert result["executable_files"] == files
    assert result["execution_nonce_sha256"] == hashlib.sha256(b"n" * 32).hexdigest()


def test_wrong_nonce_and_modified_executable_are_rejected(monkeypatch, tmp_path):
    files = _fixture(monkeypatch, tmp_path)
    with pytest.raises(permit.PrivateExecutionPermitV3Error, match="nonce differs"):
        permit.validate_signed_execution_permit(b"x" * 32)
    (tmp_path / files["runtime_package"]["path"]).write_bytes(b"changed\n")
    with pytest.raises(permit.PrivateExecutionPermitV3Error, match="digest differs"):
        permit.validate_signed_execution_permit(b"n" * 32)


def test_substituted_executable_path_is_rejected(monkeypatch, tmp_path):
    _fixture(monkeypatch, tmp_path)
    gate_path = permit.GATE_PATH
    gate = json.loads(gate_path.read_text())
    gate["executable_files"]["launcher"]["path"] = "services/api/app/fund_policy/alternate.py"
    gate_path.write_bytes(_raw(gate))
    with pytest.raises(permit.PrivateExecutionPermitV3Error):
        permit.validate_signed_execution_permit(b"n" * 32)

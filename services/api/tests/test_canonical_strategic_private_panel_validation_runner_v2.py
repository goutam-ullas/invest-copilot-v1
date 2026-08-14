from __future__ import annotations

import json

import pytest

from scripts import validate_canonical_strategic_private_panel_v1 as runner
from scripts import validate_canonical_strategic_private_panel_v2 as successor


@pytest.fixture(autouse=True)
def _configure_successor():
    with successor.configured():
        yield


def test_successor_uses_distinct_fixed_namespace_and_exact_governance() -> None:
    assert runner.RUN_STATE.name == "canonical-strategic-private-panel-validation-v2.run-state.json"
    assert runner.PUBLIC_RECEIPT.name == "canonical-strategic-private-panel-validation-v2-public-receipt-2026-08-11.json"
    assert runner.RUN_STATE_ARTIFACT == "canonical_strategic_private_panel_validation_v2_run_state"
    assert runner.PUBLIC_RECEIPT_ARTIFACT == "canonical_strategic_private_panel_validation_v2_public_receipt"
    assert runner.CONTRACT_SHA256 == "2fd7c38cf91485aa5f2fb631471c98ba81fa5af563008b6ede2aec4a0d03aafe"
    assert runner.CONTRACT_REVIEW_SHA256 == "5f4093f5ab9ddfeb2ba15fac4cc0dbbca7576830049c8e103790a0c9af613854"
    assert {(path.name, digest) for path, digest in runner.GOVERNANCE} == {
        ("canonical-strategic-private-panel-adapter-contract-v3-scientific-decimal-remediation-2026-08-11.json", "7662cbe95b97360a390c4ac244f12fd29345d9ca7e197de9d3e65447870c9401"),
        ("canonical-strategic-private-panel-adapter-contract-v3-independent-review-2026-08-11.json", "9c86d5b18909179066aac2c8ba694d2fd814a34ca6dca50ce5b1ae8aeeaf90d0"),
        ("canonical-strategic-private-panel-adapter-v3-implementation-independent-review-2026-08-11.json", "d5b68ff623ae41fa59268079a51f5e8ecca988cda20e1f210719630c7a2ace10"),
        ("canonical-strategic-private-panel-validation-runner-contract-v2-remediation-2026-08-11.json", "ac13cc675413d784543d2f4534055a44b305a81b66a7cb5e7ed18c3452ccb375"),
        ("canonical-strategic-private-panel-validation-runner-contract-v2-independent-review-2026-08-11.json", "d7ac123bd7c77adc8adf47ea45f6564765d38baf97b9c4d36ec02ac301ea062f"),
        ("canonical-strategic-private-panel-validation-v1-public-receipt-2026-08-11.json", "cd40664125fbe20fb491b367a14c13542c692d44a1ec9e1d0636bded174207d9"),
    }
    assert all("validation-v1.run-state" not in str(path) for path in (runner.RUN_STATE, runner.PUBLIC_RECEIPT))


def test_successor_receipt_and_state_identity_are_v2(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(runner, "RUN_STATE", tmp_path / "v2-state.json")
    monkeypatch.setattr(runner, "PUBLIC_RECEIPT", tmp_path / "v2-receipt.json")
    started = {
        "artifact": runner.RUN_STATE_ARTIFACT,
        "implementation_review_sha256": "a" * 64,
        "implementation_sha256": "b" * 64,
        "run_identity": "c" * 64,
        "schema_version": "1.0",
        "state": "started",
    }
    assert runner.validate_state(runner.canonical_bytes(started)) == started
    public = runner.receipt(
        status="completed", run_identity="c" * 64,
        implementation_sha="b" * 64, review_sha="a" * 64,
    )
    assert public["artifact"] == runner.PUBLIC_RECEIPT_ARTIFACT
    pending = runner.pending_state(started, public)
    runner.publish_no_replace(runner.RUN_STATE, runner.canonical_bytes(pending))
    assert runner.recovery() == 0
    assert json.loads(runner.RUN_STATE.read_bytes())["state"] == "public_complete"


def test_successor_rejects_v1_state_identity() -> None:
    stale = {
        "artifact": "canonical_strategic_private_panel_validation_v1_run_state",
        "implementation_review_sha256": "a" * 64,
        "implementation_sha256": "b" * 64,
        "run_identity": "c" * 64,
        "schema_version": "1.0",
        "state": "started",
    }
    with pytest.raises(runner.CanonicalPanelValidationRunnerError, match="identity"):
        runner.validate_state(runner.canonical_bytes(stale))


def test_successor_implementation_review_schema_is_exact(monkeypatch, tmp_path) -> None:
    files = {"a": "1" * 64}
    review = {
        "artifact": runner.IMPLEMENTATION_REVIEW_ARTIFACT,
        "schema_version": "1.0",
        "contract_sha256": runner.CONTRACT_SHA256,
        "contract_review_sha256": runner.CONTRACT_REVIEW_SHA256,
        "reviewed_files": files,
        "severity_counts": {"P0": 0, "P1": 0, "P2": 0, "P3": 0},
        "findings": [],
        "verdict": "pass",
    }
    path = tmp_path / "review.json"
    path.write_bytes(runner.canonical_bytes(review))
    monkeypatch.setattr(runner, "IMPLEMENTATION_REVIEW", path)
    assert runner.require_implementation_review(files) == runner.sha256(path.read_bytes())


def test_successor_exact_implementation_set_matches_contract() -> None:
    assert {str(path.relative_to(successor.ROOT)) for path in runner.IMPLEMENTATION_PATHS} == {
        "services/api/app/fund_policy/canonical_strategic_private_adapter_v1.py",
        "services/api/app/fund_policy/canonical_strategic_runtime_v5.py",
        "services/api/scripts/validate_canonical_strategic_private_panel_v1.py",
        "services/api/scripts/validate_canonical_strategic_private_panel_v2.py",
        "services/api/tests/test_canonical_strategic_private_panel_validation_runner_v1.py",
        "services/api/tests/test_canonical_strategic_private_panel_validation_runner_v2.py",
    }


def test_any_bound_predecessor_mismatch_blocks_before_private_read(monkeypatch, tmp_path) -> None:
    bad = tmp_path / "altered-predecessor.json"
    bad.write_bytes(b"{}\n")
    monkeypatch.setattr(runner, "GOVERNANCE", ((bad, "0" * 64), *runner.GOVERNANCE[1:]))
    private_reads = []
    monkeypatch.setattr(runner, "read_fixed", lambda *_args, **_kwargs: private_reads.append(True))
    with pytest.raises(runner.CanonicalPanelValidationRunnerError, match="governance hash"):
        runner.fresh()
    assert private_reads == []


def test_successor_configuration_restores_all_process_globals(monkeypatch) -> None:
    sentinels = {name: object() for name in successor._SETTING_NAMES}
    for name, value in sentinels.items():
        monkeypatch.setattr(runner, name, value)
    with successor.configured():
        assert runner.RUN_STATE.name == "canonical-strategic-private-panel-validation-v2.run-state.json"
        assert runner.CONTRACT_SHA256 == "2fd7c38cf91485aa5f2fb631471c98ba81fa5af563008b6ede2aec4a0d03aafe"
    assert {name: getattr(runner, name) for name in successor._SETTING_NAMES} == sentinels

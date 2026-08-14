from __future__ import annotations

import hashlib
import json
import os

import pytest

from scripts import validate_canonical_strategic_private_panel_v1 as runner


def test_fixed_reader_requires_regular_0600_exact_size_hash_and_no_symlink(tmp_path) -> None:
    path = tmp_path / "input"
    raw = b"fixed bytes"
    path.write_bytes(raw)
    os.chmod(path, 0o600)
    assert runner.read_fixed(path, expected_size=len(raw), expected_sha256=hashlib.sha256(raw).hexdigest()) == raw
    os.chmod(path, 0o644)
    with pytest.raises(runner.CanonicalPanelValidationRunnerError, match="metadata"):
        runner.read_fixed(path, expected_size=len(raw), expected_sha256=hashlib.sha256(raw).hexdigest())
    os.chmod(path, 0o600)
    link = tmp_path / "link"
    link.symlink_to(path)
    with pytest.raises(OSError):
        runner.read_fixed(link, expected_size=len(raw), expected_sha256=hashlib.sha256(raw).hexdigest())


def test_implementation_review_is_exact_and_canonical(monkeypatch, tmp_path) -> None:
    files = {"a": "1" * 64}
    review = {
        "artifact": "canonical_strategic_private_panel_validation_runner_v1_implementation_independent_review",
        "schema_version": "1.0", "contract_sha256": "2" * 64,
        "contract_review_sha256": "3" * 64, "reviewed_files": files,
        "severity_counts": {"P0": 0, "P1": 0, "P2": 0, "P3": 0}, "findings": [], "verdict": "pass",
    }
    path = tmp_path / "review.json"
    path.write_bytes(runner.canonical_bytes(review))
    monkeypatch.setattr(runner, "IMPLEMENTATION_REVIEW", path)
    monkeypatch.setattr(runner, "CONTRACT_SHA256", "2" * 64)
    monkeypatch.setattr(runner, "CONTRACT_REVIEW_SHA256", "3" * 64)
    assert runner.require_implementation_review(files) == runner.sha256(path.read_bytes())
    review["verdict"] = "fail"
    path.write_bytes(runner.canonical_bytes(review))
    with pytest.raises(runner.CanonicalPanelValidationRunnerError, match="activation"):
        runner.require_implementation_review(files)


def test_value_free_receipt_schema_has_no_return_surface() -> None:
    source = open(runner.__file__, encoding="utf-8").read()
    forbidden = ('"returns":', '"values":', '"weights":', '"metrics":')
    assert not any(token in source for token in forbidden)


def _redirect_outputs(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(runner, "RUN_STATE", tmp_path / "state.json")
    monkeypatch.setattr(runner, "PUBLIC_RECEIPT", tmp_path / "receipt.json")


def test_started_recovery_publishes_exact_value_free_failure_without_private_read(monkeypatch, tmp_path) -> None:
    _redirect_outputs(monkeypatch, tmp_path)
    started = {
        "artifact": "canonical_strategic_private_panel_validation_v1_run_state",
        "implementation_review_sha256": "a" * 64, "implementation_sha256": "b" * 64,
        "run_identity": "c" * 64, "schema_version": "1.0", "state": "started",
    }
    runner.publish_no_replace(runner.RUN_STATE, runner.canonical_bytes(started))
    assert runner.recovery() == 0
    state = json.loads(runner.RUN_STATE.read_bytes())
    receipt = json.loads(runner.PUBLIC_RECEIPT.read_bytes())
    assert state["state"] == "public_failed"
    assert receipt == runner.receipt(
        status="failed", run_identity="c" * 64, implementation_sha="b" * 64, review_sha="a" * 64,
    )
    assert state["public_receipt_sha256"] == runner.sha256(runner.PUBLIC_RECEIPT.read_bytes())


def test_pending_recovery_publishes_embedded_receipt_and_terminal_cross_hash(monkeypatch, tmp_path) -> None:
    _redirect_outputs(monkeypatch, tmp_path)
    started = {
        "artifact": "canonical_strategic_private_panel_validation_v1_run_state",
        "implementation_review_sha256": "a" * 64, "implementation_sha256": "b" * 64,
        "run_identity": "c" * 64, "schema_version": "1.0", "state": "started",
    }
    expected = runner.receipt(
        status="completed", run_identity="c" * 64, implementation_sha="b" * 64, review_sha="a" * 64,
    )
    pending = runner.pending_state(started, expected)
    runner.publish_no_replace(runner.RUN_STATE, runner.canonical_bytes(pending))
    assert runner.recovery() == 0
    assert json.loads(runner.PUBLIC_RECEIPT.read_bytes()) == expected
    state = json.loads(runner.RUN_STATE.read_bytes())
    assert state["state"] == "public_complete" and "expected_receipt" not in state


def test_receipt_schema_is_exact_for_both_outcomes() -> None:
    expected_keys = {
        "artifact", "authority", "dataset_identity", "implementation_review_sha256",
        "implementation_sha256", "input_hashes", "month_count", "run_identity",
        "schema_version", "shape", "sleeve_count", "status", "variant_count",
    }
    completed = runner.receipt(status="completed", run_identity="r", implementation_sha="i", review_sha="v")
    failed = runner.receipt(status="failed", run_identity="r", implementation_sha="i", review_sha="v")
    assert set(completed) == set(failed) == expected_keys
    assert completed["shape"] == [135, 227, 6] and failed["shape"] is None


def test_recovery_finishes_interrupted_state_cas_and_prelink_receipt_in_one_call(monkeypatch, tmp_path) -> None:
    _redirect_outputs(monkeypatch, tmp_path)
    started = {
        "artifact": "canonical_strategic_private_panel_validation_v1_run_state",
        "implementation_review_sha256": "a" * 64, "implementation_sha256": "b" * 64,
        "run_identity": "c" * 64, "schema_version": "1.0", "state": "started",
    }
    expected = runner.receipt(status="completed", run_identity="c" * 64, implementation_sha="b" * 64, review_sha="a" * 64)
    pending = runner.pending_state(started, expected)
    runner.publish_no_replace(runner.RUN_STATE, runner.canonical_bytes(started))
    runner.write_exclusive(runner.RUN_STATE.with_name(runner.RUN_STATE.name + ".next"), runner.canonical_bytes(pending))
    runner.write_exclusive(runner.PUBLIC_RECEIPT.with_name(runner.PUBLIC_RECEIPT.name + ".pending"), runner.canonical_bytes(expected))
    assert runner.recovery() == 0
    assert json.loads(runner.RUN_STATE.read_bytes())["state"] == "public_complete"
    assert json.loads(runner.PUBLIC_RECEIPT.read_bytes()) == expected


def test_recovery_rejects_state_receipt_schema_and_publication_conflicts(monkeypatch, tmp_path) -> None:
    _redirect_outputs(monkeypatch, tmp_path)
    started = {
        "artifact": "canonical_strategic_private_panel_validation_v1_run_state",
        "implementation_review_sha256": "a" * 64, "implementation_sha256": "b" * 64,
        "run_identity": "c" * 64, "schema_version": "1.0", "state": "started",
    }
    expected = runner.receipt(status="completed", run_identity="c" * 64, implementation_sha="b" * 64, review_sha="a" * 64)
    pending = runner.pending_state(started, expected)
    pending["expected_receipt"]["extra"] = "forbidden"
    pending["expected_receipt_sha256"] = runner.sha256(runner.canonical_bytes(pending["expected_receipt"]))
    runner.publish_no_replace(runner.RUN_STATE, runner.canonical_bytes(pending))
    with pytest.raises(runner.CanonicalPanelValidationRunnerError, match="receipt schema"):
        runner.recovery()

    conflict = tmp_path / "conflict"
    runner.write_exclusive(conflict, b"existing")
    with pytest.raises(runner.CanonicalPanelValidationRunnerError, match="publication differs"):
        runner.publish_no_replace(conflict, b"expected")


def test_fresh_reads_lineage_first_and_publishes_fixed_failure_on_caught_error(monkeypatch, tmp_path) -> None:
    _redirect_outputs(monkeypatch, tmp_path)
    monkeypatch.setattr(runner, "verify_governance", lambda: None)
    monkeypatch.setattr(runner, "implementation_files", lambda: {"synthetic": "d" * 64})
    monkeypatch.setattr(runner, "require_implementation_review", lambda _files: "a" * 64)
    calls = []

    def fake_read(path, **_kwargs):
        calls.append(path)
        if path == runner.PANEL_PATH:
            raise runner.CanonicalPanelValidationRunnerError("synthetic panel failure")
        return b"synthetic lineage"

    monkeypatch.setattr(runner, "read_fixed", fake_read)
    with pytest.raises(runner.CanonicalPanelValidationRunnerError, match="synthetic panel failure"):
        runner.fresh()
    assert calls == [runner.LINEAGE_PATH, runner.PANEL_PATH]
    assert json.loads(runner.RUN_STATE.read_bytes())["state"] == "public_failed"
    failure = json.loads(runner.PUBLIC_RECEIPT.read_bytes())
    assert failure["status"] == "failed" and set(failure) == set(runner.receipt(status="failed", run_identity=failure["run_identity"], implementation_sha=failure["implementation_sha256"], review_sha=failure["implementation_review_sha256"]))


def test_truncated_state_next_degrades_to_failed_terminal_in_one_recovery(monkeypatch, tmp_path) -> None:
    _redirect_outputs(monkeypatch, tmp_path)
    started = {
        "artifact": "canonical_strategic_private_panel_validation_v1_run_state",
        "implementation_review_sha256": "a" * 64, "implementation_sha256": "b" * 64,
        "run_identity": "c" * 64, "schema_version": "1.0", "state": "started",
    }
    runner.publish_no_replace(runner.RUN_STATE, runner.canonical_bytes(started))
    runner.write_exclusive(runner.RUN_STATE.with_name(runner.RUN_STATE.name + ".next"), b'{"truncated"')
    assert runner.recovery() == 0
    assert json.loads(runner.RUN_STATE.read_bytes())["state"] == "public_failed"
    assert json.loads(runner.PUBLIC_RECEIPT.read_bytes())["status"] == "failed"


def test_truncated_receipt_pending_is_rewritten_and_published_in_one_recovery(monkeypatch, tmp_path) -> None:
    _redirect_outputs(monkeypatch, tmp_path)
    started = {
        "artifact": "canonical_strategic_private_panel_validation_v1_run_state",
        "implementation_review_sha256": "a" * 64, "implementation_sha256": "b" * 64,
        "run_identity": "c" * 64, "schema_version": "1.0", "state": "started",
    }
    expected = runner.receipt(status="completed", run_identity="c" * 64, implementation_sha="b" * 64, review_sha="a" * 64)
    pending = runner.pending_state(started, expected)
    runner.publish_no_replace(runner.RUN_STATE, runner.canonical_bytes(pending))
    runner.write_exclusive(runner.PUBLIC_RECEIPT.with_name(runner.PUBLIC_RECEIPT.name + ".pending"), b'{"truncated"')
    assert runner.recovery() == 0
    assert json.loads(runner.PUBLIC_RECEIPT.read_bytes()) == expected
    assert json.loads(runner.RUN_STATE.read_bytes())["state"] == "public_complete"


def test_interrupted_initial_started_publication_is_completed_without_private_read(monkeypatch, tmp_path) -> None:
    _redirect_outputs(monkeypatch, tmp_path)
    started = {
        "artifact": "canonical_strategic_private_panel_validation_v1_run_state",
        "implementation_review_sha256": "a" * 64, "implementation_sha256": "b" * 64,
        "run_identity": "c" * 64, "schema_version": "1.0", "state": "started",
    }
    runner.write_exclusive(runner.RUN_STATE.with_name(runner.RUN_STATE.name + ".pending"), runner.canonical_bytes(started))
    assert runner.recovery() == 0
    assert json.loads(runner.RUN_STATE.read_bytes())["state"] == "public_failed"
    assert json.loads(runner.PUBLIC_RECEIPT.read_bytes())["status"] == "failed"


def test_truncated_initial_pending_is_removed_before_safe_fresh_restart(monkeypatch, tmp_path) -> None:
    _redirect_outputs(monkeypatch, tmp_path)
    pending = runner.RUN_STATE.with_name(runner.RUN_STATE.name + ".pending")
    runner.write_exclusive(pending, b'{"truncated"')
    called = []
    monkeypatch.setattr(runner, "fresh", lambda: called.append(True) or 0)
    assert runner.recovery() == 0
    assert called == [True] and not pending.exists() and not runner.RUN_STATE.exists()

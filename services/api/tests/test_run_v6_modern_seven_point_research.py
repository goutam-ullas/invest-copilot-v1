from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts import run_v6_modern_seven_point_research as runner


def test_public_d1_projection_removes_only_variant_detail():
    source = {
        "status": "research",
        "point_results": [
            {"point_id": "R04", "variant_measurements": [{"secret": 1}], "observed_metric_distributions": {"x": 2}},
            {"point_id": "R06", "status": "UNAVAILABLE"},
        ],
    }
    projected = runner.public_d1_result(source)
    assert "variant_measurements" not in projected["point_results"][0]
    assert projected["point_results"][0]["observed_metric_distributions"] == {"x": 2}
    assert projected["publication_validity"]["orphan_result_valid"] is False
    assert source["point_results"][0]["variant_measurements"] == [{"secret": 1}]


def test_terminal_repeats_input_lineage_and_completeness(monkeypatch, tmp_path: Path):
    marker = tmp_path / "marker.json"
    marker.write_bytes(b"marker\n")
    monkeypatch.setattr(runner, "MARKER", marker)
    counts = {point: 135 for point in ("R04", "R06", "R08", "R10", "R12", "R14", "R16")}
    terminal = runner.completed_terminal(
        review_sha="a" * 64,
        runtime_identity={"python": "test"},
        ledger_sha="b" * 64,
        d1_raw=b"d1-private",
        public_d1_raw=b"d1-public",
        d2_raw=b"d2-private",
        public_d2_raw=b"d2-public",
        complete_path_counts=counts,
    )
    assert terminal["complete_path_counts"] == counts
    assert terminal["input_hashes"] == runner.input_hashes()
    assert set(terminal["input_hashes"]) == {
        "acceptance_sha256", "deployable_sha256", "eonia_sha256", "estr_sha256",
        "hicp_sha256", "lineage_sha256", "panel_sha256", "signed_envelope_sha256", "tax_sha256",
    }


def test_review_gate_requires_exact_files_and_clean_counts(monkeypatch, tmp_path: Path):
    reviewed = {"a": "1" * 64}
    review = tmp_path / "review.json"
    review.write_text(json.dumps({
        "classification": "substantive",
        "verdict": "CLEAN",
        "severity_counts": {"P0": 0, "P1": 0, "P2": 0, "P3": 0},
        "reviewed_files": reviewed,
    }))
    monkeypatch.setattr(runner, "IMPLEMENTATION_REVIEW", review)
    monkeypatch.setattr(runner, "reviewed_files", lambda: reviewed)
    digest, files = runner.require_implementation_review()
    assert digest == runner.sha256_path(review)
    assert files == reviewed
    payload = json.loads(review.read_text())
    payload["severity_counts"]["P2"] = 1
    review.write_text(json.dumps(payload))
    with pytest.raises(runner.V6ModernResearchRunnerError, match="implementation review"):
        runner.require_implementation_review()


def test_adapter_argument_order_is_panel_then_lineage(monkeypatch):
    observed = []

    def fake_adapter(panel_raw, lineage_raw):
        observed.append((panel_raw, lineage_raw))
        return "adapted"

    monkeypatch.setattr(runner.private_adapter, "adapt_authenticated_private_panel", fake_adapter)
    assert runner.adapt_bound_panel(b"panel", b"lineage") == "adapted"
    assert observed == [(b"panel", b"lineage")]


def test_v2_requires_exact_consumed_v1_failure(monkeypatch, tmp_path: Path):
    receipt = tmp_path / "v1.json"
    receipt.write_bytes(runner.canonical_json({"status": "failed_no_retry"}))
    monkeypatch.setattr(runner, "V1_FAILURE_RECEIPT", receipt)
    monkeypatch.setattr(runner, "V1_FAILURE_RECEIPT_SHA", runner.sha256_path(receipt))
    runner.require_v1_failure()
    receipt.write_bytes(runner.canonical_json({"status": "completed"}))
    monkeypatch.setattr(runner, "V1_FAILURE_RECEIPT_SHA", runner.sha256_path(receipt))
    with pytest.raises(runner.V6ModernResearchRunnerError, match="V1 failure"):
        runner.require_v1_failure()


def test_write_new_is_no_replace(tmp_path: Path):
    target = tmp_path / "value.json"
    runner.write_new(target, b"one\n", 0o600)
    with pytest.raises(FileExistsError):
        runner.write_new(target, b"two\n", 0o600)
    assert target.read_bytes() == b"one\n"


def test_output_presence_prohibits_retry(monkeypatch, tmp_path: Path):
    private = tmp_path / "private"
    private.mkdir()
    monkeypatch.setattr(runner, "PRIVATE_ROOT", private)
    monkeypatch.setattr(runner, "PUBLIC_D1", tmp_path / "d1.json")
    monkeypatch.setattr(runner, "PUBLIC_D2", tmp_path / "d2.json")
    monkeypatch.setattr(runner, "PUBLIC_RECEIPT", tmp_path / "receipt.json")
    with pytest.raises(FileExistsError, match="retry prohibited"):
        runner.run_once()


def test_canonical_json_rejects_nonfinite():
    with pytest.raises(ValueError):
        runner.canonical_json({"x": float("nan")})


def test_mid_publication_failure_leaves_orphan_explicitly_invalid(monkeypatch, tmp_path: Path):
    d1_payload = runner.public_d1_result({"point_results": []})
    d1_raw = runner.canonical_json(d1_payload)
    private = tmp_path / "private"
    private.mkdir()
    marker = private / "attempt-consumed.json"
    marker.write_bytes(b"marker\n")
    monkeypatch.setattr(runner, "PRIVATE_ROOT", private)
    monkeypatch.setattr(runner, "MARKER", marker)
    monkeypatch.setattr(runner, "PRIVATE_TERMINAL", private / "terminal.json")
    monkeypatch.setattr(runner, "PUBLIC_D1", tmp_path / "d1.json")
    monkeypatch.setattr(runner, "PUBLIC_D2", tmp_path / "d2.json")
    monkeypatch.setattr(runner, "PUBLIC_RECEIPT", tmp_path / "receipt.json")
    original = runner.write_new

    def fail_on_d2(path, raw, mode):
        if path == runner.PUBLIC_D2:
            raise OSError("injected publication failure")
        original(path, raw, mode)

    monkeypatch.setattr(runner, "write_new", fail_on_d2)
    with pytest.raises(OSError, match="injected") as caught:
        runner.publish_completed(d1_raw, b"{}\n", {"status": "completed_pending_terminal_review"}, {})
    runner.record_failure(caught.value, "a" * 64)
    assert json.loads(runner.PUBLIC_D1.read_text())["publication_validity"]["orphan_result_valid"] is False
    assert not runner.PUBLIC_D2.exists()
    assert json.loads(runner.PUBLIC_RECEIPT.read_text())["status"] == "failed_no_retry"
    assert json.loads(runner.PRIVATE_TERMINAL.read_text())["status"] == "failed_no_retry"

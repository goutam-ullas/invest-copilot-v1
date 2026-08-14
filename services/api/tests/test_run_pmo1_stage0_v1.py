import pytest

from app.fund_policy import pmo1_feature_stage0_v1 as features
from scripts import run_pmo1_stage0_v1 as runner


def test_public_receipt_contains_source_proof_without_values():
    private = [{
        "origin": origin.isoformat(), "module_id": module,
        "status": "ABSTAIN", "reference_period": None, "value": None,
        "component_identity_hash": None,
    } for origin in features.forecast_origins() for module in features.MODULES]
    states = {item: "ADMITTED_PIT_SOURCE" for item in features.SERIES}
    counts = {item: 1 for item in features.SERIES}
    receipt = runner.build_public_receipt(private, states, counts, {"x": "a" * 64}, "b" * 64)
    rendered = features.canonical_bytes(receipt).decode("ascii")
    assert receipt["authenticated_source_states"] == states
    assert receipt["authenticated_source_interval_row_counts"] == counts
    assert '"value"' not in rendered
    assert receipt["authority"]["module_admission"] is False
    assert receipt["active_weight"] == 0


def test_exact_review_schema_gate(tmp_path, monkeypatch):
    files = {"a": "b" * 64}
    review = {
        "artifact": "PMO1_stage0_v1_implementation_independent_review",
        "schema_version": "1.0",
        "governing_contract_sha256": runner.BOUND_FILES["docs/fund/PMO1-stage0-execution-contract-v1-2026-08-11.json"],
        "reviewed_files": files,
        "reviewer": "independent_codex_reviewer",
        "severity_counts": {"P0": 0, "P1": 0, "P2": 0, "P3": 0},
        "findings": [],
        "test_evidence": runner.EXPECTED_TEST_EVIDENCE,
        "authority": runner.AUTHORITY_CLOSURE,
        "verdict": "pass",
    }
    path = tmp_path / "review.json"
    path.write_bytes(features.canonical_bytes(review))
    monkeypatch.setattr(runner, "REVIEW_PATH", path)
    assert runner.require_review(files) == features.sha256(path.read_bytes())
    review["findings"] = ["not clean"]
    path.write_bytes(features.canonical_bytes(review))
    with pytest.raises(features.PMO1FeatureError, match="review gate"):
        runner.require_review(files)


def test_authenticated_source_reads_exact_sealed_materialization():
    states, rows, counts = runner.authenticated_source()
    assert states == {item: "ADMITTED_PIT_SOURCE" for item in features.SERIES}
    assert counts == {
        "BAMLH0A0HYM2": 109,
        "CPIAUCSL": 265,
        "DGS10": 40746,
        "INDPRO": 10971,
        "T10YIE": 8590,
    }
    assert counts == {item: len(rows[item]) for item in sorted(rows)}


def test_state_schema_and_bindings_are_exact(tmp_path, monkeypatch):
    files = {"implementation": "a" * 64}
    review_sha = "b" * 64
    state_path = tmp_path / "state.json"
    monkeypatch.setattr(runner, "STATE_PATH", state_path)
    state = {**runner._state_base(files, review_sha), "state": "started"}
    state_path.write_bytes(features.canonical_bytes(state))
    assert runner._load_state(files, review_sha) == state
    state["source_manifest_sha256"] = "c" * 64
    state_path.write_bytes(features.canonical_bytes(state))
    with pytest.raises(features.PMO1FeatureError, match="binding"):
        runner._load_state(files, review_sha)


def test_private_recovery_rejects_hash_drift(tmp_path, monkeypatch):
    private_root = tmp_path / "private"
    private_root.mkdir()
    monkeypatch.setattr(runner, "PRIVATE_ROOT", private_root)
    panel = [{
        "origin": origin.isoformat(), "module_id": module,
        "status": "ABSTAIN", "reference_period": None, "value": None,
        "component_identity_hash": None,
    } for origin in features.forecast_origins() for module in features.MODULES]
    evidence = {
        "states": {item: "ADMITTED_PIT_SOURCE" for item in features.SERIES},
        "interval_row_counts": {item: 1 for item in features.SERIES},
    }
    panel_path = private_root / "feature-panel.json"
    evidence_path = private_root / "source-evidence.json"
    panel_path.write_bytes(features.canonical_bytes(panel))
    evidence_path.write_bytes(features.canonical_bytes(evidence))
    state = {
        "private_panel_sha256": features.sha256(panel_path.read_bytes()),
        "source_evidence_sha256": features.sha256(evidence_path.read_bytes()),
    }
    runner._load_private_artifacts(state)
    evidence["interval_row_counts"]["INDPRO"] = 2
    evidence_path.write_bytes(features.canonical_bytes(evidence))
    with pytest.raises(features.PMO1FeatureError, match="hash"):
        runner._load_private_artifacts(state)


def test_started_private_recovery_requires_authenticated_reconstruction(tmp_path, monkeypatch):
    private_root = tmp_path / "private"
    private_root.mkdir()
    monkeypatch.setattr(runner, "PRIVATE_ROOT", private_root)
    states, rows, counts = runner.authenticated_source()
    evidence = {"states": states, "interval_row_counts": counts}
    arbitrary_panel = [{
        "origin": origin.isoformat(), "module_id": module,
        "status": "ABSTAIN", "reference_period": None, "value": None,
        "component_identity_hash": None,
    } for origin in features.forecast_origins() for module in features.MODULES]
    (private_root / "feature-panel.json").write_bytes(features.canonical_bytes(arbitrary_panel))
    (private_root / "source-evidence.json").write_bytes(features.canonical_bytes(evidence))
    with pytest.raises(features.PMO1FeatureError, match="authenticated reconstruction"):
        runner._require_reconstructed_private(states, rows, counts)

import json

import pytest

from app.fund_policy import pmo1_feature_stage0_v1 as core
from scripts import run_pmo1_stage0_v2 as runner


def _abstain_panel():
    return [{
        "origin": origin.isoformat(), "module_id": module,
        "status": "ABSTAIN", "reference_period": None, "value": None,
        "component_identity_hash": None,
    } for origin in core.forecast_origins() for module in core.MODULES]


def test_public_receipt_is_value_free_and_authority_closed():
    receipt = runner.build_public_receipt(
        _abstain_panel(), {item: 1 for item in core.SERIES},
        {"implementation": "a" * 64}, "b" * 64,
    )
    rendered = core.canonical_bytes(receipt).decode("ascii")
    assert '"value"' not in rendered
    assert receipt["owner_rejected_modules"] == ["M_credit_HYOAS"]
    assert receipt["authority"] == runner.AUTHORITY
    assert receipt["active_weight"] == 0


def test_review_gate_requires_exact_canonical_clean_review(tmp_path, monkeypatch):
    files = {"implementation": "a" * 64}
    review = {
        "artifact": "PMO1_stage0_v2_implementation_independent_review",
        "authority": dict(runner.AUTHORITY), "findings": [],
        "governing_contract_sha256": runner.CONTRACT_SHA256,
        "reviewed_files": files, "reviewer": "independent_codex_reviewer_popper",
        "schema_version": "1.0",
        "severity_counts": {"P0": 0, "P1": 0, "P2": 0, "P3": 0},
        "test_evidence": runner.EXPECTED_TEST_EVIDENCE,
        "verdict": "pass_for_one_bounded_offline_stage0_run",
    }
    path = tmp_path / "review.json"
    path.write_bytes(core.canonical_bytes(review))
    monkeypatch.setattr(runner, "REVIEW_PATH", path)
    assert runner.require_review(files) == core.sha256(path.read_bytes())
    review["authority"]["selection"] = True
    path.write_bytes(core.canonical_bytes(review))
    with pytest.raises(core.PMO1FeatureError, match="review gate"):
        runner.require_review(files)


def test_bound_governance_files_are_exact():
    runner.validate_bound_files()


def test_implementation_file_universe_includes_transitive_dependencies():
    files = runner.implementation_files()
    assert set(files) == set(runner.IMPLEMENTATION_PATHS)
    assert all(len(value) == 64 for value in files.values())


def test_fresh_namespace_gate_precedes_value_access(tmp_path, monkeypatch):
    occupied = tmp_path / "occupied"
    occupied.mkdir()
    monkeypatch.setattr(runner, "PRIVATE_ROOT", occupied)
    monkeypatch.setattr(runner, "TEMP_ROOT", tmp_path / "temp")
    monkeypatch.setattr(runner, "STATE_PATH", tmp_path / "state")
    monkeypatch.setattr(runner, "PUBLIC_RECEIPT", tmp_path / "receipt")
    monkeypatch.setattr(runner, "PUBLIC_TEMP", tmp_path / "receipt.tmp")
    monkeypatch.setattr(runner, "require_review", lambda files: "a" * 64)
    monkeypatch.setattr(runner, "validate_bound_files", lambda: None)
    monkeypatch.setattr(
        runner.source, "load_production_rows",
        lambda *args: (_ for _ in ()).throw(AssertionError("source accessed")),
    )
    with pytest.raises(core.PMO1FeatureError, match="fresh output namespace"):
        runner.main()


def _sandbox_runner(tmp_path, monkeypatch):
    private = tmp_path / "private"
    monkeypatch.setattr(runner, "PRIVATE_ROOT", private)
    monkeypatch.setattr(runner, "TEMP_ROOT", tmp_path / "private.tmp")
    monkeypatch.setattr(runner, "STATE_PATH", tmp_path / "state.json")
    monkeypatch.setattr(runner, "PUBLIC_RECEIPT", tmp_path / "receipt.json")
    monkeypatch.setattr(runner, "PUBLIC_TEMP", tmp_path / "receipt.tmp")
    monkeypatch.setattr(runner, "require_review", lambda files: "a" * 64)
    monkeypatch.setattr(runner, "validate_bound_files", lambda: None)
    monkeypatch.setattr(runner.source, "load_production_rows", lambda *args: tuple())
    return private


def test_successful_publication_reauthenticates_private_and_sets_modes(tmp_path, monkeypatch):
    private = _sandbox_runner(tmp_path, monkeypatch)
    runner.main()
    state = json.loads(runner.STATE_PATH.read_bytes())
    receipt = json.loads(runner.PUBLIC_RECEIPT.read_bytes())
    assert state["state"] == "public_complete"
    assert private.stat().st_mode & 0o777 == 0o700
    assert all(path.stat().st_mode & 0o777 == 0o600 for path in private.iterdir())
    assert receipt["private_feature_panel_sha256"] == state["private_feature_panel_sha256"]
    assert '"value"' not in runner.PUBLIC_RECEIPT.read_text()
    runner.main()


def test_private_complete_and_partial_public_are_idempotently_resumed(tmp_path, monkeypatch):
    _sandbox_runner(tmp_path, monkeypatch)
    runner.main()
    complete = json.loads(runner.STATE_PATH.read_bytes())
    receipt_raw = runner.PUBLIC_RECEIPT.read_bytes()
    runner.PUBLIC_RECEIPT.unlink()
    runner.PUBLIC_TEMP.write_bytes(receipt_raw)
    runner.PUBLIC_TEMP.chmod(0o600)
    private_state = dict(complete)
    private_state["state"] = "private_complete"
    private_state.pop("public_receipt_sha256")
    runner.STATE_PATH.write_bytes(core.canonical_bytes(private_state))
    runner.main()
    assert not runner.PUBLIC_TEMP.exists()
    assert runner.PUBLIC_RECEIPT.read_bytes() == receipt_raw
    assert json.loads(runner.STATE_PATH.read_bytes())["state"] == "public_complete"


def test_started_state_discards_partial_unpublished_private_temp(tmp_path, monkeypatch):
    _sandbox_runner(tmp_path, monkeypatch)
    files = runner.implementation_files()
    runner.STATE_PATH.write_bytes(core.canonical_bytes({
        **runner._state_base(files, "a" * 64), "state": "started",
    }))
    runner.TEMP_ROOT.mkdir(mode=0o700)
    partial = runner.TEMP_ROOT / "feature-panel.json"
    partial.write_bytes(b"[{\"partial\":")
    partial.chmod(0o600)
    runner.main()
    assert not runner.TEMP_ROOT.exists()
    assert json.loads(runner.STATE_PATH.read_bytes())["state"] == "public_complete"


def test_private_complete_discards_partial_unpublished_public_temp(tmp_path, monkeypatch):
    _sandbox_runner(tmp_path, monkeypatch)
    runner.main()
    complete = json.loads(runner.STATE_PATH.read_bytes())
    runner.PUBLIC_RECEIPT.unlink()
    runner.PUBLIC_TEMP.write_bytes(b'{"partial":')
    runner.PUBLIC_TEMP.chmod(0o600)
    private_state = dict(complete)
    private_state["state"] = "private_complete"
    private_state.pop("public_receipt_sha256")
    runner.STATE_PATH.write_bytes(core.canonical_bytes(private_state))
    runner.main()
    assert not runner.PUBLIC_TEMP.exists()
    assert json.loads(runner.PUBLIC_RECEIPT.read_bytes())["artifact"] == "PMO1_stage0_v2_public_receipt"

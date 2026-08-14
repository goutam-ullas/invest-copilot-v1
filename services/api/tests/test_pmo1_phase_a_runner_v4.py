from __future__ import annotations

import json
import os
from datetime import date, datetime, timedelta, timezone

import pytest

from app.fund_policy import pmo1_phase_a_kernel_v2 as kernel
from app.fund_policy import pmo1_phase_a_runner_v4 as runner


def test_owner_acceptance_and_design_hashes_are_exact():
    raw = runner.V7_ACCEPTANCE.read_bytes()
    value = runner.parse_canonical(raw)
    assert runner.sha256(raw) == runner.V7_ACCEPTANCE_SHA256
    assert value["accepted_patch"]["sha256"] == runner.V7_PATCH_SHA256
    assert value["accepted_review"]["sha256"] == runner.V7_REVIEW_SHA256
    assert value["owner_profile_id"] == runner.OWNER_PROFILE_ID


def test_exact_20_public_governance_bindings_validate():
    assert len(runner.PUBLIC_GOVERNANCE) == 20
    runner.validate_public_governance()


def test_identity_v3_and_terminal_review_validate():
    value, digest = runner.validate_runtime_identity()
    assert value["artifact"] == "PMO1_phase_A_runtime_identity_v3_public_receipt"
    assert digest == "87a5c5fcbbb9993f8b98dd1d2b40f1327f4a7cbe80e69b2d17900a1389ae7748"


def _install_synthetic_runtime(tmp_path, monkeypatch):
    runtime_root = tmp_path / "runtime"
    executable = runtime_root / "bin" / "python3.13"
    executable.parent.mkdir(parents=True)
    library = runtime_root / "lib"
    library.mkdir()
    executable.write_bytes(b"runtime")
    executable.chmod(0o755)
    data = library / "data"
    data.write_bytes(b"payload")
    data.chmod(0o644)
    link = runtime_root / "python"
    link.symlink_to("bin/python3.13")
    entries = [
        {"mode": "0755", "path": "bin", "type": "directory"},
        {"bytes": 7, "mode": "0755", "path": "bin/python3.13", "sha256": runner.sha256(b"runtime"), "type": "regular_file"},
        {"mode": "0755", "path": "lib", "type": "directory"},
        {"bytes": 7, "mode": "0644", "path": "lib/data", "sha256": runner.sha256(b"payload"), "type": "regular_file"},
        {"path": "python", "target": "bin/python3.13", "type": "symbolic_link"},
    ]
    manifest = {"archive_sha256": "740b063ae2ddb79da346ca9e3fca0181c32732456bcddb0437bdc0f661362f37", "artifact": "PMO1_phase_A_runtime_construction_v7_tree_manifest", "destination_root": "services/api/.fund-runtime/cpython-3.13.12", "entries": entries, "run_id": "pilot-project_owner-pmo1-runtime-construction-v7-001", "schema_version": "1.0"}
    manifest_raw = runner.canonical_bytes(manifest)
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_bytes(manifest_raw)
    manifest_path.chmod(0o600)
    monkeypatch.setattr(runner, "RUNTIME_EXECUTABLE", executable)
    monkeypatch.setattr(runner, "RUNTIME_MANIFEST", manifest_path)
    monkeypatch.setattr(runner, "RUNTIME_MANIFEST_SHA256", runner.sha256(manifest_raw))
    monkeypatch.setattr(runner, "RUNTIME_MANIFEST_BYTES", len(manifest_raw))
    monkeypatch.setattr(runner, "RUNTIME_ENTRY_COUNT", len(entries))
    return runtime_root, data, link


def test_runtime_tree_authenticates_complete_synthetic_tree(tmp_path, monkeypatch):
    _install_synthetic_runtime(tmp_path, monkeypatch)
    runner.authenticate_runtime_tree()


@pytest.mark.parametrize("mutation", ["extra", "missing", "content", "symlink", "hardlink"])
def test_runtime_tree_rejects_set_content_and_symlink_drift(tmp_path, monkeypatch, mutation):
    runtime_root, data, link = _install_synthetic_runtime(tmp_path, monkeypatch)
    if mutation == "extra":
        (runtime_root / "extra").write_bytes(b"x")
    elif mutation == "missing":
        data.unlink()
    elif mutation == "content":
        data.write_bytes(b"changed")
    elif mutation == "symlink":
        link.unlink()
        link.symlink_to("lib/data")
    else:
        os.link(data, runtime_root / "lib" / "hardlink")
    with pytest.raises(runner.PMO1PhaseARunnerError, match="runtime"):
        runner.authenticate_runtime_tree()


def test_canonical_parser_rejects_duplicate_noncanonical_and_nonascii():
    assert runner.parse_canonical(b'{"a":1}\n') == {"a": 1}
    for raw in (b'{"a":1,"a":2}\n', b'{"a": 1}\n', '"é"\n'.encode()):
        with pytest.raises(runner.PMO1PhaseARunnerError):
            runner.parse_canonical(raw)


def test_private_number_is_exact_string_and_rejects_wrong_types():
    assert runner.private_number(1.25) == "1.25"
    for value in (True, 1, float("inf"), float("nan"), -0.0):
        with pytest.raises(runner.PMO1PhaseARunnerError, match="private numeric"):
            runner.private_number(value)


def test_descriptor_reader_rejects_mode_symlink_hash_and_size(tmp_path):
    path = tmp_path / "source"
    path.write_bytes(b"abc")
    path.chmod(0o600)
    assert runner.read_bound(path, mode=0o600, maximum=3, expected_size=3, expected_sha256=runner.sha256(b"abc")) == b"abc"
    with pytest.raises(runner.PMO1PhaseARunnerError):
        runner.read_bound(path, mode=0o644, maximum=3)
    with pytest.raises(runner.PMO1PhaseARunnerError):
        runner.read_bound(path, mode=0o600, maximum=2)
    with pytest.raises(runner.PMO1PhaseARunnerError):
        runner.read_bound(path, mode=0o600, maximum=3, expected_sha256="0" * 64)
    link = tmp_path / "link"
    link.symlink_to(path)
    with pytest.raises(runner.PMO1PhaseARunnerError):
        runner.read_bound(link, mode=0o600, maximum=3)


def _feature(origin, module, *, status="ABSTAIN", value=None, reference_period=None, component_identity_hash=None):
    return {"component_identity_hash": component_identity_hash, "module_id": module, "origin": origin, "reference_period": reference_period, "status": status, "value": value}


def _feature_panel():
    rows = []
    current = date(2007, 9, 30)
    modules = ("M_growth_INDPRO", "M_inflation_CPI", "M_credit_HYOAS", "M_real_yield")
    while current <= date(2026, 7, 31):
        rows.extend(_feature(current.isoformat(), module) for module in modules)
        current = kernel._month_end(kernel._month_shift((current.year, current.month), 1))
    return rows


def test_v3_reference_period_string_is_validated_and_normalized_in_memory():
    rows = _feature_panel()
    rows[0] = _feature("2007-09-30", "M_growth_INDPRO", status="AVAILABLE", value="1.25", reference_period="2007-08", component_identity_hash="a" * 64)
    selected, counters = runner.selective_feature_rows(runner.canonical_bytes(rows))
    assert selected[0]["reference_period"] == [2007, 8]
    assert selected[0]["value"] == "1.25"
    assert counters == runner.PROTECTED_COUNTERS


@pytest.mark.parametrize("reference", [[2007, 8], "2007-00", "2007-13", "2007-8"])
def test_v3_reference_period_rejects_old_array_and_noncanonical_strings(reference):
    rows = _feature_panel()
    rows[0] = _feature("2007-09-30", "M_growth_INDPRO", status="AVAILABLE", value="1.25", reference_period=reference, component_identity_hash="a" * 64)
    with pytest.raises(runner.PMO1PhaseARunnerError, match="lexical schema"):
        runner.selective_feature_rows(runner.canonical_bytes(rows))


def test_v3_main_reuses_only_the_exact_sealed_snapshot_source():
    source = runner.IMPLEMENTATION_PATHS[1].read_text()
    main_source = source[source.index("def main()") : source.index("\n\n__all__")]
    assert "read_bound(SOURCE_SNAPSHOT" in main_source
    assert "read_bound(OUTCOME_PATHS" not in main_source
    assert runner.SOURCE_SNAPSHOT_SHA256 == "d5b6736f2871b83576d98cc38d2e8575ddadc6603d5ad9689861382294ec1952"


def test_feature_parser_skips_protected_objects_without_json_decode(monkeypatch):
    rows = []
    current = date(2007, 9, 30)
    modules = ("M_growth_INDPRO", "M_inflation_CPI", "M_credit_HYOAS", "M_real_yield")
    while current <= date(2026, 7, 31):
        rows.extend(_feature(current.isoformat(), module) for module in modules)
        current = kernel._month_end(kernel._month_shift((current.year, current.month), 1))
    raw = runner.canonical_bytes(rows)
    original = json.loads
    decoded = []
    def guarded(payload, *args, **kwargs):
        if isinstance(payload, bytes):
            decoded.append(payload)
            assert b'"origin":"2023-09-30"' not in payload
        return original(payload, *args, **kwargs)
    monkeypatch.setattr(runner.json, "loads", guarded)
    selected, counters = runner.selective_feature_rows(raw)
    assert len(selected) == 768
    assert len(decoded) == 768
    assert counters == runner.PROTECTED_COUNTERS


def test_feature_parser_rejects_credit_value_and_cardinality():
    rows = []
    current = date(2007, 9, 30)
    modules = ("M_growth_INDPRO", "M_inflation_CPI", "M_credit_HYOAS", "M_real_yield")
    while current <= date(2026, 7, 31):
        rows.extend(_feature(current.isoformat(), module) for module in modules)
        current = kernel._month_end(kernel._month_shift((current.year, current.month), 1))
    rows[2] = _feature("2007-09-30", "M_credit_HYOAS", status="AVAILABLE", value="1")
    with pytest.raises(runner.PMO1PhaseARunnerError, match="credit"):
        runner.selective_feature_rows(runner.canonical_bytes(rows))
    with pytest.raises(runner.PMO1PhaseARunnerError, match="cardinality"):
        runner.selective_feature_rows(runner.canonical_bytes(rows[:-1]))


def test_outcome_parser_decodes_only_demanded_values():
    raw = (
        b'{"observation_date":"2024-12-31","realtime_end":"9999-12-31","realtime_start":"2024-12-31","value":"1.25"}\n'
        b'{"observation_date":"2025-01-01","realtime_end":"9999-12-31","realtime_start":"2025-01-01","value":"SECRET"}\n'
    )
    demanded = {("DGS10", date(2024, 12, 31), date(2024, 12, 31), date(9999, 12, 31))}
    rows = runner.selective_outcome_rows(raw, "DGS10", demanded)
    assert len(rows) == 1 and rows[0].value == "1.25"
    assert all(row.value != "SECRET" for row in rows)


def test_outcome_parser_rejects_missing_terminal_lf_and_schema_order():
    line = b'{"observation_date":"2024-12-31","realtime_end":"9999-12-31","realtime_start":"2024-12-31","value":"1"}'
    with pytest.raises(runner.PMO1PhaseARunnerError):
        runner.outcome_metadata(line, "DGS10")
    wrong = b'{"value":"1","observation_date":"2024-12-31","realtime_end":"9999-12-31","realtime_start":"2024-12-31"}\n'
    with pytest.raises(runner.PMO1PhaseARunnerError):
        runner.outcome_metadata(wrong, "DGS10")


def test_outcome_metadata_rejects_control_character_but_skips_valid_escaped_value():
    invalid = b'{"observation_date":"2024-12-31","realtime_end":"9999-12-31","realtime_start":"2024-12-31","value":"bad\tvalue"}\n'
    with pytest.raises(runner.PMO1PhaseARunnerError, match="outcome line"):
        runner.outcome_metadata(invalid, "DGS10")
    escaped = b'{"observation_date":"2025-01-01","realtime_end":"9999-12-31","realtime_start":"2025-01-01","value":"not\\tdecoded"}\n'
    metadata = runner.outcome_metadata(escaped, "DGS10")
    assert len(metadata) == 1
    assert runner.selective_outcome_rows(escaped, "DGS10", set()) == []


def test_source_demand_set_is_metadata_derived_and_excludes_irrelevant_future():
    forever = date(9999, 12, 31)
    metadata = [
        ("INDPRO", date(2006, 9, 1), date(2006, 9, 1), forever),
        ("INDPRO", date(2007, 9, 1), date(2007, 9, 1), forever),
        ("INDPRO", date(2008, 9, 1), date(2008, 9, 1), forever),
        ("DGS10", date(2007, 9, 28), date(2007, 9, 28), forever),
        ("T10YIE", date(2007, 9, 28), date(2007, 9, 28), forever),
        ("DGS10", date(2008, 9, 30), date(2008, 9, 30), forever),
        ("T10YIE", date(2008, 9, 30), date(2008, 9, 30), forever),
        ("DGS10", date(2025, 1, 1), date(2025, 1, 1), forever),
        ("DGS10", date(2024, 1, 2), date(2000, 1, 1), forever),
        ("T10YIE", date(2024, 1, 2), date(2000, 1, 1), forever),
    ]
    demanded = runner.source_demand_set(metadata)
    assert metadata[0] in demanded and metadata[1] in demanded and metadata[2] in demanded
    assert metadata[3] in demanded and metadata[4] in demanded
    assert metadata[-3] not in demanded
    assert metadata[-2] not in demanded and metadata[-1] not in demanded


def _base():
    implementation = {key: "b" * 64 for key in ("kernel", "runner", "runner_script", "runner_test", "runner_script_test", "implementation_review")}
    inputs = {"feature_panel": "c" * 64, "source_outcome_snapshot": "d" * 64}
    return runner.state_base("a" * 64, implementation, inputs, "e" * 64, "f" * 64, "1" * 64)


def _file_bindings():
    return {name: {"bytes": 1, "mode": "0600", "path": runner.relative_path(runner.FINAL_PATH_BY_NAME[name]), "sha256": "2" * 64} for name in runner.FINAL_NAMES}


def _variant_extras(name, revision):
    common = {"attempt_consumed": True}
    if name == "PREPARED":
        return {}
    if (name, revision) in {("OUTCOME_SNAPSHOT_PENDING", 1), ("OUTCOMES_SEALED", 0)}:
        return {**common, "snapshot_bytes": 1, "snapshot_sha256": "3" * 64}
    if name in {"RESULT_PENDING", "PUBLIC_PENDING", "COMPLETE"}:
        value = {**common, "result_files": _file_bindings(), "snapshot_bytes": 1, "snapshot_sha256": "3" * 64}
        if name == "PUBLIC_PENDING" and revision == 1 or name == "COMPLETE":
            value.update({"public_receipt_bytes": 1, "public_receipt_sha256": "4" * 64, "receipt_bound_run_state_sha256": "5" * 64})
        if name == "COMPLETE":
            value["public_pending_revision_1_sha256"] = "6" * 64
        return value
    if name == "FAILED_AFTER_ACCESS":
        return {**common, "failure_code": "STATE_RECOVERY", "last_valid_state": "OUTCOME_SNAPSHOT_PENDING", "last_valid_state_revision": 0, "last_valid_state_sha256": "7" * 64, "retained_artifact_bindings": {"private_files": {}, "public_receipt": None}}
    return common


@pytest.mark.parametrize("name,revision", [
    ("PREPARED", 0), ("OUTCOME_SNAPSHOT_PENDING", 0),
    ("OUTCOME_SNAPSHOT_PENDING", 1), ("OUTCOMES_SEALED", 0),
    ("RESULT_PENDING", 0), ("PUBLIC_PENDING", 0),
    ("PUBLIC_PENDING", 1), ("COMPLETE", 0), ("FAILED_AFTER_ACCESS", 0),
])
def test_exact_state_and_revision_universe(name, revision):
    extras = _variant_extras(name, revision)
    value = {**_base(), "state": name, "state_revision": revision, **extras}
    runner.validate_state(value)


def test_state_rejects_attempt_boolean_revision_and_unknown_edge():
    base = _base()
    bad = {**base, "state": "PREPARED", "state_revision": True}
    with pytest.raises(runner.PMO1PhaseARunnerError):
        runner.validate_state(bad)
    bad = {**base, "state": "OUTCOMES_SEALED", "state_revision": 1, "attempt_consumed": True}
    with pytest.raises(runner.PMO1PhaseARunnerError):
        runner.validate_state(bad)
    bad = {**base, "state": "OUTCOMES_SEALED", "state_revision": 0, "attempt_consumed": False}
    with pytest.raises(runner.PMO1PhaseARunnerError):
        runner.validate_state(bad)


def test_state_rejects_extra_key_wrong_binding_path_and_illegal_edge(tmp_path, monkeypatch):
    prepared = {**_base(), "state": "PREPARED", "state_revision": 0}
    extra = {**prepared, "extra": False}
    with pytest.raises(runner.PMO1PhaseARunnerError, match="variant"):
        runner.validate_state(extra)
    result = {**_base(), "state": "RESULT_PENDING", "state_revision": 0, **_variant_extras("RESULT_PENDING", 0)}
    result["result_files"][runner.FINAL_NAMES[0]]["path"] = "wrong"
    with pytest.raises(runner.PMO1PhaseARunnerError, match="path"):
        runner.validate_state(result)
    state = tmp_path / "state.json"
    state.write_bytes(runner.canonical_bytes(prepared))
    state.chmod(0o600)
    monkeypatch.setattr(runner, "STATE_PATH", state)
    monkeypatch.setattr(runner, "STATE_NEXT", tmp_path / "state.next")
    sealed = {**_base(), "state": "OUTCOMES_SEALED", "state_revision": 0, **_variant_extras("OUTCOMES_SEALED", 0)}
    with pytest.raises(runner.PMO1PhaseARunnerError, match="transition"):
        runner.cas_state(runner.canonical_bytes(prepared), sealed)


def test_pending_state_is_reconciled_only_for_exact_legal_successor(tmp_path, monkeypatch):
    prepared = {**_base(), "state": "PREPARED", "state_revision": 0}
    pending = {**_base(), "state": "OUTCOME_SNAPSHOT_PENDING", "state_revision": 0, "attempt_consumed": True}
    state_path, next_path = tmp_path / "state.json", tmp_path / "state.next"
    state_path.write_bytes(runner.canonical_bytes(prepared)); state_path.chmod(0o600)
    next_path.write_bytes(runner.canonical_bytes(pending)); next_path.chmod(0o600)
    monkeypatch.setattr(runner, "STATE_PATH", state_path)
    monkeypatch.setattr(runner, "STATE_NEXT", next_path)
    raw, value = runner.reconcile_state_next(runner.canonical_bytes(prepared), prepared)
    assert value["state"] == "OUTCOME_SNAPSHOT_PENDING"
    assert state_path.read_bytes() == raw and not next_path.exists()


def test_pre_tree_pending_state_authentication_is_read_only(tmp_path, monkeypatch):
    prepared = {**_base(), "state": "PREPARED", "state_revision": 0}
    pending = {**_base(), "state": "OUTCOME_SNAPSHOT_PENDING", "state_revision": 0, "attempt_consumed": True}
    state_path, next_path = tmp_path / "state.json", tmp_path / "state.next"
    state_raw, next_raw = runner.canonical_bytes(prepared), runner.canonical_bytes(pending)
    state_path.write_bytes(state_raw); state_path.chmod(0o600)
    next_path.write_bytes(next_raw); next_path.chmod(0o600)
    monkeypatch.setattr(runner, "STATE_PATH", state_path)
    monkeypatch.setattr(runner, "STATE_NEXT", next_path)
    runner.authenticate_state_next_read_only(state_raw, prepared)
    assert state_path.read_bytes() == state_raw
    assert next_path.read_bytes() == next_raw


def test_invalid_pending_state_retains_evidence_and_valid_consumed_predecessor(tmp_path, monkeypatch):
    pending = {**_base(), "state": "OUTCOME_SNAPSHOT_PENDING", "state_revision": 0, "attempt_consumed": True}
    state_path, next_path = tmp_path / "state.json", tmp_path / "state.next"
    state_path.write_bytes(runner.canonical_bytes(pending)); state_path.chmod(0o600)
    next_path.write_bytes(runner.canonical_bytes({"invalid": True})); next_path.chmod(0o600)
    monkeypatch.setattr(runner, "STATE_PATH", state_path)
    monkeypatch.setattr(runner, "STATE_NEXT", next_path)
    with pytest.raises(runner.PMO1PhaseARunnerError):
        runner.main()
    retained = runner.parse_canonical(state_path.read_bytes())
    assert retained == pending
    assert next_path.exists()


def test_consumed_without_snapshot_recovers_to_terminal_failure(tmp_path, monkeypatch):
    pending = {**_base(), "state": "OUTCOME_SNAPSHOT_PENDING", "state_revision": 0, "attempt_consumed": True}
    state_path = tmp_path / "state.json"
    state_path.write_bytes(runner.canonical_bytes(pending)); state_path.chmod(0o600)
    monkeypatch.setattr(runner, "STATE_PATH", state_path)
    monkeypatch.setattr(runner, "STATE_NEXT", tmp_path / "state.next")
    assert runner.recover() == 0
    failed = runner.parse_canonical(state_path.read_bytes())
    assert failed["state"] == "FAILED_AFTER_ACCESS"
    assert failed["last_valid_state_sha256"] == runner.sha256(runner.canonical_bytes(pending))


def test_recovery_binding_change_is_terminal_after_attempt_consumption(tmp_path, monkeypatch):
    pending = {**_base(), "state": "OUTCOME_SNAPSHOT_PENDING", "state_revision": 0, "attempt_consumed": True}
    state_path = tmp_path / "state.json"
    state_path.write_bytes(runner.canonical_bytes(pending)); state_path.chmod(0o600)
    monkeypatch.setattr(runner, "STATE_PATH", state_path)
    monkeypatch.setattr(runner, "STATE_NEXT", tmp_path / "state.next")
    changed = dict(_base())
    changed["runtime_identity_sha256"] = "9" * 64
    with pytest.raises(runner.PMO1PhaseARunnerError, match="recovery binding"):
        runner.recover(changed)
    failed = runner.parse_canonical(state_path.read_bytes())
    assert failed["state"] == "FAILED_AFTER_ACCESS"
    assert failed["failure_code"] == "RUNTIME_OR_CONTRACT_CHANGE"


def test_failure_retention_copies_every_hash_bound_artifact_even_when_pending(tmp_path, monkeypatch):
    result_files = {
        name: {"bytes": index + 1, "mode": "0600", "path": runner.relative_path(runner.FINAL_PATH_BY_NAME[name]), "sha256": str(index + 1) * 64}
        for index, name in enumerate(runner.FINAL_NAMES)
    }
    state = {**_base(), "state": "PUBLIC_PENDING", "state_revision": 1, "attempt_consumed": True, "result_files": result_files, "snapshot_bytes": 1, "snapshot_sha256": "3" * 64, "public_receipt_bytes": 7, "public_receipt_sha256": "8" * 64, "receipt_bound_run_state_sha256": "9" * 64}
    retained = runner._retained_bindings(state)
    assert retained["private_files"] == result_files
    assert retained["public_receipt"] == {"bytes": 7, "mode": "0600", "path": runner.relative_path(runner.PUBLIC_RECEIPT), "sha256": "8" * 64}


def _install_execution_gates(tmp_path, monkeypatch, *, module_authority=None, timestamp=None):
    tmp_path.mkdir(parents=True, exist_ok=True)
    implementation_sha, runtime_sha = "a" * 64, "b" * 64
    module = {"artifact": "PMO1_phase_A_v4_module_execution_use_owner_authorization", "authority": module_authority or "exact_three_module_execution_use_true_credit_false_phase_B_phase_C_and_investment_actions_false", "modules": ["M_growth_INDPRO", "M_inflation_CPI", "M_real_yield"], "owner_profile_id": runner.OWNER_PROFILE_ID, "schema_version": "1.0", "status": "accepted_for_one_historical_phase_A_v4_research_attempt_only"}
    module_raw = runner.canonical_bytes(module)
    attempt = kernel.attempt_id([runner.V7_PATCH_SHA256, implementation_sha, runner.FEATURE_PANEL_SHA256, runner.SOURCE_SNAPSHOT_SHA256, runner.ANCHOR_ACCEPTANCE_SHA256])
    fresh = {"all_absent": True, "artifact": "PMO1_phase_A_v4_fresh_namespace_attestation", "attempt_id": attempt, "checked_at_utc": timestamp or datetime.now(timezone.utc).isoformat(timespec="microseconds"), "checked_paths": sorted(runner.relative_path(path) for path in runner.ALL_OUTPUT_PATHS), "schema_version": "1.0", "status": "fresh_namespace_verified"}
    fresh_raw = runner.canonical_bytes(fresh)
    fresh_review = {"artifact": "PMO1_phase_A_v4_fresh_namespace_attestation_independent_review", "authority": "attestation_review_only_all_actions_false", "findings": [], "reviewed_attestation_sha256": runner.sha256(fresh_raw), "reviewer": "independent_codex_reviewer_popper", "schema_version": "1.0", "severity_counts": {"P0": 0, "P1": 0, "P2": 0, "P3": 0}, "verdict": "pass_for_exact_v4_attempt_namespace_only"}
    review_raw = runner.canonical_bytes(fresh_review)
    runtime_review_raw = b"runtime-review\n"
    bound = {"fresh_namespace_attestation": runner.sha256(fresh_raw), "fresh_namespace_review": runner.sha256(review_raw), "module_execution_use_authorization": runner.sha256(module_raw), "runner_design_owner_acceptance": runner.DESIGN_ACCEPTANCE_SHA256, "runner_design_review": runner.DESIGN_REVIEW_SHA256, "runner_implementation_review": implementation_sha, "runtime_identity": runtime_sha, "runtime_identity_review": runner.sha256(runtime_review_raw), "source_outcome_snapshot": runner.SOURCE_SNAPSHOT_SHA256}
    authorization = {"artifact": "PMO1_phase_A_v4_one_attempt_owner_authorization", "attempt_id": attempt, "authority": {"allocation": False, "deployment": False, "historical_phase_A_one_attempt": True, "orders": False, "phase_B": False, "phase_C": False, "trades": False}, "bound_hashes": bound, "owner_profile_id": runner.OWNER_PROFILE_ID, "schema_version": "1.0", "status": "accepted_one_exact_phase_A_v4_research_attempt"}
    paths = {}
    for name, raw in (("module", module_raw), ("fresh", fresh_raw), ("fresh-review", review_raw), ("runtime-review", runtime_review_raw), ("attempt", runner.canonical_bytes(authorization))):
        path = tmp_path / name
        path.write_bytes(raw); path.chmod(0o644); paths[name] = path
    monkeypatch.setattr(runner, "MODULE_AUTHORIZATION", paths["module"])
    monkeypatch.setattr(runner, "FRESH_ATTESTATION", paths["fresh"])
    monkeypatch.setattr(runner, "FRESH_REVIEW", paths["fresh-review"])
    monkeypatch.setattr(runner, "RUNTIME_REVIEW", paths["runtime-review"])
    monkeypatch.setattr(runner, "ATTEMPT_AUTHORIZATION", paths["attempt"])
    return implementation_sha, runtime_sha


def test_execution_gates_require_exact_authorities_hashes_and_timestamp(tmp_path, monkeypatch):
    implementation_sha, runtime_sha = _install_execution_gates(tmp_path, monkeypatch)
    attempt, _module, _authorization, checked = runner.validate_execution_gates(implementation_sha, runtime_sha)
    assert attempt and checked.tzinfo == timezone.utc
    implementation_sha, runtime_sha = _install_execution_gates(tmp_path / "bad-authority", monkeypatch, module_authority="wrong")
    with pytest.raises(runner.PMO1PhaseARunnerError, match="module authorization"):
        runner.validate_execution_gates(implementation_sha, runtime_sha)


def test_execution_gate_rejects_nonexact_timestamp_grammar(tmp_path, monkeypatch):
    implementation_sha, runtime_sha = _install_execution_gates(tmp_path, monkeypatch, timestamp="2026-08-12T00:00:00+00:00")
    with pytest.raises(runner.PMO1PhaseARunnerError, match="timestamp grammar"):
        runner.validate_execution_gates(implementation_sha, runtime_sha)


def test_no_replace_publication_is_idempotent_and_tamper_closed(tmp_path):
    pending, final = tmp_path / ".x.pending", tmp_path / "x"
    runner.publish_no_replace(pending, final, b"value")
    assert final.read_bytes() == b"value" and not pending.exists()
    runner.publish_no_replace(pending, final, b"value")
    final.write_bytes(b"tampered")
    with pytest.raises(runner.PMO1PhaseARunnerError):
        runner.publish_no_replace(pending, final, b"value")


def test_fresh_namespace_uses_only_exact_paths(tmp_path, monkeypatch):
    root = tmp_path / "pmo1-phase-a-v4"
    root.mkdir(mode=0o700)
    absent = (root / "a", root / "b")
    monkeypatch.setattr(runner, "PRIVATE_ROOT", root)
    monkeypatch.setattr(runner, "ALL_OUTPUT_PATHS", absent)
    runner.validate_fresh_namespace()
    absent[1].write_bytes(b"occupied")
    with pytest.raises(runner.PMO1PhaseARunnerError, match="not empty"):
        runner.validate_fresh_namespace()
    absent[1].unlink()
    (root / "unexpected").write_bytes(b"occupied")
    with pytest.raises(runner.PMO1PhaseARunnerError, match="not empty"):
        runner.validate_fresh_namespace()


def test_v2_private_root_requires_exact_nofollow_directory_mode(tmp_path, monkeypatch):
    root = tmp_path / "pmo1-phase-a-v4"
    monkeypatch.setattr(runner, "PRIVATE_ROOT", root)
    with pytest.raises(runner.PMO1PhaseARunnerError, match="unavailable"):
        runner.validate_private_root()
    root.mkdir(mode=0o700)
    runner.validate_private_root()
    root.chmod(0o755)
    with pytest.raises(runner.PMO1PhaseARunnerError, match="differs"):
        runner.validate_private_root()
    root.rmdir()
    target = tmp_path / "target"
    target.mkdir(mode=0o700)
    root.symlink_to(target, target_is_directory=True)
    with pytest.raises(runner.PMO1PhaseARunnerError, match="differs"):
        runner.validate_private_root()
    root.unlink()
    root.write_bytes(b"not a directory")
    root.chmod(0o700)
    with pytest.raises(runner.PMO1PhaseARunnerError, match="differs"):
        runner.validate_private_root()


def test_v3_private_root_rejects_wrong_owner_and_identity_drift(tmp_path, monkeypatch):
    root = tmp_path / "pmo1-phase-a-v4"
    root.mkdir(mode=0o700)
    monkeypatch.setattr(runner, "PRIVATE_ROOT", root)
    actual_uid = os.getuid()
    monkeypatch.setattr(runner.os, "getuid", lambda: actual_uid + 1)
    with pytest.raises(runner.PMO1PhaseARunnerError, match="differs"):
        runner.validate_private_root()
    monkeypatch.setattr(runner.os, "getuid", lambda: actual_uid)
    original_stat = runner.os.stat

    def drifted_stat(path, *args, **kwargs):
        info = original_stat(path, *args, **kwargs)
        if kwargs.get("dir_fd") is not None and kwargs.get("follow_symlinks") is False and path == root.name:
            fields = list(info)
            fields[1] += 1
            return os.stat_result(fields)
        return info

    monkeypatch.setattr(runner.os, "stat", drifted_stat)
    with pytest.raises(runner.PMO1PhaseARunnerError, match="differs"):
        runner.validate_private_root()


def test_exclusive_write_rejects_zero_progress(tmp_path, monkeypatch):
    target = tmp_path / "output"
    monkeypatch.setattr(runner.os, "write", lambda _descriptor, _raw: 0)
    with pytest.raises(runner.PMO1PhaseARunnerError, match="no progress"):
        runner._write_exclusive(target, b"value")


def test_anchored_replace_closes_source_when_destination_open_fails(tmp_path, monkeypatch):
    source_parent = os.open(tmp_path, os.O_RDONLY | os.O_DIRECTORY)
    calls = []

    def parent(path):
        calls.append(path)
        if len(calls) == 1:
            return source_parent, "source"
        raise runner.PMO1PhaseARunnerError("destination rejected")

    closed = []
    original_close = os.close
    monkeypatch.setattr(runner, "_open_parent_anchored", parent)
    monkeypatch.setattr(runner.os, "close", lambda descriptor: closed.append(descriptor) or original_close(descriptor))
    with pytest.raises(runner.PMO1PhaseARunnerError, match="destination rejected"):
        runner._replace_anchored(tmp_path / "source", tmp_path / "destination")
    assert closed == [source_parent]


def test_v2_root_failure_precedes_state_read_creation_and_preserves_v1(tmp_path, monkeypatch):
    v1_state = tmp_path / "pmo1-phase-a-v1.run-state.json"
    v1_raw = b"terminal-v1-evidence\n"
    v1_state.write_bytes(v1_raw)
    state = tmp_path / "pmo1-phase-a-v4.run-state.json"
    state.write_bytes(b"must-not-be-read\n")
    monkeypatch.setattr(runner, "V1_TERMINAL_STATE", v1_state)
    monkeypatch.setattr(runner, "STATE_PATH", state)
    monkeypatch.setattr(runner, "STATE_NEXT", tmp_path / ".v2.next")
    monkeypatch.setattr(runner, "PRIVATE_ROOT", tmp_path / "absent-v2-root")
    monkeypatch.setattr(runner, "validate_public_governance", lambda: None)
    files = {runner.relative_path(path): str(index + 1) * 64 for index, path in enumerate(runner.IMPLEMENTATION_PATHS)}
    monkeypatch.setattr(runner, "implementation_files", lambda: files)
    monkeypatch.setattr(runner, "require_implementation_review", lambda _files: "6" * 64)
    monkeypatch.setattr(runner, "validate_runtime_identity", lambda: ({}, "7" * 64))
    monkeypatch.setattr(runner, "validate_execution_gates", lambda *_args: ("8" * 64, "9" * 64, "a" * 64, datetime.now(timezone.utc)))
    monkeypatch.setattr(runner, "attest_current_process", lambda _runtime: None)
    monkeypatch.setattr(runner, "authenticate_runtime_tree", lambda: None)
    monkeypatch.setattr(runner, "load_state", lambda: (_ for _ in ()).throw(AssertionError("state read")))
    monkeypatch.setattr(runner, "cas_state", lambda *_args: (_ for _ in ()).throw(AssertionError("state write")))
    with pytest.raises(runner.PMO1PhaseARunnerError, match="root is unavailable"):
        runner.main()
    assert v1_state.read_bytes() == v1_raw
    assert state.read_bytes() == b"must-not-be-read\n"


def test_runtime_process_requires_exact_executable_argv_version_and_flags(monkeypatch):
    executable = {"bytes": 1, "sha256": "a" * 64}
    monkeypatch.setattr(runner.sys, "executable", "/wrong")
    with pytest.raises(runner.PMO1PhaseARunnerError, match="process attestation"):
        runner.attest_current_process({"executable": executable})


def test_main_fails_before_private_access_when_governance_gate_fails(monkeypatch):
    private_opens = []
    monkeypatch.setattr(runner, "validate_public_governance", lambda: (_ for _ in ()).throw(runner.PMO1PhaseARunnerError("gate")))
    monkeypatch.setattr(runner, "read_bound", lambda path, **kwargs: private_opens.append(path))
    with pytest.raises(runner.PMO1PhaseARunnerError, match="gate"):
        runner.main()
    assert private_opens == []


def test_stale_freshness_after_consumption_terminalizes_as_authorization_gate(tmp_path, monkeypatch):
    state_path, next_path = tmp_path / "state.json", tmp_path / "state.next"
    monkeypatch.setattr(runner, "STATE_PATH", state_path)
    monkeypatch.setattr(runner, "STATE_NEXT", next_path)
    monkeypatch.setattr(runner, "validate_public_governance", lambda: None)
    files = {runner.relative_path(path): str(index + 1) * 64 for index, path in enumerate(runner.IMPLEMENTATION_PATHS)}
    monkeypatch.setattr(runner, "implementation_files", lambda: files)
    monkeypatch.setattr(runner, "require_implementation_review", lambda _files: "6" * 64)
    monkeypatch.setattr(runner, "validate_runtime_identity", lambda: ({}, "7" * 64))
    monkeypatch.setattr(runner, "validate_execution_gates", lambda *_args: ("8" * 64, "9" * 64, "a" * 64, datetime.now(timezone.utc)))
    monkeypatch.setattr(runner, "attest_current_process", lambda _runtime: None)
    monkeypatch.setattr(runner, "authenticate_runtime_tree", lambda: None)
    monkeypatch.setattr(runner, "validate_private_root", lambda: None)
    monkeypatch.setattr(runner, "validate_fresh_namespace", lambda: None)
    monkeypatch.setattr(runner, "require_freshness", lambda _checked: (_ for _ in ()).throw(runner.PMO1PhaseARunnerError("stale")))
    with pytest.raises(runner.PMO1PhaseARunnerError, match="stale"):
        runner.main()
    failed = runner.parse_canonical(state_path.read_bytes())
    assert failed["state"] == "FAILED_AFTER_ACCESS"
    assert failed["failure_code"] == "AUTHORIZATION_GATE"


def test_public_governance_mismatch_precedes_private_access(monkeypatch):
    first = runner.PUBLIC_GOVERNANCE[0]
    monkeypatch.setattr(runner, "PUBLIC_GOVERNANCE", ((first[0], "0" * 64), *runner.PUBLIC_GOVERNANCE[1:]))
    with pytest.raises(runner.PMO1PhaseARunnerError, match="authentication"):
        runner.validate_public_governance()


def test_attempt_identity_uses_exact_five_bound_hashes():
    hashes = [runner.V7_PATCH_SHA256, "a" * 64, runner.FEATURE_PANEL_SHA256, runner.SOURCE_SNAPSHOT_SHA256, runner.ANCHOR_ACCEPTANCE_SHA256]
    assert runner.kernel.attempt_id(hashes) == runner.sha256(runner.canonical_bytes(hashes))


def test_public_constants_have_zero_investment_authority():
    assert runner.ZERO_AUTHORITY["allocation"] is False
    assert runner.ZERO_AUTHORITY["deployment"] is False
    assert runner.ZERO_AUTHORITY["orders"] is False
    assert runner.ZERO_AUTHORITY["trades"] is False
    assert runner.STATE_AUTHORITY["active_weight"] == 0


def test_implementation_file_set_is_exact_six():
    assert [str(path.relative_to(runner.ROOT)) for path in runner.IMPLEMENTATION_PATHS] == [
        "services/api/app/fund_policy/pmo1_phase_a_kernel_v2.py",
        "services/api/app/fund_policy/pmo1_phase_a_runner_v4.py",
        "services/api/scripts/run_pmo1_phase_a_v4.py",
        "services/api/tests/test_pmo1_phase_a_kernel_v2.py",
        "services/api/tests/test_pmo1_phase_a_runner_v4.py",
        "services/api/tests/test_run_pmo1_phase_a_v4.py",
    ]


def test_fixed_paths_are_absolute_and_argv_is_singleton_contract():
    assert runner.ROOT == runner.ROOT.resolve()
    assert runner.RUNTIME_EXECUTABLE == runner.ROOT / "services/api/.fund-runtime/cpython-3.13.12/bin/python3.13"
    assert runner.RUNNER_SCRIPT == runner.ROOT / "services/api/scripts/run_pmo1_phase_a_v4.py"
    assert ".." not in runner.RUNTIME_EXECUTABLE.parts
    assert runner.PRIVATE_ROOT == runner.OWNER_ROOT / "pmo1-phase-a-v4"
    assert runner.STATE_PATH == runner.OWNER_ROOT / "pmo1-phase-a-v4.run-state.json"
    assert runner.V1_TERMINAL_STATE == runner.OWNER_ROOT / "pmo1-phase-a-v1.run-state.json"
    assert runner.V1_TERMINAL_STATE not in runner.ALL_OUTPUT_PATHS


def test_protected_counters_are_exact_seven_integer_zeros():
    assert len(runner.PROTECTED_COUNTERS) == 7
    assert all(type(value) is int and value == 0 for value in runner.PROTECTED_COUNTERS.values())


def test_feature_array_rejects_missing_comma_between_valid_objects():
    item = runner.canonical_bytes(_feature("2023-09-30", "M_growth_INDPRO"))[:-1]
    raw = b"[" + item * 908 + b"]\n"
    with pytest.raises(runner.PMO1PhaseARunnerError, match="separator"):
        runner.selective_feature_rows(raw)


def _full_synthetic_results(attempt="a" * 64, snapshot_sha="b" * 64):
    origins = []
    current = date(2007, 9, 30)
    while current <= date(2023, 8, 31):
        origins.append(current)
        current = kernel._month_end(kernel._month_shift((current.year, current.month), 1))
    outcomes = {}
    features = []
    modules = ("M_growth_INDPRO", "M_inflation_CPI", "M_credit_HYOAS", "M_real_yield")
    for claim in kernel.CLAIMS:
        for index, origin in enumerate(origins):
            reference = (origin.year, origin.month)
            resolution = kernel._month_end(kernel._month_shift(reference, 12)) + timedelta(days=120)
            outcomes[(claim, origin.isoformat())] = kernel.ClaimOutcome(claim, reference, 0.0, float(index % 2), index % 2, resolution)
    for index, origin in enumerate(origins):
        for module in modules:
            abstain = module == "M_credit_HYOAS"
            features.append({"component_identity_hash": None, "module_id": module, "origin": origin.isoformat(), "reference_period": None if abstain else [origin.year, origin.month], "status": "ABSTAIN" if abstain else "AVAILABLE", "value": None if abstain else str(index + 1)})
    return runner.build_results(features, outcomes, attempt, snapshot_sha)


def _underpowered_credit_results():
    origins = []
    current = date(2007, 9, 30)
    while current <= date(2023, 8, 31):
        origins.append(current)
        current = kernel._month_end(kernel._month_shift((current.year, current.month), 1))
    outcomes = {}
    features = []
    modules = ("M_growth_INDPRO", "M_inflation_CPI", "M_credit_HYOAS", "M_real_yield")
    for claim in kernel.CLAIMS:
        for index, origin in enumerate(origins):
            reference = (origin.year, origin.month)
            resolution = kernel._month_end(kernel._month_shift(reference, 12)) + timedelta(days=120)
            if claim == "credit_wider" and origin != date(2021, 9, 30):
                outcomes[(claim, origin.isoformat())] = None
            else:
                outcomes[(claim, origin.isoformat())] = kernel.ClaimOutcome(claim, reference, 0.0, float(index % 2), index % 2, resolution)
    for index, origin in enumerate(origins):
        for module in modules:
            abstain = module == "M_credit_HYOAS"
            features.append({"component_identity_hash": None, "module_id": module, "origin": origin.isoformat(), "reference_period": None if abstain else [origin.year, origin.month], "status": "ABSTAIN" if abstain else "AVAILABLE", "value": None if abstain else str(index + 1)})
    return runner.build_results(features, outcomes, "c" * 64, "d" * 64)


def test_full_synthetic_result_construction_has_exact_cardinalities():
    result = _full_synthetic_results()
    assert len(result["candidate-status-panel.json"]["rows"]) == 864
    assert len(result["selected-forecast-panel.json"]["rows"]) == 288
    assert len(result["fitted-components.json"]["records"]) == 21
    records = result["fitted-components.json"]["records"]
    assert [item["fold_id"] for item in records[:7]] == ["F1"] * 7
    assert records[0]["claim"] == "growth_lower" and records[2]["claim"] == "inflation_higher"
    assert set(result["bootstrap-cell-results.json"]["cells"]) == set(kernel.CELL_ORDER)


def test_underpowered_credit_preserves_family_and_propagates_unscoreable_status():
    result = _underpowered_credit_results()
    candidate = result["candidate-status-panel.json"]["rows"]
    selected = result["selected-forecast-panel.json"]["rows"]
    cells = result["bootstrap-cell-results.json"]["cells"]
    unscoreable = [row for row in candidate if row["status"] == "UNSCOREABLE_CLIMATOLOGY"]
    assert len(candidate) == 864 and len(selected) == 288 and len(cells) == 12
    assert len(unscoreable) == 3
    assert {row["candidate_id"] for row in unscoreable} == set(kernel.CANDIDATES)
    assert all(row["claim"] == "credit_wider" and row["origin"] == "2021-09-30" and row["label"] in {0, 1} for row in unscoreable)
    assert all(row[key] is None for row in unscoreable for key in ("candidate_probability", "null_probability", "candidate_brier", "null_brier", "paired_skill"))
    selected_unscoreable = [row for row in selected if row["status"] == "UNSCOREABLE_CLIMATOLOGY"]
    assert len(selected_unscoreable) == 1 and selected_unscoreable[0]["claim"] == "credit_wider"
    for candidate_id in kernel.CANDIDATES:
        cell = cells[f"credit_wider__{candidate_id}"]
        assert cell["selectable"] is False and cell["raw_p"] == "1" and cell["mean_skill"] == "0"
    runner.validate_result_artifacts(result, "c" * 64, "d" * 64)


@pytest.mark.parametrize("status,label,probability", [
    ("PROBABILITY", 1, None),
    ("PROBABILITY", None, "0.5"),
    ("ABSTAIN", None, None),
    ("ABSTAIN", 1, "0.5"),
    ("UNSCOREABLE_CLIMATOLOGY", 1, "0.5"),
    ("UNRESOLVED_LABEL", None, "0.5"),
])
def test_selected_artifact_rejects_four_state_payload_drift(status, label, probability):
    result = _underpowered_credit_results()
    artifact = result["selected-forecast-panel.json"]
    artifact["rows"][0] = {**artifact["rows"][0], "status": status, "label": label, "probability": probability}
    with pytest.raises(runner.PMO1PhaseARunnerError, match="selected"):
        runner.validate_selected_artifact(artifact, "c" * 64, "d" * 64)


def test_no_private_data_tokens_enter_public_contract():
    public_names = runner.canonical_bytes({"authority": runner.ZERO_AUTHORITY}).decode("ascii")
    for forbidden in ("origin_measure", "target_measure", "feature_value", "candidate_probability"):
        assert forbidden not in public_names


def _install_synthetic_result_pending(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "ROOT", tmp_path)
    private = tmp_path / "private"
    private.mkdir()
    final_paths = tuple(private / name for name in runner.FINAL_NAMES)
    pending_paths = tuple(private / f".{name}.pending" for name in runner.FINAL_NAMES)
    monkeypatch.setattr(runner, "FINAL_PATHS", final_paths)
    monkeypatch.setattr(runner, "PENDING_PATHS", pending_paths)
    monkeypatch.setattr(runner, "FINAL_PATH_BY_NAME", dict(zip(runner.FINAL_NAMES, final_paths)))
    monkeypatch.setattr(runner, "PENDING_PATH_BY_NAME", dict(zip(runner.FINAL_NAMES, pending_paths)))
    monkeypatch.setattr(runner, "BOUND_PRIVATE_PATHS", {runner.relative_path(path): path for path in final_paths})
    monkeypatch.setattr(runner, "STATE_PATH", tmp_path / "state.json")
    monkeypatch.setattr(runner, "STATE_NEXT", tmp_path / ".state.next")
    monkeypatch.setattr(runner, "PUBLIC_RECEIPT", tmp_path / "receipt.json")
    monkeypatch.setattr(runner, "PUBLIC_PENDING", tmp_path / ".receipt.pending")
    base = _base()
    attempt = base["attempt_id"]
    snapshot_raw = runner.canonical_bytes({"synthetic_snapshot": True})
    snapshot_sha = runner.sha256(snapshot_raw)
    artifacts = _full_synthetic_results(attempt, snapshot_sha)
    raws = {runner.FINAL_NAMES[0]: snapshot_raw}
    raws.update({name: runner.canonical_bytes(artifacts[name]) for name in runner.FINAL_NAMES[1:5]})
    bindings = {runner.FINAL_NAMES[0]: runner._binding(final_paths[0], snapshot_raw)}
    for index, name in enumerate(runner.FINAL_NAMES[1:5], start=1):
        bindings[name] = runner._binding(final_paths[index], raws[name])
    manifest = {"artifact": "PMO1_phase_A_v4_private_manifest", "attempt_id": attempt, "contract_hashes": base["contract_hashes"], "implementation_hashes": base["implementation_hashes"], "input_hashes": base["input_hashes"], "private_files": {key: bindings[key] for key in sorted(bindings)}, "protected_access_counters": runner.PROTECTED_COUNTERS, "runtime_identity_sha256": base["runtime_identity_sha256"], "schema_version": "1.0", "selected_global_candidate": artifacts["_selection"]["selected"]}
    raws[runner.FINAL_NAMES[5]] = runner.canonical_bytes(manifest)
    bindings[runner.FINAL_NAMES[5]] = runner._binding(final_paths[5], raws[runner.FINAL_NAMES[5]])
    final_paths[0].write_bytes(snapshot_raw); final_paths[0].chmod(0o600)
    pending_paths[0].write_bytes(snapshot_raw); pending_paths[0].chmod(0o600)
    for index, name in enumerate(runner.FINAL_NAMES[1:], start=1):
        pending_paths[index].write_bytes(raws[name]); pending_paths[index].chmod(0o600)
    final_paths[1].write_bytes(raws[runner.FINAL_NAMES[1]]); final_paths[1].chmod(0o600)
    state = runner.state_value(base, "RESULT_PENDING", 0, attempt_consumed=True, result_files=bindings, snapshot_bytes=len(snapshot_raw), snapshot_sha256=snapshot_sha)
    state_raw = runner.canonical_bytes(state)
    runner.STATE_PATH.write_bytes(state_raw); runner.STATE_PATH.chmod(0o600)
    return state_raw, state, final_paths, pending_paths


def test_result_pending_recovery_publishes_manifest_last_and_completes(tmp_path, monkeypatch):
    state_raw, state, final_paths, pending_paths = _install_synthetic_result_pending(tmp_path, monkeypatch)
    published = []
    original = runner.publish_no_replace
    def observed(pending, final, raw):
        published.append(final.name)
        original(pending, final, raw)
    monkeypatch.setattr(runner, "publish_no_replace", observed)
    assert runner.advance_publication(state_raw, state) == 0
    complete = runner.parse_canonical(runner.STATE_PATH.read_bytes())
    assert complete["state"] == "COMPLETE"
    assert published[:6] == list(runner.FINAL_NAMES)
    assert published[-1] == "receipt.json"
    assert all(path.exists() for path in final_paths)
    assert all(not path.exists() for path in pending_paths)


@pytest.mark.parametrize("revision", [0, 1])
def test_public_pending_revision_restarts_complete_with_real_receipt(tmp_path, monkeypatch, revision):
    _result_raw, result, _final_paths, _pending_paths = _install_synthetic_result_pending(tmp_path, monkeypatch)
    for index in range(6):
        runner._complete_bound_publication(result["result_files"][runner.FINAL_NAMES[index]], runner.PENDING_PATHS[index], runner.FINAL_PATHS[index])
    public0 = runner.state_value(runner._state_base_from(result), "PUBLIC_PENDING", 0, attempt_consumed=True, result_files=result["result_files"], snapshot_bytes=result["snapshot_bytes"], snapshot_sha256=result["snapshot_sha256"])
    public0_raw = runner.canonical_bytes(public0)
    receipt_raw = runner.canonical_bytes(runner._public_receipt_from_results(result, runner.sha256(public0_raw)))
    runner.PUBLIC_PENDING.write_bytes(receipt_raw); runner.PUBLIC_PENDING.chmod(0o600)
    state = public0
    if revision == 1:
        state = runner.state_value(runner._state_base_from(result), "PUBLIC_PENDING", 1, attempt_consumed=True, public_receipt_bytes=len(receipt_raw), public_receipt_sha256=runner.sha256(receipt_raw), receipt_bound_run_state_sha256=runner.sha256(public0_raw), result_files=result["result_files"], snapshot_bytes=result["snapshot_bytes"], snapshot_sha256=result["snapshot_sha256"])
        runner.publish_no_replace(runner.PUBLIC_PENDING, runner.PUBLIC_RECEIPT, receipt_raw)
    runner.STATE_PATH.write_bytes(runner.canonical_bytes(state)); runner.STATE_PATH.chmod(0o600)
    assert runner.recover() == 0
    complete = runner.parse_canonical(runner.STATE_PATH.read_bytes())
    assert complete["state"] == "COMPLETE"
    assert runner.PUBLIC_RECEIPT.exists()


def test_constructed_public_receipt_has_no_private_values_and_rejects_authority_contradiction(tmp_path, monkeypatch):
    _raw, state, _final, _pending = _install_synthetic_result_pending(tmp_path, monkeypatch)
    for index in range(1, 6):
        runner.publish_no_replace(runner.PENDING_PATHS[index], runner.FINAL_PATHS[index], runner.PENDING_PATHS[index].read_bytes())
    receipt = runner._public_receipt_from_results(state, "d" * 64)
    assert receipt["availability_mask_hashes"] == runner.SEALED_MASKS
    assert receipt["artifact_hashes"]["preregistration_composite"] == runner.V7_PATCH_SHA256
    raw = runner.canonical_bytes(receipt)
    for forbidden in (b"origin_measure", b"target_measure", b"feature_value", b"candidate_probability"):
        assert forbidden not in raw
    contradictory = dict(receipt)
    contradictory["active_weight"] = 1
    with pytest.raises(kernel.PMO1PhaseAError):
        kernel.validate_public_payload(contradictory)

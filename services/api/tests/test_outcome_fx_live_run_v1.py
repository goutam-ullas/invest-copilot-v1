from __future__ import annotations

import base64
import ast
import inspect
import json
import os
import platform
import sys
from copy import deepcopy
from pathlib import Path

import pytest

from app.fund_policy import outcome_fx_live_run_v1 as live


def _activation():
    bindings = {key: "1" * 64 for key in live.PROPOSAL_BINDING_KEYS}
    bindings.update({
        "live_run_design_v3_sha256": live.DESIGN_SHA256,
        "live_run_design_v3_review_sha256": live.DESIGN_REVIEW_SHA256,
        "owner_construction_acceptance_sha256": live.CONSTRUCTION_ACCEPTANCE_SHA256,
    })
    proposal = {
        "schema_version": "1.0", "artifact": "stage3_outcome_FX_policy_v3_live_run_activation_proposal",
        "owner_profile_id": live.OWNER_PROFILE_ID, "run_id": live.RUN_ID,
        "bindings": bindings, "authorization": dict(live.RUN_AUTHORITY),
    }
    proposal_hash = live._hash_object(proposal)
    acceptance = {
        "schema_version": "1.0", "artifact": "stage3_outcome_FX_policy_v3_live_run_owner_acceptance",
        "owner_profile_id": live.OWNER_PROFILE_ID, "owner_identity": live.OWNER_IDENTITY,
        "run_id": live.RUN_ID,
        "accepted_proposal": {"path": "proposal.json", "sha256": proposal_hash},
        "owner_statement": f"I accept {proposal_hash} for one bounded FX database reconciliation run",
        "authorization": dict(live.RUN_AUTHORITY),
    }
    return proposal, acceptance, bindings, proposal_hash


def _pair(name, ordinal, *, sql=False, outcome="SUCCESS"):
    common = {"class" if sql else "operation": name}
    if sql:
        common["statement_template_sha256"] = "2" * 64
    return [
        {"ordinal": ordinal, **common, "phase": "ATTEMPT", "outcome": "PENDING"},
        {"ordinal": ordinal + 1, **common, "phase": "RESULT", "outcome": outcome},
    ]


def _frozen_sql_records(*, failed_class=None):
    records = []
    for digest in live.SQL_TEMPLATE_SEQUENCE:
        sql_class = live.SQL_TEMPLATE_REGISTRY[digest][0]
        records.extend([
            {"ordinal": len(records) + 1, "class": sql_class, "statement_template_sha256": digest, "phase": "ATTEMPT", "outcome": "PENDING"},
            {"ordinal": len(records) + 2, "class": sql_class, "statement_template_sha256": digest, "phase": "RESULT", "outcome": "FAILURE" if sql_class == failed_class else "SUCCESS"},
        ])
        if sql_class == failed_class: break
    return records


def _state(name, generation, prior=live.ZERO_HASH, terminal=live.ZERO_HASH):
    return {
        "schema_version": "1.0", "artifact": "stage3_outcome_FX_policy_v3_live_run_state",
        "owner_profile_id": live.OWNER_PROFILE_ID, "run_id": live.RUN_ID,
        "activation_proposal_sha256": "1" * 64, "owner_run_acceptance_sha256": "2" * 64,
        "implementation_sha256": "3" * 64, "state": name, "generation": generation,
        "prior_state_sha256": prior, "terminal_artifact_sha256": terminal,
    }


def _receipt(success=True):
    authority = {key: False for key in live.TERMINAL_AUTHORITY_KEYS}
    authority["run_execution_completed"] = success
    value = {
        "schema_version": "1.0",
        "artifact": "stage3_outcome_FX_policy_v3_completed_receipt" if success else "stage3_outcome_FX_policy_v3_failed_receipt",
        "owner_profile_id": live.OWNER_PROFILE_ID, "run_id": live.RUN_ID,
        "activation_proposal_sha256": "1" * 64, "owner_run_acceptance_sha256": "2" * 64,
        "implementation_review_sha256": "3" * 64,
        "terminal_state": "COMPLETED" if success else "FAILED_TERMINAL", "authority": authority,
    }
    if success:
        value.update(sealed_envelope_commitment="4" * 64, command_class_counts={name: (1 if name == "ENDPOINT_VALUE_QUERY" else 0) for name in live.SQL_CLASSES})
    else:
        value["failure_class"] = "TRANSACTION_FAILURE"
    return value


def _review():
    return {
        "schema_version": "1.0",
        "artifact": "stage3_outcome_FX_policy_v3_live_run_v10_implementation_independent_review",
        "as_of_date": "2026-08-09", "owner_profile_id": live.OWNER_PROFILE_ID,
        "review_mode": "process_separated_independent_adversarial_implementation_review",
        "reviewed_files": {
            "implementation": {"path": "services/api/app/fund_policy/outcome_fx_live_run_v1.py", "sha256": "1" * 64},
            "tests": {"path": "services/api/tests/test_outcome_fx_live_run_v1.py", "sha256": "2" * 64},
        },
        "bindings": {
            "design": {"path": live.DESIGN_PATH.relative_to(live.REPO_ROOT).as_posix(), "sha256": live.DESIGN_SHA256},
            "design_review": {"path": live.DESIGN_REVIEW_PATH.relative_to(live.REPO_ROOT).as_posix(), "sha256": live.DESIGN_REVIEW_SHA256},
            "owner_construction_acceptance": {"path": live.CONSTRUCTION_ACCEPTANCE_PATH.relative_to(live.REPO_ROOT).as_posix(), "sha256": live.CONSTRUCTION_ACCEPTANCE_SHA256},
            "dependency_contract": {"path": live.DEPENDENCY_CONTRACT_PATH.relative_to(live.REPO_ROOT).as_posix(), "sha256": "3" * 64},
        },
        "findings": [], "severity_counts": {"P0": 0, "P1": 0, "P2": 0, "P3": 0},
        "disposition": {"clean": True, "eligible_for_activation_proposal": True, "database_run_authorized": False},
        "authority": {
            "implementation_review_record": True, "activation_proposal": False,
            "database_or_private_value_query": False, "reconciliation_execution": False,
            "PIT_use": False, "feature_construction": False, "calibration": False,
            "selection": False, "admission": False, "allocation": False,
            "deployment": False, "orders": False, "trades": False,
        },
    }


class _FakeEvents:
    def __init__(self): self.callbacks = {}
    def listens_for(self, target, name, **kwargs):
        del kwargs
        def decorator(callback):
            self.callbacks[(id(target), name)] = callback
            return callback
        return decorator
    def call(self, target, name, *args):
        callback = self.callbacks.get((id(target), name))
        return callback(*args) if callback is not None else None


class _FakeResult:
    def __init__(self, scalar=None, rows=None): self.scalar_value, self.rows = scalar, list(rows or [])
    def scalar_one(self): return self.scalar_value
    def mappings(self): return iter(self.rows)


class _FakeEngine:
    def __init__(self, events, *, fail_operation=None, fail_sql=None, snapshot_value="100:200:150"):
        self.events, self.fail_sql, self.snapshot_value = events, fail_sql, snapshot_value
        self.fail_operations = set(fail_operation) if isinstance(fail_operation, (set, tuple, list)) else ({fail_operation} if fail_operation else set())
        self.pool = self._Pool(self)
        self.dialect = self._Dialect(self)
    def fails(self, operation): return operation in self.fail_operations
    class _Pool:
        def __init__(self, engine): self.engine = engine
    class _RawConnection:
        def __init__(self, engine): self.engine, self.closed = engine, False
        def close(self):
            if self.engine.fails("POOL_INVALIDATE"): raise RuntimeError("synthetic")
            self.closed = True
    class _Dialect:
        def __init__(self, engine):
            self.engine = engine
            class DBAPI:
                @staticmethod
                def connect(*args, **kwargs):
                    del args, kwargs
                    if engine.fails("DRIVER_CONNECT"): raise RuntimeError("synthetic")
                    return _FakeEngine._RawConnection(engine)
            self.dbapi = DBAPI
    def connect(self):
        callback = self.events.callbacks[(id(self.dialect), "do_connect")]
        raw = callback(self.dialect, object(), (), {})
        if self.fails("POOL_CHECKOUT"): raise RuntimeError("synthetic")
        self.events.call(self.pool, "checkout", raw, object(), object())
        return self._Connection(self, raw)
    def dispose(self):
        if self.fails("ENGINE_DISPOSE"): raise RuntimeError("synthetic")
    class _Connection:
        def __init__(self, engine, raw): self.engine, self.raw = engine, raw
        def execution_options(self, **kwargs):
            del kwargs
            if self.engine.fails("POST_CHECKOUT_SETUP"): raise RuntimeError("synthetic")
            return self
        def begin(self):
            if self.engine.fails("TRANSACTION_BEGIN"): raise RuntimeError("synthetic")
            return _FakeEngine._Transaction(self.engine)
        def execute(self, statement, parameters):
            del parameters
            options = dict(statement._execution_options)
            context = type("Context", (), {"execution_options": options})()
            self.engine.events.call(self.engine, "before_cursor_execute", self, object(), str(statement), {}, context, False)
            sql_class = live.classify_sql_template(options["fx_template_sha256"], options["fx_statement_template"])
            if self.engine.fail_sql == sql_class:
                self.engine.events.call(self.engine, "handle_error", object())
                raise RuntimeError("synthetic")
            self.engine.events.call(self.engine, "after_cursor_execute", self, object(), str(statement), {}, context, False)
            scalar = {
                "TRANSACTION_CHARACTERISTIC_VERIFY": "repeatable read" if "isolation" in options["fx_statement_template"] else "on",
                "SNAPSHOT_IDENTITY": self.engine.snapshot_value, "SCHEMA_INTROSPECTION": "fund_macro_vintage_manifests",
                "STORED_MANIFEST_LOAD": {"manifest_hash": live.MANIFEST_HASH, "research_profile_id": live.PROFILE_ID, "source_id": live.SOURCE_ID, "as_of_timestamp": live.CUTOFF, "series_ids": [live.SERIES_ID]},
            }.get(sql_class)
            return _FakeResult(scalar=scalar, rows=[])
        def close(self):
            if self.engine.fails("CONNECTION_CLOSE"): raise RuntimeError("synthetic")
            if not self.engine.fails("POOL_CHECKIN"): self.engine.events.call(self.engine.pool, "checkin", self.raw, object())
        def invalidate(self):
            self.raw.close()
    class _Transaction:
        def __init__(self, engine): self.engine = engine
        def commit(self):
            if self.engine.fails("TRANSACTION_COMMIT"): raise RuntimeError("synthetic")
        def rollback(self):
            if self.engine.fails("TRANSACTION_ROLLBACK"): raise RuntimeError("synthetic")


def _install_fake_run(monkeypatch, tmp_path, *, fail_operation=None, fail_sql=None, snapshot_value="100:200:150"):
    proposal_hash, acceptance_hash = "a" * 64, "b" * 64
    bindings = {key: "c" * 64 for key in live.PROPOSAL_BINDING_KEYS}
    bindings["implementation_sha256"] = "d" * 64
    bindings["implementation_review_sha256"] = "e" * 64
    monkeypatch.setattr(live, "validate_construction_governance", lambda: None)
    anchors = [f"{2010 + index // 12:04d}-{index % 12 + 1:02d}-01" for index in range(183)]
    anchor = {"deterministic_replay": {"anchor_dates": anchors}, "sample_assessment": {"joint_anchor_count": 183}}
    monkeypatch.setattr(live, "_load_validated_activation_pair", lambda: ({}, {}, bindings, anchor))
    monkeypatch.setattr(live, "ACTIVATION_PROPOSAL_SHA256", proposal_hash)
    monkeypatch.setattr(live, "OWNER_RUN_ACCEPTANCE_SHA256", acceptance_hash)
    root = tmp_path / "private"
    monkeypatch.setattr(live, "PRIVATE_ROOT", root)
    for name, filename in (("LOCK_PATH", "run.lock"), ("STATE_PATH", "state.json"), ("PRIVATE_ENVELOPE_PATH", "private-envelope.json"), ("PRIVATE_FAILURE_EVIDENCE_PATH", "private-failure-evidence.json"), ("COMPLETED_RECEIPT_PATH", "completed-receipt.json"), ("FAILED_RECEIPT_PATH", "failed-receipt.json"), ("RECOVERY_RECEIPT_PATH", "recovery-failure-receipt.json"), ("RECOVERY_RECEIPT_STAGING_PATH", "recovery-failure-receipt.next"), ("FAILED_TERMINAL_COMMITMENT_PATH", "failed-terminal-commitment.json"), ("FAILED_TERMINAL_COMMITMENT_STAGING_PATH", "failed-terminal-commitment.next"), ("RECOVERY_SUCCESSOR_STAGING_PATH", "recovery-receipt-successor.next"), ("PRIVATE_EVIDENCE_SUCCESSOR_STAGING_PATH", "private-evidence-successor.next"), ("ABSENCE_PROOF_STAGING_PATH", "cleanup-absence-proof.next")):
        monkeypatch.setattr(live, name, root / filename)
    monkeypatch.setattr(live, "RECOVERY_RECEIPTS_DIR", root / "recovery-receipts")
    monkeypatch.setattr(live, "PRIVATE_FAILURE_EVIDENCE_DIR", root / "private-failure-evidence")
    monkeypatch.setattr(live, "CLEANUP_ABSENCE_PROOFS_DIR", root / "cleanup-absence-proofs")
    monkeypatch.setattr(live.os, "environ", {"DATABASE_URL": "synthetic://"})
    events = _FakeEvents(); engine = _FakeEngine(events, fail_operation=fail_operation, fail_sql=fail_sql, snapshot_value=snapshot_value)
    monkeypatch.setattr(live, "_event", events)
    requested_failures = set(fail_operation) if isinstance(fail_operation, (set, tuple, list)) else {fail_operation}
    if "ENGINE_CREATE" in requested_failures: monkeypatch.setattr(live, "_create_engine", lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("synthetic")))
    else: monkeypatch.setattr(live, "_create_engine", lambda *args, **kwargs: engine)
    monkeypatch.setattr(live._manifest_module, "verify_vintage_manifest", lambda connection, manifest: dict(live.MANIFEST_VERIFICATION))
    def kernel(rows, *, endpoint_dates, snapshot_id):
        del rows
        query_parameters = {"research_profile_id": live.PROFILE_ID, "source_registry_hash": live.REGISTRY_HASH, "source_id": live.SOURCE_ID, "series_id": live.SERIES_ID, "observation_dates": list(endpoint_dates), "manifest_cutoff": live.CUTOFF}
        proof = {key: "f" * 64 for key in live.PROOF_KEYS}
        proof.update({"complete_candidate_count": 1, "latest_available_at_count": 1, "winning_revision_row_count": 1, "distinct_revision_id_count_at_latest_available_at": 1, "selected_revision_id": "synthetic", "selected_available_at": "2020-01-01T00:00:00.000000+00:00", "selected_retrieved_at": "2020-01-01T00:00:00.000000+00:00", "query_parameters": query_parameters, "manifest_hash": live.MANIFEST_HASH, "manifest_dataset_hash": live.DATASET_HASH, "manifest_row_count": live.MANIFEST_ROW_COUNT, "manifest_verification_result_hash": live._hash_object(live.MANIFEST_VERIFICATION), "query_contract_hash": live.ENDPOINT_QUERY_SHA256, "manifest_cutoff": live.CUTOFF, "execution_contract_hash": live._hash_object({"query_contract_hash": live.ENDPOINT_QUERY_SHA256, "query_parameters": query_parameters, "manifest_verification": live.MANIFEST_VERIFICATION, "snapshot_id": snapshot_id}), "transaction_snapshot_hash": live._hash_object({"snapshot_id": snapshot_id, "isolation": "repeatable read", "read_only": "on"})})
        return {value: {"value": "1.1", "proof": deepcopy(proof)} for value in endpoint_dates}
    monkeypatch.setattr(live._kernel_module, "evaluate_synthetic_complete_universe_v8", kernel)
    return root


def _only_content_artifact(directory):
    entries = list(directory.iterdir())
    assert len(entries) == 1
    return entries[0], json.loads(entries[0].read_bytes())


def test_exact_governance_chain_and_active_manifest_resolve():
    live.validate_construction_governance()
    design = live._load_exact_json(live.DESIGN_PATH, live.DESIGN_SHA256, "design")
    assert len(live.validate_active_manifest(design)) == 20


def test_entrypoint_is_argument_free_and_hard_closes_before_operational_surfaces(monkeypatch):
    assert tuple(inspect.signature(live.execute_authorized_run).parameters) == ()
    events = []
    monkeypatch.setattr(live, "validate_construction_governance", lambda: events.append("governance"))
    monkeypatch.setattr(live, "ACTIVATION_PROPOSAL_SHA256", None)
    with pytest.raises(live.FXRunActivationClosed, match="activation is absent"):
        live.execute_authorized_run()
    assert events == []
    assert not live.PRIVATE_ROOT.exists()


def test_proposal_is_loaded_before_separate_acceptance(monkeypatch):
    events = []
    monkeypatch.setattr(live, "ACTIVATION_PROPOSAL_SHA256", "1" * 64)
    monkeypatch.setattr(live, "OWNER_RUN_ACCEPTANCE_SHA256", "2" * 64)
    monkeypatch.setattr(Path, "is_file", lambda self: True)
    def reject_proposal(path, expected_hash, label):
        events.append(label)
        raise ValueError("proposal rejected")
    monkeypatch.setattr(live, "_load_exact_json", reject_proposal)
    with pytest.raises(ValueError, match="proposal rejected"):
        live._load_validated_activation_pair()
    assert events == ["activation proposal"]


def test_activation_failure_precedes_lock_environment_engine_and_database(monkeypatch):
    events = []
    monkeypatch.setattr(live, "validate_construction_governance", lambda: events.append("governance"))
    monkeypatch.setattr(live, "_load_validated_activation_pair", lambda: (_ for _ in ()).throw(live.FXRunActivationClosed("closed")))
    monkeypatch.setattr(live, "_prepare_private_root", lambda: events.append("lock"))
    monkeypatch.setattr(live, "_create_engine", lambda *args, **kwargs: events.append("engine"))
    with pytest.raises(live.FXRunActivationClosed): live.execute_authorized_run()
    assert events == []


def test_static_production_order_and_owned_database_surface():
    source = inspect.getsource(live.execute_authorized_run)
    ordered = [
        "_load_validated_activation_pair()", "_prepare_private_root()",
        "derive_endpoint_dates(anchor_manifest)",
        'os.environ.get("DATABASE_URL")', "_create_engine(database_url",
        'execute_frozen_sql("TRANSACTION_CONTROL", TRANSACTION_CONTROL_SQL)',
        'execute_frozen_sql("TRANSACTION_CHARACTERISTIC_VERIFY", ISOLATION_VERIFY_SQL)',
        "_manifest_module.verify_vintage_manifest(_ReplayConnection(rebuild_rows), stored_manifest)",
        'execute_frozen_sql("ENDPOINT_VALUE_QUERY", ENDPOINT_QUERY',
        "_kernel_module.evaluate_synthetic_complete_universe_v8(", "transaction.commit()",
        "connection.close()", "engine.dispose()", "_exclusive_write(PRIVATE_ENVELOPE_PATH",
        "_exclusive_write(COMPLETED_RECEIPT_PATH", "_cas_write(STATE_PATH, completed_state",
    ]
    positions = [source.index(token) for token in ordered]
    assert positions == sorted(positions)
    tree = ast.parse(inspect.getsource(live))
    create_calls = [node for node in ast.walk(tree) if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "_create_engine"]
    assert len(create_calls) == 1


def test_dynamic_file_and_clean_review_verification_precedes_lock_statically():
    loader = inspect.getsource(live._load_validated_activation_pair)
    ordered = [
        '"activation proposal"', '"owner run acceptance"',
        "validate_construction_governance()", '"anchor manifest"',
        "IMPLEMENTATION_PATH.read_bytes()", '"dependency contract"',
        '"implementation review"',
    ]
    positions = [loader.index(token) for token in ordered]
    assert positions == sorted(positions)
    runner = inspect.getsource(live.execute_authorized_run)
    assert runner.index("_load_validated_activation_pair()") < runner.index("_prepare_private_root()")


@pytest.mark.parametrize("attack", ["unknown", "changed", "uppercase", "endpoint_alias"])
def test_frozen_sql_classifier_fails_closed(attack):
    template = live.ENDPOINT_QUERY
    digest = live.ENDPOINT_QUERY_SHA256
    if attack == "unknown": digest = "9" * 64
    elif attack == "changed": template += " "
    elif attack == "uppercase": digest = digest.upper()
    else:
        digest = next(key for key, value in live.SQL_TEMPLATE_REGISTRY.items() if value[0] != "ENDPOINT_VALUE_QUERY")
    with pytest.raises(ValueError): live.classify_sql_template(digest, template)


def test_frozen_sql_registry_is_exact_and_endpoint_contract_bound():
    assert live.classify_sql_template(live.ENDPOINT_QUERY_SHA256, live.ENDPOINT_QUERY) == "ENDPOINT_VALUE_QUERY"
    assert set(value[0] for value in live.SQL_TEMPLATE_REGISTRY.values()) == set(live.SQL_CLASSES)
    assert len(live.SQL_TEMPLATE_REGISTRY) == 8


@pytest.mark.parametrize("attack", ["missing_second_characteristic", "swapped_templates", "extra_rebuild", "class_substitution"])
def test_sql_exact_template_multiplicity_attacks_fail(attack):
    records = _frozen_sql_records()
    if attack == "missing_second_characteristic": del records[4:6]
    elif attack == "swapped_templates":
        records[2]["statement_template_sha256"], records[4]["statement_template_sha256"] = records[4]["statement_template_sha256"], records[2]["statement_template_sha256"]
        records[3]["statement_template_sha256"], records[5]["statement_template_sha256"] = records[5]["statement_template_sha256"], records[3]["statement_template_sha256"]
    elif attack == "extra_rebuild":
        pair = deepcopy(records[12:14])
        for item in pair: item["ordinal"] += 2
        records[14:14] = pair
        for index, item in enumerate(records): item["ordinal"] = index + 1
    else: records[0]["class"] = records[1]["class"] = "MANIFEST_REBUILD"
    with pytest.raises(ValueError): live.validate_sql_ledger(records)


def test_uv_version_prefers_installed_metadata_without_subprocess(monkeypatch):
    monkeypatch.setattr(live.importlib.metadata, "version", lambda name: "0.9.7")
    monkeypatch.setattr(live.subprocess, "run", lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("subprocess used")))
    assert live._installed_uv_version() == "0.9.7"


def test_uv_version_bounded_fallback_is_exact_and_synthetic(monkeypatch):
    def absent(name): raise live.importlib.metadata.PackageNotFoundError(name)
    monkeypatch.setattr(live.importlib.metadata, "version", absent)
    monkeypatch.setattr(live.shutil, "which", lambda name: "/synthetic/bin/uv")
    result = type("Result", (), {"stdout": "uv 0.9.8\n"})()
    monkeypatch.setattr(live.subprocess, "run", lambda *args, **kwargs: result)
    assert live._installed_uv_version() == "0.9.8"


@pytest.mark.parametrize("attack", ["extra", "identity", "path", "hash", "binding", "finding", "severity", "disposition", "authority"])
def test_implementation_review_exact_schema_attacks_fail(attack):
    review = _review()
    if attack == "extra": review["extra"] = True
    elif attack == "identity": review["artifact"] = "other"
    elif attack == "path": review["reviewed_files"]["implementation"]["path"] = "other.py"
    elif attack == "hash": review["reviewed_files"]["tests"]["sha256"] = "9" * 64
    elif attack == "binding": review["bindings"]["design"]["sha256"] = "9" * 64
    elif attack == "finding": review["findings"] = [{"severity": "P3"}]
    elif attack == "severity": review["severity_counts"]["P3"] = 1
    elif attack == "disposition": review["disposition"]["database_run_authorized"] = True
    else: review["authority"]["database_or_private_value_query"] = True
    with pytest.raises(ValueError):
        live.validate_implementation_review(review, implementation_hash="1" * 64, tests_hash="2" * 64, dependency_hash="3" * 64)


def test_implementation_review_proposed_schema_is_accepted():
    live.validate_implementation_review(_review(), implementation_hash="1" * 64, tests_hash="2" * 64, dependency_hash="3" * 64)


@pytest.mark.parametrize("target", ["design", "review", "acceptance"])
def test_governance_hash_substitution_fails(tmp_path, monkeypatch, target):
    path_name = {"design": "DESIGN_PATH", "review": "DESIGN_REVIEW_PATH", "acceptance": "CONSTRUCTION_ACCEPTANCE_PATH"}[target]
    original = getattr(live, path_name)
    changed = tmp_path / "changed.json"
    changed.write_bytes(original.read_bytes() + b" ")
    monkeypatch.setattr(live, path_name, changed)
    with pytest.raises(ValueError, match="bytes differ"):
        live.validate_construction_governance()


def test_active_manifest_rejects_duplicate_missing_inactive_and_unknown_source():
    design = live._load_exact_json(
        live.REPO_ROOT / "docs/fund/stage3-outcome-FX-policy-v3-live-run-design-v10-2026-08-09.json",
        "a75ba9578df0d69d3f3551d88c84b4548550709c988f1a2c3b1a09080b987e01",
        "FX v10 active design",
    )
    for mutation in (
        lambda p: p["active_clause_manifest"]["clauses"].__setitem__(1, deepcopy(p["active_clause_manifest"]["clauses"][0])),
        lambda p: p["active_clause_manifest"]["clauses"][0].__setitem__("pointer", "/missing"),
        lambda p: p["active_clause_manifest"]["clauses"][0].__setitem__("pointer", "/anchor_derivation_v2"),
        lambda p: p["active_clause_manifest"]["clauses"][0].__setitem__("sha256", "9" * 64),
    ):
        changed = deepcopy(design); mutation(changed)
        with pytest.raises(ValueError):
            live.validate_active_manifest(changed)


@pytest.mark.parametrize("attack", ["proposal_extra", "proposal_id", "binding", "authority", "acceptance_extra", "owner", "path", "hash", "statement", "authority_mismatch"])
def test_split_activation_attacks_fail(attack):
    proposal, acceptance, bindings, proposal_hash = _activation()
    if attack == "proposal_extra": proposal["extra"] = True
    elif attack == "proposal_id": proposal["run_id"] = "other"
    elif attack == "binding": proposal["bindings"]["implementation_sha256"] = "x" * 64
    elif attack == "authority": proposal["authorization"]["trades"] = True
    elif attack == "acceptance_extra": acceptance["extra"] = True
    elif attack == "owner": acceptance["owner_identity"] = "contact@example.com"
    elif attack == "path": acceptance["accepted_proposal"]["path"] = "other.json"
    elif attack == "hash": acceptance["accepted_proposal"]["sha256"] = "9" * 64
    elif attack == "statement": acceptance["owner_statement"] = "accepted"
    else: acceptance["authorization"]["orders"] = True
    with pytest.raises(ValueError):
        live.validate_activation_pair(proposal, acceptance, expected_bindings=bindings, proposal_path="proposal.json", proposal_sha256=proposal_hash)


def test_valid_split_activation_contract():
    proposal, acceptance, bindings, proposal_hash = _activation()
    live.validate_activation_pair(proposal, acceptance, expected_bindings=bindings, proposal_path="proposal.json", proposal_sha256=proposal_hash)


def test_anchor_derivation_uses_exact_pointers_and_final_adjacent_months():
    manifest = json.loads((live.REPO_ROOT / "docs/fund/stage4-canonical-real-evidence-execution-manifest-v1-2026-08-08.json").read_text())
    endpoints = live.derive_endpoint_dates(manifest)
    assert len(endpoints) == 2 and endpoints == tuple(manifest["deterministic_replay"]["anchor_dates"][-2:])


@pytest.mark.parametrize("attack", ["bool", "float", "count", "duplicate", "reorder", "bad_date", "month_gap", "pointer"])
def test_anchor_attacks_fail(attack):
    anchors = [f"{2010 + index // 12:04d}-{index % 12 + 1:02d}-01" for index in range(183)]
    manifest = {"deterministic_replay": {"anchor_dates": anchors}, "sample_assessment": {"joint_anchor_count": 183}}
    if attack == "bool": manifest["sample_assessment"]["joint_anchor_count"] = True
    elif attack == "float": manifest["sample_assessment"]["joint_anchor_count"] = 183.0
    elif attack == "count": manifest["sample_assessment"]["joint_anchor_count"] = 182
    elif attack == "duplicate": anchors[-1] = anchors[-2]
    elif attack == "reorder": anchors[-1], anchors[-2] = anchors[-2], anchors[-1]
    elif attack == "bad_date": anchors[-1] = "2025-02-30"
    elif attack == "month_gap": anchors[-1] = "2025-06-01"
    else: manifest["deterministic_replay"]["renamed"] = manifest["deterministic_replay"].pop("anchor_dates")
    with pytest.raises(ValueError): live.derive_endpoint_dates(manifest)


def test_state_schema_and_hash_chaining():
    zero = _state("AUTHORIZED_NOT_STARTED", 0)
    live.validate_state(zero)
    zero_bytes = live._canonical_bytes(zero)
    running = _state("RUNNING", 1, live._hash_bytes(zero_bytes))
    live.validate_state(running, prior_bytes=zero_bytes)
    running_bytes = live._canonical_bytes(running); receipt = b"receipt"
    completed = _state("COMPLETED", 2, live._hash_bytes(running_bytes), live._hash_bytes(receipt))
    live.validate_state(completed, prior_bytes=running_bytes, terminal_bytes=receipt)


@pytest.mark.parametrize("attack", ["bool_generation", "wrong_generation", "wrong_prior", "wrong_terminal", "extra", "bad_hash"])
def test_state_attacks_fail(attack):
    value = _state("AUTHORIZED_NOT_STARTED", 0)
    if attack == "bool_generation": value["generation"] = False
    elif attack == "wrong_generation": value["generation"] = 1
    elif attack == "wrong_prior": value["prior_state_sha256"] = "1" * 64
    elif attack == "wrong_terminal": value["terminal_artifact_sha256"] = "1" * 64
    elif attack == "extra": value["extra"] = 1
    else: value["implementation_sha256"] = "X" * 64
    with pytest.raises(ValueError): live.validate_state(value)


def test_sql_ledger_pairs_ordinals_hashes_and_endpoint_count():
    records = _frozen_sql_records()
    counts = live.validate_sql_ledger(records)
    assert counts["ENDPOINT_VALUE_QUERY"] == 1 and counts["TRANSACTION_CHARACTERISTIC_VERIFY"] == 2 and sum(counts.values()) == 8


@pytest.mark.parametrize("failed_class", live.SQL_CLASSES)
def test_failure_at_every_sql_class_is_terminal_and_has_no_orphan(failed_class):
    records = _frozen_sql_records(failed_class=failed_class)
    counts = live.validate_sql_ledger(records, require_endpoint=False)
    assert counts[failed_class] == 1 and records[-1]["outcome"] == "FAILURE"


@pytest.mark.parametrize("attack", ["orphan", "ordinal", "bool_ordinal", "phase", "outcome", "hash", "duplicate_endpoint", "after_failure", "extra_key"])
def test_sql_ledger_attacks_fail(attack):
    records = _frozen_sql_records()
    if attack == "orphan": records.pop()
    elif attack == "ordinal": records[2]["ordinal"] = 9
    elif attack == "bool_ordinal": records[0]["ordinal"] = True
    elif attack == "phase": records[0]["phase"] = "RESULT"
    elif attack == "outcome": records[1]["outcome"] = "PENDING"
    elif attack == "hash": records[0]["statement_template_sha256"] = "x" * 64
    elif attack == "duplicate_endpoint": records[0]["class"] = records[1]["class"] = "ENDPOINT_VALUE_QUERY"
    elif attack == "after_failure": records[1]["outcome"] = "FAILURE"
    else: records[0]["sql"] = "secret"
    with pytest.raises(ValueError): live.validate_sql_ledger(records)


def test_success_operation_ledger_and_publication_order():
    names = ["ENGINE_CREATE", "DRIVER_CONNECT", "POOL_CHECKOUT", "TRANSACTION_BEGIN", "TRANSACTION_COMMIT", "CONNECTION_CLOSE", "POOL_CHECKIN", "ENGINE_DISPOSE"]
    records = []
    for name in names: records.extend(_pair(name, len(records) + 1))
    live.validate_operation_ledger(records, success=True)
    live.validate_publication_events(["SQL_SUCCESS", "TRANSACTION_COMMIT_SUCCESS", "CONNECTION_CLOSE_SUCCESS", "POOL_CHECKIN_SUCCESS", "ENGINE_DISPOSE_SUCCESS", "PRIVATE_ENVELOPE_DURABLE", "COMPLETED_RECEIPT_DURABLE", "CAS_COMPLETED"], success=True)


def test_v5_lifecycle_records_preserve_full_v10_operation_ledger_exactly():
    names = ["ENGINE_CREATE", "DRIVER_CONNECT", "POOL_CHECKOUT", "TRANSACTION_BEGIN", "TRANSACTION_COMMIT", "CONNECTION_CLOSE", "POOL_CHECKIN", "ENGINE_DISPOSE"]
    records = []
    for name in names: records.extend(_pair(name, len(records) + 1))
    lifecycle = live.encode_operation_lifecycle(records)
    assert live.decode_operation_lifecycle(lifecycle) == records
    assert all(set(item) == {"ordinal", "event"} for item in lifecycle)
    assert all(item["event"].startswith("OP_V10:") for item in lifecycle)


@pytest.mark.parametrize("attack", ["event", "ordinal", "padding", "json", "record"])
def test_v10_operation_lifecycle_encoding_attacks_fail(attack):
    names = ["ENGINE_CREATE", "DRIVER_CONNECT", "POOL_CHECKOUT", "TRANSACTION_BEGIN", "TRANSACTION_COMMIT", "CONNECTION_CLOSE", "POOL_CHECKIN", "ENGINE_DISPOSE"]
    records = []
    for name in names: records.extend(_pair(name, len(records) + 1))
    lifecycle = live.encode_operation_lifecycle(records)
    if attack == "event": lifecycle[0]["event"] = "ENGINE_CREATE"
    elif attack == "ordinal": lifecycle[0]["ordinal"] = True
    elif attack == "padding": lifecycle[0]["event"] += "="
    elif attack == "json": lifecycle[0]["event"] = "OP_V10:bm90LWpzb24"
    else:
        changed = deepcopy(records[0]); changed["outcome"] = "SUCCESS"
        lifecycle[0]["event"] = "OP_V10:" + base64.urlsafe_b64encode(live._canonical_bytes(changed)).decode().rstrip("=")
    with pytest.raises(ValueError): live.decode_operation_lifecycle(lifecycle)


@pytest.mark.parametrize("attack", ["missing_cleanup", "rollback", "failure", "reorder", "orphan", "bool_ordinal"])
def test_success_operation_attacks_fail(attack):
    names = ["ENGINE_CREATE", "DRIVER_CONNECT", "POOL_CHECKOUT", "TRANSACTION_BEGIN", "TRANSACTION_COMMIT", "CONNECTION_CLOSE", "POOL_CHECKIN", "ENGINE_DISPOSE"]
    records = []
    for name in names: records.extend(_pair(name, len(records) + 1))
    if attack == "missing_cleanup": del records[-2:]
    elif attack == "rollback": records[8]["operation"] = records[9]["operation"] = "TRANSACTION_ROLLBACK"
    elif attack == "failure": records[1]["outcome"] = "FAILURE"
    elif attack == "reorder": records[8:12] = records[10:12] + records[8:10]
    elif attack == "orphan": records.pop()
    else: records[0]["ordinal"] = True
    with pytest.raises(ValueError): live.validate_operation_ledger(records, success=True)


def test_failure_operation_mutex_and_cleanup_publication():
    names = ["ENGINE_CREATE", "DRIVER_CONNECT", "POOL_CHECKOUT", "TRANSACTION_BEGIN", "TRANSACTION_ROLLBACK", "CONNECTION_CLOSE", "POOL_CHECKIN", "ENGINE_DISPOSE"]
    records = []
    for name in names: records.extend(_pair(name, len(records) + 1))
    live.validate_operation_ledger(records, success=False)
    live.validate_publication_events(["REQUIRED_CLEANUP_ATTEMPTED", "FAILED_OR_RECOVERY_RECEIPT_DURABLE", "CAS_FAILED_TERMINAL"], success=False)


def test_pool_invalidate_and_checkin_presence_is_always_mutually_exclusive():
    names = ["ENGINE_CREATE", "DRIVER_CONNECT", "POOL_CHECKOUT", "TRANSACTION_BEGIN", "TRANSACTION_ROLLBACK", "CONNECTION_CLOSE", "POOL_CHECKIN", "POOL_INVALIDATE", "ENGINE_DISPOSE"]
    records = []
    for name in names: records.extend(_pair(name, len(records) + 1, outcome="FAILURE" if name == "POOL_CHECKIN" else "SUCCESS"))
    with pytest.raises(ValueError, match="mutually exclusive"): live.validate_operation_ledger(records, success=False)


@pytest.mark.parametrize("failed", live.OPERATIONS)
def test_failure_at_every_operation_is_bounded_and_cleanup_can_continue(failed):
    if failed == "TRANSACTION_COMMIT":
        names = ["ENGINE_CREATE", "DRIVER_CONNECT", "POOL_CHECKOUT", "TRANSACTION_BEGIN", "TRANSACTION_COMMIT", "TRANSACTION_ROLLBACK", "CONNECTION_CLOSE", "POOL_CHECKIN", "ENGINE_DISPOSE"]
    elif failed in {"TRANSACTION_ROLLBACK", "CONNECTION_CLOSE", "POOL_CHECKIN", "ENGINE_DISPOSE"}:
        names = ["ENGINE_CREATE", "DRIVER_CONNECT", "POOL_CHECKOUT", "TRANSACTION_BEGIN", "TRANSACTION_ROLLBACK", "CONNECTION_CLOSE", "POOL_CHECKIN", "ENGINE_DISPOSE"]
        if failed == "POOL_CHECKIN":
            names = ["ENGINE_CREATE", "DRIVER_CONNECT", "POOL_CHECKOUT", "TRANSACTION_BEGIN", "TRANSACTION_ROLLBACK", "CONNECTION_CLOSE", "POOL_INVALIDATE", "ENGINE_DISPOSE"]
        elif failed == "CONNECTION_CLOSE":
            names = ["ENGINE_CREATE", "DRIVER_CONNECT", "POOL_CHECKOUT", "TRANSACTION_BEGIN", "TRANSACTION_ROLLBACK", "CONNECTION_CLOSE", "POOL_INVALIDATE", "ENGINE_DISPOSE"]
    elif failed == "POOL_INVALIDATE":
        names = ["ENGINE_CREATE", "DRIVER_CONNECT", "POOL_CHECKOUT", "POOL_INVALIDATE", "ENGINE_DISPOSE"]
    else:
        primary = ["ENGINE_CREATE", "DRIVER_CONNECT", "POOL_CHECKOUT", "TRANSACTION_BEGIN"]
        names = primary[:primary.index(failed) + 1]
        if failed == "POOL_CHECKOUT":
            names.append("POOL_INVALIDATE")
        if failed == "TRANSACTION_BEGIN":
            names.extend(["CONNECTION_CLOSE", "POOL_CHECKIN"])
        if failed != "ENGINE_CREATE":
            names.append("ENGINE_DISPOSE")
    records = []
    for name in names:
        outcome = "FAILURE" if name == failed or (failed == "POOL_INVALIDATE" and name == "POOL_CHECKOUT") else "SUCCESS"
        records.extend(_pair(name, len(records) + 1, outcome=outcome))
    live.validate_operation_ledger(records, success=False)


@pytest.mark.parametrize("success,events", [
    (True, ["SQL_SUCCESS", "TRANSACTION_COMMIT_SUCCESS", "COMPLETED_RECEIPT_DURABLE", "CONNECTION_CLOSE_SUCCESS", "POOL_CHECKIN_SUCCESS", "ENGINE_DISPOSE_SUCCESS", "PRIVATE_ENVELOPE_DURABLE", "CAS_COMPLETED"]),
    (True, ["SQL_SUCCESS", "TRANSACTION_COMMIT_SUCCESS", "CONNECTION_CLOSE_SUCCESS", "POOL_CHECKIN_SUCCESS", "ENGINE_DISPOSE_SUCCESS", "COMPLETED_RECEIPT_DURABLE", "PRIVATE_ENVELOPE_DURABLE", "CAS_COMPLETED"]),
    (False, ["FAILED_OR_RECOVERY_RECEIPT_DURABLE", "REQUIRED_CLEANUP_ATTEMPTED", "CAS_FAILED_TERMINAL"]),
    (False, ["REQUIRED_CLEANUP_ATTEMPTED", "CAS_FAILED_TERMINAL", "FAILED_OR_RECOVERY_RECEIPT_DURABLE"]),
])
def test_publication_before_cleanup_or_receipt_before_cas_attacks_fail(success, events):
    with pytest.raises(ValueError): live.validate_publication_events(events, success=success)


def test_nonce_commitment_is_salted_stable_and_nonce_is_private_only():
    nonce = base64.urlsafe_b64encode(bytes(range(32))).decode().rstrip("=")
    envelope = {"nonce_b64": nonce, "private_result": {"value": "secret"}}
    left = live.sealed_envelope_commitment(envelope, proposal_sha256="1" * 64, acceptance_sha256="2" * 64)
    right = live.sealed_envelope_commitment(envelope, proposal_sha256="1" * 64, acceptance_sha256="2" * 64)
    changed = deepcopy(envelope); changed["nonce_b64"] = base64.urlsafe_b64encode(bytes(range(1, 33))).decode().rstrip("=")
    assert left == right and left != live.sealed_envelope_commitment(changed, proposal_sha256="1" * 64, acceptance_sha256="2" * 64)
    receipt = _receipt(True); receipt["sealed_envelope_commitment"] = left
    live.validate_terminal_receipt(receipt, success=True)
    assert nonce not in json.dumps(receipt) and "private_result" not in receipt


@pytest.mark.parametrize("nonce", ["", "A" * 42, "A" * 44, "A" * 43 + "=", "!" * 43])
def test_nonce_attacks_fail(nonce):
    with pytest.raises(ValueError): live.validate_nonce(nonce)


@pytest.mark.parametrize("success,attack", [(True, "extra"), (True, "commitment"), (True, "count_bool"), (True, "authority"), (False, "failure"), (False, "artifact"), (False, "authority")])
def test_receipt_schema_nonleakage_and_authority_attacks_fail(success, attack):
    receipt = _receipt(success)
    if attack == "extra": receipt["nonce_b64"] = "secret"
    elif attack == "commitment": receipt["sealed_envelope_commitment"] = "x" * 64
    elif attack == "count_bool": receipt["command_class_counts"]["TRANSACTION_CONTROL"] = True
    elif attack == "authority": receipt["authority"]["admission"] = True
    elif attack == "failure": receipt["failure_class"] = "SECRET: value"
    else: receipt["artifact"] = "other"
    with pytest.raises(ValueError): live.validate_terminal_receipt(receipt, success=success)


@pytest.mark.parametrize("flags,expected", [
    ((True, True, False, False), "COMPLETED"),
    ((False, False, True, False), "FAILED_TERMINAL"),
    ((True, False, False, False), "RECOVERY_FAILURE"),
    ((False, True, False, False), "RECOVERY_FAILURE"),
    ((True, True, True, False), "RECOVERY_FAILURE"),
    ((False, False, False, False), "RECOVERY_FAILURE"),
    ((True, True, False, True), "RECOVERY_FAILURE"),
])
def test_recovery_boundaries_are_database_free_and_conservative(flags, expected):
    assert live.classify_recovery(private_envelope_valid=flags[0], completed_receipt_valid=flags[1], failed_receipt_valid=flags[2], malformed_or_contradictory=flags[3]) == expected
    assert "DATABASE_URL" not in inspect.getsource(live.classify_recovery)


def test_recovery_rejects_running_state_not_reconstructed_from_generation_zero():
    _, running = live._expected_preterminal_states(proposal_hash="1" * 64, acceptance_hash="2" * 64, implementation_hash="3" * 64)
    changed = bytearray(running); changed[-2] = ord("1") if changed[-2] != ord("1") else ord("2")
    with pytest.raises(ValueError, match="RUNNING state bytes differ"):
        live._recover_running_state(bytes(changed), proposal_hash="1" * 64, acceptance_hash="2" * 64, implementation_hash="3" * 64, implementation_review_hash="4" * 64)


def test_terminal_reentry_and_recovery_have_no_environment_or_database_surface():
    for function in (live._recover_running_state, live._terminal_reentry):
        source = inspect.getsource(function)
        assert "DATABASE_URL" not in source and "_create_engine" not in source and ".execute(" not in source


def test_private_reads_require_owned_mode_canonical_regular_contained_files(monkeypatch, tmp_path):
    root = tmp_path / "owned"; monkeypatch.setattr(live, "PRIVATE_ROOT", root)
    live._prepare_private_root()
    path = root / "state.json"
    live._exclusive_write(path, {"a": 1})
    assert live._secure_read_private(path) == b'{"a":1}'
    path.chmod(0o644)
    with pytest.raises(ValueError, match="ownership or mode"): live._secure_read_private(path)
    path.chmod(0o600); path.write_bytes(b'{ "a": 1 }')
    with pytest.raises(ValueError, match="not canonical"): live._secure_read_private(path)
    outside = tmp_path / "outside.json"; outside.write_bytes(b'{}'); outside.chmod(0o600)
    with pytest.raises(ValueError, match="containment"): live._secure_read_private(outside)


def test_private_reads_reject_symlink_root_file_and_state_temp(monkeypatch, tmp_path):
    real_root = tmp_path / "real"; real_root.mkdir(mode=0o700)
    symlink_root = tmp_path / "linked"; symlink_root.symlink_to(real_root, target_is_directory=True)
    monkeypatch.setattr(live, "PRIVATE_ROOT", symlink_root)
    with pytest.raises(ValueError): live._prepare_private_root()
    monkeypatch.setattr(live, "PRIVATE_ROOT", real_root)
    target = tmp_path / "target"; target.write_bytes(b'{}'); target.chmod(0o600)
    linked_file = real_root / "state.json"; linked_file.symlink_to(target)
    with pytest.raises(ValueError): live._secure_read_private(linked_file)
    linked_file.unlink(); live._exclusive_write(linked_file, {"a": 1})
    temporary = real_root / "state.next"; temporary.symlink_to(target)
    with pytest.raises(ValueError): live._cas_write(linked_file, {"a": 2}, expected_bytes=b'{"a":1}')


def test_private_root_requires_exact_0700(monkeypatch, tmp_path):
    root = tmp_path / "root"; root.mkdir(mode=0o700); root.chmod(0o755)
    monkeypatch.setattr(live, "PRIVATE_ROOT", root)
    with pytest.raises(ValueError, match="private root"): live._prepare_private_root()


def test_recovery_and_failure_publication_are_cleanup_first_statically():
    recovery = inspect.getsource(live._recover_running_state_v15)
    assert "DATABASE_URL" not in recovery and "_create_engine" not in recovery
    assert "operation_records=[]" not in recovery and "sql_records=[]" not in recovery
    assert recovery.index("_inventory_recovery_evidence(") < recovery.index("_recovery_receipt_object(") < recovery.index("_publish_content_addressed(")
    assert "operation_records=None, sql_records=None" in recovery
    assert recovery.index("if valid_evidence:") < recovery.index("elif valid_proofs:") < recovery.index("if len(malformed_evidence_paths) == 1:") < recovery.index("unavailable_after_crash=True")
    assert recovery.index('if inventory["completed"][0]:') < recovery.index("for path in (FAILED_TERMINAL_COMMITMENT_PATH")
    assert recovery.index("_commit_failed_terminal_v15(") < recovery.rindex("_cas_failed_commitment_v15(")
    runner = inspect.getsource(live.execute_authorized_run)
    failure = runner[runner.index("if database_stage == \"CONNECT\""):]
    assert failure.index("transaction.rollback()") < failure.index("if connection is not None and not close_attempted") < failure.index("if engine is not None and not dispose_attempted")
    assert failure.index("engine.dispose()") < failure.index("_publish_content_addressed(") < failure.index("_exclusive_write(FAILED_RECEIPT_PATH") < failure.index("_commit_failed_terminal_v15(") < failure.index("_cas_write(STATE_PATH, failed_state")
    assert runner.count('execute_frozen_sql("ENDPOINT_VALUE_QUERY", ENDPOINT_QUERY') == 1


def test_no_dynamic_or_injectable_production_surface():
    assert tuple(inspect.signature(live.execute_authorized_run).parameters) == ()
    public_callables = [name for name, value in vars(live).items() if inspect.isfunction(value) and value.__module__ == live.__name__ and not name.startswith("_")]
    assert "execute_authorized_run" in public_callables
    assert all("connection" not in inspect.signature(getattr(live, name)).parameters and "engine" not in inspect.signature(getattr(live, name)).parameters for name in public_callables)
    source = inspect.getsource(live)
    tree = ast.parse(source)
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name != "execute_authorized_run":
            assert not any(isinstance(call, ast.Call) and isinstance(call.func, ast.Name) and call.func.id == "_create_engine" for call in ast.walk(node))


@pytest.mark.parametrize("failed_operation", live.OPERATIONS)
def test_post_activation_fake_engine_failure_at_each_operation_is_terminal(monkeypatch, tmp_path, failed_operation):
    failures = failed_operation
    fail_sql = None
    if failed_operation == "TRANSACTION_ROLLBACK":
        failures, fail_sql = {"TRANSACTION_ROLLBACK"}, "TRANSACTION_CONTROL"
    elif failed_operation == "POOL_INVALIDATE":
        failures = {"DRIVER_CONNECT", "POOL_INVALIDATE"}
    root = _install_fake_run(monkeypatch, tmp_path, fail_operation=failures, fail_sql=fail_sql)
    receipt = live.execute_authorized_run()
    assert receipt["terminal_state"] == "FAILED_TERMINAL"
    assert (root / "failed-receipt.json").is_file()
    assert json.loads((root / "state.json").read_text())["state"] == "FAILED_TERMINAL"


@pytest.mark.parametrize("failed_sql", live.SQL_CLASSES)
def test_post_activation_fake_engine_failure_at_each_sql_class_is_terminal(monkeypatch, tmp_path, failed_sql):
    root = _install_fake_run(monkeypatch, tmp_path, fail_sql=failed_sql)
    receipt = live.execute_authorized_run()
    assert receipt["terminal_state"] == "FAILED_TERMINAL"
    assert (root / "failed-receipt.json").is_file()
    assert not (root / "completed-receipt.json").exists()


def test_existing_generation_zero_must_be_exact_canonical_bytes_before_running(monkeypatch, tmp_path):
    root = _install_fake_run(monkeypatch, tmp_path)
    root.mkdir(mode=0o700)
    authorized = live._state_object("AUTHORIZED_NOT_STARTED", proposal_hash="a" * 64, acceptance_hash="b" * 64, implementation_hash="d" * 64, prior_hash=live.ZERO_HASH, terminal_hash=live.ZERO_HASH)
    state_path = root / "state.json"
    state_path.write_text(json.dumps(authorized, sort_keys=True, indent=2)); state_path.chmod(0o600)
    monkeypatch.setattr(live, "_create_engine", lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("engine reached")))
    with pytest.raises(ValueError, match="not canonical"): live.execute_authorized_run()


def test_completed_pair_cas_failure_leaves_running_then_recovers_and_reenters_without_db(monkeypatch, tmp_path):
    root = _install_fake_run(monkeypatch, tmp_path)
    original_cas = live._cas_write
    def fail_completed_cas(path, value, *, expected_bytes):
        if value["state"] == "COMPLETED": raise OSError("synthetic CAS failure")
        return original_cas(path, value, expected_bytes=expected_bytes)
    monkeypatch.setattr(live, "_cas_write", fail_completed_cas)
    with pytest.raises(OSError, match="synthetic CAS failure"): live.execute_authorized_run()
    assert json.loads((root / "state.json").read_text())["state"] == "RUNNING"
    assert (root / "private-envelope.json").is_file() and (root / "completed-receipt.json").is_file()
    envelope = json.loads((root / "private-envelope.json").read_text())
    operation_records = live.decode_operation_lifecycle(envelope["command_ledger"]["lifecycle_events"])
    assert operation_records[0]["phase"] == "ATTEMPT" and operation_records[-1]["operation"] == "ENGINE_DISPOSE"
    assert not (root / "failed-receipt.json").exists()
    monkeypatch.setattr(live, "_cas_write", original_cas)
    monkeypatch.setattr(live, "_create_engine", lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("DB path reached during recovery")))
    recovered = live.execute_authorized_run()
    assert recovered["terminal_state"] == "COMPLETED"
    assert json.loads((root / "state.json").read_text())["state"] == "COMPLETED"
    reentered = live.execute_authorized_run()
    assert reentered == recovered


@pytest.mark.parametrize("attack", ["bool_count", "count_relation", "blank_revision", "fixed_hash", "timestamp", "snapshot", "cross_date_binding"])
def test_private_proof_exact_type_and_relation_attacks_fail(monkeypatch, tmp_path, attack):
    root = _install_fake_run(monkeypatch, tmp_path)
    live.execute_authorized_run()
    envelope = json.loads((root / "private-envelope.json").read_text())
    proofs = [item["proof"] for item in envelope["proof_bundle"]["endpoint_proofs"]]
    if attack == "bool_count": proofs[0]["complete_candidate_count"] = True
    elif attack == "count_relation": proofs[0]["winning_revision_row_count"] = 2
    elif attack == "blank_revision": proofs[0]["selected_revision_id"] = " "
    elif attack == "fixed_hash": proofs[0]["query_contract_hash"] = "9" * 64
    elif attack == "timestamp": proofs[0]["selected_available_at"] = "2020-01-01T00:00:00"
    elif attack == "snapshot":
        records = live.decode_operation_lifecycle(envelope["command_ledger"]["lifecycle_events"])
        envelope["command_ledger"]["lifecycle_events"] = live.encode_operation_lifecycle(records, snapshot_id="101:201:151")
    else: proofs[1]["complete_universe_binding_hash"] = "9" * 64
    with pytest.raises(ValueError): live.validate_private_envelope(envelope)


def test_failed_terminal_reentry_returns_exact_receipt_without_engine(monkeypatch, tmp_path):
    root = _install_fake_run(monkeypatch, tmp_path, fail_sql="TRANSACTION_CONTROL")
    first = live.execute_authorized_run()
    expected_bytes = (root / "failed-receipt.json").read_bytes()
    monkeypatch.setattr(live, "_create_engine", lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("DB path reached during terminal reentry")))
    second = live.execute_authorized_run()
    assert second == first == json.loads(expected_bytes)


def test_terminal_reentry_rejects_terminal_hash_substitution_before_engine(monkeypatch, tmp_path):
    root = _install_fake_run(monkeypatch, tmp_path, fail_sql="TRANSACTION_CONTROL")
    live.execute_authorized_run()
    state = json.loads((root / "state.json").read_text())
    state["terminal_artifact_sha256"] = "9" * 64
    (root / "state.json").write_bytes(live._canonical_bytes(state))
    monkeypatch.setattr(live, "_create_engine", lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("DB path reached")))
    with pytest.raises(ValueError): live.execute_authorized_run()


def test_recovery_with_unauthenticated_stale_envelope_uses_unavailable_status(monkeypatch, tmp_path):
    root = _install_fake_run(monkeypatch, tmp_path)
    original_cas = live._cas_write
    def fail_completed_cas(path, value, *, expected_bytes):
        if value["state"] == "COMPLETED": raise OSError("synthetic CAS failure")
        return original_cas(path, value, expected_bytes=expected_bytes)
    monkeypatch.setattr(live, "_cas_write", fail_completed_cas)
    with pytest.raises(OSError): live.execute_authorized_run()
    envelope = json.loads((root / "private-envelope.json").read_text())
    envelope["implementation_review_sha256"] = "9" * 64
    (root / "private-envelope.json").write_bytes(live._canonical_bytes(envelope))
    monkeypatch.setattr(live, "_cas_write", original_cas)
    monkeypatch.setattr(live, "_create_engine", lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("DB path reached")))
    selected = live.execute_authorized_run()
    _, commitment = _load_v15_commitment(root)
    assert selected["artifact"] == "stage3_outcome_FX_policy_v3_recovery_failure_receipt"
    assert commitment["private_evidence_status"] == "UNAVAILABLE_AFTER_CRASH"
    assert json.loads((root / "state.json").read_text())["state"] == "FAILED_TERMINAL"


def test_cas_resumes_exact_durable_state_next_after_crash(monkeypatch, tmp_path):
    root = tmp_path / "private"; monkeypatch.setattr(live, "PRIVATE_ROOT", root)
    live._prepare_private_root()
    state_path = root / "state.json"
    before = live._exclusive_write(state_path, {"generation": 0})
    expected = {"generation": 1}
    live._exclusive_write(root / "state.next", expected)
    assert live._cas_write(state_path, expected, expected_bytes=before) == live._canonical_bytes(expected)
    assert live._secure_read_private(state_path) == live._canonical_bytes(expected)
    assert not (root / "state.next").exists()


def test_cas_terminal_target_is_idempotent_and_cleans_exact_state_next(monkeypatch, tmp_path):
    root = tmp_path / "private"; monkeypatch.setattr(live, "PRIVATE_ROOT", root)
    live._prepare_private_root()
    target = {"generation": 2}
    state_path = root / "state.json"
    target_bytes = live._exclusive_write(state_path, target)
    live._exclusive_write(root / "state.next", target)
    assert live._cas_write(state_path, target, expected_bytes=b"irrelevant") == target_bytes
    assert not (root / "state.next").exists()


@pytest.mark.parametrize("temporary", [{"generation": 9}, {"malformed": True}])
def test_cas_rejects_nonmatching_preserved_state_next(monkeypatch, tmp_path, temporary):
    root = tmp_path / "private"; monkeypatch.setattr(live, "PRIVATE_ROOT", root)
    live._prepare_private_root()
    state_path = root / "state.json"
    before = live._exclusive_write(state_path, {"generation": 0})
    live._exclusive_write(root / "state.next", temporary)
    with pytest.raises(ValueError, match="temporary differs"):
        live._cas_write(state_path, {"generation": 1}, expected_bytes=before)
    assert live._secure_read_private(state_path) == before


def test_private_files_and_state_next_reject_hard_links(monkeypatch, tmp_path):
    root = tmp_path / "private"; monkeypatch.setattr(live, "PRIVATE_ROOT", root)
    live._prepare_private_root()
    state_path = root / "state.json"
    live._exclusive_write(state_path, {"generation": 0})
    os.link(state_path, root / "state-alias.json")
    with pytest.raises(ValueError, match="ownership or mode"):
        live._secure_read_private(state_path)
    (root / "state-alias.json").unlink()
    before = live._secure_read_private(state_path)
    live._exclusive_write(root / "state.next", {"generation": 1})
    os.link(root / "state.next", root / "next-alias.json")
    with pytest.raises(ValueError, match="ownership or mode"):
        live._cas_write(state_path, {"generation": 1}, expected_bytes=before)


def test_private_descriptor_rejects_hard_link_added_between_path_check_and_open(monkeypatch, tmp_path):
    root = tmp_path / "private"; monkeypatch.setattr(live, "PRIVATE_ROOT", root)
    live._prepare_private_root()
    state_path = root / "state.json"
    live._exclusive_write(state_path, {"generation": 0})
    real_open = os.open
    linked = False
    def racing_open(path, flags, *args, **kwargs):
        nonlocal linked
        if Path(path) == state_path and not linked:
            os.link(state_path, root / "state-alias.json"); linked = True
        return real_open(path, flags, *args, **kwargs)
    monkeypatch.setattr(live.os, "open", racing_open)
    with pytest.raises(ValueError, match="open file differs"):
        live._secure_read_private(state_path)


def test_failed_reentry_rejects_post_commit_uninventoried_malformed_evidence(monkeypatch, tmp_path):
    root = _install_fake_run(monkeypatch, tmp_path, fail_sql="TRANSACTION_CONTROL")
    selected = live.execute_authorized_run()
    live._exclusive_write(root / "private-envelope.json", {})
    live._exclusive_write(root / "completed-receipt.json", {})
    monkeypatch.setattr(live, "_create_engine", lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("DB path reached")))
    with pytest.raises(ValueError, match="inventory differs"):
        live.execute_authorized_run()


def test_completed_reentry_ignores_malformed_unselected_failed_evidence(monkeypatch, tmp_path):
    root = _install_fake_run(monkeypatch, tmp_path)
    selected = live.execute_authorized_run()
    live._exclusive_write(root / "failed-receipt.json", {})
    live._exclusive_write(root / "recovery-failure-receipt.json", {})
    monkeypatch.setattr(live, "_create_engine", lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("DB path reached")))
    assert live.execute_authorized_run() == selected


def test_failed_reentry_rejects_second_valid_terminal_contradiction(monkeypatch, tmp_path):
    root = _install_fake_run(monkeypatch, tmp_path, fail_sql="TRANSACTION_CONTROL")
    selected = live.execute_authorized_run()
    contradiction = deepcopy(selected)
    contradiction["artifact"] = "stage3_outcome_FX_policy_v3_recovery_failure_receipt"
    contradiction["failure_class"] = "RECOVERY_FAILURE"
    live.validate_terminal_receipt(contradiction, success=False)
    live._exclusive_write(root / "recovery-failure-receipt.json", contradiction)
    monkeypatch.setattr(live, "_create_engine", lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("DB path reached")))
    with pytest.raises(ValueError, match="inventory differs"):
        live.execute_authorized_run()


@pytest.mark.parametrize("attack", [
    "missing_dispose", "missing_close", "missing_transaction_terminal",
    "spurious_checkin", "spurious_invalidate", "operation_after_dispose",
    "commit_failure_without_rollback", "rollback_after_commit_success",
])
def test_failure_lifecycle_inverse_prerequisites_fail_closed(attack):
    names = ["ENGINE_CREATE", "DRIVER_CONNECT", "POOL_CHECKOUT", "TRANSACTION_BEGIN", "TRANSACTION_ROLLBACK", "CONNECTION_CLOSE", "POOL_CHECKIN", "ENGINE_DISPOSE"]
    outcomes = {"TRANSACTION_ROLLBACK": "SUCCESS"}
    if attack == "missing_dispose": names.remove("ENGINE_DISPOSE")
    elif attack == "missing_close": names.remove("CONNECTION_CLOSE"); names.remove("POOL_CHECKIN")
    elif attack == "missing_transaction_terminal": names.remove("TRANSACTION_ROLLBACK")
    elif attack == "spurious_checkin": outcomes["CONNECTION_CLOSE"] = "FAILURE"
    elif attack == "spurious_invalidate":
        names = ["ENGINE_CREATE", "POOL_INVALIDATE", "ENGINE_DISPOSE"]
    elif attack == "operation_after_dispose": names[-2], names[-1] = names[-1], names[-2]
    elif attack == "commit_failure_without_rollback":
        names[names.index("TRANSACTION_ROLLBACK")] = "TRANSACTION_COMMIT"
        outcomes["TRANSACTION_COMMIT"] = "FAILURE"
    else:
        names[names.index("TRANSACTION_ROLLBACK")] = "TRANSACTION_COMMIT"
    records = []
    for name in names:
        records.extend(_pair(name, len(records) + 1, outcome=outcomes.get(name, "SUCCESS")))
    with pytest.raises(ValueError):
        live.validate_operation_ledger(records, success=False)


@pytest.mark.parametrize("attack", ["unpinned", "unhashed", "duplicate", "unfinished"])
def test_hashed_requirement_lock_attacks_fail(attack):
    digest = "0" * 64
    values = {
        "unpinned": f"SQLAlchemy>=2 --hash=sha256:{digest}\n",
        "unhashed": "SQLAlchemy==2.0.0\n",
        "duplicate": f"SQLAlchemy==2.0.0 --hash=sha256:{digest}\nsqlalchemy==2.0.0 --hash=sha256:{digest}\n",
        "unfinished": f"SQLAlchemy==2.0.0 --hash=sha256:{digest} \\\n",
    }
    with pytest.raises(ValueError):
        live._parse_hashed_requirements_lock(values[attack].encode())


def test_distribution_closure_reconstructed_and_installed_versions_compared(monkeypatch):
    monkeypatch.setattr(live.importlib.metadata, "packages_distributions", lambda: {"sqlalchemy": ["SQLAlchemy"]})
    monkeypatch.setattr(live.importlib.metadata, "requires", lambda name: ["greenlet>=1"] if name == "sqlalchemy" else [])
    versions = {"sqlalchemy": "2.0.41", "greenlet": "3.2.4"}
    monkeypatch.setattr(live.importlib.metadata, "version", lambda name: versions[name])
    locked = {"sqlalchemy": "2.0.41", "greenlet": "3.2.4"}
    assert live._expected_distribution_versions({"sqlalchemy"}, locked) == {"greenlet": "3.2.4", "sqlalchemy": "2.0.41"}
    with pytest.raises(ValueError, match="closure"):
        live._expected_distribution_versions({"sqlalchemy"}, {**locked, "unused": "1.0"})
    versions["greenlet"] = "3.2.3"
    with pytest.raises(ValueError, match="installed distribution version"):
        live._expected_distribution_versions({"sqlalchemy"}, locked)


def test_dependency_project_files_are_exact_closure_with_mandatory_floor(monkeypatch, tmp_path):
    floor = {
        "services/api/app/fund_policy/outcome_fx_live_run_v1.py",
        "services/api/tests/test_outcome_fx_live_run_v1.py",
        "services/api/app/fund_policy/outcome_fx_offline_kernel_v8.py",
        "services/api/app/fund_policy/outcome_fx_offline_kernel_v7.py",
        "services/api/app/fund_policy/outcome_fx_offline_kernel_v6.py",
        "services/api/app/fund_policy/outcome_fx_manifest_universe_v5.py",
        "services/api/app/fund_policy/outcome_fx_manifest_universe_v4.py",
        "services/api/app/fund_policy/outcome_fx_manifest_universe_v3.py",
        "services/api/app/fund_policy/macro_vintage_manifest.py",
        "docs/fund/stage4-canonical-real-evidence-execution-manifest-v1-2026-08-08.json",
    }
    for relative in floor:
        path = tmp_path / relative; path.parent.mkdir(parents=True, exist_ok=True); path.write_bytes(relative.encode())
    lock_path = tmp_path / "requirements.lock"
    lock_path.write_text("SQLAlchemy==2.0.0 --hash=sha256:" + "0" * 64 + "\n")
    monkeypatch.setattr(live, "REPO_ROOT", tmp_path)
    python_floor = {value for value in floor if value.endswith(".py")}
    monkeypatch.setattr(live, "_resolve_project_closure", lambda roots: (set(python_floor), {"sqlalchemy"}))
    monkeypatch.setattr(live, "_expected_distribution_versions", lambda modules, locked: dict(locked))
    monkeypatch.setattr(live, "_installed_uv_version", lambda: "0.9.7")
    project_files = {relative: live._hash_bytes((tmp_path / relative).read_bytes()) for relative in sorted(floor)}
    contract = {
        "schema_version": "1.0", "artifact": "stage3_outcome_FX_policy_v3_live_run_dependency_contract",
        "entrypoint": "app.fund_policy.outcome_fx_live_run_v1.execute_authorized_run",
        "project_files": project_files,
        "requirements_lock": {"path": "requirements.lock", "sha256": live._hash_bytes(lock_path.read_bytes())},
        "interpreter_runtime": {
            "python_implementation": platform.python_implementation(), "python_version": platform.python_version(),
            "python_executable_sha256": live._hash_bytes(Path(sys.executable).read_bytes()),
            "platform_system": platform.system(), "platform_machine": platform.machine(), "uv_version": "0.9.7",
        },
        "dynamic_entrypoints": [],
    }
    live.validate_dependency_contract(contract)
    extra = tmp_path / "services/api/app/extra.py"; extra.write_bytes(b"extra")
    attacked = deepcopy(contract)
    attacked["project_files"]["services/api/app/extra.py"] = live._hash_bytes(extra.read_bytes())
    attacked["project_files"] = dict(sorted(attacked["project_files"].items()))
    with pytest.raises(ValueError, match="exact closure"):
        live.validate_dependency_contract(attacked)
    missing = deepcopy(contract)
    missing["project_files"].pop("services/api/app/fund_policy/outcome_fx_offline_kernel_v6.py")
    with pytest.raises(ValueError, match="exact closure"):
        live.validate_dependency_contract(missing)


def test_checked_out_close_failure_uses_sqlalchemy_connection_invalidate(monkeypatch, tmp_path):
    calls = []
    original = _FakeEngine._Connection.invalidate
    def observed(connection):
        calls.append("CONNECTION_INVALIDATE")
        return original(connection)
    monkeypatch.setattr(_FakeEngine._Connection, "invalidate", observed)
    root = _install_fake_run(monkeypatch, tmp_path, fail_operation="CONNECTION_CLOSE")
    receipt = live.execute_authorized_run()
    assert receipt["terminal_state"] == "FAILED_TERMINAL"
    assert calls == ["CONNECTION_INVALIDATE"]
    assert (root / "failed-receipt.json").is_file()
    assert "engine.pool.dispose" not in inspect.getsource(live.execute_authorized_run)


@pytest.mark.parametrize("failed_operation", ["POOL_CHECKOUT", "POOL_CHECKIN"])
def test_checkout_or_missing_checkin_uses_exact_dbapi_close(monkeypatch, tmp_path, failed_operation):
    calls = []
    original = _FakeEngine._RawConnection.close
    def observed(connection):
        calls.append("DBAPI_CLOSE")
        return original(connection)
    monkeypatch.setattr(_FakeEngine._RawConnection, "close", observed)
    _install_fake_run(monkeypatch, tmp_path, fail_operation=failed_operation)
    receipt = live.execute_authorized_run()
    assert receipt["terminal_state"] == "FAILED_TERMINAL"
    assert calls == ["DBAPI_CLOSE"]


def test_driver_connect_failure_has_no_nonexistent_connection_invalidation(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(_FakeEngine._RawConnection, "close", lambda connection: calls.append("DBAPI_CLOSE"))
    _install_fake_run(monkeypatch, tmp_path, fail_operation="DRIVER_CONNECT")
    assert live.execute_authorized_run()["terminal_state"] == "FAILED_TERMINAL"
    assert calls == []


def test_missing_checkin_invalidation_must_follow_successful_close():
    names = ["ENGINE_CREATE", "DRIVER_CONNECT", "POOL_CHECKOUT", "TRANSACTION_BEGIN", "TRANSACTION_ROLLBACK", "POOL_INVALIDATE", "CONNECTION_CLOSE", "ENGINE_DISPOSE"]
    records = []
    for name in names:
        records.extend(_pair(name, len(records) + 1))
    with pytest.raises(ValueError, match="ordering"):
        live.validate_operation_ledger(records, success=False)


def test_private_failure_evidence_preserves_primary_and_secondary_cleanup_failures():
    names = ["ENGINE_CREATE", "DRIVER_CONNECT", "POOL_CHECKOUT", "TRANSACTION_BEGIN", "TRANSACTION_ROLLBACK", "CONNECTION_CLOSE", "POOL_CHECKIN", "ENGINE_DISPOSE"]
    records = []
    for name in names:
        outcome = "FAILURE" if name in {"TRANSACTION_ROLLBACK", "ENGINE_DISPOSE"} else "SUCCESS"
        records.extend(_pair(name, len(records) + 1, outcome=outcome))
    evidence = live.build_private_failure_evidence(
        records, _frozen_sql_records(failed_class="TRANSACTION_CONTROL"),
        public_failure_class="TRANSACTION_FAILURE", primary_before_cleanup=True,
        failed_receipt=_receipt(False), proposal_hash="1" * 64,
        acceptance_hash="2" * 64, implementation_review_hash="3" * 64,
    )
    assert evidence["first_cleanup_failure"] is None
    assert evidence["secondary_cleanup_failures"] == ["TRANSACTION_ROLLBACK", "ENGINE_DISPOSE"]
    assert evidence["operation_ledger"] == records
    assert "secondary_cleanup_failures" not in json.dumps(_receipt(False))


def test_first_cleanup_failure_and_later_private_failures_are_classified_in_order():
    names = ["ENGINE_CREATE", "DRIVER_CONNECT", "POOL_CHECKOUT", "TRANSACTION_BEGIN", "TRANSACTION_COMMIT", "CONNECTION_CLOSE", "POOL_INVALIDATE", "ENGINE_DISPOSE"]
    records = []
    for name in names:
        outcome = "FAILURE" if name in {"CONNECTION_CLOSE", "POOL_INVALIDATE", "ENGINE_DISPOSE"} else "SUCCESS"
        records.extend(_pair(name, len(records) + 1, outcome=outcome))
    evidence = live.build_private_failure_evidence(
        records, _frozen_sql_records(), public_failure_class="TRANSACTION_FAILURE",
        primary_before_cleanup=False,
        failed_receipt=_receipt(False), proposal_hash="1" * 64,
        acceptance_hash="2" * 64, implementation_review_hash="3" * 64,
    )
    assert evidence["first_cleanup_failure"] == "CONNECTION_CLOSE"
    assert evidence["secondary_cleanup_failures"] == ["POOL_INVALIDATE", "ENGINE_DISPOSE"]


def test_missing_checkin_is_the_inferred_first_cleanup_failure():
    names = ["ENGINE_CREATE", "DRIVER_CONNECT", "POOL_CHECKOUT", "TRANSACTION_BEGIN", "TRANSACTION_COMMIT", "CONNECTION_CLOSE", "POOL_INVALIDATE", "ENGINE_DISPOSE"]
    records = []
    for name in names:
        records.extend(_pair(name, len(records) + 1))
    evidence = live.build_private_failure_evidence(
        records, _frozen_sql_records(), public_failure_class="TRANSACTION_FAILURE",
        primary_before_cleanup=False,
        failed_receipt=_receipt(False), proposal_hash="1" * 64,
        acceptance_hash="2" * 64, implementation_review_hash="3" * 64,
    )
    assert evidence["first_cleanup_failure"] == "POOL_CHECKIN"
    assert evidence["secondary_cleanup_failures"] == []


def test_runtime_double_cleanup_failure_stays_private_and_public_enum_bounded(monkeypatch, tmp_path):
    captured = []
    original = live.build_private_failure_evidence
    def observed(*args, **kwargs):
        evidence = original(*args, **kwargs); captured.append(deepcopy(evidence)); return evidence
    _install_fake_run(
        monkeypatch, tmp_path,
        fail_operation={"TRANSACTION_ROLLBACK", "ENGINE_DISPOSE"},
        fail_sql="TRANSACTION_CONTROL",
    )
    monkeypatch.setattr(live, "build_private_failure_evidence", observed)
    receipt = live.execute_authorized_run()
    assert receipt["failure_class"] == "TRANSACTION_FAILURE"
    assert captured[0]["secondary_cleanup_failures"] == ["TRANSACTION_ROLLBACK", "ENGINE_DISPOSE"]
    assert set(receipt) == {
        "schema_version", "artifact", "owner_profile_id", "run_id",
        "activation_proposal_sha256", "owner_run_acceptance_sha256",
        "implementation_review_sha256", "terminal_state", "failure_class", "authority",
    }


def test_external_durability_primary_allows_exact_successful_resource_lifecycle(monkeypatch, tmp_path):
    _install_fake_run(monkeypatch, tmp_path)
    monkeypatch.setattr(live.secrets, "token_bytes", lambda size: (_ for _ in ()).throw(RuntimeError("synthetic")))
    receipt = live.execute_authorized_run()
    assert receipt["terminal_state"] == "FAILED_TERMINAL"
    assert receipt["failure_class"] == "DURABILITY_FAILURE"
    assert "private_failure" not in json.dumps(receipt)


@pytest.mark.parametrize("success,external", [(True, True), (False, 1), (False, None)])
def test_operation_external_primary_context_is_exact_boolean_and_failure_only(success, external):
    names = ["ENGINE_CREATE", "DRIVER_CONNECT", "POOL_CHECKOUT", "TRANSACTION_BEGIN", "TRANSACTION_COMMIT", "CONNECTION_CLOSE", "POOL_CHECKIN", "ENGINE_DISPOSE"]
    records = []
    for name in names:
        records.extend(_pair(name, len(records) + 1))
    with pytest.raises(ValueError, match="primary-failure context"):
        live.validate_operation_ledger(records, success=success, external_primary=external)


@pytest.mark.parametrize("value", [None, 123, True, "", "synthetic-snapshot", "01:2:", "2:1:", "1:3:3", "1:4:3,2", "1:4:4"])
def test_snapshot_identity_rejects_null_nonstring_and_noncanonical_values(value):
    with pytest.raises(ValueError, match="snapshot identity"):
        live.validate_snapshot_identity(value)


@pytest.mark.parametrize("value", ["0:0:", "1:2:", "100:200:150", "100:200:101,150,199"])
def test_snapshot_identity_accepts_exact_canonical_postgres_values(value):
    assert live.validate_snapshot_identity(value) == value


@pytest.mark.parametrize("value", [None, 42, "synthetic-snapshot"])
def test_runtime_snapshot_rejection_occurs_before_kernel_without_str_laundering(monkeypatch, tmp_path, value):
    _install_fake_run(monkeypatch, tmp_path, snapshot_value=value)
    monkeypatch.setattr(live._kernel_module, "evaluate_synthetic_complete_universe_v8", lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("kernel reached")))
    receipt = live.execute_authorized_run()
    assert receipt["terminal_state"] == "FAILED_TERMINAL"
    assert receipt["failure_class"] == "TRANSACTION_FAILURE"


def test_failed_receipt_has_durable_exact_private_companion_binding(monkeypatch, tmp_path):
    root = _install_fake_run(monkeypatch, tmp_path, fail_sql="TRANSACTION_CONTROL", fail_operation="ENGINE_DISPOSE")
    receipt = live.execute_authorized_run()
    receipt_bytes = (root / "failed-receipt.json").read_bytes()
    evidence_path, evidence = _only_content_artifact(root / "private-failure-evidence")
    assert evidence_path.stat().st_mode & 0o777 == 0o600
    assert evidence["failed_receipt_sha256"] == live._hash_bytes(receipt_bytes)
    assert evidence["first_cleanup_failure"] is None
    assert evidence["secondary_cleanup_failures"] == ["ENGINE_DISPOSE"]
    live.validate_private_failure_evidence(
        evidence, failed_receipt_bytes=receipt_bytes,
        proposal_hash=receipt["activation_proposal_sha256"],
        acceptance_hash=receipt["owner_run_acceptance_sha256"],
        implementation_review_hash=receipt["implementation_review_sha256"],
    )


def test_private_companion_preserves_exact_absence_when_no_cleanup_detail(monkeypatch, tmp_path):
    root = _install_fake_run(monkeypatch, tmp_path)
    monkeypatch.setattr(live.os, "environ", {})
    receipt = live.execute_authorized_run()
    _, evidence = _only_content_artifact(root / "cleanup-absence-proofs")
    assert receipt["failure_class"] == "DATABASE_ENVIRONMENT_FAILURE"
    assert evidence["proof_result"] == "ABSENT_PROVEN_EMPTY"
    assert evidence["cleanup_failure_count"] == 0
    assert evidence["operation_records"] == [] and evidence["SQL_records"] == []


@pytest.mark.parametrize("attack", ["extra", "governance", "receipt_hash", "classification", "first", "secondary", "operation", "sql"])
def test_private_failure_evidence_exact_schema_and_relation_attacks_fail(monkeypatch, tmp_path, attack):
    root = _install_fake_run(monkeypatch, tmp_path, fail_sql="TRANSACTION_CONTROL", fail_operation="ENGINE_DISPOSE")
    receipt = live.execute_authorized_run()
    receipt_bytes = (root / "failed-receipt.json").read_bytes()
    _, evidence = _only_content_artifact(root / "private-failure-evidence")
    if attack == "extra": evidence["extra"] = True
    elif attack == "governance": evidence["implementation_review_sha256"] = "9" * 64
    elif attack == "receipt_hash": evidence["failed_receipt_sha256"] = "9" * 64
    elif attack == "classification": evidence["public_failure_class"] = "MANIFEST_FAILURE"
    elif attack == "first": evidence["first_cleanup_failure"] = "ENGINE_DISPOSE"
    elif attack == "secondary": evidence["secondary_cleanup_failures"] = []
    elif attack == "operation": evidence["operation_ledger"][1]["outcome"] = "FAILURE"
    else: evidence["SQL_ledger"][1]["outcome"] = "SUCCESS"
    with pytest.raises(ValueError):
        live.validate_private_failure_evidence(
            evidence, failed_receipt_bytes=receipt_bytes,
            proposal_hash=receipt["activation_proposal_sha256"],
            acceptance_hash=receipt["owner_run_acceptance_sha256"],
            implementation_review_hash=receipt["implementation_review_sha256"],
        )


def test_failed_terminal_reentry_requires_selected_receipt_companion(monkeypatch, tmp_path):
    root = _install_fake_run(monkeypatch, tmp_path, fail_sql="TRANSACTION_CONTROL")
    live.execute_authorized_run()
    proof_path, _ = _only_content_artifact(root / "cleanup-absence-proofs")
    proof_path.unlink()
    monkeypatch.setattr(live, "_create_engine", lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("DB path reached")))
    with pytest.raises(ValueError, match="inventory differs"):
        live.execute_authorized_run()


def test_crash_after_private_failure_evidence_before_receipt_reconstructs_and_resumes(monkeypatch, tmp_path):
    root = _install_fake_run(monkeypatch, tmp_path, fail_sql="TRANSACTION_CONTROL", fail_operation="ENGINE_DISPOSE")
    original_write = live._exclusive_write
    failed_once = False
    def crash_before_receipt(path, value):
        nonlocal failed_once
        if path == live.FAILED_RECEIPT_PATH and not failed_once:
            failed_once = True
            raise OSError("synthetic receipt crash")
        return original_write(path, value)
    monkeypatch.setattr(live, "_exclusive_write", crash_before_receipt)
    with pytest.raises(OSError, match="receipt crash"):
        live.execute_authorized_run()
    assert len(list((root / "private-failure-evidence").iterdir())) == 1
    assert not (root / "failed-receipt.json").exists()
    assert json.loads((root / "state.json").read_text())["state"] == "RUNNING"
    monkeypatch.setattr(live, "_exclusive_write", original_write)
    monkeypatch.setattr(live, "_create_engine", lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("DB path reached")))
    selected = live.execute_authorized_run()
    _, commitment = _load_v15_commitment(root)
    assert selected["artifact"] == "stage3_outcome_FX_policy_v3_failed_receipt"
    assert commitment["private_evidence_status"] == "VALID"
    assert json.loads((root / "state.json").read_text())["state"] == "FAILED_TERMINAL"


def test_crashed_private_evidence_with_stale_governance_hash_fails_closed(monkeypatch, tmp_path):
    root = _install_fake_run(monkeypatch, tmp_path, fail_sql="TRANSACTION_CONTROL", fail_operation="ENGINE_DISPOSE")
    original_write = live._exclusive_write
    def crash_before_receipt(path, value):
        if path == live.FAILED_RECEIPT_PATH: raise OSError("synthetic receipt crash")
        return original_write(path, value)
    monkeypatch.setattr(live, "_exclusive_write", crash_before_receipt)
    with pytest.raises(OSError):
        live.execute_authorized_run()
    evidence_path, evidence = _only_content_artifact(root / "private-failure-evidence")
    evidence["implementation_review_sha256"] = "9" * 64
    evidence_path.write_bytes(live._canonical_bytes(evidence))
    monkeypatch.setattr(live, "_exclusive_write", original_write)
    monkeypatch.setattr(live, "_create_engine", lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("DB path reached")))
    before = {path.relative_to(root): path.read_bytes() for path in root.rglob("*") if path.is_file()}
    with pytest.raises(ValueError, match="filename hash differs"):
        live.execute_authorized_run()
    assert not (root / "failed-receipt.json").exists()
    assert {path.relative_to(root): path.read_bytes() for path in root.rglob("*") if path.is_file()} == before


def test_crash_after_failed_pair_before_cas_recovers_exact_pair_without_db(monkeypatch, tmp_path):
    root = _install_fake_run(monkeypatch, tmp_path, fail_sql="TRANSACTION_CONTROL")
    original_cas = live._cas_write
    def crash_failed_cas(path, value, *, expected_bytes):
        if value["state"] == "FAILED_TERMINAL": raise OSError("synthetic failed CAS crash")
        return original_cas(path, value, expected_bytes=expected_bytes)
    monkeypatch.setattr(live, "_cas_write", crash_failed_cas)
    with pytest.raises(OSError, match="failed CAS crash"):
        live.execute_authorized_run()
    assert len(list((root / "cleanup-absence-proofs").iterdir())) == 1
    assert (root / "failed-receipt.json").is_file()
    assert (root / "failed-terminal-commitment.json").is_file()
    monkeypatch.setattr(live, "_cas_write", original_cas)
    monkeypatch.setattr(live, "_create_engine", lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("DB path reached")))
    assert live.execute_authorized_run()["artifact"] == "stage3_outcome_FX_policy_v3_failed_receipt"


@pytest.mark.parametrize("close_fails", [False, True])
def test_post_checkout_setup_failure_retains_connection_for_real_cleanup(monkeypatch, tmp_path, close_fails):
    captured = []
    original = live.build_private_failure_evidence
    def observed(*args, **kwargs):
        value = original(*args, **kwargs); captured.append(deepcopy(value)); return value
    failures = {"POST_CHECKOUT_SETUP"} | ({"CONNECTION_CLOSE"} if close_fails else set())
    _install_fake_run(monkeypatch, tmp_path, fail_operation=failures)
    monkeypatch.setattr(live, "build_private_failure_evidence", observed)
    receipt = live.execute_authorized_run()
    if close_fails:
        ledger = captured[0]["operation_ledger"]
    else:
        _, proof = _only_content_artifact(live.CLEANUP_ABSENCE_PROOFS_DIR)
        ledger = proof["operation_records"]
    operations = [record["operation"] for record in ledger if record["phase"] == "ATTEMPT"]
    assert receipt["terminal_state"] == "FAILED_TERMINAL"
    assert operations[:3] == ["ENGINE_CREATE", "DRIVER_CONNECT", "POOL_CHECKOUT"]
    assert "TRANSACTION_BEGIN" not in operations
    assert operations[-1] == "ENGINE_DISPOSE"
    if close_fails:
        assert operations[-3:-1] == ["CONNECTION_CLOSE", "POOL_INVALIDATE"]
    else:
        assert operations[-3:-1] == ["CONNECTION_CLOSE", "POOL_CHECKIN"]


@pytest.mark.parametrize("attack", ["syntax", "execution_hash", "snapshot_hash"])
def test_private_envelope_snapshot_identity_and_hash_cross_bind_attacks_fail(monkeypatch, tmp_path, attack):
    root = _install_fake_run(monkeypatch, tmp_path)
    live.execute_authorized_run()
    envelope = json.loads((root / "private-envelope.json").read_bytes())
    if attack == "syntax":
        lifecycle = envelope["command_ledger"]["lifecycle_events"]
        raw = live._canonical_bytes({"snapshot_id": "invalid-snapshot"})
        lifecycle[0]["event"] = "SNAPSHOT_V10:" + base64.urlsafe_b64encode(raw).decode().rstrip("=")
    elif attack == "execution_hash":
        envelope["proof_bundle"]["endpoint_proofs"][0]["proof"]["execution_contract_hash"] = "9" * 64
    else:
        envelope["proof_bundle"]["endpoint_proofs"][0]["proof"]["transaction_snapshot_hash"] = "9" * 64
    with pytest.raises(ValueError):
        live.validate_private_envelope(envelope)


def _leave_completed_pair_running(monkeypatch, tmp_path):
    root = _install_fake_run(monkeypatch, tmp_path)
    original_cas = live._cas_write
    def crash_completed(path, value, *, expected_bytes):
        if value["state"] == "COMPLETED": raise OSError("synthetic completed CAS crash")
        return original_cas(path, value, expected_bytes=expected_bytes)
    monkeypatch.setattr(live, "_cas_write", crash_completed)
    with pytest.raises(OSError, match="completed CAS crash"):
        live.execute_authorized_run()
    monkeypatch.setattr(live, "_cas_write", original_cas)
    return root


def _current_recovery_receipt():
    return {
        "schema_version": "1.0", "artifact": "stage3_outcome_FX_policy_v3_recovery_failure_receipt",
        "owner_profile_id": live.OWNER_PROFILE_ID, "run_id": live.RUN_ID,
        "activation_proposal_sha256": "a" * 64,
        "owner_run_acceptance_sha256": "b" * 64,
        "implementation_review_sha256": "e" * 64,
        "terminal_state": "FAILED_TERMINAL", "failure_class": "RECOVERY_FAILURE",
        "authority": live._terminal_authority(False),
    }


def test_running_recovery_preserves_existing_recovery_conflict_without_cas(monkeypatch, tmp_path):
    root = _leave_completed_pair_running(monkeypatch, tmp_path)
    recovery = _current_recovery_receipt()
    live._exclusive_write(root / "recovery-failure-receipt.json", recovery)
    before = {path.name: path.read_bytes() for path in root.iterdir() if path.is_file() and path.name != "state.json"}
    monkeypatch.setattr(live, "_create_engine", lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("DB path reached")))
    with pytest.raises(live.FXRunRecoveryDesignConflict):
        live.execute_authorized_run()
    assert json.loads((root / "state.json").read_text())["state"] == "RUNNING"
    assert {name: (root / name).read_bytes() for name in before} == before
    assert not (root / "failed-terminal-commitment.json").exists()


def test_malformed_final_recovery_is_preserved_by_design_conflict(monkeypatch, tmp_path):
    root = _leave_completed_pair_running(monkeypatch, tmp_path)
    malformed = live._exclusive_write(root / "recovery-failure-receipt.json", {})
    monkeypatch.setattr(live, "_create_engine", lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("DB path reached")))
    before = {path.relative_to(root): path.read_bytes() for path in root.rglob("*") if path.is_file()}
    with pytest.raises(live.FXRunRecoveryDesignConflict):
        live.execute_authorized_run()
    assert (root / "recovery-failure-receipt.json").read_bytes() == malformed
    assert {path.relative_to(root): path.read_bytes() for path in root.rglob("*") if path.is_file()} == before


def test_running_conflict_never_attempts_recovery_receipt_publication(monkeypatch, tmp_path):
    root = _leave_completed_pair_running(monkeypatch, tmp_path)
    live._exclusive_write(root / "failed-receipt.json", {})
    monkeypatch.setattr(live, "_atomic_no_replace", lambda *args: (_ for _ in ()).throw(AssertionError("publication reached")))
    before = {path.relative_to(root): path.read_bytes() for path in root.rglob("*") if path.is_file()}
    with pytest.raises(live.FXRunRecoveryDesignConflict):
        live.execute_authorized_run()
    assert json.loads((root / "state.json").read_text())["state"] == "RUNNING"
    assert {path.relative_to(root): path.read_bytes() for path in root.rglob("*") if path.is_file()} == before
    assert not (root / "recovery-receipt-successor.next").exists()


def test_recovery_inventory_marks_complete_valid_malformed_and_contradictory_evidence(monkeypatch, tmp_path):
    root = _leave_completed_pair_running(monkeypatch, tmp_path)
    live._exclusive_write(root / "recovery-failure-receipt.json", _current_recovery_receipt())
    live._exclusive_write(root / "failed-receipt.json", {})
    inventory = live._inventory_recovery_evidence(
        proposal_hash="a" * 64, acceptance_hash="b" * 64,
        implementation_review_hash="e" * 64,
    )
    assert inventory["completed"][0] is True
    assert inventory["recovery"][0] is True
    assert inventory["failed"][0] is False
    assert inventory["malformed"] is True and inventory["contradictory"] is True


def test_failure_publication_requires_private_evidence_when_applicable():
    valid = [
        "REQUIRED_CLEANUP_ATTEMPTED", "PRIVATE_FAILURE_EVIDENCE_DURABLE",
        "FAILED_OR_RECOVERY_RECEIPT_DURABLE", "CAS_FAILED_TERMINAL",
    ]
    live.validate_publication_events(valid, success=False, private_failure_evidence_applicable=True)
    with pytest.raises(ValueError, match="cardinality"):
        live.validate_publication_events(
            ["REQUIRED_CLEANUP_ATTEMPTED", "FAILED_OR_RECOVERY_RECEIPT_DURABLE", "CAS_FAILED_TERMINAL"],
            success=False, private_failure_evidence_applicable=True,
        )
    with pytest.raises(ValueError, match="private-evidence cardinality"):
        live.validate_publication_events(valid, success=False, private_failure_evidence_applicable=False)
    with pytest.raises(ValueError, match="ordering"):
        live.validate_publication_events(
            ["REQUIRED_CLEANUP_ATTEMPTED", "FAILED_OR_RECOVERY_RECEIPT_DURABLE", "PRIVATE_FAILURE_EVIDENCE_DURABLE", "CAS_FAILED_TERMINAL"],
            success=False, private_failure_evidence_applicable=True,
        )


def test_commitment_limitation_remains_explicit_and_unclosed():
    limitation = live.CRYPTOGRAPHIC_COMMITMENT_LIMITATION.casefold()
    assert "not a keyed authentication" in limitation
    assert "does not prove publisher identity" in limitation


def _load_v15_commitment(root):
    raw = (root / "failed-terminal-commitment.json").read_bytes()
    return raw, json.loads(raw)


def _validate_v15_commitment(commitment):
    return live.validate_failed_terminal_commitment(
        commitment, proposal_hash="a" * 64, acceptance_hash="b" * 64,
        implementation_review_hash="e" * 64,
    )


def test_v15_absent_commitment_exact_graph_and_state_binding_are_stable(monkeypatch, tmp_path):
    root = _install_fake_run(monkeypatch, tmp_path, fail_sql="TRANSACTION_CONTROL")
    selected = live.execute_authorized_run()
    commitment_raw, commitment = _load_v15_commitment(root)
    assert set(commitment) == live.FAILED_TERMINAL_COMMITMENT_KEYS
    assert commitment["private_evidence_status"] == "ABSENT_PROVEN_EMPTY"
    assert commitment["private_failure_evidence_path"] is None
    assert commitment["absence_proof_path"].startswith("cleanup-absence-proofs/sha256-")
    state = json.loads((root / "state.json").read_bytes())
    assert state["terminal_artifact_sha256"] == live._hash_bytes(commitment_raw)
    assert _validate_v15_commitment(commitment)[1] == selected
    before = {path.relative_to(root): path.read_bytes() for path in root.rglob("*") if path.is_file()}
    monkeypatch.setattr(live, "_create_engine", lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("DB path reached")))
    assert live.execute_authorized_run() == selected
    assert {path.relative_to(root): path.read_bytes() for path in root.rglob("*") if path.is_file()} == before


def test_v15_valid_private_evidence_cross_binds_selected_failed_receipt(monkeypatch, tmp_path):
    root = _install_fake_run(
        monkeypatch, tmp_path, fail_sql="TRANSACTION_CONTROL",
        fail_operation="ENGINE_DISPOSE",
    )
    selected = live.execute_authorized_run()
    _, commitment = _load_v15_commitment(root)
    assert commitment["private_evidence_status"] == "VALID"
    evidence_raw = live._terminal_artifact_raw(commitment["private_failure_evidence_path"])
    evidence = json.loads(evidence_raw)
    assert evidence["failed_receipt_sha256"] == commitment["selected_receipt_sha256"]
    assert commitment["private_failure_evidence_sha256"] == live._hash_bytes(evidence_raw)
    assert _validate_v15_commitment(commitment)[1] == selected


def test_v15_malformed_private_evidence_without_authenticated_ledgers_is_preserved(monkeypatch, tmp_path):
    root = _install_running_without_terminal_evidence(monkeypatch, tmp_path)
    malformed_path, malformed_raw = live._publish_content_addressed(
        live.PRIVATE_FAILURE_EVIDENCE_DIR,
        live.PRIVATE_EVIDENCE_SUCCESSOR_STAGING_PATH,
        {"opaque": "preserve-only"},
    )
    monkeypatch.setattr(live, "_create_engine", lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("DB path reached")))
    selected = live.execute_authorized_run()
    _, commitment = _load_v15_commitment(root)
    assert commitment["private_evidence_status"] == "MALFORMED_PRESERVED"
    assert commitment["private_failure_evidence_path"] == malformed_path
    assert commitment["private_failure_evidence_sha256"] == live._hash_bytes(malformed_raw)
    assert live._terminal_artifact_raw(malformed_path) == malformed_raw
    assert json.loads((root / "state.json").read_bytes())["state"] == "FAILED_TERMINAL"
    before = {path.relative_to(root): path.read_bytes() for path in root.rglob("*") if path.is_file()}
    assert live.execute_authorized_run() == selected
    assert {path.relative_to(root): path.read_bytes() for path in root.rglob("*") if path.is_file()} == before


@pytest.mark.parametrize("attack", [
    "extra", "missing", "selected_hash", "proof_hash", "proof_path",
    "unexpected_evidence", "status", "inventory_omit", "inventory_reorder",
    "inventory_hash",
])
def test_v15_absent_commitment_schema_relation_and_inventory_attacks_fail(monkeypatch, tmp_path, attack):
    root = _install_fake_run(monkeypatch, tmp_path, fail_sql="TRANSACTION_CONTROL")
    live.execute_authorized_run()
    _, commitment = _load_v15_commitment(root)
    if attack == "extra": commitment["extra"] = True
    elif attack == "missing": del commitment["absence_proof_sha256"]
    elif attack == "selected_hash": commitment["selected_receipt_sha256"] = "9" * 64
    elif attack == "proof_hash": commitment["absence_proof_sha256"] = "9" * 64
    elif attack == "proof_path": commitment["absence_proof_path"] = "cleanup-absence-proofs/sha256-" + "9" * 64 + ".json"
    elif attack == "unexpected_evidence": commitment["private_failure_evidence_path"] = "private-failure-evidence.json"
    elif attack == "status": commitment["private_evidence_status"] = "VALID"
    elif attack == "inventory_omit": commitment["preserved_terminal_inventory"].pop()
    elif attack == "inventory_reorder": commitment["preserved_terminal_inventory"].reverse()
    else: commitment["preserved_terminal_inventory"][-1]["sha256"] = "9" * 64
    with pytest.raises((ValueError, FileNotFoundError)):
        _validate_v15_commitment(commitment)


@pytest.mark.parametrize("attack", ["receipt_hash", "orphan_attempt", "cleanup_failure", "extra"])
def test_v15_absence_proof_attacks_fail(monkeypatch, tmp_path, attack):
    root = _install_fake_run(monkeypatch, tmp_path, fail_sql="TRANSACTION_CONTROL")
    selected = live.execute_authorized_run()
    _, proof = _only_content_artifact(root / "cleanup-absence-proofs")
    if attack == "receipt_hash": proof["selected_receipt_sha256"] = "9" * 64
    elif attack == "orphan_attempt": proof["operation_records"].append({"ordinal": 999, "operation": "ENGINE_DISPOSE", "phase": "ATTEMPT", "outcome": None})
    elif attack == "cleanup_failure": proof["operation_records"][-1]["outcome"] = "FAILURE"
    else: proof["extra"] = True
    with pytest.raises(ValueError):
        live.validate_cleanup_absence_proof(
            proof, selected_receipt_bytes=live._canonical_bytes(selected),
            proposal_hash="a" * 64, acceptance_hash="b" * 64,
            implementation_review_hash="e" * 64,
        )


@pytest.mark.parametrize(("stage", "expected"), [
    ("environment", "DATABASE_ENVIRONMENT_FAILURE"),
    ("engine", "TRANSACTION_FAILURE"),
    ("transaction_sql", "TRANSACTION_FAILURE"),
    ("manifest_sql", "MANIFEST_FAILURE"),
    ("endpoint_sql", "ENDPOINT_QUERY_FAILURE"),
    ("selection", "SELECTION_ABSTENTION"),
    ("durability", "DURABILITY_FAILURE"),
])
def test_v15_absence_proof_derives_and_binds_exact_public_failure_class(monkeypatch, tmp_path, stage, expected):
    fail_operation = "ENGINE_CREATE" if stage == "engine" else None
    fail_sql = {
        "transaction_sql": "TRANSACTION_CONTROL",
        "manifest_sql": "SCHEMA_INTROSPECTION",
        "endpoint_sql": "ENDPOINT_VALUE_QUERY",
    }.get(stage)
    root = _install_fake_run(monkeypatch, tmp_path, fail_operation=fail_operation, fail_sql=fail_sql)
    if stage == "environment":
        monkeypatch.setattr(live.os, "environ", {})
    elif stage == "selection":
        monkeypatch.setattr(live._kernel_module, "evaluate_synthetic_complete_universe_v8", lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("synthetic")))
    elif stage == "durability":
        monkeypatch.setattr(live.secrets, "token_bytes", lambda size: (_ for _ in ()).throw(RuntimeError("synthetic")))
    selected = live.execute_authorized_run()
    _, proof = _only_content_artifact(root / "cleanup-absence-proofs")
    assert selected["failure_class"] == expected
    live.validate_cleanup_absence_proof(
        proof, selected_receipt_bytes=live._canonical_bytes(selected),
        proposal_hash="a" * 64, acceptance_hash="b" * 64,
        implementation_review_hash="e" * 64,
    )
    mismatch = deepcopy(selected)
    mismatch["failure_class"] = next(value for value in sorted(live.FAILURE_CLASSES) if value != expected)
    mismatch_bytes = live._canonical_bytes(mismatch)
    mismatch_proof = deepcopy(proof)
    mismatch_proof["selected_receipt_sha256"] = live._hash_bytes(mismatch_bytes)
    with pytest.raises(ValueError, match="failure class differs"):
        live.validate_cleanup_absence_proof(
            mismatch_proof, selected_receipt_bytes=mismatch_bytes,
            proposal_hash="a" * 64, acceptance_hash="b" * 64,
            implementation_review_hash="e" * 64,
        )


def test_v15_running_recovery_resumes_one_authenticated_absence_relation(monkeypatch, tmp_path):
    root = _install_fake_run(monkeypatch, tmp_path, fail_sql="TRANSACTION_CONTROL")
    original_publish = live._publish_failed_terminal_commitment
    monkeypatch.setattr(
        live, "_publish_failed_terminal_commitment",
        lambda commitment: (_ for _ in ()).throw(OSError("synthetic pre-commitment crash")),
    )
    with pytest.raises(OSError, match="pre-commitment crash"):
        live.execute_authorized_run()
    assert json.loads((root / "state.json").read_bytes())["state"] == "RUNNING"
    assert (root / "failed-receipt.json").is_file()
    assert len(list((root / "cleanup-absence-proofs").iterdir())) == 1
    assert not (root / "failed-terminal-commitment.json").exists()
    monkeypatch.setattr(live, "_publish_failed_terminal_commitment", original_publish)
    monkeypatch.setattr(live, "_create_engine", lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("DB path reached")))
    selected = live.execute_authorized_run()
    assert selected["failure_class"] == "TRANSACTION_FAILURE"
    assert json.loads((root / "state.json").read_bytes())["state"] == "FAILED_TERMINAL"


def test_v15_malformed_status_rejects_semantically_valid_evidence(monkeypatch, tmp_path):
    root = _install_fake_run(
        monkeypatch, tmp_path, fail_sql="TRANSACTION_CONTROL",
        fail_operation="ENGINE_DISPOSE",
    )
    live.execute_authorized_run()
    _, commitment = _load_v15_commitment(root)
    commitment["private_evidence_status"] = "MALFORMED_PRESERVED"
    with pytest.raises(ValueError, match="MALFORMED"):
        _validate_v15_commitment(commitment)


def test_v15_successor_directory_and_hardlink_rules_fail_closed(monkeypatch, tmp_path):
    root = _install_fake_run(monkeypatch, tmp_path, fail_sql="TRANSACTION_CONTROL")
    live.execute_authorized_run()
    proof_path, _ = _only_content_artifact(root / "cleanup-absence-proofs")
    alias = root / "cleanup-absence-proofs" / ("sha256-" + "9" * 64 + ".json")
    os.link(proof_path, alias)
    with pytest.raises(ValueError, match="unsupported entry"):
        live._verify_successor_directory(root / "cleanup-absence-proofs", create=False)
    alias.unlink()
    (root / "cleanup-absence-proofs").chmod(0o770)
    with pytest.raises(ValueError, match="ownership or mode"):
        live._verify_successor_directory(root / "cleanup-absence-proofs", create=False)


def test_v15_atomic_publication_never_replaces_existing_destination(tmp_path):
    source, destination = tmp_path / "source", tmp_path / "destination"
    source.write_bytes(b"new")
    destination.write_bytes(b"preserved")
    with pytest.raises(FileExistsError):
        live._atomic_no_replace(source, destination)
    assert source.read_bytes() == b"new"
    assert destination.read_bytes() == b"preserved"


def test_v15_commitment_staging_resumes_exactly_after_promotion_crash(monkeypatch, tmp_path):
    root = _install_fake_run(monkeypatch, tmp_path, fail_sql="TRANSACTION_CONTROL")
    real_rename = live._atomic_no_replace
    def crash_commitment(source, destination):
        if Path(source) == live.FAILED_TERMINAL_COMMITMENT_STAGING_PATH:
            raise OSError("synthetic commitment promotion crash")
        return real_rename(source, destination)
    monkeypatch.setattr(live, "_atomic_no_replace", crash_commitment)
    with pytest.raises(OSError, match="commitment promotion crash"):
        live.execute_authorized_run()
    staged = (root / "failed-terminal-commitment.next").read_bytes()
    assert json.loads((root / "state.json").read_bytes())["state"] == "RUNNING"
    monkeypatch.setattr(live, "_atomic_no_replace", real_rename)
    monkeypatch.setattr(live, "_create_engine", lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("DB path reached")))
    selected = live.execute_authorized_run()
    assert selected["artifact"] == "stage3_outcome_FX_policy_v3_failed_receipt"
    assert (root / "failed-terminal-commitment.json").read_bytes() == staged
    assert not (root / "failed-terminal-commitment.next").exists()


def _install_running_without_terminal_evidence(monkeypatch, tmp_path):
    root = _install_fake_run(monkeypatch, tmp_path)
    root.mkdir(mode=0o700)
    _, running_raw = live._expected_preterminal_states(
        proposal_hash="a" * 64, acceptance_hash="b" * 64,
        implementation_hash="d" * 64,
    )
    live._exclusive_write(root / "state.json", json.loads(running_raw))
    return root


def test_v17_governance_and_exact_four_status_set_are_bound():
    live.validate_construction_governance()
    assert live.PRIVATE_EVIDENCE_STATUSES == {
        "VALID", "MALFORMED_PRESERVED", "ABSENT_PROVEN_EMPTY",
        "UNAVAILABLE_AFTER_CRASH",
    }
    assert live.DESIGN_SHA256 == "bcaefa6f1b6aac6884e3bb32f1e407daaab98f9c5ac0c9a4606b7bf16b52c19d"
    assert live.DESIGN_REVIEW_SHA256 == "fdd628194296538d7f33ce0f067fd3ff7be6efbe57d7bd178dc8599353f9c87d"
    assert live.CONSTRUCTION_REQUEST_SHA256 == "d059ee2b2d55c81e8e9305c1ca97d0a75955678fb4905db89055e8d1c950e54a"
    assert live.CONSTRUCTION_ACCEPTANCE_SHA256 == "2ea4ede37ac34dcbff5ffcc3f505e13974902140b6c737959f776293667dedea"


def test_v17_unavailable_after_crash_exact_commitment_and_db_free_reentry(monkeypatch, tmp_path):
    root = _install_running_without_terminal_evidence(monkeypatch, tmp_path)
    selected = live.execute_authorized_run()
    commitment_raw, commitment = _load_v15_commitment(root)
    assert selected["artifact"] == "stage3_outcome_FX_policy_v3_recovery_failure_receipt"
    assert selected["failure_class"] == "RECOVERY_FAILURE"
    assert commitment["private_evidence_status"] == "UNAVAILABLE_AFTER_CRASH"
    assert commitment["selected_receipt_path"].startswith("recovery-receipts/sha256-")
    assert all(commitment[key] is None for key in (
        "private_failure_evidence_path", "private_failure_evidence_sha256",
        "absence_proof_path", "absence_proof_sha256",
    ))
    state = json.loads((root / "state.json").read_bytes())
    assert state["terminal_artifact_sha256"] == live._hash_bytes(commitment_raw)
    assert not (root / "cleanup-absence-proofs").exists()
    before = {path.relative_to(root): path.read_bytes() for path in root.rglob("*") if path.is_file()}
    monkeypatch.setattr(live, "_create_engine", lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("DB path reached")))
    assert live.execute_authorized_run() == selected
    assert {path.relative_to(root): path.read_bytes() for path in root.rglob("*") if path.is_file()} == before


@pytest.mark.parametrize("ledgers", [([], None), (None, []), ([], [])])
def test_v16_unavailable_rejects_synthesized_or_partial_empty_ledgers(monkeypatch, tmp_path, ledgers):
    root = _install_running_without_terminal_evidence(monkeypatch, tmp_path)
    recovery = _current_recovery_receipt()
    selected_path, _ = live._publish_content_addressed(
        live.RECOVERY_RECEIPTS_DIR, live.RECOVERY_SUCCESSOR_STAGING_PATH, recovery,
    )
    with pytest.raises(ValueError, match="cannot use reconstructed ledgers"):
        live._commit_failed_terminal_v15(
            selected_receipt_path=selected_path, selected_receipt=recovery,
            operation_records=ledgers[0], sql_records=ledgers[1],
            proposal_hash="a" * 64, acceptance_hash="b" * 64,
            implementation_review_hash="e" * 64,
            unavailable_after_crash=True,
        )
    assert json.loads((root / "state.json").read_bytes())["state"] == "RUNNING"
    assert not (root / "failed-terminal-commitment.json").exists()


def test_v16_unavailable_cannot_be_used_for_initial_nonrecovery_failure(monkeypatch, tmp_path):
    root = _install_fake_run(monkeypatch, tmp_path, fail_sql="TRANSACTION_CONTROL")
    selected = live.execute_authorized_run()
    _, commitment = _load_v15_commitment(root)
    commitment.update({
        "private_evidence_status": "UNAVAILABLE_AFTER_CRASH",
        "private_failure_evidence_path": None,
        "private_failure_evidence_sha256": None,
        "absence_proof_path": None,
        "absence_proof_sha256": None,
    })
    assert selected["artifact"] == "stage3_outcome_FX_policy_v3_failed_receipt"
    with pytest.raises(ValueError, match="selected receipt differs"):
        _validate_v15_commitment(commitment)


@pytest.mark.parametrize("field", [
    "private_failure_evidence_path", "private_failure_evidence_sha256",
    "absence_proof_path", "absence_proof_sha256",
])
def test_v17_unavailable_rejects_every_nonnull_evidence_or_proof_field(monkeypatch, tmp_path, field):
    root = _install_running_without_terminal_evidence(monkeypatch, tmp_path)
    live.execute_authorized_run()
    _, commitment = _load_v15_commitment(root)
    commitment[field] = "9" * 64
    with pytest.raises(ValueError, match="evidence relation differs"):
        _validate_v15_commitment(commitment)


def test_v17_missing_or_unknown_status_branch_fails_closed(monkeypatch, tmp_path):
    root = _install_running_without_terminal_evidence(monkeypatch, tmp_path)
    live.execute_authorized_run()
    _, commitment = _load_v15_commitment(root)
    del commitment["private_evidence_status"]
    with pytest.raises(ValueError):
        _validate_v15_commitment(commitment)
    _, commitment = _load_v15_commitment(root)
    commitment["private_evidence_status"] = "UNKNOWN"
    with pytest.raises(ValueError, match="status differs"):
        _validate_v15_commitment(commitment)


def test_v17_valid_absence_proof_prevents_unavailable_classification(monkeypatch, tmp_path):
    root = _install_fake_run(monkeypatch, tmp_path, fail_sql="TRANSACTION_CONTROL")
    original_publish = live._publish_failed_terminal_commitment
    monkeypatch.setattr(
        live, "_publish_failed_terminal_commitment",
        lambda commitment: (_ for _ in ()).throw(OSError("synthetic pre-commitment crash")),
    )
    with pytest.raises(OSError, match="pre-commitment crash"):
        live.execute_authorized_run()
    monkeypatch.setattr(live, "_publish_failed_terminal_commitment", original_publish)
    monkeypatch.setattr(live, "_create_engine", lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("DB path reached")))
    selected = live.execute_authorized_run()
    _, commitment = _load_v15_commitment(root)
    assert selected["artifact"] == "stage3_outcome_FX_policy_v3_failed_receipt"
    assert commitment["private_evidence_status"] == "ABSENT_PROVEN_EMPTY"
    assert commitment["selected_receipt_path"] == "failed-receipt.json"


def test_v17_missing_failed_receipt_is_reconstructed_from_durable_absence_proof(monkeypatch, tmp_path):
    root = _install_fake_run(monkeypatch, tmp_path, fail_sql="TRANSACTION_CONTROL")
    original_write = live._exclusive_write
    def crash_before_receipt(path, value):
        if path == live.FAILED_RECEIPT_PATH:
            raise OSError("synthetic receipt crash")
        return original_write(path, value)
    monkeypatch.setattr(live, "_exclusive_write", crash_before_receipt)
    with pytest.raises(OSError, match="receipt crash"):
        live.execute_authorized_run()
    assert not (root / "failed-receipt.json").exists()
    assert len(list((root / "cleanup-absence-proofs").iterdir())) == 1
    monkeypatch.setattr(live, "_exclusive_write", original_write)
    monkeypatch.setattr(live, "_create_engine", lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("DB path reached")))
    selected = live.execute_authorized_run()
    _, commitment = _load_v15_commitment(root)
    assert selected["failure_class"] == "TRANSACTION_FAILURE"
    assert commitment["private_evidence_status"] == "ABSENT_PROVEN_EMPTY"
    assert commitment["selected_receipt_path"] == "failed-receipt.json"


def test_v17_unavailable_inventory_rejects_late_valid_absence_proof(monkeypatch, tmp_path):
    root = _install_running_without_terminal_evidence(monkeypatch, tmp_path)
    selected = live.execute_authorized_run()
    _, commitment = _load_v15_commitment(root)
    proof = live.build_cleanup_absence_proof(
        [], [], selected_receipt={**selected, "failure_class": "DATABASE_ENVIRONMENT_FAILURE", "artifact": "stage3_outcome_FX_policy_v3_failed_receipt"},
        proposal_hash="a" * 64, acceptance_hash="b" * 64,
        implementation_review_hash="e" * 64,
    )
    live._publish_content_addressed(
        live.CLEANUP_ABSENCE_PROOFS_DIR, live.ABSENCE_PROOF_STAGING_PATH, proof,
    )
    with pytest.raises(ValueError, match="inventory differs"):
        _validate_v15_commitment(commitment)


def test_v17_unavailable_validator_independently_rejects_reconstructible_absence_proof(monkeypatch, tmp_path):
    root = _install_running_without_terminal_evidence(monkeypatch, tmp_path)
    selected = live.execute_authorized_run()
    _, commitment = _load_v15_commitment(root)
    failed = {
        **selected,
        "artifact": "stage3_outcome_FX_policy_v3_failed_receipt",
        "failure_class": "DATABASE_ENVIRONMENT_FAILURE",
    }
    proof = live.build_cleanup_absence_proof(
        [], [], selected_receipt=failed,
        proposal_hash="a" * 64, acceptance_hash="b" * 64,
        implementation_review_hash="e" * 64,
    )
    live._publish_content_addressed(
        live.CLEANUP_ABSENCE_PROOFS_DIR, live.ABSENCE_PROOF_STAGING_PATH, proof,
    )
    commitment["preserved_terminal_inventory"] = live.build_preserved_terminal_inventory(
        selected_receipt_path=commitment["selected_receipt_path"],
        proposal_hash="a" * 64, acceptance_hash="b" * 64,
        implementation_review_hash="e" * 64,
    )
    with pytest.raises(ValueError, match="reconstructible absence proof"):
        _validate_v15_commitment(commitment)


def test_v17_unavailable_validator_independently_rejects_reconstructible_private_evidence(monkeypatch, tmp_path):
    root = _install_running_without_terminal_evidence(monkeypatch, tmp_path)
    selected = live.execute_authorized_run()
    _, commitment = _load_v15_commitment(root)
    failed = {
        **selected,
        "artifact": "stage3_outcome_FX_policy_v3_failed_receipt",
        "failure_class": "DATABASE_ENVIRONMENT_FAILURE",
    }
    evidence = live.build_private_failure_evidence(
        [], [], public_failure_class="DATABASE_ENVIRONMENT_FAILURE",
        primary_before_cleanup=True, failed_receipt=failed,
        proposal_hash="a" * 64, acceptance_hash="b" * 64,
        implementation_review_hash="e" * 64,
    )
    live._publish_content_addressed(
        live.PRIVATE_FAILURE_EVIDENCE_DIR,
        live.PRIVATE_EVIDENCE_SUCCESSOR_STAGING_PATH,
        evidence,
    )
    commitment["preserved_terminal_inventory"] = live.build_preserved_terminal_inventory(
        selected_receipt_path=commitment["selected_receipt_path"],
        proposal_hash="a" * 64, acceptance_hash="b" * 64,
        implementation_review_hash="e" * 64,
    )
    with pytest.raises(ValueError, match="reconstructible private evidence"):
        _validate_v15_commitment(commitment)


def test_v17_legacy_fixed_malformed_evidence_executes_and_reenters(monkeypatch, tmp_path):
    root = _install_running_without_terminal_evidence(monkeypatch, tmp_path)
    malformed_raw = live._exclusive_write(live.PRIVATE_FAILURE_EVIDENCE_PATH, {"opaque": "legacy"})
    selected = live.execute_authorized_run()
    _, commitment = _load_v15_commitment(root)
    assert commitment["private_evidence_status"] == "MALFORMED_PRESERVED"
    assert commitment["private_failure_evidence_path"] == "private-failure-evidence.json"
    assert commitment["private_failure_evidence_sha256"] == live._hash_bytes(malformed_raw)
    before = {path.relative_to(root): path.read_bytes() for path in root.rglob("*") if path.is_file()}
    monkeypatch.setattr(live, "_create_engine", lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("DB path reached")))
    assert live.execute_authorized_run() == selected
    assert {path.relative_to(root): path.read_bytes() for path in root.rglob("*") if path.is_file()} == before


def test_v17_multiple_malformed_evidence_is_unavailable_without_selected_claim(monkeypatch, tmp_path):
    root = _install_running_without_terminal_evidence(monkeypatch, tmp_path)
    live._exclusive_write(live.PRIVATE_FAILURE_EVIDENCE_PATH, {"opaque": "legacy"})
    live._publish_content_addressed(
        live.PRIVATE_FAILURE_EVIDENCE_DIR,
        live.PRIVATE_EVIDENCE_SUCCESSOR_STAGING_PATH,
        {"opaque": "content"},
    )
    selected = live.execute_authorized_run()
    _, commitment = _load_v15_commitment(root)
    assert commitment["private_evidence_status"] == "UNAVAILABLE_AFTER_CRASH"
    assert all(commitment[key] is None for key in (
        "private_failure_evidence_path", "private_failure_evidence_sha256",
        "absence_proof_path", "absence_proof_sha256",
    ))
    malformed = [
        item for item in commitment["preserved_terminal_inventory"]
        if item["classification"] == "MALFORMED_PRESERVED"
        and (item["path"] == "private-failure-evidence.json" or item["path"].startswith("private-failure-evidence/"))
    ]
    assert len(malformed) == 2
    attacked = deepcopy(commitment)
    attacked.update({
        "private_evidence_status": "MALFORMED_PRESERVED",
        "private_failure_evidence_path": malformed[0]["path"],
        "private_failure_evidence_sha256": malformed[0]["sha256"],
    })
    with pytest.raises(ValueError, match="cardinality differs"):
        _validate_v15_commitment(attacked)
    monkeypatch.setattr(live, "_create_engine", lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("DB path reached")))
    assert live.execute_authorized_run() == selected


def test_v17_valid_evidence_precedes_valid_proof_and_malformed(monkeypatch, tmp_path):
    root = _install_fake_run(
        monkeypatch, tmp_path, fail_sql="TRANSACTION_CONTROL",
        fail_operation="ENGINE_DISPOSE",
    )
    original_publish = live._publish_failed_terminal_commitment
    monkeypatch.setattr(
        live, "_publish_failed_terminal_commitment",
        lambda commitment: (_ for _ in ()).throw(OSError("synthetic pre-commitment crash")),
    )
    with pytest.raises(OSError, match="pre-commitment crash"):
        live.execute_authorized_run()
    failed = json.loads((root / "failed-receipt.json").read_bytes())
    records = []
    for operation in (
        "ENGINE_CREATE", "DRIVER_CONNECT", "POOL_CHECKOUT", "TRANSACTION_BEGIN",
        "TRANSACTION_ROLLBACK", "CONNECTION_CLOSE", "POOL_CHECKIN", "ENGINE_DISPOSE",
    ):
        records.extend(_pair(operation, len(records) + 1))
    proof = live.build_cleanup_absence_proof(
        records, _frozen_sql_records(failed_class="TRANSACTION_CONTROL"),
        selected_receipt=failed, proposal_hash="a" * 64,
        acceptance_hash="b" * 64, implementation_review_hash="e" * 64,
    )
    live._publish_content_addressed(
        live.CLEANUP_ABSENCE_PROOFS_DIR, live.ABSENCE_PROOF_STAGING_PATH, proof,
    )
    live._exclusive_write(live.PRIVATE_FAILURE_EVIDENCE_PATH, {"opaque": "lower-priority"})
    monkeypatch.setattr(live, "_publish_failed_terminal_commitment", original_publish)
    selected = live.execute_authorized_run()
    _, commitment = _load_v15_commitment(root)
    assert selected == failed
    assert commitment["private_evidence_status"] == "VALID"
    assert commitment["private_failure_evidence_path"].startswith("private-failure-evidence/sha256-")
    proof_item = next(
        item for item in commitment["preserved_terminal_inventory"]
        if item["path"].startswith("cleanup-absence-proofs/")
    )
    attacked = deepcopy(commitment)
    attacked.update({
        "private_evidence_status": "ABSENT_PROVEN_EMPTY",
        "private_failure_evidence_path": None,
        "private_failure_evidence_sha256": None,
        "absence_proof_path": proof_item["path"],
        "absence_proof_sha256": proof_item["sha256"],
    })
    with pytest.raises(ValueError, match="ABSENT private evidence precedence differs"):
        _validate_v15_commitment(attacked)


def test_v17_valid_proof_precedes_single_malformed_evidence(monkeypatch, tmp_path):
    root = _install_fake_run(monkeypatch, tmp_path, fail_sql="TRANSACTION_CONTROL")
    original_publish = live._publish_failed_terminal_commitment
    monkeypatch.setattr(
        live, "_publish_failed_terminal_commitment",
        lambda commitment: (_ for _ in ()).throw(OSError("synthetic pre-commitment crash")),
    )
    with pytest.raises(OSError, match="pre-commitment crash"):
        live.execute_authorized_run()
    live._exclusive_write(live.PRIVATE_FAILURE_EVIDENCE_PATH, {"opaque": "lower-priority"})
    monkeypatch.setattr(live, "_publish_failed_terminal_commitment", original_publish)
    selected = live.execute_authorized_run()
    _, commitment = _load_v15_commitment(root)
    assert selected["failure_class"] == "TRANSACTION_FAILURE"
    assert commitment["private_evidence_status"] == "ABSENT_PROVEN_EMPTY"
    assert commitment["absence_proof_path"].startswith("cleanup-absence-proofs/sha256-")
    malformed_item = next(
        item for item in commitment["preserved_terminal_inventory"]
        if item["path"] == "private-failure-evidence.json"
    )
    attacked = deepcopy(commitment)
    attacked.update({
        "private_evidence_status": "MALFORMED_PRESERVED",
        "private_failure_evidence_path": malformed_item["path"],
        "private_failure_evidence_sha256": malformed_item["sha256"],
        "absence_proof_path": None,
        "absence_proof_sha256": None,
    })
    with pytest.raises(ValueError, match="precedence differs"):
        _validate_v15_commitment(attacked)


@pytest.mark.parametrize("extra", ["failed", "evidence", "proof", "commitment", "recovery"])
def test_v17_completed_pair_plus_any_extra_terminal_artifact_preserves_running(monkeypatch, tmp_path, extra):
    root = _leave_completed_pair_running(monkeypatch, tmp_path)
    if extra == "failed":
        live._exclusive_write(live.FAILED_RECEIPT_PATH, {"opaque": "coexisting"})
    elif extra == "evidence":
        live._publish_content_addressed(
            live.PRIVATE_FAILURE_EVIDENCE_DIR,
            live.PRIVATE_EVIDENCE_SUCCESSOR_STAGING_PATH,
            {"opaque": "coexisting"},
        )
    elif extra == "proof":
        live._publish_content_addressed(
            live.CLEANUP_ABSENCE_PROOFS_DIR,
            live.ABSENCE_PROOF_STAGING_PATH,
            {"opaque": "coexisting"},
        )
    elif extra == "commitment":
        live._exclusive_write(live.FAILED_TERMINAL_COMMITMENT_PATH, {"opaque": "coexisting"})
    else:
        live._exclusive_write(live.RECOVERY_RECEIPT_PATH, {"opaque": "coexisting"})
    before = {path.relative_to(root): path.read_bytes() for path in root.rglob("*") if path.is_file()}
    monkeypatch.setattr(live, "_create_engine", lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("DB path reached")))
    with pytest.raises(live.FXRunRecoveryDesignConflict, match="completed pair coexists"):
        live.execute_authorized_run()
    assert json.loads((root / "state.json").read_bytes())["state"] == "RUNNING"
    assert {path.relative_to(root): path.read_bytes() for path in root.rglob("*") if path.is_file()} == before


def test_v17_multiple_valid_evidence_relations_fail_execution_even_when_bytes_match(monkeypatch, tmp_path):
    root = _install_fake_run(
        monkeypatch, tmp_path, fail_sql="TRANSACTION_CONTROL",
        fail_operation="ENGINE_DISPOSE",
    )
    original_publish = live._publish_failed_terminal_commitment
    monkeypatch.setattr(
        live, "_publish_failed_terminal_commitment",
        lambda commitment: (_ for _ in ()).throw(OSError("synthetic pre-commitment crash")),
    )
    with pytest.raises(OSError, match="pre-commitment crash"):
        live.execute_authorized_run()
    _, evidence = _only_content_artifact(root / "private-failure-evidence")
    live._exclusive_write(live.PRIVATE_FAILURE_EVIDENCE_PATH, evidence)
    monkeypatch.setattr(live, "_publish_failed_terminal_commitment", original_publish)
    before = {path.relative_to(root): path.read_bytes() for path in root.rglob("*") if path.is_file()}
    with pytest.raises(live.FXRunRecoveryDesignConflict, match="multiple valid private evidence"):
        live.execute_authorized_run()
    assert json.loads((root / "state.json").read_bytes())["state"] == "RUNNING"
    assert {path.relative_to(root): path.read_bytes() for path in root.rglob("*") if path.is_file()} == before


def test_v17_multiple_valid_absence_proofs_fail_execution(monkeypatch, tmp_path):
    root = _install_fake_run(monkeypatch, tmp_path, fail_sql="TRANSACTION_CONTROL")
    original_publish = live._publish_failed_terminal_commitment
    monkeypatch.setattr(
        live, "_publish_failed_terminal_commitment",
        lambda commitment: (_ for _ in ()).throw(OSError("synthetic pre-commitment crash")),
    )
    with pytest.raises(OSError, match="pre-commitment crash"):
        live.execute_authorized_run()
    failed = json.loads((root / "failed-receipt.json").read_bytes())
    second_proof = live.build_cleanup_absence_proof(
        _pair("ENGINE_CREATE", 1, outcome="FAILURE"), [], selected_receipt=failed,
        proposal_hash="a" * 64, acceptance_hash="b" * 64,
        implementation_review_hash="e" * 64,
    )
    live._publish_content_addressed(
        live.CLEANUP_ABSENCE_PROOFS_DIR, live.ABSENCE_PROOF_STAGING_PATH, second_proof,
    )
    monkeypatch.setattr(live, "_publish_failed_terminal_commitment", original_publish)
    before = {path.relative_to(root): path.read_bytes() for path in root.rglob("*") if path.is_file()}
    with pytest.raises(live.FXRunRecoveryDesignConflict, match="multiple valid absence proof"):
        live.execute_authorized_run()
    assert json.loads((root / "state.json").read_bytes())["state"] == "RUNNING"
    assert {path.relative_to(root): path.read_bytes() for path in root.rglob("*") if path.is_file()} == before


def _rebind_failed_terminal_commitment_for_attack(root, commitment):
    commitment_raw = live._canonical_bytes(commitment)
    (root / "failed-terminal-commitment.json").write_bytes(commitment_raw)
    state = json.loads((root / "state.json").read_bytes())
    state["terminal_artifact_sha256"] = live._hash_bytes(commitment_raw)
    (root / "state.json").write_bytes(live._canonical_bytes(state))


def test_v17_multiple_valid_evidence_relations_fail_state_bound_reentry(monkeypatch, tmp_path):
    root = _install_fake_run(
        monkeypatch, tmp_path, fail_sql="TRANSACTION_CONTROL",
        fail_operation="ENGINE_DISPOSE",
    )
    live.execute_authorized_run()
    _, evidence = _only_content_artifact(root / "private-failure-evidence")
    live._exclusive_write(live.PRIVATE_FAILURE_EVIDENCE_PATH, evidence)
    _, commitment = _load_v15_commitment(root)
    commitment["preserved_terminal_inventory"] = live.build_preserved_terminal_inventory(
        selected_receipt_path=commitment["selected_receipt_path"],
        proposal_hash="a" * 64, acceptance_hash="b" * 64,
        implementation_review_hash="e" * 64,
    )
    _rebind_failed_terminal_commitment_for_attack(root, commitment)
    monkeypatch.setattr(live, "_create_engine", lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("DB path reached")))
    with pytest.raises(ValueError, match="relation cardinality differs"):
        live.execute_authorized_run()


def test_v17_multiple_valid_proofs_fail_state_bound_reentry(monkeypatch, tmp_path):
    root = _install_fake_run(monkeypatch, tmp_path, fail_sql="TRANSACTION_CONTROL")
    failed = live.execute_authorized_run()
    second_proof = live.build_cleanup_absence_proof(
        _pair("ENGINE_CREATE", 1, outcome="FAILURE"), [], selected_receipt=failed,
        proposal_hash="a" * 64, acceptance_hash="b" * 64,
        implementation_review_hash="e" * 64,
    )
    live._publish_content_addressed(
        live.CLEANUP_ABSENCE_PROOFS_DIR, live.ABSENCE_PROOF_STAGING_PATH, second_proof,
    )
    _, commitment = _load_v15_commitment(root)
    commitment["preserved_terminal_inventory"] = live.build_preserved_terminal_inventory(
        selected_receipt_path=commitment["selected_receipt_path"],
        proposal_hash="a" * 64, acceptance_hash="b" * 64,
        implementation_review_hash="e" * 64,
    )
    _rebind_failed_terminal_commitment_for_attack(root, commitment)
    monkeypatch.setattr(live, "_create_engine", lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("DB path reached")))
    with pytest.raises(ValueError, match="proof relation cardinality differs"):
        live.execute_authorized_run()


def test_v17_valid_reentry_rejects_second_relation_for_different_failed_receipt(monkeypatch, tmp_path):
    root = _install_fake_run(
        monkeypatch, tmp_path, fail_sql="TRANSACTION_CONTROL",
        fail_operation="ENGINE_DISPOSE",
    )
    live.execute_authorized_run()
    different_receipt = {
        **json.loads((root / "failed-receipt.json").read_bytes()),
        "failure_class": "DATABASE_ENVIRONMENT_FAILURE",
    }
    different_evidence = live.build_private_failure_evidence(
        [], [], public_failure_class="DATABASE_ENVIRONMENT_FAILURE",
        primary_before_cleanup=True, failed_receipt=different_receipt,
        proposal_hash="a" * 64, acceptance_hash="b" * 64,
        implementation_review_hash="e" * 64,
    )
    live._publish_content_addressed(
        live.PRIVATE_FAILURE_EVIDENCE_DIR,
        live.PRIVATE_EVIDENCE_SUCCESSOR_STAGING_PATH,
        different_evidence,
    )
    _, commitment = _load_v15_commitment(root)
    commitment["preserved_terminal_inventory"] = live.build_preserved_terminal_inventory(
        selected_receipt_path=commitment["selected_receipt_path"],
        proposal_hash="a" * 64, acceptance_hash="b" * 64,
        implementation_review_hash="e" * 64,
    )
    _rebind_failed_terminal_commitment_for_attack(root, commitment)
    monkeypatch.setattr(live, "_create_engine", lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("DB path reached")))
    with pytest.raises(ValueError, match="relation cardinality differs"):
        live.execute_authorized_run()


def test_v17_absent_reentry_rejects_second_relation_for_different_failed_receipt(monkeypatch, tmp_path):
    root = _install_fake_run(monkeypatch, tmp_path, fail_sql="TRANSACTION_CONTROL")
    selected = live.execute_authorized_run()
    different_receipt = {
        **selected,
        "failure_class": "DATABASE_ENVIRONMENT_FAILURE",
    }
    different_proof = live.build_cleanup_absence_proof(
        [], [], selected_receipt=different_receipt,
        proposal_hash="a" * 64, acceptance_hash="b" * 64,
        implementation_review_hash="e" * 64,
    )
    live._publish_content_addressed(
        live.CLEANUP_ABSENCE_PROOFS_DIR,
        live.ABSENCE_PROOF_STAGING_PATH,
        different_proof,
    )
    _, commitment = _load_v15_commitment(root)
    commitment["preserved_terminal_inventory"] = live.build_preserved_terminal_inventory(
        selected_receipt_path=commitment["selected_receipt_path"],
        proposal_hash="a" * 64, acceptance_hash="b" * 64,
        implementation_review_hash="e" * 64,
    )
    _rebind_failed_terminal_commitment_for_attack(root, commitment)
    monkeypatch.setattr(live, "_create_engine", lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("DB path reached")))
    with pytest.raises(ValueError, match="proof relation cardinality differs"):
        live.execute_authorized_run()


def test_v17_failed_commitment_reentry_rejects_coexisting_valid_completed_pair(monkeypatch, tmp_path):
    failed_root = _install_fake_run(monkeypatch, tmp_path / "failed", fail_sql="TRANSACTION_CONTROL")
    live.execute_authorized_run()
    completed_root = _install_fake_run(monkeypatch, tmp_path / "completed")
    live.execute_authorized_run()
    envelope = json.loads((completed_root / "private-envelope.json").read_bytes())
    completed = json.loads((completed_root / "completed-receipt.json").read_bytes())
    _install_fake_run(monkeypatch, tmp_path / "failed", fail_sql="TRANSACTION_CONTROL")
    live._exclusive_write(failed_root / "private-envelope.json", envelope)
    live._exclusive_write(failed_root / "completed-receipt.json", completed)
    _, commitment = _load_v15_commitment(failed_root)
    commitment["preserved_terminal_inventory"] = live.build_preserved_terminal_inventory(
        selected_receipt_path=commitment["selected_receipt_path"],
        proposal_hash="a" * 64, acceptance_hash="b" * 64,
        implementation_review_hash="e" * 64,
    )
    _rebind_failed_terminal_commitment_for_attack(failed_root, commitment)
    monkeypatch.setattr(live, "_create_engine", lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("DB path reached")))
    with pytest.raises(ValueError, match="conflicts with valid completed pair"):
        live.execute_authorized_run()

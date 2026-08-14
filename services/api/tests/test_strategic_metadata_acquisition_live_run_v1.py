from __future__ import annotations

import copy
import gzip
import hashlib
import inspect
import io
import json
import os
import socket
import stat
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.fund_policy import strategic_metadata_acquisition_live_run_v1 as live
from app.fund_policy.strategic_metadata_acquisition_runtime_v10 import stream_and_process_v10


H = "1" * 64


def canonical(value):
    return json.dumps(value, allow_nan=False, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode()


def field(target_id, raw_hash):
    target = live.TARGETS[target_id]
    return {
        "field_name": "provider_and_identifier", "state": "SOURCE_BOUND_candidate",
        "normalized_string": target["provider"], "raw_sha256": raw_hash,
        "source_locator": {"document_kind": "PDF_page" if target["content_type"] == "application/pdf" else "HTML_element", "ordinal": 1, "label": "provider_identifier"},
    }


def make_package(statuses=None, encodings=None):
    statuses = statuses or ["SUCCESS_FIELDS_PROMOTED"] * 6
    encodings = encodings or ["identity"] * 6
    files = {}
    targets, attempts, terminal, gaps = [], [], [], []
    for ordinal, (target_id, status, encoding) in enumerate(zip(live.TARGET_ORDER, statuses, encodings, strict=True), 1):
        present = status in live.RAW_PRESENT_STATUSES
        decoded = (f"synthetic-{target_id}-" * 3).encode()
        raw = gzip.compress(decoded) if encoding == "gzip" else decoded
        if present:
            files[f"raw-target-{ordinal:02d}.bin"] = raw
        raw_hash = hashlib.sha256(raw).hexdigest() if present else None
        failure = next(iter(live.STATUS_FAILURES[status]))
        promoted = [field(target_id, raw_hash)] if status == "SUCCESS_FIELDS_PROMOTED" else []
        parser_completed = status in {"SUCCESS_FIELDS_PROMOTED", "SUCCESS_NO_FIELD_PROMOTED", "IDENTITY_FAILURE", "CANDIDATE_AMBIGUITY"}
        identity = status in {"SUCCESS_FIELDS_PROMOTED", "SUCCESS_NO_FIELD_PROMOTED", "CANDIDATE_AMBIGUITY"}
        record = {
            "target_id": target_id, "ordinal": ordinal, "status": status,
            "raw_presence": "present" if present else "absent", "raw_sha256": raw_hash,
            "observed_wire_bytes": len(raw) if present else 7,
            "observed_decoded_bytes": len(decoded) if present else 0,
            "stored_raw_bytes": len(raw) if present else 0,
            "HTTP_accepted": status != "HTTP_OR_TRANSPORT_FAILURE", "identity_passed": identity,
            "parser_completed": parser_completed,
            "candidate_count": 2 if status == "CANDIDATE_AMBIGUITY" else len(promoted),
            "failure_class": failure,
        }
        attempt = {
            "target_id": target_id, "ordinal": ordinal, "request_started": True, "request_count": 1,
            "HTTP_accepted": record["HTTP_accepted"], "observed_wire_bytes": record["observed_wire_bytes"],
            "observed_decoded_bytes": record["observed_decoded_bytes"], "stored_raw_bytes": record["stored_raw_bytes"],
            "raw_sha256": raw_hash, "terminal_status": status, "failure_class": failure,
        }
        targets.append({
            "target_id": target_id, "ordinal": ordinal, "instrument_id": live.TARGETS[target_id]["instrument_id"],
            "ISIN": live.TARGETS[target_id]["ISIN"], "status": status, "raw_sha256": raw_hash,
            "identity_passed": identity, "promoted_fields": promoted,
        })
        attempts.append(attempt)
        terminal.append(record)
        promoted_names = {item["field_name"] for item in promoted}
        for field_name in sorted(live.ALL_FIELDS - promoted_names):
            gaps.append({"target_id": target_id, "field_name": field_name, "predecessor_state": "unchanged", "result_state": "unchanged", "failure_class": failure or "not_promoted"})
    base = {
        "schema_version": "1.0", "owner_profile_id": live.OWNER_PROFILE_ID, "run_id": live.RUN_ID,
        "activation_proposal_sha256": "2" * 64, "owner_run_acceptance_sha256": "3" * 64,
        "registry_sha256": live.REGISTRY_SHA256, "authority": live.NORMALIZED_AUTHORITY,
    }
    files["candidate-registry.json"] = canonical({**base, "artifact": "strategic_policy_metadata_acquisition_v4_candidate_registry", "targets": targets})
    files["residual-gap-matrix.json"] = canonical({**base, "artifact": "strategic_policy_metadata_acquisition_v4_residual_gap_matrix", "gaps": gaps})
    files["attempt-ledger.json"] = canonical({**base, "artifact": "strategic_policy_metadata_acquisition_v4_attempt_ledger", "attempts": attempts})
    present = {name: {"sha256": hashlib.sha256(body).hexdigest(), "size": len(body)} for name, body in sorted(files.items())}
    raw_names = {f"raw-target-{i:02d}.bin" for i in range(1, 7)}
    commit = {
        "schema_version": "1.0", "artifact": "strategic_policy_metadata_acquisition_v4_private_COMMIT",
        "owner_profile_id": live.OWNER_PROFILE_ID, "run_id": live.RUN_ID,
        "live_run_design_sha256": live.DESIGN_SHA256, "live_run_design_review_sha256": live.DESIGN_REVIEW_SHA256,
        "owner_construction_acceptance_sha256": live.CONSTRUCTION_ACCEPTANCE_SHA256,
        "activation_proposal_sha256": "2" * 64, "owner_run_acceptance_sha256": "3" * 64,
        "implementation_sha256": "4" * 64, "tests_sha256": "5" * 64,
        "dependency_contract_sha256": "6" * 64, "implementation_review_sha256": "7" * 64,
        "registry_sha256": live.REGISTRY_SHA256, "terminal_state": "COMMITTED",
        "present_files": present, "absent_raw_files": sorted(raw_names - set(files)),
        "target_terminal_records": terminal, "attempt_records": attempts, "authority": live.AUTHORITY,
    }
    commit["internal_package_hash"] = hashlib.sha256(canonical(commit)).hexdigest()
    files["COMMIT.json"] = canonical(commit)
    return files


def rebind(files, filename):
    commit = json.loads(files["COMMIT.json"])
    commit["present_files"][filename] = {"sha256": hashlib.sha256(files[filename]).hexdigest(), "size": len(files[filename])}
    commit.pop("internal_package_hash")
    commit["internal_package_hash"] = hashlib.sha256(canonical(commit)).hexdigest()
    files["COMMIT.json"] = canonical(commit)


def committed_receipt(files):
    commit = json.loads(files["COMMIT.json"])
    counts = {status: 0 for status in live.TERMINAL_STATUSES}
    for record in commit["target_terminal_records"]:
        counts[record["status"]] += 1
    return {
        "schema_version": "1.0", "artifact": "strategic_policy_metadata_acquisition_v4_committed_receipt",
        "owner_profile_id": live.OWNER_PROFILE_ID, "run_id": live.RUN_ID,
        "activation_proposal_sha256": "2" * 64, "owner_run_acceptance_sha256": "3" * 64,
        "implementation_review_sha256": "7" * 64, "terminal_state": "COMMITTED",
        "target_count": 6, "attempt_count": 6, "status_counts": counts,
        "private_COMMIT_sha256": hashlib.sha256(files["COMMIT.json"]).hexdigest(), "authority": live.AUTHORITY,
    }


def failed_receipt(artifact="strategic_policy_metadata_acquisition_v4_failed_receipt", failure="NETWORK_CLIENT_FAILURE"):
    return {
        "schema_version": "1.0", "artifact": artifact, "owner_profile_id": live.OWNER_PROFILE_ID,
        "run_id": live.RUN_ID, "activation_proposal_sha256": "2" * 64,
        "owner_run_acceptance_sha256": "3" * 64, "implementation_review_sha256": "7" * 64,
        "terminal_state": "FAILED_TERMINAL", "failure_class": failure, "authority": live.FAILED_AUTHORITY,
    }


def mutate_normalized(files, filename, mutate):
    value = json.loads(files[filename]); mutate(value); files[filename] = canonical(value); rebind(files, filename)


def activate_synthetic(monkeypatch, tmp_path):
    bindings = {key: str(index) * 64 for index, key in enumerate(sorted(live.PROPOSAL_BINDING_KEYS), 1)}
    bindings.update({"live_run_design_v3_sha256": live.DESIGN_SHA256, "live_run_design_v3_review_sha256": live.DESIGN_REVIEW_SHA256, "owner_construction_acceptance_sha256": live.CONSTRUCTION_ACCEPTANCE_SHA256, "canonical_registry_sha256": live.REGISTRY_SHA256})
    proposal = {"schema_version": "1.0", "artifact": "strategic_policy_metadata_acquisition_v4_live_run_activation_proposal", "owner_profile_id": live.OWNER_PROFILE_ID, "run_id": live.RUN_ID, "bindings": bindings, "authorization": live.PROPOSAL_AUTHORITY}
    proposal_body = canonical(proposal)
    acceptance = {"schema_version": "1.0", "artifact": "strategic_policy_metadata_acquisition_v4_live_run_owner_acceptance", "owner_profile_id": live.OWNER_PROFILE_ID, "owner_identity": live.OWNER_IDENTITY, "run_id": live.RUN_ID, "accepted_proposal": {"path": str(live.ACTIVATION_PROPOSAL_PATH.relative_to(live.REPO_ROOT)), "sha256": hashlib.sha256(proposal_body).hexdigest()}, "owner_statement": f"accept {hashlib.sha256(proposal_body).hexdigest()} private archival", "authorization": live.PROPOSAL_AUTHORITY}
    acceptance_body = canonical(acceptance)
    monkeypatch.setattr(live, "ACTIVATION_PROPOSAL_SHA256", hashlib.sha256(proposal_body).hexdigest())
    monkeypatch.setattr(live, "OWNER_RUN_ACCEPTANCE_SHA256", hashlib.sha256(acceptance_body).hexdigest())
    monkeypatch.setattr(live, "_validate_construction_chain", lambda: None)
    monkeypatch.setattr(live, "_validate_dependency_and_review", lambda value: None)
    monkeypatch.setattr(live, "_install_authenticated_import_guard", lambda value: None)
    original_loader = live._load_canonical
    def synthetic_loader(path, expected_hash=None):
        if path == live.ACTIVATION_PROPOSAL_PATH:
            return proposal, proposal_body
        if path == live.OWNER_RUN_ACCEPTANCE_PATH:
            return acceptance, acceptance_body
        return original_loader(path, expected_hash=expected_hash)
    monkeypatch.setattr(live, "_load_canonical", synthetic_loader)
    root = tmp_path / "private"
    for name, value in {"PRIVATE_ROOT": root, "LOCK_PATH": root / "run.lock", "STATE_PATH": root / "state.json", "PACKAGE_PATH": root / "private-package", "COMMITTED_RECEIPT_PATH": root / "committed-receipt.json", "FAILED_RECEIPT_PATH": root / "failed-receipt.json", "RECOVERY_RECEIPT_PATH": root / "recovery-failure-receipt.json", "RECOVERY_RECEIPTS_PATH": root / "recovery-receipts", "FAILED_TERMINAL_COMMITMENT_PATH": root / "failed-terminal-commitment.json"}.items():
        monkeypatch.setattr(live, name, value)
    return root


def clean_review(bindings, dependency_bytes=b"dependency"):
    return {
        "schema_version": "1.0",
        "artifact": "strategic_policy_metadata_acquisition_v4_live_run_v1_independent_review",
        "owner_profile_id": live.OWNER_PROFILE_ID,
        "run_id": live.RUN_ID,
        "reviewer": "independent_codex_reviewer",
        "review_mode": "synthetic_data_free_adversarial",
        "governance_bindings": {
            "design": {"path": str(live.DESIGN_PATH.relative_to(live.REPO_ROOT)), "sha256": live.DESIGN_SHA256},
            "design_review": {"path": str(live.DESIGN_REVIEW_PATH.relative_to(live.REPO_ROOT)), "sha256": live.DESIGN_REVIEW_SHA256},
            "owner_construction_acceptance": {"path": str(live.CONSTRUCTION_ACCEPTANCE_PATH.relative_to(live.REPO_ROOT)), "sha256": live.CONSTRUCTION_ACCEPTANCE_SHA256},
        },
        "reviewed_files": {
            "implementation": {"path": str(live.IMPLEMENTATION_PATH.relative_to(live.REPO_ROOT)), "sha256": bindings["implementation_sha256"]},
            "tests": {"path": str(live.TESTS_PATH.relative_to(live.REPO_ROOT)), "sha256": bindings["tests_sha256"]},
            "dependency_contract": {"path": str(live.DEPENDENCY_CONTRACT_PATH.relative_to(live.REPO_ROOT)), "sha256": hashlib.sha256(dependency_bytes).hexdigest()},
        },
        "findings": [], "severity_counts": {"P0": 0, "P1": 0, "P2": 0, "P3": 0},
        "disposition": "pass_eligible_for_exact_owner_run_activation",
        "authority": dict(live.IMPLEMENTATION_REVIEW_AUTHORITY),
    }


def configure_transport(monkeypatch, behavior):
    calls = []
    monkeypatch.setattr(live.os, "environ", {})
    monkeypatch.setattr(live.signal, "getitimer", lambda *_: (0.0, 0.0))
    monkeypatch.setattr(live.signal, "signal", lambda *args: None)
    monkeypatch.setattr(live.signal, "setitimer", lambda *args: (0.0, 0.0))

    def dns(host, *args, **kwargs):
        if behavior == "dns":
            raise socket.gaierror
        return [(live.socket.AF_INET, live.socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]

    class RawSocket:
        def settimeout(self, value): pass
        def connect(self, address):
            if behavior == "connect": raise OSError
            if behavior == "programming": raise RuntimeError("synthetic defect")
        def close(self):
            if behavior == "close": raise OSError

    class Context:
        def wrap_socket(self, raw, server_hostname):
            if behavior == "tls": raise live.ssl.SSLError
            return raw

    class Response:
        status = 302 if behavior == "redirect" else 500 if behavior in {"http", "close"} else 200
        def getheader(self, name, default=None):
            return "text/html" if name == "Content-Type" else default
        def read(self, size):
            if behavior == "body_timeout": raise socket.timeout
            if behavior == "wire_limit": return b"12345"
            return b""
        def close(self):
            if behavior == "close": raise OSError

    class Connection:
        def __init__(self, host, *args, **kwargs): self.host, self.sock = host, None
        def request(self, method, path, headers):
            calls.append((self.host, method, path, headers))
            if behavior == "request": raise OSError
        def getresponse(self):
            if behavior == "headers": raise live.http.client.LineTooLong("synthetic")
            return Response()
        def close(self):
            if behavior == "close": raise OSError

    monkeypatch.setattr(live.socket, "getaddrinfo", dns)
    monkeypatch.setattr(live.socket, "socket", lambda *args, **kwargs: RawSocket())
    if behavior == "context":
        monkeypatch.setattr(live.ssl, "create_default_context", lambda: (_ for _ in ()).throw(live.ssl.SSLError()))
    else:
        monkeypatch.setattr(live.ssl, "create_default_context", lambda: Context())
    monkeypatch.setattr(live.http.client, "HTTPSConnection", Connection)
    if behavior == "wire_limit": monkeypatch.setattr(live, "WIRE_LIMIT", 4)
    return calls


def configure_header_limit_transport(monkeypatch):
    monkeypatch.setattr(live.os, "environ", {})
    monkeypatch.setattr(live.signal, "getitimer", lambda *_: (0.0, 0.0))
    monkeypatch.setattr(live.signal, "signal", lambda *args: None)
    monkeypatch.setattr(live.signal, "setitimer", lambda *args: (0.0, 0.0))
    monkeypatch.setattr(live.socket, "getaddrinfo", lambda *a, **k: [(live.socket.AF_INET, live.socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))])
    class RawSocket:
        def settimeout(self, value): pass
        def connect(self, address): pass
        def close(self): pass
    class Context:
        def wrap_socket(self, raw, server_hostname): return raw
    class Connection:
        def __init__(self, *a, **k): self.sock = None
        def request(self, *a, **k): pass
        def getresponse(self): raise live.http.client.LineTooLong("synthetic")
        def close(self): pass
    monkeypatch.setattr(live.socket, "socket", lambda *a, **k: RawSocket())
    monkeypatch.setattr(live.ssl, "create_default_context", lambda: Context())
    monkeypatch.setattr(live.http.client, "HTTPSConnection", Connection)


def test_exact_governance_bindings_and_registry():
    live._validate_construction_chain()
    assert hashlib.sha256(canonical(live.canonical_registry())).hexdigest() == live.REGISTRY_SHA256


def test_only_production_entrypoint_is_argument_free_and_hard_closed_before_effects(monkeypatch):
    assert tuple(inspect.signature(live.execute_authorized_run).parameters) == ()
    assert live.ACTIVATION_PROPOSAL_SHA256 is None and live.OWNER_RUN_ACCEPTANCE_SHA256 is None
    monkeypatch.setattr(live, "_validate_construction_chain", lambda: pytest.fail("manifest accessed"))
    monkeypatch.setattr(live, "_load_canonical", lambda *a, **k: pytest.fail("activation file accessed"))
    monkeypatch.setattr(os, "open", lambda *a, **k: pytest.fail("mutation attempted"))
    monkeypatch.setattr(os, "getenv", lambda *a, **k: pytest.fail("environment accessed"))
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: pytest.fail("DNS accessed"))
    with pytest.raises(live.MetadataRunActivationClosed, match="remains closed"):
        live.execute_authorized_run()


def test_proposal_precedes_acceptance_and_both_precede_effects(monkeypatch, tmp_path):
    proposal = tmp_path / "proposal.json"; proposal.write_bytes(b"{}")
    monkeypatch.setattr(live, "ACTIVATION_PROPOSAL_PATH", proposal)
    monkeypatch.setattr(live, "OWNER_RUN_ACCEPTANCE_PATH", Path("/absent-acceptance"))
    monkeypatch.setattr(live, "ACTIVATION_PROPOSAL_SHA256", hashlib.sha256(b"{}").hexdigest())
    monkeypatch.setattr(live, "OWNER_RUN_ACCEPTANCE_SHA256", H)
    with pytest.raises(ValueError, match="proposal schema"):
        live.execute_authorized_run()


def test_module_has_no_network_or_injection_surface():
    network_tokens = ("HTTPSConnection(", "socket.getaddrinfo(", "connection.request(", "raw_socket.connect(")
    network_functions = []
    for name, value in vars(live).items():
        if inspect.isfunction(value) and value.__module__ == live.__name__:
            if any(token in inspect.getsource(value) for token in network_tokens):
                network_functions.append(name)
    assert network_functions == ["execute_authorized_run"]
    assert all(name.startswith("_") or name in {"execute_authorized_run", "validate_state", "validate_receipt", "validate_terminal_package", "terminal_publication_contract", "recovery_contract", "canonical_registry", "private_package_tree_manifest", "validate_private_package_tree_manifest", "validate_dependency_contract_v2", "validate_wheel_runtime_manifest", "validate_runtime_origin_snapshot", "validate_failed_terminal_commitment"}
               for name, value in vars(live).items() if inspect.isfunction(value) and value.__module__ == live.__name__)


def test_production_order_places_all_effects_after_run_gates():
    source = inspect.getsource(live.execute_authorized_run)
    gates = [
        "ACTIVATION_PROPOSAL_SHA256 is None", "_validate_proposal(proposal)",
        "_validate_owner_run_acceptance", "_validate_construction_chain()",
        "_validate_dependency_and_review(bindings)", "_prepare_private_root(PRIVATE_ROOT)",
    ]
    assert [source.index(token) for token in gates] == sorted(source.index(token) for token in gates)
    new_run = source[source.index("if current != generation_zero"):]
    ordered = [
        "_atomic_cas(STATE_PATH, current, running)", "os.environ.get",
        "socket.getaddrinfo", "http.client.HTTPSConnection", "connection.request",
        "_parse_archived_body(", "_publish_private_package(files)",
        "_write_atomic_new(COMMITTED_RECEIPT_PATH", "_atomic_cas(STATE_PATH, running, terminal)",
    ]
    positions = [new_run.index(token) for token in ordered]
    assert positions == sorted(positions)


def test_in_memory_production_builder_emits_exact_valid_package():
    synthetic = make_package()
    commit = json.loads(synthetic["COMMIT.json"])
    registry = json.loads(synthetic["candidate-registry.json"])
    results = []
    for ordinal, (target, record, attempt) in enumerate(zip(registry["targets"], commit["target_terminal_records"], commit["attempt_records"], strict=True), 1):
        results.append({"record": record, "attempt": attempt, "fields": target["promoted_fields"], "raw": synthetic.get(f"raw-target-{ordinal:02d}.bin")})
    bindings = {"implementation_sha256": "4" * 64, "tests_sha256": "5" * 64, "dependency_contract_sha256": "6" * 64, "implementation_review_sha256": "7" * 64}
    built = live._build_private_package(results, bindings, "2" * 64, "3" * 64)
    assert set(built) == {"candidate-registry.json", "residual-gap-matrix.json", "attempt-ledger.json", "COMMIT.json", *(f"raw-target-{i:02d}.bin" for i in range(1, 7))}
    assert live.validate_terminal_package(built)["terminal_state"] == "COMMITTED"


def test_private_package_must_match_exact_current_run_bindings():
    files = make_package(statuses=["HTTP_OR_TRANSPORT_FAILURE"] * 6)
    bindings = {"implementation_sha256": "4" * 64, "tests_sha256": "5" * 64, "dependency_contract_sha256": "6" * 64, "implementation_review_sha256": "7" * 64}
    live._validate_package_bindings(files, bindings, "2" * 64, "3" * 64)
    commit = json.loads(files["COMMIT.json"]); commit["implementation_sha256"] = "9" * 64
    commit.pop("internal_package_hash"); commit["internal_package_hash"] = hashlib.sha256(canonical(commit)).hexdigest(); files["COMMIT.json"] = canonical(commit)
    assert live.validate_terminal_package(files)["implementation_sha256"] == "9" * 64
    with pytest.raises(ValueError, match="current binding"):
        live._validate_package_bindings(files, bindings, "2" * 64, "3" * 64)


def test_dependency_closure_is_exact_and_omission_detectable():
    floor = {
        "services/api/app/fund_policy/strategic_metadata_acquisition_live_run_v1.py",
        "services/api/tests/test_strategic_metadata_acquisition_live_run_v1.py",
        *(f"services/api/app/fund_policy/strategic_metadata_acquisition_runtime_v{i}.py" for i in range(4, 11)),
        "services/api/app/fund_policy/strategic_metadata_acquisition_design_v4.py",
    }
    closure = live._reconstruct_project_closure(floor)
    assert floor <= closure
    assert "services/api/app/fund_policy/strategic_metadata_acquisition_runtime_v6.py" in closure
    assert closure != closure - {"services/api/app/fund_policy/strategic_metadata_acquisition_runtime_v6.py"}


def test_dependency_closure_resolves_repo_root_and_rejects_path_mutation(monkeypatch, tmp_path):
    root = tmp_path / "repo"; runner = root / "services/api/app/runner.py"; helper = root / "shared/helper.py"
    runner.parent.mkdir(parents=True); helper.parent.mkdir(parents=True); (helper.parent / "__init__.py").write_text("")
    runner.write_text("from shared import helper\n"); helper.write_text("VALUE = 1\n")
    monkeypatch.setattr(live, "REPO_ROOT", root)
    assert live._reconstruct_project_closure({"services/api/app/runner.py"}) == {"services/api/app/runner.py", "shared/__init__.py", "shared/helper.py"}
    helper.write_text("import sys\nsys.path.append('/tmp')\n")
    with pytest.raises(ValueError, match="module path mutation"):
        live._reconstruct_project_closure({"services/api/app/runner.py"})


def test_hash_locked_external_distribution_closure_is_reconstructed_exactly(monkeypatch, tmp_path):
    root = tmp_path / "repo"; source = root / "services/api/app/runner.py"
    source.parent.mkdir(parents=True); source.write_text("import demo_module\nimport json\n")
    lock = root / "runtime.lock"
    lock.write_text(f"demo-dist==1.2.3 --hash=sha256:{'a' * 64}\n")
    monkeypatch.setattr(live, "REPO_ROOT", root)
    monkeypatch.setattr(live.importlib.metadata, "packages_distributions", lambda: {"demo_module": ["demo-dist"]})
    monkeypatch.setattr(live.importlib.metadata, "version", lambda name: {"demo-dist": "1.2.3"}[name])
    monkeypatch.setattr(live.importlib.metadata, "requires", lambda name: [])
    project_files = {"services/api/app/runner.py": hashlib.sha256(source.read_bytes()).hexdigest()}
    assert live._reconstruct_external_distribution_closure(project_files, lock) == {"demo-dist": "1.2.3"}
    lock.write_text("demo-dist>=1.2.3\n")
    with pytest.raises(ValueError, match="exact and hash locked"):
        live._reconstruct_external_distribution_closure(project_files, lock)


def test_external_distribution_closure_rejects_missing_and_ambiguous_lock_matches(monkeypatch, tmp_path):
    root = tmp_path / "repo"; source = root / "runner.py"; source.parent.mkdir(parents=True); source.write_text("import demo_module\n")
    lock = root / "runtime.lock"; lock.write_text(f"other==1.0 --hash=sha256:{'a' * 64}\n")
    monkeypatch.setattr(live, "REPO_ROOT", root)
    monkeypatch.setattr(live.importlib.metadata, "packages_distributions", lambda: {"demo_module": ["demo-a", "demo-b"]})
    files = {"runner.py": hashlib.sha256(source.read_bytes()).hexdigest()}
    with pytest.raises(ValueError, match="ambiguous"):
        live._reconstruct_external_distribution_closure(files, lock)
    lock.write_text(f"demo-a==1.0 --hash=sha256:{'a' * 64}\ndemo-b==2.0 --hash=sha256:{'b' * 64}\n")
    with pytest.raises(ValueError, match="ambiguous"):
        live._reconstruct_external_distribution_closure(files, lock)


def test_transitive_requires_dist_closure_evaluates_runtime_markers_and_rejects_extras(monkeypatch, tmp_path):
    root = tmp_path / "repo"; source = root / "runner.py"; source.parent.mkdir(parents=True); source.write_text("import root_module\n")
    versions = {"root-dist": "1.0", "child-dist": "2.1", "grand-dist": "3.0", "py-dist": "4.0"}
    requirements = {
        "root-dist": ["child-dist>=2", "py-dist==4.0; python_version >= '3.0'", "win-dist; sys_platform == 'win32'"],
        "child-dist": ["grand-dist==3.0"], "grand-dist": [], "py-dist": [],
    }
    lock = root / "runtime.lock"
    lock.write_text("".join(f"{name}=={version} --hash=sha256:{str(index) * 64}\n" for index, (name, version) in enumerate(versions.items(), 1)))
    monkeypatch.setattr(live, "REPO_ROOT", root)
    monkeypatch.setattr(live.importlib.metadata, "packages_distributions", lambda: {"root_module": ["root-dist"]})
    monkeypatch.setattr(live.importlib.metadata, "version", lambda name: versions[name])
    monkeypatch.setattr(live.importlib.metadata, "requires", lambda name: requirements[name])
    files = {"runner.py": hashlib.sha256(source.read_bytes()).hexdigest()}
    assert live._reconstruct_external_distribution_closure(files, lock) == versions
    lock.write_text(lock.read_text() + f"extra-dist==9.0 --hash=sha256:{'a' * 64}\n")
    with pytest.raises(ValueError, match="outside runtime closure"):
        live._reconstruct_external_distribution_closure(files, lock)


def test_transitive_requires_dist_rejects_missing_active_dependency(monkeypatch, tmp_path):
    root = tmp_path / "repo"; root.mkdir(); source = root / "runner.py"; source.write_text("import root_module\n")
    lock = root / "runtime.lock"; lock.write_text(f"root-dist==1.0 --hash=sha256:{'a' * 64}\n")
    monkeypatch.setattr(live, "REPO_ROOT", root)
    monkeypatch.setattr(live.importlib.metadata, "packages_distributions", lambda: {"root_module": ["root-dist"]})
    monkeypatch.setattr(live.importlib.metadata, "version", lambda name: "1.0")
    monkeypatch.setattr(live.importlib.metadata, "requires", lambda name: ["missing-dist>=1"])
    with pytest.raises(ValueError, match="missing from lock"):
        live._reconstruct_external_distribution_closure({"runner.py": hashlib.sha256(source.read_bytes()).hexdigest()}, lock)


def test_actual_uv_version_uses_fixed_executable_and_exact_output(monkeypatch, tmp_path):
    executable = tmp_path / "uv"; executable.write_bytes(b"synthetic"); executable.chmod(0o700)
    observed = {}
    monkeypatch.setattr(live.shutil, "which", lambda name: str(executable))
    def run(command, **kwargs):
        observed.update(command=command, kwargs=kwargs)
        return live.subprocess.CompletedProcess(command, 0, stdout=b"uv 1.2.3 (synthetic)\n", stderr=b"")
    monkeypatch.setattr(live.subprocess, "run", run)
    assert live._actual_uv_version() == "1.2.3"
    assert observed["command"] == [str(executable), "--version"]
    assert observed["kwargs"]["env"] == {} and observed["kwargs"]["timeout"] == 5


def test_private_root_symlink_is_rejected_before_chmod(tmp_path):
    target = tmp_path / "target"; target.mkdir(mode=0o755); os.chmod(target, 0o755)
    link = tmp_path / "private"; link.symlink_to(target, target_is_directory=True)
    with pytest.raises(ValueError, match="ownership"):
        live._prepare_private_root(link)
    assert stat.S_IMODE(target.stat().st_mode) == 0o755


@pytest.mark.parametrize(
    "mutation",
    [
        lambda review: review.update(extra=True),
        lambda review: review.update(reviewer="self_reviewer"),
        lambda review: review.update(owner_profile_id="other_owner"),
        lambda review: review["governance_bindings"]["design"].update(sha256="0" * 64),
        lambda review: review["reviewed_files"]["implementation"].update(path="wrong.py"),
        lambda review: review.update(findings=[{"severity": "P1"}]),
        lambda review: review["severity_counts"].update(P1=1),
        lambda review: review.update(disposition="changes_required"),
        lambda review: review["authority"].update(network_or_public_document_run=True),
    ],
)
def test_implementation_review_rejects_forged_schema_identity_governance_and_authority(mutation):
    bindings = {
        "implementation_sha256": "4" * 64, "tests_sha256": "5" * 64,
        "dependency_contract_sha256": "6" * 64, "implementation_review_sha256": "7" * 64,
    }
    dependency = b"dependency"
    review = clean_review(bindings, dependency)
    mutation(review)
    with pytest.raises(ValueError):
        live._validate_implementation_review(review, bindings, dependency)


def test_exact_clean_implementation_review_contract_passes():
    bindings = {
        "implementation_sha256": "4" * 64, "tests_sha256": "5" * 64,
        "dependency_contract_sha256": "6" * 64, "implementation_review_sha256": "7" * 64,
    }
    live._validate_implementation_review(clean_review(bindings), bindings, b"dependency")


def test_bool_generations_ordinals_counts_and_sizes_are_rejected():
    base = {"schema_version": "1.0", "artifact": "strategic_policy_metadata_acquisition_v4_live_run_state", "owner_profile_id": live.OWNER_PROFILE_ID, "run_id": live.RUN_ID, "activation_proposal_sha256": "2" * 64, "owner_run_acceptance_sha256": "3" * 64, "implementation_sha256": "4" * 64, "dependency_contract_sha256": "6" * 64, "state": "RUNNING", "generation": True, "prior_state_sha256": "8" * 64, "terminal_artifact_sha256": live.ZERO_HASH}
    with pytest.raises(ValueError, match="generation"): live.validate_state(base, previous_bytes=b"previous")
    receipt = committed_receipt(make_package()); receipt["target_count"] = True
    with pytest.raises(ValueError, match="count"): live.validate_receipt(receipt)
    files = make_package(); mutate_normalized(files, "candidate-registry.json", lambda payload: payload["targets"][0].update(ordinal=True))
    with pytest.raises(ValueError, match="identity"): live.validate_terminal_package(files)
    files = make_package(); commit = json.loads(files["COMMIT.json"]); commit["target_terminal_records"][0]["ordinal"] = True; commit["attempt_records"][0]["ordinal"] = True; commit.pop("internal_package_hash"); commit["internal_package_hash"] = hashlib.sha256(canonical(commit)).hexdigest(); files["COMMIT.json"] = canonical(commit)
    mutate_normalized(files, "attempt-ledger.json", lambda payload: payload["attempts"][0].update(ordinal=True))
    with pytest.raises(ValueError, match="ordinal"): live.validate_terminal_package(files)
    files = make_package(); commit = json.loads(files["COMMIT.json"]); first = next(iter(commit["present_files"])); commit["present_files"][first]["size"] = True; commit.pop("internal_package_hash"); commit["internal_package_hash"] = hashlib.sha256(canonical(commit)).hexdigest(); files["COMMIT.json"] = canonical(commit)
    with pytest.raises(ValueError, match="size"): live.validate_terminal_package(files)


def test_state_cas_resumes_matching_stale_temporary(tmp_path):
    state = tmp_path / "state.json"; old = b"old"; new = b"new"
    state.write_bytes(old); os.chmod(state, 0o600)
    temporary = tmp_path / ".state.next"; temporary.write_bytes(new); os.chmod(temporary, 0o600)
    live._atomic_cas(state, old, new)
    assert state.read_bytes() == new and not temporary.exists()
    temporary.write_bytes(b"stale"); os.chmod(temporary, 0o600)
    with pytest.raises(ValueError, match="contradicts durable state"):
        live._atomic_cas(state, old, new)
    assert temporary.read_bytes() == b"stale"


def test_state_cas_mismatching_durable_intent_is_never_deleted(tmp_path):
    state = tmp_path / "state.json"; state.write_bytes(b"old"); os.chmod(state, 0o600)
    temporary = tmp_path / ".state.next"; temporary.write_bytes(b"other-transition"); os.chmod(temporary, 0o600)
    with pytest.raises(ValueError, match="contradicts requested transition"):
        live._atomic_cas(state, b"old", b"new")
    assert state.read_bytes() == b"old" and temporary.read_bytes() == b"other-transition"


def test_atomic_publication_never_deletes_malformed_staging_evidence(tmp_path):
    target = tmp_path / "receipt.json"
    staging = tmp_path / ".receipt.json.staging"; staging.write_bytes(b"partial"); os.chmod(staging, 0o600)
    with pytest.raises(ValueError, match="contradicts requested publication"):
        live._write_atomic_new(target, b"canonical")
    assert staging.read_bytes() == b"partial" and not target.exists()


def test_failed_terminal_selection_uses_content_bound_commitment(monkeypatch, tmp_path):
    root = tmp_path
    bindings = {"implementation_review_sha256": "7" * 64}
    recovery = failed_receipt("strategic_policy_metadata_acquisition_v4_recovery_failure_receipt", "RECOVERY_FAILURE")
    recovery_body = canonical(recovery)
    recovery_dir = root / "recovery-receipts"; recovery_dir.mkdir(mode=0o700)
    recovery_path = recovery_dir / f"sha256-{hashlib.sha256(recovery_body).hexdigest()}.json"
    recovery_path.write_bytes(recovery_body); os.chmod(recovery_path, 0o600)
    for name, value in {"PRIVATE_ROOT": root, "PACKAGE_PATH": root / "private-package", "COMMITTED_RECEIPT_PATH": root / "committed-receipt.json", "FAILED_RECEIPT_PATH": root / "failed-receipt.json", "RECOVERY_RECEIPT_PATH": root / "recovery-failure-receipt.json", "RECOVERY_RECEIPTS_PATH": recovery_dir, "FAILED_TERMINAL_COMMITMENT_PATH": root / "failed-terminal-commitment.json"}.items():
        monkeypatch.setattr(live, name, value)
    selected_path = f"recovery-receipts/{recovery_path.name}"
    commitment = live._failed_terminal_commitment(bindings, "2" * 64, "3" * 64, selected_path, recovery_body)
    commitment_body = canonical(commitment); live.FAILED_TERMINAL_COMMITMENT_PATH.write_bytes(commitment_body); os.chmod(live.FAILED_TERMINAL_COMMITMENT_PATH, 0o600)
    selected, body = live._select_terminal_receipt("FAILED_TERMINAL", hashlib.sha256(commitment_body).hexdigest(), bindings, "2" * 64, "3" * 64)
    assert selected["artifact"].endswith("recovery_failure_receipt") and body == commitment_body


def test_running_recovery_treats_two_failed_receipts_as_contradictory():
    candidates = [(Path("failed"), failed_receipt()), (Path("recovery"), failed_receipt("strategic_policy_metadata_acquisition_v4_recovery_failure_receipt", "RECOVERY_FAILURE"))]
    action, path, receipt = live._classify_running_recovery(None, None, candidates)
    assert action.startswith("CREATE_OR_VALIDATE_RECOVERY") and path is receipt is None


def test_header_limit_is_per_target_and_environment_is_terminalized():
    source = inspect.getsource(live.execute_authorized_run)
    assert 'failure = "HEADER_LIMIT"' in source
    assert '"environment": "NETWORK_CLIENT_FAILURE"' in source
    assert source.index('stage = "environment"') < source.index("os.environ.get") < source.index("socket.getaddrinfo")


def test_synthetic_internal_header_limit_completes_all_six_without_network(monkeypatch, tmp_path):
    root = activate_synthetic(monkeypatch, tmp_path)
    configure_header_limit_transport(monkeypatch)
    receipt = live.execute_authorized_run()
    assert receipt["status_counts"]["HTTP_OR_TRANSPORT_FAILURE"] == 6
    package = {item.name: item.read_bytes() for item in (root / "private-package").iterdir()}
    assert {record["failure_class"] for record in live.validate_terminal_package(package)["target_terminal_records"]} == {"HEADER_LIMIT"}


@pytest.mark.parametrize(
    ("behavior", "expected"),
    [
        ("dns", "TIMEOUT"), ("context", "URL_OR_REDIRECT"),
        ("connect", "URL_OR_REDIRECT"), ("tls", "URL_OR_REDIRECT"),
        ("request", "URL_OR_REDIRECT"), ("headers", "HEADER_LIMIT"),
        ("redirect", "URL_OR_REDIRECT"), ("http", "HTTP_STATUS"),
        ("body_timeout", "TIMEOUT"), ("wire_limit", "WIRE_LIMIT"),
        ("close", "HTTP_STATUS"),
    ],
)
def test_every_target_local_transport_failure_completes_all_six(monkeypatch, tmp_path, behavior, expected):
    root = activate_synthetic(monkeypatch, tmp_path)
    calls = configure_transport(monkeypatch, behavior)
    receipt = live.execute_authorized_run()
    assert receipt["terminal_state"] == "COMMITTED"
    package = {item.name: item.read_bytes() for item in (root / "private-package").iterdir()}
    records = live.validate_terminal_package(package)["target_terminal_records"]
    assert len(records) == 6 and {item["failure_class"] for item in records} == {expected}
    expected_requests = 0 if behavior in {"dns", "context", "connect", "tls"} else 6
    assert len(calls) == expected_requests


def test_transport_is_exactly_six_fixed_gets_in_registry_order(monkeypatch, tmp_path):
    activate_synthetic(monkeypatch, tmp_path)
    calls = configure_transport(monkeypatch, "http")
    live.execute_authorized_run()
    expected = []
    for target_id in live.TARGET_ORDER:
        split = live.urlsplit(live.TARGETS[target_id]["URL"])
        path = split.path or "/"
        if split.query: path += "?" + split.query
        expected.append((split.hostname, "GET", path))
    assert [(host, method, path) for host, method, path, _ in calls] == expected
    assert all(headers["Connection"] == "close" for *_, headers in calls)


def test_unexpected_transport_programming_defect_is_global_not_target_local(monkeypatch, tmp_path):
    root = activate_synthetic(monkeypatch, tmp_path)
    configure_transport(monkeypatch, "programming")
    receipt = live.execute_authorized_run()
    assert receipt["terminal_state"] == "FAILED_TERMINAL"
    assert receipt["failure_class"] == "GLOBAL_TRANSPORT_CONTRACT_FAILURE"
    assert not (root / "private-package").exists()


def test_absolute_deadline_remaining_is_cumulative_and_never_resets(monkeypatch):
    times = iter([5.0, 20.0, 44.9, 45.0, 271.0])
    monkeypatch.setattr(live.time, "monotonic", lambda: next(times))
    assert live._remaining_deadline(45.0, 270.0) == 40.0
    assert live._remaining_deadline(45.0, 270.0, cap=10) == 10
    assert live._remaining_deadline(45.0, 270.0) == pytest.approx(0.1)
    with pytest.raises(TimeoutError): live._remaining_deadline(45.0, 270.0)
    with pytest.raises(TimeoutError): live._remaining_deadline(400.0, 270.0)


def test_target_alarm_remains_armed_until_cleanup():
    source = inspect.getsource(live.execute_authorized_run)
    loop = source[source.index("for ordinal, target_id"):source.index("if failure is not None")]
    assert loop.count("signal.setitimer(signal.ITIMER_REAL, target_remaining)") == 1
    assert "signal.setitimer(signal.ITIMER_REAL, 0)" not in loop
    assert loop.index("socket.getaddrinfo") < loop.index("raw_socket.connect") < loop.index("context.wrap_socket") < loop.index("connection.request") < loop.index("connection.getresponse") < loop.index("response.read") < loop.index("_remaining_deadline(run_deadline, run_deadline)")


def test_absolute_run_deadline_covers_parsing_package_receipt_and_cas():
    source = inspect.getsource(live.execute_authorized_run)
    start = source.index("run_deadline = time.monotonic() + 270")
    ordered = [
        "signal.setitimer(signal.ITIMER_REAL, _remaining_deadline(run_deadline, run_deadline))",
        "_parse_archived_body(", "stage = \"package_possible\"",
        "_build_private_package(", "_publish_private_package(", "stage = \"receipt_possible\"",
        "_write_atomic_new(COMMITTED_RECEIPT_PATH", "stage = \"commit_cas\"",
        "_atomic_cas(STATE_PATH, running, terminal)", "signal.setitimer(signal.ITIMER_REAL, 0)",
    ]
    positions = [source.index(token, start) for token in ordered]
    assert positions == sorted(positions)
    post_fetch = source[source.index("stage = \"package_possible\""):source.index("return _guarded_return(receipt)", source.index("stage = \"package_possible\""))]
    assert post_fetch.count("_remaining_deadline(run_deadline, run_deadline)") >= 5


def test_package_construction_deadline_failure_leaves_running_then_recovers_terminal(monkeypatch, tmp_path):
    root = activate_synthetic(monkeypatch, tmp_path)
    configure_transport(monkeypatch, "http")
    real_builder = live._build_private_package
    monkeypatch.setattr(live, "_build_private_package", lambda *args, **kwargs: (_ for _ in ()).throw(TimeoutError("run deadline")))
    with pytest.raises(TimeoutError, match="run deadline"):
        live.execute_authorized_run()
    assert json.loads((root / "state.json").read_bytes())["state"] == "RUNNING"
    assert not (root / "failed-receipt.json").exists() and not (root / "private-package").exists()
    monkeypatch.setattr(live, "_build_private_package", real_builder)
    monkeypatch.setattr(live.socket, "getaddrinfo", lambda *a, **k: pytest.fail("recovery used DNS"))
    receipt = live.execute_authorized_run()
    assert receipt["failure_class"] == "RECOVERY_FAILURE"
    assert json.loads((root / "state.json").read_bytes())["state"] == "FAILED_TERMINAL"


def test_parsing_deadline_failure_is_global_before_any_package(monkeypatch, tmp_path):
    root = activate_synthetic(monkeypatch, tmp_path)
    configure_transport(monkeypatch, "success")
    monkeypatch.setattr(live, "_parse_archived_body", lambda *args, **kwargs: (_ for _ in ()).throw(TimeoutError("run deadline")))
    receipt = live.execute_authorized_run()
    assert receipt["terminal_state"] == "FAILED_TERMINAL"
    assert receipt["failure_class"] == "GLOBAL_TRANSPORT_CONTRACT_FAILURE"
    assert not (root / "private-package").exists()


def test_aggregate_headers_fail_inside_response_parser_before_allocation():
    headers = b"".join(b"X-%04d: %s\r\n" % (index, b"a" * 1000) for index in range(70))
    payload = b"HTTP/1.1 200 OK\r\n" + headers + b"\r\n"
    class Socket:
        def makefile(self, mode): return io.BytesIO(payload)
    response = live._HeaderBoundedHTTPResponse(Socket())
    with pytest.raises(live.http.client.LineTooLong):
        response.begin()


def test_parser_classifier_uses_typed_codes_and_identity_ambiguity_is_unreachable():
    html_id = next(target_id for target_id in live.TARGET_ORDER if live.TARGETS[target_id]["content_type"] == "text/html")
    html = live.TARGETS[html_id]
    with pytest.raises(live._BodyContractError) as encoding:
        live._parse_archived_body(html_id, html, "text/html", "br", b"x")
    assert encoding.value.code == "CONTENT_ENCODING"
    with pytest.raises(live._BodyContractError) as mime:
        live._parse_archived_body(html_id, html, "application/json", "identity", b"{}")
    assert mime.value.code == "MIME_MISMATCH"
    with pytest.raises(live._BodyContractError) as gzip_error:
        live._parse_archived_body(html_id, html, "text/html", "gzip", b"not-gzip")
    assert gzip_error.value.code == "GZIP_INVALID"
    with pytest.raises(live._BodyContractError) as parser_error:
        live._parse_archived_body(html_id, html, "text/html", "identity", b'<link rel="stylesheet" href="x">')
    assert parser_error.value.code == "PARSER_REJECTED"
    body = f"{html['ISIN']} {html['benchmark']} {html['ISIN']} {html['benchmark']} {html['provider']}".encode()
    result = live._parse_archived_body(html_id, html, "text/html", "identity", body)
    assert result[0] in {"SUCCESS_FIELDS_PROMOTED", "SUCCESS_NO_FIELD_PROMOTED"}
    assert live.IDENTITY_AMBIGUOUS_REACHABLE is False


@pytest.mark.parametrize("mutation", [
    lambda value: value.update(extra=True),
    lambda value: value.update(decoded_count=True),
    lambda value: value.update(status="unknown"),
    lambda value: value.update(fields="not-a-list"),
    lambda value: value.update(identity_gate_passed=1),
])
def test_malformed_accepted_parser_results_are_typed_target_local_rejections(monkeypatch, mutation):
    target_id = next(item for item in live.TARGET_ORDER if live.TARGETS[item]["content_type"] == "text/html")
    target = live.TARGETS[target_id]
    body = f"{target['ISIN']} {target['benchmark']} {target['provider']}".encode()
    valid = live._accepted_parser.stream_and_process_v10(
        target_id=target_id, requested_URL=target["URL"], final_URL=target["URL"], status=200,
        content_type="text/html", content_encoding="identity", chunks=[body],
    )
    malformed = copy.deepcopy(valid); mutation(malformed)
    monkeypatch.setattr(live._accepted_parser, "stream_and_process_v10", lambda **kwargs: malformed)
    with pytest.raises(live._BodyContractError) as rejected:
        live._parse_archived_body(target_id, target, "text/html", "identity", body)
    assert rejected.value.code == "PARSER_REJECTED"


def test_unexpected_parser_programming_defect_is_not_swallowed_target_locally(monkeypatch):
    target_id = next(item for item in live.TARGET_ORDER if live.TARGETS[item]["content_type"] == "text/html")
    target = live.TARGETS[target_id]
    body = f"{target['ISIN']} {target['benchmark']}".encode()
    monkeypatch.setattr(live._accepted_parser, "stream_and_process_v10", lambda **kwargs: (_ for _ in ()).throw(RuntimeError("defect")))
    with pytest.raises(RuntimeError, match="defect"):
        live._parse_archived_body(target_id, target, "text/html", "identity", body)


def test_parser_decoded_sha256_is_recomputed_from_bounded_stream(monkeypatch):
    target_id = next(item for item in live.TARGET_ORDER if live.TARGETS[item]["content_type"] == "text/html")
    target = live.TARGETS[target_id]
    decoded = f"{target['ISIN']} {target['benchmark']} {target['provider']}".encode()
    wire = gzip.compress(decoded)
    valid = live._accepted_parser.stream_and_process_v10(
        target_id=target_id, requested_URL=target["URL"], final_URL=target["URL"], status=200,
        content_type="text/html", content_encoding="gzip", chunks=[wire],
    )
    forged = copy.deepcopy(valid); forged["decoded_sha256"] = "0" * 64
    for item in forged["fields"]: item["decoded_sha256"] = "0" * 64
    monkeypatch.setattr(live._accepted_parser, "stream_and_process_v10", lambda **kwargs: forged)
    with pytest.raises(live._BodyContractError) as rejected:
        live._parse_archived_body(target_id, target, "text/html", "gzip", wire)
    assert rejected.value.code == "PARSER_REJECTED"
    count, digest = live._validate_body_contract(target, "text/html", "gzip", wire)
    assert count == len(decoded) and digest == hashlib.sha256(decoded).hexdigest()


def test_pdf_body_safety_is_typed_and_gzip_count_is_streaming(monkeypatch):
    pdf_id = next(target_id for target_id in live.TARGET_ORDER if live.TARGETS[target_id]["content_type"] == "application/pdf")
    with pytest.raises(live._BodyContractError) as unsafe:
        live._validate_body_contract(live.TARGETS[pdf_id], "application/pdf", "identity", b"%PDF /Java#53cript")
    assert unsafe.value.code == "BODY_SAFETY"
    decoded = b"x" * 200_000
    assert live._stream_gzip_count(gzip.compress(decoded)) == len(decoded)
    monkeypatch.setattr(live, "DECODED_LIMIT", 10)
    with pytest.raises(live._BodyContractError) as limited:
        live._stream_gzip_count(gzip.compress(decoded))
    assert limited.value.code == "DECODE_LIMIT"


def test_synthetic_environment_failure_terminalizes_without_dns_or_package(monkeypatch, tmp_path):
    root = activate_synthetic(monkeypatch, tmp_path)
    monkeypatch.setattr(live.os, "environ", {"HTTPS_PROXY": "synthetic"})
    monkeypatch.setattr(live.socket, "getaddrinfo", lambda *a, **k: pytest.fail("DNS accessed"))
    receipt = live.execute_authorized_run()
    assert receipt["failure_class"] == "NETWORK_CLIENT_FAILURE"
    assert not (root / "private-package").exists()
    assert json.loads((root / "state.json").read_bytes())["state"] == "FAILED_TERMINAL"


def test_committed_cas_crash_leaves_running_then_recovers_commit(monkeypatch, tmp_path):
    root = activate_synthetic(monkeypatch, tmp_path)
    configure_header_limit_transport(monkeypatch)
    real_replace = live.os.replace; replacements = 0
    def crash_second_state_replace(source, destination):
        nonlocal replacements
        replacements += 1
        if replacements == 2:
            raise OSError("synthetic CAS crash")
        return real_replace(source, destination)
    monkeypatch.setattr(live.os, "replace", crash_second_state_replace)
    with pytest.raises(OSError, match="synthetic CAS crash"):
        live.execute_authorized_run()
    assert json.loads((root / "state.json").read_bytes())["state"] == "RUNNING"
    assert (root / "private-package").is_dir() and (root / "committed-receipt.json").is_file()
    assert not (root / "failed-receipt.json").exists()
    monkeypatch.setattr(live.os, "replace", real_replace)
    receipt = live.execute_authorized_run()
    assert receipt["terminal_state"] == "COMMITTED"
    assert json.loads((root / "state.json").read_bytes())["state"] == "COMMITTED"


def test_package_rename_crash_preserves_running_without_failed_receipt(monkeypatch, tmp_path):
    root = activate_synthetic(monkeypatch, tmp_path)
    configure_transport(monkeypatch, "http")
    real_rename = live.os.rename
    def crash_package_rename(source, destination):
        if destination == live.PACKAGE_PATH: raise OSError("rename crash")
        return real_rename(source, destination)
    monkeypatch.setattr(live.os, "rename", crash_package_rename)
    with pytest.raises(OSError, match="rename crash"):
        live.execute_authorized_run()
    assert json.loads((root / "state.json").read_bytes())["state"] == "RUNNING"
    assert not (root / "failed-receipt.json").exists()
    monkeypatch.setattr(live.os, "rename", real_rename)


@pytest.mark.parametrize("artifact", ["staging", "package", "committed_receipt", "recovery_receipt"])
def test_malformed_partial_crash_evidence_terminalizes_recovery_failure(monkeypatch, tmp_path, artifact):
    root = activate_synthetic(monkeypatch, tmp_path)
    configure_transport(monkeypatch, "http")
    real_builder = live._build_private_package
    monkeypatch.setattr(live, "_build_private_package", lambda *args, **kwargs: (_ for _ in ()).throw(TimeoutError("seed running")))
    with pytest.raises(OSError, match="seed running"):
        live.execute_authorized_run()
    monkeypatch.setattr(live, "_build_private_package", real_builder)
    if artifact in {"staging", "package"}:
        directory = root / (".private-package.staging" if artifact == "staging" else "private-package")
        directory.mkdir(mode=0o700); os.chmod(directory, 0o700)
        partial = directory / "COMMIT.json"; partial.write_bytes(b"{"); os.chmod(partial, 0o600)
        immutable_path = partial
    else:
        path = root / ("committed-receipt.json" if artifact == "committed_receipt" else "recovery-failure-receipt.json")
        path.write_bytes(b"{"); os.chmod(path, 0o600)
        immutable_path = path
    immutable_bytes = immutable_path.read_bytes()
    monkeypatch.setattr(live.socket, "getaddrinfo", lambda *a, **k: pytest.fail("recovery used DNS"))
    receipt = live.execute_authorized_run()
    assert receipt["terminal_state"] == "FAILED_TERMINAL" and receipt["failure_class"] == "RECOVERY_FAILURE"
    assert immutable_path.read_bytes() == immutable_bytes
    receipt_paths = list((root / "recovery-receipts").glob("sha256-*.json"))
    assert len(receipt_paths) == 1
    assert live.validate_receipt(json.loads(receipt_paths[0].read_bytes()))["failure_class"] == "RECOVERY_FAILURE"
    commitment = json.loads((root / "failed-terminal-commitment.json").read_bytes())
    assert commitment["selected_receipt_path"] == f"recovery-receipts/{receipt_paths[0].name}"
    assert json.loads((root / "state.json").read_bytes())["state"] == "FAILED_TERMINAL"
    assert live.execute_authorized_run() == receipt


def test_both_malformed_fixed_receipt_slots_are_inventory_bound_without_overwrite(monkeypatch, tmp_path):
    root = activate_synthetic(monkeypatch, tmp_path)
    configure_transport(monkeypatch, "http")
    real_builder = live._build_private_package
    monkeypatch.setattr(live, "_build_private_package", lambda *args, **kwargs: (_ for _ in ()).throw(TimeoutError("seed running")))
    with pytest.raises(TimeoutError): live.execute_authorized_run()
    monkeypatch.setattr(live, "_build_private_package", real_builder)
    paths = (root / "failed-receipt.json", root / "recovery-failure-receipt.json")
    for index, path in enumerate(paths): path.write_bytes(b"{" + bytes([48 + index])); os.chmod(path, 0o600)
    before = {path: path.read_bytes() for path in paths}
    receipt = live.execute_authorized_run()
    assert {path: path.read_bytes() for path in paths} == before
    assert receipt["failure_class"] == "RECOVERY_FAILURE"
    commitment = json.loads((root / "failed-terminal-commitment.json").read_bytes())
    inventory = {entry["path"]: entry for entry in commitment["preserved_terminal_inventory"]}
    assert inventory["failed-receipt.json"]["classification"] == "MALFORMED_PRESERVED"
    assert inventory["recovery-failure-receipt.json"]["classification"] == "MALFORMED_PRESERVED"
    assert json.loads((root / "state.json").read_bytes())["state"] == "FAILED_TERMINAL"


def test_conflicting_durable_state_intent_is_preserved_and_state_stays_running(monkeypatch, tmp_path):
    root = activate_synthetic(monkeypatch, tmp_path)
    configure_transport(monkeypatch, "http")
    real_builder = live._build_private_package
    monkeypatch.setattr(live, "_build_private_package", lambda *args, **kwargs: (_ for _ in ()).throw(TimeoutError("seed running")))
    with pytest.raises(TimeoutError): live.execute_authorized_run()
    monkeypatch.setattr(live, "_build_private_package", real_builder)
    intent = root / ".state.next"; intent.write_bytes(b"different durable transition"); os.chmod(intent, 0o600)
    with pytest.raises(ValueError, match="state CAS temporary contradicts"):
        live.execute_authorized_run()
    assert intent.read_bytes() == b"different durable transition"
    assert (root / "failed-terminal-commitment.json").is_file()
    assert json.loads((root / "state.json").read_bytes())["state"] == "RUNNING"


def test_recovery_terminal_reentry_accepts_preserved_valid_contradictions(monkeypatch, tmp_path):
    root = activate_synthetic(monkeypatch, tmp_path)
    configure_transport(monkeypatch, "http")
    real_builder = live._build_private_package
    monkeypatch.setattr(live, "_build_private_package", lambda *args, **kwargs: (_ for _ in ()).throw(TimeoutError("seed running")))
    with pytest.raises(TimeoutError): live.execute_authorized_run()
    monkeypatch.setattr(live, "_build_private_package", real_builder)
    state = json.loads((root / "state.json").read_bytes())
    bindings = {key: str(index) * 64 for index, key in enumerate(sorted(live.PROPOSAL_BINDING_KEYS), 1)}
    bindings.update({"live_run_design_v3_sha256": live.DESIGN_SHA256, "live_run_design_v3_review_sha256": live.DESIGN_REVIEW_SHA256, "owner_construction_acceptance_sha256": live.CONSTRUCTION_ACCEPTANCE_SHA256, "canonical_registry_sha256": live.REGISTRY_SHA256})
    synthetic = make_package(); commit = json.loads(synthetic["COMMIT.json"]); registry = json.loads(synthetic["candidate-registry.json"])
    results = [{"record": record, "attempt": attempt, "fields": target["promoted_fields"], "raw": synthetic.get(f"raw-target-{ordinal:02d}.bin")} for ordinal, (target, record, attempt) in enumerate(zip(registry["targets"], commit["target_terminal_records"], commit["attempt_records"], strict=True), 1)]
    files = live._build_private_package(results, bindings, state["activation_proposal_sha256"], state["owner_run_acceptance_sha256"])
    live._publish_private_package(files)
    committed = live._receipt(bindings, state["activation_proposal_sha256"], state["owner_run_acceptance_sha256"], files=files)
    live._write_atomic_new(root / "committed-receipt.json", canonical(committed))
    failed = {
        "schema_version": "1.0", "artifact": "strategic_policy_metadata_acquisition_v4_failed_receipt",
        "owner_profile_id": live.OWNER_PROFILE_ID, "run_id": live.RUN_ID,
        "activation_proposal_sha256": committed["activation_proposal_sha256"],
        "owner_run_acceptance_sha256": committed["owner_run_acceptance_sha256"],
        "implementation_review_sha256": committed["implementation_review_sha256"],
        "terminal_state": "FAILED_TERMINAL", "failure_class": "RECOVERY_FAILURE", "authority": live.FAILED_AUTHORITY,
    }
    failed_path = root / "failed-receipt.json"; failed_path.write_bytes(canonical(failed)); os.chmod(failed_path, 0o600)
    immutable = {path: path.read_bytes() for path in (root / "committed-receipt.json", failed_path, root / "private-package" / "COMMIT.json")}
    recovery = live.execute_authorized_run()
    assert recovery["artifact"].endswith("recovery_failure_receipt")
    assert {path: path.read_bytes() for path in immutable} == immutable
    assert live.execute_authorized_run() == recovery


def test_post_rename_parent_fsync_crash_recovers_package_and_receipt(monkeypatch, tmp_path):
    root = activate_synthetic(monkeypatch, tmp_path)
    configure_transport(monkeypatch, "http")
    real_fsync = live._fsync_directory
    crashed = False
    def crash_after_rename(path):
        nonlocal crashed
        if path == root and (root / "private-package").exists() and not crashed:
            crashed = True
            raise OSError("parent fsync crash")
        return real_fsync(path)
    monkeypatch.setattr(live, "_fsync_directory", crash_after_rename)
    with pytest.raises(OSError, match="parent fsync crash"):
        live.execute_authorized_run()
    assert (root / "private-package").is_dir()
    assert not (root / "committed-receipt.json").exists() and not (root / "failed-receipt.json").exists()
    monkeypatch.setattr(live, "_fsync_directory", real_fsync)
    monkeypatch.setattr(live.socket, "getaddrinfo", lambda *a, **k: pytest.fail("recovery used DNS"))
    assert live.execute_authorized_run()["terminal_state"] == "COMMITTED"


def test_committed_receipt_write_crash_recovers_without_network(monkeypatch, tmp_path):
    root = activate_synthetic(monkeypatch, tmp_path)
    configure_transport(monkeypatch, "http")
    real_write = live._write_atomic_new
    def crash_receipt(path, body):
        if path == live.COMMITTED_RECEIPT_PATH:
            raise OSError("receipt crash")
        return real_write(path, body)
    monkeypatch.setattr(live, "_write_atomic_new", crash_receipt)
    with pytest.raises(OSError, match="receipt crash"):
        live.execute_authorized_run()
    assert (root / "private-package").is_dir() and not (root / "failed-receipt.json").exists()
    monkeypatch.setattr(live, "_write_atomic_new", real_write)
    monkeypatch.setattr(live.socket, "getaddrinfo", lambda *a, **k: pytest.fail("recovery used DNS"))
    assert live.execute_authorized_run()["terminal_state"] == "COMMITTED"


def test_committed_receipt_rename_crash_recovers_exact_staging_without_network(monkeypatch, tmp_path):
    root = activate_synthetic(monkeypatch, tmp_path)
    configure_transport(monkeypatch, "http")
    real_rename = live.os.rename
    crashed = False
    def crash_receipt_rename(source, destination):
        nonlocal crashed
        if destination == live.COMMITTED_RECEIPT_PATH and not crashed:
            crashed = True
            raise OSError("receipt rename crash")
        return real_rename(source, destination)
    monkeypatch.setattr(live.os, "rename", crash_receipt_rename)
    with pytest.raises(OSError, match="receipt rename crash"):
        live.execute_authorized_run()
    staging = root / ".committed-receipt.json.staging"
    assert staging.is_file() and stat.S_IMODE(staging.stat().st_mode) == 0o600
    assert not (root / "failed-receipt.json").exists()
    monkeypatch.setattr(live.os, "rename", real_rename)
    monkeypatch.setattr(live.socket, "getaddrinfo", lambda *a, **k: pytest.fail("recovery used DNS"))
    assert live.execute_authorized_run()["terminal_state"] == "COMMITTED"


def test_failed_receipt_cas_crash_leaves_running_then_recovers_failure(monkeypatch, tmp_path):
    root = activate_synthetic(monkeypatch, tmp_path)
    monkeypatch.setattr(live.os, "environ", {"HTTPS_PROXY": "synthetic"})
    monkeypatch.setattr(live.socket, "getaddrinfo", lambda *a, **k: pytest.fail("DNS accessed"))
    real_replace = live.os.replace; replacements = 0
    def crash_second_state_replace(source, destination):
        nonlocal replacements
        replacements += 1
        if replacements == 2:
            raise OSError("synthetic failed CAS crash")
        return real_replace(source, destination)
    monkeypatch.setattr(live.os, "replace", crash_second_state_replace)
    with pytest.raises(OSError, match="synthetic failed CAS crash"):
        live.execute_authorized_run()
    assert json.loads((root / "state.json").read_bytes())["state"] == "RUNNING"
    assert (root / "failed-receipt.json").is_file() and not (root / "private-package").exists()
    monkeypatch.setattr(live.os, "replace", real_replace)
    receipt = live.execute_authorized_run()
    assert receipt["terminal_state"] == "FAILED_TERMINAL"
    assert json.loads((root / "state.json").read_bytes())["state"] == "FAILED_TERMINAL"


@pytest.mark.parametrize("valid_contradiction", [True, False])
def test_committed_reentry_rejects_valid_failed_receipt_but_tolerates_malformed_unselected(monkeypatch, tmp_path, valid_contradiction):
    root = activate_synthetic(monkeypatch, tmp_path)
    configure_transport(monkeypatch, "http")
    committed = live.execute_authorized_run()
    path = root / "failed-receipt.json"
    if valid_contradiction:
        contradictory = {
            "schema_version": "1.0", "artifact": "strategic_policy_metadata_acquisition_v4_failed_receipt",
            "owner_profile_id": live.OWNER_PROFILE_ID, "run_id": live.RUN_ID,
            "activation_proposal_sha256": committed["activation_proposal_sha256"],
            "owner_run_acceptance_sha256": committed["owner_run_acceptance_sha256"],
            "implementation_review_sha256": committed["implementation_review_sha256"],
            "terminal_state": "FAILED_TERMINAL", "failure_class": "RECOVERY_FAILURE", "authority": live.FAILED_AUTHORITY,
        }
        path.write_bytes(canonical(contradictory))
    else:
        path.write_bytes(b"{")
    os.chmod(path, 0o600)
    monkeypatch.setattr(live.socket, "getaddrinfo", lambda *a, **k: pytest.fail("terminal reentry used DNS"))
    if valid_contradiction:
        with pytest.raises(ValueError, match="contradictory terminal receipt"):
            live.execute_authorized_run()
    else:
        assert live.execute_authorized_run() == committed


@pytest.mark.parametrize("contradiction", ["committed", "second_failed", "malformed"])
def test_failed_reentry_detects_second_valid_terminal_evidence_only(monkeypatch, tmp_path, contradiction):
    root = activate_synthetic(monkeypatch, tmp_path)
    monkeypatch.setattr(live.os, "environ", {"HTTPS_PROXY": "synthetic"})
    selected = live.execute_authorized_run()
    if contradiction == "committed":
        counts = {status: 0 for status in live.TERMINAL_STATUSES}; counts["HTTP_OR_TRANSPORT_FAILURE"] = 6
        artifact = {
            "schema_version": "1.0", "artifact": "strategic_policy_metadata_acquisition_v4_committed_receipt",
            "owner_profile_id": live.OWNER_PROFILE_ID, "run_id": live.RUN_ID,
            "activation_proposal_sha256": selected["activation_proposal_sha256"],
            "owner_run_acceptance_sha256": selected["owner_run_acceptance_sha256"],
            "implementation_review_sha256": selected["implementation_review_sha256"], "terminal_state": "COMMITTED",
            "target_count": 6, "attempt_count": 6, "status_counts": counts,
            "private_COMMIT_sha256": "a" * 64, "authority": live.AUTHORITY,
        }
        path = root / "committed-receipt.json"; path.write_bytes(canonical(artifact))
    elif contradiction == "second_failed":
        artifact = dict(selected); artifact["artifact"] = "strategic_policy_metadata_acquisition_v4_recovery_failure_receipt"; artifact["failure_class"] = "RECOVERY_FAILURE"
        path = root / "recovery-failure-receipt.json"; path.write_bytes(canonical(artifact))
    else:
        path = root / "committed-receipt.json"; path.write_bytes(b"{")
    os.chmod(path, 0o600)
    with pytest.raises(ValueError, match="failed terminal commitment inventory differs"):
        live.execute_authorized_run()


def test_private_tree_permissions_and_single_link_contract(monkeypatch, tmp_path):
    root = activate_synthetic(monkeypatch, tmp_path)
    configure_transport(monkeypatch, "http")
    live.execute_authorized_run()
    assert stat.S_IMODE(root.stat().st_mode) == 0o700
    package = root / "private-package"
    assert stat.S_IMODE(package.stat().st_mode) == 0o700
    for path in (root / "run.lock", root / "state.json", root / "committed-receipt.json", *package.iterdir()):
        metadata = path.stat()
        assert stat.S_IMODE(metadata.st_mode) == 0o600 and metadata.st_uid == os.getuid() and metadata.st_nlink == 1
    os.chmod(root / "state.json", 0o644)
    assert not live._owned_regular(root / "state.json")


def test_package_inventory_requires_full_terminal_semantics_and_allows_legitimate_absent_raw(monkeypatch, tmp_path):
    root = tmp_path / "private"; root.mkdir(mode=0o700)
    package_path = root / "private-package"; package_path.mkdir(mode=0o700)
    bindings = {"implementation_sha256": "4" * 64, "tests_sha256": "5" * 64, "dependency_contract_sha256": "6" * 64, "implementation_review_sha256": "7" * 64}
    files = make_package(statuses=["HTTP_OR_TRANSPORT_FAILURE"] * 6)
    for name, body in files.items():
        path = package_path / name; path.write_bytes(body); os.chmod(path, 0o600)
    monkeypatch.setattr(live, "PACKAGE_PATH", package_path)
    digest, valid = live._package_evidence_hash(bindings, "2" * 64, "3" * 64)
    manifest = live.private_package_tree_manifest(files)
    assert [node["path"] for node in manifest["nodes"]] == sorted(files)
    assert live.validate_private_package_tree_manifest(manifest, files) == manifest
    malformed_manifest = copy.deepcopy(manifest); malformed_manifest["nodes"].reverse()
    with pytest.raises(ValueError):
        live.validate_private_package_tree_manifest(malformed_manifest, files)
    assert valid and digest == hashlib.sha256(canonical(manifest)).hexdigest()
    selected = live._valid_unselected_package(bindings, "2" * 64, "3" * 64)
    assert selected is not None and selected[0] == files and selected[1]["terminal_state"] == "COMMITTED"
    core = package_path / "candidate-registry.json"; core.unlink()
    assert live._package_evidence_hash(bindings, "2" * 64, "3" * 64)[1] is False
    assert live._valid_unselected_package(bindings, "2" * 64, "3" * 64) is None
    core.write_bytes(files["candidate-registry.json"]); os.chmod(core, 0o600)
    injected = package_path / "raw-target-01.bin"; injected.write_bytes(b"invalid raw complement"); os.chmod(injected, 0o600)
    assert live._package_evidence_hash(bindings, "2" * 64, "3" * 64)[1] is False


def test_committed_reentry_inventory_includes_recovery_directory_and_failed_commitment(monkeypatch, tmp_path):
    root = tmp_path / "private"; root.mkdir(mode=0o700)
    recovery = root / "recovery-receipts"; recovery.mkdir(mode=0o700)
    malformed = recovery / f"sha256-{'a' * 64}.json"; malformed.write_bytes(b"{"); os.chmod(malformed, 0o600)
    commitment = root / "failed-terminal-commitment.json"; commitment.write_bytes(b"{}"); os.chmod(commitment, 0o600)
    monkeypatch.setattr(live, "RECOVERY_RECEIPTS_PATH", recovery)
    monkeypatch.setattr(live, "FAILED_TERMINAL_COMMITMENT_PATH", commitment)
    inventory = live._committed_conflict_inventory({"implementation_review_sha256": "7" * 64}, "2" * 64, "3" * 64)
    assert [item["path"] for item in inventory] == ["failed-terminal-commitment.json", f"recovery-receipts/{malformed.name}"]
    assert all(item["classification"] == "MALFORMED_PRESERVED" for item in inventory)


def test_loaded_executable_modules_require_spec_and_matching_origin(tmp_path):
    source = tmp_path / "bound.py"; source.write_text("VALUE=1\n")
    guard = SimpleNamespace(validate_loaded_module=lambda name, module, spec: None)
    with pytest.raises(ValueError, match="lacks valid spec"):
        live._validate_loaded_executable_modules(guard, {"forged": SimpleNamespace(__file__=str(source), __spec__=None)})
    wrong = SimpleNamespace(origin=str(tmp_path / "other.py"), submodule_search_locations=None)
    with pytest.raises((ValueError, FileNotFoundError)):
        live._validate_loaded_executable_modules(guard, {"forged": SimpleNamespace(__file__=str(source), __spec__=wrong)})


def test_compromised_guard_blocks_publication_cas_return_and_cleanup_boundaries(monkeypatch, tmp_path):
    class Compromised:
        def assert_healthy(self):
            raise RuntimeError("sticky compromise")
    monkeypatch.setattr(live, "_ACTIVE_IMPORT_GUARD", Compromised())
    target = tmp_path / "new.json"
    with pytest.raises(RuntimeError, match="sticky compromise"):
        live._write_atomic_new(target, b"{}")
    assert not target.exists()
    state = tmp_path / "state.json"; state.write_bytes(b"old"); os.chmod(state, 0o600)
    with pytest.raises(RuntimeError, match="sticky compromise"):
        live._atomic_cas(state, b"old", b"new")
    assert state.read_bytes() == b"old"
    with pytest.raises(RuntimeError, match="sticky compromise"):
        live._guarded_return({"terminal": True})
    source_code = inspect.getsource(live.execute_authorized_run)
    assert source_code.count("_assert_guard_healthy_if_active()") >= 3


def test_package_loader_rejects_wrong_directory_mode_file_mode_and_hardlink(tmp_path):
    package = tmp_path / "package"; package.mkdir(mode=0o700)
    files = make_package(["HTTP_OR_TRANSPORT_FAILURE"] * 6)
    for name, body in files.items():
        path = package / name; path.write_bytes(body); os.chmod(path, 0o600)
    item = package / "COMMIT.json"
    assert live._load_package(package) == files
    os.chmod(package, 0o755); assert live._load_package(package) is None
    os.chmod(package, 0o700); os.chmod(item, 0o644); assert live._load_package(package) is None
    os.chmod(item, 0o600); os.link(item, package / "raw-target-06.bin")
    assert live._load_package(package) is None


@pytest.mark.parametrize("attack", ["huge", "count", "name", "missing_core", "aggregate"])
def test_package_loader_preflight_rejects_before_any_file_open(monkeypatch, tmp_path, attack):
    package = tmp_path / "package"; package.mkdir(mode=0o700)
    core = ("candidate-registry.json", "residual-gap-matrix.json", "attempt-ledger.json", "COMMIT.json")
    names = list(core)
    if attack == "count":
        names.extend(f"raw-target-{index:02d}.bin" for index in range(1, 7)); names.append("eleventh.bin")
    elif attack == "name":
        names.append("evil.json")
    elif attack == "missing_core":
        names.remove("COMMIT.json")
    else:
        names.extend(("raw-target-01.bin", "raw-target-02.bin"))
    for name in names:
        path = package / name; path.write_bytes(b"x"); os.chmod(path, 0o600)
    if attack == "huge":
        with (package / "raw-target-01.bin").open("r+b") as handle:
            handle.truncate(live.PACKAGE_FILE_LIMIT + 1)
    if attack == "aggregate":
        monkeypatch.setattr(live, "PACKAGE_AGGREGATE_LIMIT", 5)
    monkeypatch.setattr(live.os, "open", lambda *args, **kwargs: pytest.fail("package content opened before preflight completed"))
    assert live._load_package(package) is None


@pytest.mark.parametrize("status", live.COMMITTABLE_STATUSES)
def test_each_committable_status_validates(status):
    statuses = [status] * 6
    assert live.validate_terminal_package(make_package(statuses))["terminal_state"] == "COMMITTED"


@pytest.mark.parametrize("status", live.RAW_PRESENT_STATUSES)
def test_present_status_rejects_absent_raw(status):
    files = make_package([status] * 6); files.pop("raw-target-01.bin")
    with pytest.raises(ValueError): live.validate_terminal_package(files)


def test_transport_failure_rejects_present_raw_and_global_status_never_commits():
    files = make_package(["HTTP_OR_TRANSPORT_FAILURE"] * 6)
    files["raw-target-01.bin"] = b"complete"; rebind(files, "raw-target-01.bin")
    with pytest.raises(ValueError): live.validate_terminal_package(files)
    with pytest.raises(KeyError): make_package(["NOT_ATTEMPTED_GLOBAL_FAILURE"] * 6)


def test_zero_partial_and_complete_counts_are_distinguished():
    files = make_package(["HTTP_OR_TRANSPORT_FAILURE"] * 6)
    assert live.validate_terminal_package(files)["target_terminal_records"][0]["observed_wire_bytes"] == 7
    mutate_normalized(files, "attempt-ledger.json", lambda p: p["attempts"][0].update(observed_wire_bytes=0))
    with pytest.raises(ValueError): live.validate_terminal_package(files)


def test_gzip_wire_and_decoded_counts_bind_same_archived_stream():
    files = make_package(encodings=["gzip"] * 6)
    result = live.validate_terminal_package(files)
    first = result["target_terminal_records"][0]
    assert first["observed_wire_bytes"] == len(files["raw-target-01.bin"])
    assert first["observed_decoded_bytes"] == len(gzip.decompress(files["raw-target-01.bin"]))
    commit = json.loads(files["COMMIT.json"])
    commit["target_terminal_records"][0]["observed_decoded_bytes"] += 1
    commit["attempt_records"][0]["observed_decoded_bytes"] += 1
    commit.pop("internal_package_hash")
    commit["internal_package_hash"] = hashlib.sha256(canonical(commit)).hexdigest()
    files["COMMIT.json"] = canonical(commit)
    mutate_normalized(files, "attempt-ledger.json", lambda p: p["attempts"][0].update(observed_decoded_bytes=commit["attempt_records"][0]["observed_decoded_bytes"]))
    with pytest.raises(ValueError, match="decoded count"): live.validate_terminal_package(files)


def test_accepted_v10_parser_classifies_synthetic_gzip_data():
    target_id = "global_equity"; target = live.TARGETS[target_id]
    body = f"<html><body>{target['ISIN']} {target['benchmark']} {target['provider']}</body></html>".encode()
    wire = gzip.compress(body)
    result = stream_and_process_v10(target_id=target_id, requested_URL=target["URL"], final_URL=target["URL"], status=200, content_type="text/html", content_encoding="gzip", chunks=[wire])
    assert result["wire_count"] == len(wire) and result["decoded_count"] == len(body)


@pytest.mark.parametrize("filename", ["candidate-registry.json", "residual-gap-matrix.json", "attempt-ledger.json"])
def test_normalized_schemas_reject_extra_keys(filename):
    files = make_package(); mutate_normalized(files, filename, lambda p: p.update(extra="forbidden"))
    with pytest.raises(ValueError): live.validate_terminal_package(files)


def test_candidate_and_attempt_cross_file_mutations_fail():
    files = make_package(); mutate_normalized(files, "candidate-registry.json", lambda p: p["targets"][0].update(raw_sha256="0" * 64))
    with pytest.raises(ValueError): live.validate_terminal_package(files)
    files = make_package(); mutate_normalized(files, "attempt-ledger.json", lambda p: p["attempts"][0].update(terminal_status="BODY_REJECTED"))
    with pytest.raises(ValueError): live.validate_terminal_package(files)


def test_attempt_terminal_status_must_exactly_match_terminal_record_even_when_cross_files_agree():
    files = make_package()
    ledger = json.loads(files["attempt-ledger.json"]); ledger["attempts"][0]["terminal_status"] = "BODY_REJECTED"; files["attempt-ledger.json"] = canonical(ledger)
    commit = json.loads(files["COMMIT.json"])
    commit["attempt_records"][0]["terminal_status"] = "BODY_REJECTED"
    commit["present_files"]["attempt-ledger.json"] = {"sha256": hashlib.sha256(files["attempt-ledger.json"]).hexdigest(), "size": len(files["attempt-ledger.json"])}
    commit.pop("internal_package_hash"); commit["internal_package_hash"] = hashlib.sha256(canonical(commit)).hexdigest(); files["COMMIT.json"] = canonical(commit)
    with pytest.raises(ValueError, match="attempt terminal relation"):
        live.validate_terminal_package(files)


def test_gap_completeness_sorting_and_failure_binding():
    files = make_package(); mutate_normalized(files, "residual-gap-matrix.json", lambda p: p["gaps"].pop())
    with pytest.raises(ValueError, match="gap completeness"): live.validate_terminal_package(files)
    files = make_package(); mutate_normalized(files, "residual-gap-matrix.json", lambda p: p["gaps"][0].update(failure_class="PARSER_REJECTED"))
    with pytest.raises(ValueError, match="gap failure"): live.validate_terminal_package(files)


def test_commit_internal_hash_and_final_file_hash_are_distinct_and_bound():
    files = make_package(); result = live.validate_terminal_package(files)
    assert result["internal_package_hash"] != result["COMMIT_sha256"]
    commit = json.loads(files["COMMIT.json"]); commit["internal_package_hash"] = "0" * 64; files["COMMIT.json"] = canonical(commit)
    with pytest.raises(ValueError, match="internal package hash"): live.validate_terminal_package(files)


def test_present_absent_complement_and_universe_reject_mutation():
    files = make_package(); commit = json.loads(files["COMMIT.json"]); commit["absent_raw_files"] = ["raw-target-01.bin"]; commit.pop("internal_package_hash"); commit["internal_package_hash"] = hashlib.sha256(canonical(commit)).hexdigest(); files["COMMIT.json"] = canonical(commit)
    with pytest.raises(ValueError, match="absent raw complement"): live.validate_terminal_package(files)
    files = make_package(); files["secret.txt"] = b"value"
    with pytest.raises(ValueError, match="file universe"): live.validate_terminal_package(files)


def test_receipt_status_counts_and_authority():
    files = make_package(); receipt = committed_receipt(files)
    assert live.validate_receipt(receipt)["target_count"] == 6
    receipt["status_counts"]["NOT_ATTEMPTED_GLOBAL_FAILURE"] = 1; receipt["status_counts"]["SUCCESS_FIELDS_PROMOTED"] -= 1
    with pytest.raises(ValueError): live.validate_receipt(receipt)
    assert live.validate_receipt(failed_receipt())["authority"]["run_execution_completed"] is False


def test_v14_successor_keeps_receipt_schema_and_replaces_dependency_schema():
    recovery = failed_receipt("strategic_policy_metadata_acquisition_v4_recovery_failure_receipt", "RECOVERY_FAILURE")
    assert set(recovery) == {
        "schema_version", "artifact", "owner_profile_id", "run_id", "activation_proposal_sha256",
        "owner_run_acceptance_sha256", "implementation_review_sha256", "terminal_state",
        "failure_class", "authority",
    }
    assert "conflict_inventory" not in recovery
    dependency_keys = {
        "schema_version", "artifact", "entrypoint", "project_files", "requirements_lock",
        "interpreter_runtime", "installed_distributions", "runtime_authentication", "dynamic_entrypoints",
    }
    source = inspect.getsource(live.validate_dependency_contract_v2)
    assert all(f'"{key}"' in source for key in dependency_keys)


def test_state_generation_hash_chain():
    base = {"schema_version": "1.0", "artifact": "strategic_policy_metadata_acquisition_v4_live_run_state", "owner_profile_id": live.OWNER_PROFILE_ID, "run_id": live.RUN_ID, "activation_proposal_sha256": "2" * 64, "owner_run_acceptance_sha256": "3" * 64, "implementation_sha256": "4" * 64, "dependency_contract_sha256": "6" * 64}
    g0 = {**base, "state": "AUTHORIZED_NOT_STARTED", "generation": 0, "prior_state_sha256": live.ZERO_HASH, "terminal_artifact_sha256": live.ZERO_HASH}
    g0b = canonical(g0); live.validate_state(g0)
    g1 = {**base, "state": "RUNNING", "generation": 1, "prior_state_sha256": hashlib.sha256(g0b).hexdigest(), "terminal_artifact_sha256": live.ZERO_HASH}
    g1b = canonical(g1); live.validate_state(g1, previous_bytes=g0b)
    rb = canonical(committed_receipt(make_package()))
    g2 = {**base, "state": "COMMITTED", "generation": 2, "prior_state_sha256": hashlib.sha256(g1b).hexdigest(), "terminal_artifact_sha256": hashlib.sha256(rb).hexdigest()}
    live.validate_state(g2, previous_bytes=g1b, terminal_receipt_bytes=rb)


def test_terminal_order_and_recovery_are_no_network():
    assert live.terminal_publication_contract()["committed"][-1] == "CAS_RUNNING_to_COMMITTED"
    files = make_package(); committed = committed_receipt(files); failed = failed_receipt()
    assert live.recovery_contract(state="RUNNING", package_files=files, committed_receipt=committed, failed_receipt=None) == "CAS_RUNNING_TO_COMMITTED_NO_NETWORK"
    assert live.recovery_contract(state="RUNNING", package_files=None, committed_receipt=None, failed_receipt=failed).startswith("PRESERVE_FAILED")
    assert live.recovery_contract(state="RUNNING", package_files=files, committed_receipt=committed, failed_receipt=failed).startswith("CREATE_OR_VALIDATE_RECOVERY")
    assert live.recovery_contract(state="AUTHORIZED_NOT_STARTED", package_files=None, committed_receipt=None, failed_receipt=None).endswith("NO_NETWORK")


def test_reentry_validates_and_returns_exact_receipt_without_network():
    files = make_package(); receipt = committed_receipt(files)
    assert live.recovery_contract(state="COMMITTED", package_files=files, committed_receipt=receipt, failed_receipt=None) == "RETURN_EXACT_TERMINAL_RECEIPT_NO_NETWORK"


def test_public_contracts_do_not_leak_raw_or_normalized_values(capsys):
    files = make_package(); receipt = committed_receipt(files)
    live.validate_terminal_package(files); live.validate_receipt(receipt)
    captured = capsys.readouterr()
    assert captured.out == captured.err == ""
    encoded = json.dumps(receipt)
    assert "synthetic-" not in encoded and "normalized_string" not in encoded and "LU0290358497" not in encoded


def test_errors_are_static_and_do_not_interpolate_private_input():
    secret = "PRIVATE_RESPONSE_12345"
    files = make_package(); files[secret] = b"secret"
    with pytest.raises(ValueError) as exc:
        live.validate_terminal_package(files)
    assert secret not in str(exc.value) and "secret" not in str(exc.value)

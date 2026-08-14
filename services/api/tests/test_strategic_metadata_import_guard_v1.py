from __future__ import annotations

import copy
import base64
import hashlib
import importlib.machinery
import json
import os
import stat
import subprocess
import sys
import io
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest
from packaging.requirements import Requirement
from packaging.specifiers import SpecifierSet

from app.fund_policy import strategic_metadata_acquisition_live_run_v1 as live
from app.fund_policy import strategic_metadata_import_guard_v1 as guard_module


H = "1" * 64


def canonical(value):
    return json.dumps(value, allow_nan=False, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode()


def dependency_contract():
    guard_path = str(live.IMPORT_GUARD_PATH.relative_to(live.REPO_ROOT))
    authentication = {
        "site_packages_root": "/synthetic/site-packages",
        "site_packages_directories": {"demo_dist-1.0.dist-info": {"mode": 0o700}},
        "site_packages_files": {
            "demo.py": {"sha256": "2" * 64, "size": 7, "mode": 0o600, "distribution": "demo-dist"},
            "demo_dist-1.0.dist-info/METADATA": {"sha256": "9" * 64, "size": 11, "mode": 0o600, "distribution": "demo-dist"},
            "demo_dist-1.0.dist-info/RECORD": {"sha256": "a" * 64, "size": 12, "mode": 0o600, "distribution": "demo-dist"},
            "demo_dist-1.0.dist-info/WHEEL": {"sha256": "b" * 64, "size": 13, "mode": 0o600, "distribution": "demo-dist"},
        },
        "stdlib_files": {
            "json": {"normalized_absolute_path": "/synthetic/stdlib/json.py", "sha256": "3" * 64, "size": 9, "mode": 0o644},
        },
        "builtin_modules": ["sys"],
        "frozen_modules": ["importlib._bootstrap"],
        "import_guard": {"implementation_path": guard_path, "implementation_sha256": "4" * 64, "policy_sha256": guard_module.ZERO_HASH},
    }
    authentication["import_guard"]["policy_sha256"] = guard_module.policy_sha256(authentication)
    return {
        "schema_version": "2.0",
        "artifact": "strategic_policy_metadata_acquisition_v4_live_run_dependency_contract",
        "entrypoint": "app.fund_policy.strategic_metadata_acquisition_live_run_v1.execute_authorized_run",
        "project_files": {guard_path: "4" * 64},
        "requirements_lock": {"path": "services/api/requirements.lock", "sha256": "5" * 64},
        "interpreter_runtime": {
            "python_implementation": "CPython", "python_version": "3.12.0",
            "python_executable_sha256": "6" * 64, "platform_system": "Linux",
            "platform_machine": "x86_64", "uv_version": "0.1.0",
        },
        "installed_distributions": {
            "demo-dist": {
                "normalized_name": "demo-dist", "version": "1.0", "selected_wheel_filename": "demo_dist-1.0-py3-none-any.whl",
                "selected_wheel_sha256": "7" * 64, "wheel_tags": ["py3-none-any"], "wheel_RECORD_sha256": "8" * 64,
                "wheel_members": {
                    "demo.py": {"sha256": "2" * 64, "size": 7, "installed_path": "demo.py"},
                    "demo_dist-1.0.dist-info/METADATA": {"sha256": "9" * 64, "size": 11, "installed_path": "demo_dist-1.0.dist-info/METADATA"},
                    "demo_dist-1.0.dist-info/RECORD": {"sha256": "a" * 64, "size": 12, "installed_path": "demo_dist-1.0.dist-info/RECORD"},
                    "demo_dist-1.0.dist-info/WHEEL": {"sha256": "b" * 64, "size": 13, "installed_path": "demo_dist-1.0.dist-info/WHEEL"},
                },
                "installation_generated_files": {}, "import_origins": {"demo": "demo.py"},
            },
        },
        "runtime_authentication": authentication,
        "dynamic_entrypoints": [],
    }


def rehash_policy(contract):
    contract["runtime_authentication"]["import_guard"]["policy_sha256"] = guard_module.policy_sha256(contract["runtime_authentication"])


def synthetic_wheel(
    payloads=None, *, dist_info="demo_dist-1.0.dist-info", name="demo-dist", version="1.0",
    wheel_version="1.0", purelib="true", tags=("py3-none-any",), compression=zipfile.ZIP_STORED,
    requires_python=">=3.8", requires_dist=(),
):
    payloads = dict(payloads or {"demo.py": b"VALUE=1"})
    dependency_headers = "" if requires_python is None else f"Requires-Python: {requires_python}\n"
    dependency_headers += "".join(f"Requires-Dist: {requirement}\n" for requirement in requires_dist)
    payloads[f"{dist_info}/METADATA"] = (
        f"Metadata-Version: 2.4\nName: {name}\nVersion: {version}\n{dependency_headers}\n"
    ).encode()
    tag_headers = "".join(f"Tag: {tag}\n" for tag in tags)
    payloads[f"{dist_info}/WHEEL"] = f"Wheel-Version: {wheel_version}\nRoot-Is-Purelib: {purelib}\n{tag_headers}\n".encode()
    rows = []
    for path, body in sorted(payloads.items()):
        digest = hashlib.sha256(body).hexdigest()
        encoded = base64.urlsafe_b64encode(bytes.fromhex(digest)).rstrip(b"=").decode()
        rows.append(f"{path},sha256={encoded},{len(body)}\n")
    record_path = f"{dist_info}/RECORD"
    record = ("".join(rows) + f"{record_path},,\n").encode()
    payloads[record_path] = record
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=compression) as archive:
        for path, body in payloads.items():
            archive.writestr(path, body)
    members = {
        path: {"sha256": hashlib.sha256(body).hexdigest(), "size": len(body), "installed_path": path}
        for path, body in sorted(payloads.items())
    }
    return buffer.getvalue(), record, members


def validated_synthetic_wheel(**kwargs):
    wheel, record, members = synthetic_wheel(**kwargs)
    distribution = dependency_contract()["installed_distributions"]["demo-dist"]
    distribution["selected_wheel_sha256"] = hashlib.sha256(wheel).hexdigest()
    distribution["wheel_RECORD_sha256"] = hashlib.sha256(record).hexdigest()
    distribution["wheel_members"] = members
    return live.validate_wheel_runtime_manifest(distribution, wheel)


def dependency_metadata(*requirements, requires_python=">=3.8"):
    return {
        "requires_python": SpecifierSet(requires_python),
        "requirements": tuple(Requirement(requirement) for requirement in requirements),
    }


def closure_contract(versions):
    return {
        "interpreter_runtime": {
            "python_implementation": "CPython", "python_version": "3.12.0",
            "platform_system": "Linux", "platform_machine": "x86_64",
        },
        "installed_distributions": {
            name: {"version": version} for name, version in sorted(versions.items())
        },
    }


def closure_lock(versions):
    return {
        name: (name, version, frozenset({"f" * 64}))
        for name, version in sorted(versions.items())
    }


def test_v14_dependency_contract_accepts_exact_wheel_derived_manifest():
    assert live.validate_dependency_contract_v2(dependency_contract())["schema_version"] == "2.0"


def test_runtime_origin_snapshot_distinguishes_stdlib_builtin_and_frozen():
    authentication = dependency_contract()["runtime_authentication"]
    observed = {
        "importlib._bootstrap": {"origin": "frozen"},
        "json": {"origin": "/synthetic/stdlib/json.py", "sha256": "3" * 64, "size": 9, "mode": 0o644},
        "sys": {"origin": "built-in"},
    }
    live.validate_runtime_origin_snapshot(authentication, observed)
    attacked = copy.deepcopy(observed); attacked["sys"] = {"origin": "frozen"}
    with pytest.raises(ValueError, match="builtin origin"):
        live.validate_runtime_origin_snapshot(authentication, attacked)


def test_synthetic_wheel_bytes_reconstruct_exact_runtime_manifest():
    wheel, record, members = synthetic_wheel()
    distribution = dependency_contract()["installed_distributions"]["demo-dist"]
    distribution["selected_wheel_sha256"] = hashlib.sha256(wheel).hexdigest()
    distribution["wheel_RECORD_sha256"] = hashlib.sha256(record).hexdigest()
    distribution["wheel_members"] = members
    live.validate_wheel_runtime_manifest(distribution, wheel)
    attacked = bytearray(wheel); attacked[-1] ^= 1
    with pytest.raises(ValueError):
        live.validate_wheel_runtime_manifest(distribution, bytes(attacked))
    mapping_attack = copy.deepcopy(distribution)
    mapping_attack["wheel_members"]["demo.py"]["installed_path"] = "renamed.py"
    with pytest.raises(ValueError, match="normative installation mapping"):
        live.validate_wheel_runtime_manifest(mapping_attack, wheel)


@pytest.mark.parametrize(
    "filename",
    ["../demo.whl", "dir/demo.whl", "dir\\demo.whl", "/tmp/demo.whl", "C:\\demo.whl", "demo..whl", "démo.whl"],
)
def test_selected_wheel_filename_is_ascii_basename_only(filename):
    value = dependency_contract()
    value["installed_distributions"]["demo-dist"]["selected_wheel_filename"] = filename
    with pytest.raises(ValueError, match="wheel filename|wheel identity"):
        live.validate_dependency_contract_v2(value)


@pytest.mark.parametrize("filename", ["other_dist-1.0-py3-none-any.whl", "demo_dist-1.0.0-py3-none-any.whl"])
def test_wheel_filename_distribution_and_version_equal_record(filename):
    value = dependency_contract()
    value["installed_distributions"]["demo-dist"]["selected_wheel_filename"] = filename
    with pytest.raises(ValueError, match="distribution identity"):
        live.validate_dependency_contract_v2(value)


def test_wheel_archive_requires_exact_dist_info_identity():
    wheel, _, _ = synthetic_wheel(dist_info="other_dist-1.0.dist-info", name="other-dist")
    distribution = dependency_contract()["installed_distributions"]["demo-dist"]
    distribution["selected_wheel_sha256"] = hashlib.sha256(wheel).hexdigest()
    with pytest.raises(ValueError, match="RECORD selection"):
        live.validate_wheel_runtime_manifest(distribution, wheel)


@pytest.mark.parametrize("missing", ["METADATA", "WHEEL"])
def test_wheel_requires_all_canonical_dist_info_members(missing):
    wheel, _, _ = synthetic_wheel()
    source = zipfile.ZipFile(io.BytesIO(wheel))
    buffer = io.BytesIO()
    with source, zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_STORED) as attacked:
        for name in source.namelist():
            if name != f"demo_dist-1.0.dist-info/{missing}":
                attacked.writestr(name, source.read(name))
    wheel = buffer.getvalue()
    distribution = dependency_contract()["installed_distributions"]["demo-dist"]
    distribution["selected_wheel_sha256"] = hashlib.sha256(wheel).hexdigest()
    with pytest.raises(ValueError, match="canonical dist-info members"):
        live.validate_wheel_runtime_manifest(distribution, wheel)


@pytest.mark.parametrize(
    ("wheel_kwargs", "message"),
    [
        ({"name": "evil-dist"}, "METADATA Name"),
        ({"version": "2.0"}, "METADATA Version"),
        ({"wheel_version": "2.0"}, "Wheel-Version"),
        ({"purelib": "false"}, "Root-Is-Purelib"),
        ({"tags": ("py3-none-any", "py2-none-any")}, "Tag set"),
        ({"tags": ("py3-none-any", "py3-none-any")}, "Tag set"),
    ],
)
def test_wheel_rfc_headers_are_exactly_bound(wheel_kwargs, message):
    wheel, record, members = synthetic_wheel(**wheel_kwargs)
    distribution = dependency_contract()["installed_distributions"]["demo-dist"]
    distribution["selected_wheel_sha256"] = hashlib.sha256(wheel).hexdigest()
    distribution["wheel_RECORD_sha256"] = hashlib.sha256(record).hexdigest()
    distribution["wheel_members"] = members
    with pytest.raises(ValueError, match=message):
        live.validate_wheel_runtime_manifest(distribution, wheel)


@pytest.mark.parametrize(
    ("wheel_kwargs", "message"),
    [
        ({"requires_python": None}, "Requires-Python"),
        ({"requires_dist": ("child @ https://example.invalid/child.whl",)}, "direct URL"),
        ({"requires_dist": ("not a requirement ???",)}, "Requires-Dist"),
        ({"requires_dist": ("child[fast]>=1",)}, "unsupported extra"),
        ({"requires_dist": ("Child>=1",)}, "normalized key"),
        ({"requires_dist": ("child; platform_release == 'x'",)}, "marker environment"),
    ],
)
def test_wheel_dependency_metadata_rejects_unbound_inputs(wheel_kwargs, message):
    with pytest.raises(ValueError, match=message):
        validated_synthetic_wheel(**wheel_kwargs)


def test_requires_python_and_recursive_dependency_closure_are_exact():
    versions = {"child": "2.0", "leaf": "3.0", "root": "1.0"}
    parsed = {
        "root": dependency_metadata("child>=2"),
        "child": dependency_metadata("leaf==3.0"),
        "leaf": dependency_metadata(),
    }
    live._validate_wheel_dependency_closure(
        closure_contract(versions), closure_lock(versions), parsed, {"root"}
    )

    excluded = dict(parsed)
    excluded["root"] = dependency_metadata("child>=2", requires_python=">=99")
    with pytest.raises(ValueError, match="Requires-Python"):
        live._validate_wheel_dependency_closure(
            closure_contract(versions), closure_lock(versions), excluded, {"root"}
        )


def test_marker_true_and_false_use_only_bound_environment():
    true_versions = {"child": "2.0", "root": "1.0"}
    true_parsed = {
        "root": dependency_metadata("child==2.0; python_version >= '3.12' and platform_system == 'Linux'"),
        "child": dependency_metadata(),
    }
    live._validate_wheel_dependency_closure(
        closure_contract(true_versions), closure_lock(true_versions), true_parsed, {"root"}
    )

    false_versions = {"root": "1.0"}
    false_parsed = {
        "root": dependency_metadata("missing==9; python_version < '3'", "missing==9; extra == 'feature'"),
    }
    live._validate_wheel_dependency_closure(
        closure_contract(false_versions), closure_lock(false_versions), false_parsed, {"root"}
    )


def test_pypy_contract_and_differing_marker_are_rejected_before_evaluation():
    contract = dependency_contract()
    contract["interpreter_runtime"]["python_implementation"] = "PyPy"
    with pytest.raises(ValueError, match="must be CPython"):
        live.validate_dependency_contract_v2(contract)

    versions = {"root": "1.0"}
    closure = closure_contract(versions)
    closure["interpreter_runtime"]["python_implementation"] = "PyPy"
    parsed = {
        "root": dependency_metadata("missing==9; implementation_name == 'pypy' and implementation_version == '3.12.0'"),
    }
    with pytest.raises(ValueError, match="must be CPython"):
        live._validate_wheel_dependency_closure(
            closure, closure_lock(versions), parsed, {"root"}
        )


@pytest.mark.parametrize("attack", ["missing", "version", "undeclared"])
def test_dependency_closure_rejects_missing_version_mismatch_and_extra(attack):
    if attack == "missing":
        versions = {"root": "1.0"}
        parsed = {"root": dependency_metadata("child>=1")}
        message = "missing"
    elif attack == "version":
        versions = {"child": "2.0", "root": "1.0"}
        parsed = {"root": dependency_metadata("child>=3"), "child": dependency_metadata()}
        message = "version mismatch"
    else:
        versions = {"child": "2.0", "root": "1.0"}
        parsed = {"root": dependency_metadata(), "child": dependency_metadata()}
        message = "undeclared or extra"
    with pytest.raises(ValueError, match=message):
        live._validate_wheel_dependency_closure(
            closure_contract(versions), closure_lock(versions), parsed, {"root"}
        )


def test_root_is_purelib_binds_normative_data_scheme():
    archive_path = "demo_dist-1.0.data/platlib/demo.py"
    wheel, record, members = synthetic_wheel({archive_path: b"VALUE=1"})
    distribution = dependency_contract()["installed_distributions"]["demo-dist"]
    distribution["selected_wheel_sha256"] = hashlib.sha256(wheel).hexdigest()
    distribution["wheel_RECORD_sha256"] = hashlib.sha256(record).hexdigest()
    distribution["wheel_members"] = members
    distribution["wheel_members"][archive_path]["installed_path"] = "demo.py"
    with pytest.raises(ValueError, match="Root-Is-Purelib mapping"):
        live.validate_wheel_runtime_manifest(distribution, wheel)


def test_wheel_zip_bomb_ratio_and_aggregate_limits_are_checked_before_read(monkeypatch):
    distribution = dependency_contract()["installed_distributions"]["demo-dist"]
    ratio_buffer = io.BytesIO()
    with zipfile.ZipFile(ratio_buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("bomb.bin", b"0" * 2_000_000)
        archive.writestr("demo_dist-1.0.dist-info/RECORD", b"")
    ratio_wheel = ratio_buffer.getvalue()
    distribution["selected_wheel_sha256"] = hashlib.sha256(ratio_wheel).hexdigest()
    with pytest.raises(ValueError, match="compression ratio"):
        live.validate_wheel_runtime_manifest(distribution, ratio_wheel)

    aggregate_buffer = io.BytesIO()
    with zipfile.ZipFile(aggregate_buffer, "w", compression=zipfile.ZIP_STORED) as archive:
        archive.writestr("one.bin", b"1" * 700)
        archive.writestr("two.bin", b"2" * 700)
        archive.writestr("demo_dist-1.0.dist-info/RECORD", b"")
    aggregate_wheel = aggregate_buffer.getvalue()
    distribution["selected_wheel_sha256"] = hashlib.sha256(aggregate_wheel).hexdigest()
    monkeypatch.setattr(live, "WHEEL_UNCOMPRESSED_LIMIT", 1000)
    with pytest.raises(ValueError, match="aggregate uncompressed"):
        live.validate_wheel_runtime_manifest(distribution, aggregate_wheel)


def test_authenticated_wheelhouse_parent_is_exact_and_cannot_escape(monkeypatch, tmp_path):
    runtime = tmp_path / "runtime"; wheelhouse = runtime / "wheelhouse"; wheelhouse.mkdir(parents=True, mode=0o700)
    wheel = wheelhouse / "demo_dist-1.0-py3-none-any.whl"; wheel.write_bytes(b"wheel"); os.chmod(wheel, 0o600)
    monkeypatch.setattr(live, "_trusted_directory_chain", lambda path, leaf_uid: True)
    assert live._read_authenticated_wheel(runtime / "site-packages", wheel.name) == b"wheel"
    for filename in ("../outside.whl", "nested/demo.whl", "nested\\demo.whl"):
        with pytest.raises(ValueError, match="wheel filename"):
            live._read_authenticated_wheel(runtime / "site-packages", filename)
    outside = tmp_path / "outside.whl"; outside.write_bytes(b"outside")
    link = wheelhouse / "linked-1.0-py3-none-any.whl"; link.symlink_to(outside)
    with pytest.raises(ValueError, match="parent|wheel file"):
        live._read_authenticated_wheel(runtime / "site-packages", link.name)


def test_selected_wheel_runtime_validation_binds_lock_tags_and_invokes_archive_validator(monkeypatch, tmp_path):
    dependency = dependency_contract()
    distribution = dependency["installed_distributions"]["demo-dist"]
    lock = tmp_path / "requirements.lock"
    lock.write_text(f"demo-dist==1.0 --hash=sha256:{distribution['selected_wheel_sha256']}\n")
    calls = []
    monkeypatch.setattr(live, "sys_tags", lambda: ["py3-none-any"])
    monkeypatch.setattr(live, "_external_import_roots", lambda project: {"demo"})
    monkeypatch.setattr(live, "_read_authenticated_wheel", lambda root, filename: b"synthetic-wheel")
    def validate(record, body):
        calls.append((record, body))
        return dependency_metadata()
    monkeypatch.setattr(live, "validate_wheel_runtime_manifest", validate)
    live._validate_selected_wheel_manifests(dependency, tmp_path / "site-packages", lock)
    assert calls == [(distribution, b"synthetic-wheel")]
    lock.write_text(f"demo-dist==1.0 --hash=sha256:{'f' * 64}\n")
    with pytest.raises(ValueError, match="lock-selected wheel"):
        live._validate_selected_wheel_manifests(dependency, tmp_path / "site-packages", lock)


def test_generated_installer_metadata_rules_are_closed_and_deterministic():
    dist_info = "demo_dist-1.0.dist-info"
    assert live._generated_rule_bytes(f"{dist_info}/REQUESTED", "empty_file", dist_info) == b""
    encoded = base64.urlsafe_b64encode(b"uv\n").rstrip(b"=").decode()
    assert live._generated_rule_bytes(f"{dist_info}/INSTALLER", f"literal_base64url:{encoded}", dist_info) == b"uv\n"
    with pytest.raises(ValueError):
        live._generated_rule_bytes("demo.py", "empty_file", dist_info)
    with pytest.raises(ValueError):
        live._generated_rule_bytes(f"{dist_info}/INSTALLER", "shell:echo unsafe", dist_info)
    with pytest.raises(ValueError, match="metadata path"):
        live._generated_rule_bytes("evil-1.0.dist-info/INSTALLER", "empty_file", dist_info)


def test_alternate_data_and_generated_identity_prefixes_are_rejected_by_contract():
    value = dependency_contract()
    distribution = value["installed_distributions"]["demo-dist"]
    member = distribution["wheel_members"].pop("demo.py")
    distribution["wheel_members"]["evil-1.0.data/purelib/demo.py"] = member
    with pytest.raises(ValueError, match="data identity root"):
        live.validate_dependency_contract_v2(value)

    value = dependency_contract()
    value["installed_distributions"]["demo-dist"]["installation_generated_files"] = {
        "evil-1.0.dist-info/INSTALLER": {
            "sha256": hashlib.sha256(b"").hexdigest(), "size": 0, "mode": 0o600, "generation_rule": "empty_file",
        },
    }
    with pytest.raises(ValueError, match="metadata path"):
        live.validate_dependency_contract_v2(value)


def test_wheel_bytes_reject_alternate_data_identity_root():
    payload = b"VALUE=1"
    archive_path = "evil-1.0.data/purelib/demo.py"
    wheel, record, members = synthetic_wheel({archive_path: payload})
    distribution = dependency_contract()["installed_distributions"]["demo-dist"]
    distribution["selected_wheel_sha256"] = hashlib.sha256(wheel).hexdigest()
    distribution["wheel_RECORD_sha256"] = hashlib.sha256(record).hexdigest()
    members[archive_path]["installed_path"] = "demo.py"
    distribution["wheel_members"] = members
    with pytest.raises(ValueError, match="data identity root"):
        live.validate_wheel_runtime_manifest(distribution, wheel)


@pytest.mark.parametrize("mutation", ["old_schema", "extra_key", "policy", "bool_size", "bytecode", "extra_file", "wheel_hash", "origin"])
def test_v14_dependency_contract_rejects_schema_and_runtime_manifest_attacks(mutation):
    value = dependency_contract()
    if mutation == "old_schema":
        value["schema_version"] = "1.0"
    elif mutation == "extra_key":
        value["external_packages"] = {}
    elif mutation == "policy":
        value["runtime_authentication"]["import_guard"]["policy_sha256"] = H
    elif mutation == "bool_size":
        value["runtime_authentication"]["site_packages_files"]["demo.py"]["size"] = True; rehash_policy(value)
    elif mutation == "bytecode":
        record = value["runtime_authentication"]["site_packages_files"].pop("demo.py")
        value["runtime_authentication"]["site_packages_files"]["demo.pyc"] = record; rehash_policy(value)
    elif mutation == "extra_file":
        value["runtime_authentication"]["site_packages_files"]["extra.py"] = dict(value["runtime_authentication"]["site_packages_files"]["demo.py"]); rehash_policy(value)
    elif mutation == "wheel_hash":
        value["installed_distributions"]["demo-dist"]["wheel_members"]["demo.py"]["sha256"] = H
    else:
        value["installed_distributions"]["demo-dist"]["import_origins"]["demo"] = "missing.py"
    with pytest.raises(ValueError):
        live.validate_dependency_contract_v2(value)


def test_private_package_tree_manifest_rejects_structural_one_file_substitutes():
    with pytest.raises(ValueError):
        live.private_package_tree_manifest({"COMMIT.json": b"{}"})
    with pytest.raises(ValueError):
        live.private_package_tree_manifest({"nested/file": b"x"})


def test_failed_terminal_commitment_requires_one_exact_selected_inventory_entry():
    receipt = b"receipt"
    digest = hashlib.sha256(receipt).hexdigest()
    selected_path = f"recovery-receipts/sha256-{digest}.json"
    inventory = [
        {"path": "private-package", "classification": "ABSENT", "sha256": "0" * 64},
        {"path": "committed-receipt.json", "classification": "ABSENT", "sha256": "0" * 64},
        {"path": "failed-receipt.json", "classification": "MALFORMED_PRESERVED", "sha256": H},
        {"path": "recovery-failure-receipt.json", "classification": "ABSENT", "sha256": "0" * 64},
        {"path": selected_path, "classification": "VALID_SELECTED", "sha256": digest},
    ]
    commitment = {
        "schema_version": "1.0", "artifact": "strategic_policy_metadata_acquisition_v4_failed_terminal_commitment",
        "owner_profile_id": live.OWNER_PROFILE_ID, "run_id": live.RUN_ID,
        "activation_proposal_sha256": "2" * 64, "owner_run_acceptance_sha256": "3" * 64,
        "implementation_review_sha256": "4" * 64, "selected_receipt_path": selected_path,
        "selected_receipt_sha256": digest, "preserved_terminal_inventory": inventory,
    }
    assert live.validate_failed_terminal_commitment(commitment, inventory=inventory, selected_receipt_bytes=receipt) == commitment
    attacked = copy.deepcopy(inventory); attacked[2]["classification"] = "VALID_SELECTED"
    with pytest.raises(ValueError):
        live.validate_failed_terminal_commitment({**commitment, "preserved_terminal_inventory": attacked}, inventory=attacked, selected_receipt_bytes=receipt)


def file_record(path):
    metadata = path.lstat()
    return {"sha256": hashlib.sha256(path.read_bytes()).hexdigest(), "size": metadata.st_size, "mode": stat.S_IMODE(metadata.st_mode)}


def guard_policy(tmp_path):
    return {
        "site_packages_root": str(tmp_path), "site_packages_directories": {}, "site_packages_files": {},
        "stdlib_files": {}, "builtin_modules": ["sys"], "frozen_modules": ["importlib._bootstrap"],
        "import_guard": {"implementation_path": "guard.py", "implementation_sha256": H, "policy_sha256": H},
    }


def test_import_guard_validates_builtin_frozen_source_mutation_namespace_and_origin_swap(tmp_path):
    module_path = tmp_path / "synthetic_guarded.py"; module_path.write_text("VALUE = 1\n"); os.chmod(module_path, 0o600)
    origin = str(module_path.resolve())
    guard = guard_module.AuthenticatedImportGuard(guard_policy(tmp_path), {origin: file_record(module_path)})
    guard.validate_spec("sys", SimpleNamespace(origin="built-in", submodule_search_locations=None))
    guard.validate_spec("importlib._bootstrap", SimpleNamespace(origin="frozen", submodule_search_locations=None))
    spec = importlib.machinery.ModuleSpec("synthetic_guarded", importlib.machinery.SourceFileLoader("synthetic_guarded", origin), origin=origin)
    guard.validate_spec("synthetic_guarded", spec)
    with pytest.raises(ImportError, match="namespace"):
        guard.validate_spec("namespace", SimpleNamespace(origin=None, submodule_search_locations=[str(tmp_path)]))
    module_path.write_text("VALUE = 2\n")
    with pytest.raises(ImportError, match="content"):
        guard.validate_spec("synthetic_guarded", spec)
    module = SimpleNamespace(__spec__=SimpleNamespace(origin="/different.py"), __loader__=spec.loader)
    with pytest.raises(ImportError, match="origin changed"):
        guard.validate_loaded_module("synthetic_guarded", module, spec)


def test_persistent_guard_allows_authenticated_lazy_import_and_detects_removal_and_dynamic_load(tmp_path):
    module_path = tmp_path / "synthetic_guarded.py"; module_path.write_text("VALUE = 17\n"); os.chmod(module_path, 0o600)
    script = tmp_path / "runner.py"
    policy = guard_policy(tmp_path)
    record = file_record(module_path)
    script.write_text(
        "import json,sys\n"
        "from pathlib import Path\n"
        "from app.fund_policy import strategic_metadata_import_guard_v1 as g\n"
        f"policy=json.loads({json.dumps(json.dumps(policy))})\n"
        f"origin={json.dumps(str(module_path.resolve()))}\n"
        f"guard=g.AuthenticatedImportGuard(policy,{{origin:json.loads({json.dumps(json.dumps(record))})}})\n"
        "sys.path.insert(0,str(Path(origin).parent))\n"
        "guard.install()\n"
        "import synthetic_guarded\n"
        "assert synthetic_guarded.VALUE == 17\n"
        "try: sys.audit('ctypes.dlopen','synthetic')\n"
        "except RuntimeError: pass\n"
        "else: raise AssertionError('dynamic load not blocked')\n"
        "sys.meta_path.remove(guard)\n"
        "try: guard.assert_installed()\n"
        "except RuntimeError: pass\n"
        "else: raise AssertionError('removal not detected')\n"
    )
    environment = {"PYTHONPATH": str(live.REPO_ROOT / "services/api"), "PYTHONDONTWRITEBYTECODE": "1"}
    result = subprocess.run([sys.executable, str(script)], env=environment, capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stderr
    assert not list(tmp_path.rglob("*.pyc")) and not list(tmp_path.rglob("__pycache__"))


def test_direct_source_loader_bypass_compromises_guard_stickily(tmp_path):
    module_path = tmp_path / "synthetic_guarded.py"; module_path.write_text("VALUE = 19\n"); os.chmod(module_path, 0o600)
    script = tmp_path / "direct_loader.py"
    policy = guard_policy(tmp_path); record = file_record(module_path)
    script.write_text(
        "import importlib.machinery,importlib.util,json,sys\n"
        "from app.fund_policy import strategic_metadata_import_guard_v1 as g\n"
        f"policy=json.loads({json.dumps(json.dumps(policy))})\n"
        f"origin={json.dumps(str(module_path.resolve()))}\n"
        f"guard=g.AuthenticatedImportGuard(policy,{{origin:json.loads({json.dumps(json.dumps(record))})}})\n"
        "guard.install()\n"
        "loader=importlib.machinery.SourceFileLoader('direct_bypass',origin)\n"
        "spec=importlib.util.spec_from_loader('direct_bypass',loader)\n"
        "module=importlib.util.module_from_spec(spec)\n"
        "try: loader.exec_module(module)\n"
        "except RuntimeError: pass\n"
        "else: raise AssertionError('direct loader bypass succeeded')\n"
        "try: guard.assert_healthy()\n"
        "except RuntimeError: pass\n"
        "else: raise AssertionError('compromise was not sticky')\n"
    )
    environment = {"PYTHONPATH": str(live.REPO_ROOT / "services/api"), "PYTHONDONTWRITEBYTECODE": "1"}
    result = subprocess.run([sys.executable, str(script)], env=environment, capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stderr


def test_guard_removal_cannot_be_repaired_by_reinsertion(tmp_path):
    script = tmp_path / "remove_guard.py"
    policy = guard_policy(tmp_path)
    script.write_text(
        "import json,sys\n"
        "from app.fund_policy import strategic_metadata_import_guard_v1 as g\n"
        f"guard=g.AuthenticatedImportGuard(json.loads({json.dumps(json.dumps(policy))}))\n"
        "guard.install(); sys.meta_path.remove(guard)\n"
        "try: guard.assert_healthy()\n"
        "except RuntimeError: pass\n"
        "else: raise AssertionError('removal not detected')\n"
        "sys.meta_path.insert(0,guard)\n"
        "try: guard.assert_healthy()\n"
        "except RuntimeError: pass\n"
        "else: raise AssertionError('sticky compromise repaired')\n"
    )
    environment = {"PYTHONPATH": str(live.REPO_ROOT / "services/api"), "PYTHONDONTWRITEBYTECODE": "1"}
    result = subprocess.run([sys.executable, str(script)], env=environment, capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stderr

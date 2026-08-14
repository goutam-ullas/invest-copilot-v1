import hashlib
import json
from pathlib import Path
import stat
import subprocess
import sys
import threading

import pytest

from app.fund_policy.authenticated_wheel_inventory_acquisition_v1 import canonical_bytes
from scripts.authenticated_wheel_prerun_live_adapter_v3 import (
    AdapterError,
    AuthenticatedWheelPrerunAdapter,
    ConfigError,
    FileIdentity,
    FileRaceError,
    FileTypeError,
    LimitError,
    MetadataError,
    RUNTIME_FIXED_ARGV,
    RuntimeAuthorityError,
    RuntimeEvidenceError,
    VerifiedExecutionRequest,
    parse_config,
    project_metadata,
)
from scripts.inventory_authenticated_wheel_prerun_evidence_v2 import inventory_prerun_evidence


REGULAR = stat.S_IFREG | 0o444
PROJECT = "/repo/project.py"
METADATA = "/env/packaging.dist-info/METADATA"
WHEEL = "/cache/packaging-25.0-py3-none-any.whl"
ARTIFACT = "/repo/evidence.json"
RUNTIME_EVIDENCE = "/repo/runtime.json"
EXECUTABLE = "/runtime/python3.13"


def _value(**changes):
    executable = b"synthetic executable"
    value = {
        "schema_version": "3.0",
        "owner_identity": "contact@example.com",
        "owner_profile_id": "replicable_owner",
        "run_id": "synthetic-v3",
        "target_runtime": {
            "implementation": "CPython",
            "python_version": "3.13.12",
            "platform_system": "Darwin",
            "platform_machine": "arm64",
        },
        "direct_roots": ["packaging==25.0"],
        "read_roots": ["/cache", "/env", "/repo", "/runtime"],
        "paths": {
            "project": [PROJECT],
            "installed_metadata": [METADATA],
            "cache_wheels": [WHEEL],
            "existing_artifacts": [ARTIFACT],
        },
        "limits": {
            "per_file_bytes": 1024,
            "aggregate_bytes": 4096,
            "read_chunk_bytes": 7,
        },
        "runtime": {
            "evidence_path": RUNTIME_EVIDENCE,
            "executable_path": EXECUTABLE,
            "executable_sha256": hashlib.sha256(executable).hexdigest(),
            "authority_enabled": False,
            "authority_run_id": "synthetic-v3",
            "authority_nonce": "synthetic-one-shot-nonce",
            "deadline_ms": 250,
            "max_output_bytes": 512,
        },
    }
    value.update(changes)
    return value


def _config(**changes):
    value = _value(**changes)
    return parse_config(canonical_bytes(value))


class FakeHandle:
    def __init__(self, token):
        self.token = token


class FakeOperations:
    def __init__(self, files=None):
        self.files = dict(files or {})
        self.calls = []
        self.identities = {}
        self.read_offsets = {}
        self.after_path = {}
        self.after_fd = {}
        self.handles = {}
        self.closed = []
        self._next_handle = 0

    def identity(self, path):
        raw = self.files[path]
        return self.identities.get(path, FileIdentity(REGULAR, len(raw), 1, abs(hash(path))))

    def lstat(self, path):
        self.calls.append(("lstat", path))
        if path not in self.files:
            raise FileNotFoundError(path)
        if any(
            record[0] == path and self.read_offsets.get(handle, 0)
            for handle, record in self.handles.items()
        ):
            return self.after_path.get(path, self.identity(path))
        return self.identity(path)

    def open_no_follow(self, path):
        self.calls.append(("open_no_follow", path))
        self._next_handle += 1
        handle = FakeHandle(self._next_handle)
        self.handles[handle] = (path, self.files[path], self.identity(path))
        return handle

    def fstat(self, handle):
        self.calls.append(("fstat", handle.token))
        if self.read_offsets.get(handle, 0):
            return self.after_fd.get(self.handles[handle][0], self.handles[handle][2])
        return self.handles[handle][2]

    def read(self, handle, size):
        self.calls.append(("read", handle.token, size))
        offset = self.read_offsets.get(handle, 0)
        chunk = self.handles[handle][1][offset:offset + size]
        self.read_offsets[handle] = offset + len(chunk)
        return chunk

    def close(self, handle):
        self.calls.append(("close", handle.token))
        self.closed.append(handle)


class FakeExecutor:
    def __init__(self, output=None, callback=None):
        self.output = output or canonical_bytes({
            "implementation": "CPython",
            "python_version": "3.13.12",
            "platform_system": "Darwin",
            "platform_machine": "arm64",
        })
        self.calls = []
        self.callback = callback

    def execute_verified(self, request):
        assert type(request) is VerifiedExecutionRequest
        self.calls.append(request)
        if self.callback is not None:
            self.callback(request)
        return self.output


class SharedAtomicAuthority:
    def __init__(self, run_id="synthetic-v3", nonce="synthetic-one-shot-nonce", result_type=bool):
        self.run_id = run_id
        self.nonce = nonce
        self.result_type = result_type
        self.consumed = False
        self.calls = []
        self.lock = threading.Lock()

    def consume(self, run_id, nonce):
        with self.lock:
            self.calls.append((run_id, nonce))
            if run_id != self.run_id or nonce != self.nonce:
                return self.result_type(False)
            if self.consumed:
                return self.result_type(False)
            self.consumed = True
            return self.result_type(True)


def _files():
    return {
        PROJECT: b"project bytes",
        METADATA: b"Metadata-Version: 2.4\nName: Packaging\nVersion: 25.0\n\nBody",
        WHEEL: b"wheel bytes",
        ARTIFACT: b"{}",
        EXECUTABLE: b"synthetic executable",
    }


def test_true_cold_import_and_construction_touch_no_guarded_surface():
    api_root = Path(__file__).resolve().parents[1]
    source_paths = {
        "app.fund_policy.authenticated_wheel_inventory_acquisition_v1": (
            api_root / "app/fund_policy/authenticated_wheel_inventory_acquisition_v1.py"
        ),
        "scripts.inventory_authenticated_wheel_prerun_evidence_v2": (
            api_root / "scripts/inventory_authenticated_wheel_prerun_evidence_v2.py"
        ),
        "scripts.authenticated_wheel_prerun_live_adapter_v3": (
            api_root / "scripts/authenticated_wheel_prerun_live_adapter_v3.py"
        ),
    }
    sources = {name: path.read_text(encoding="ascii") for name, path in source_paths.items()}
    harness = r'''
import _io, ast, base64, builtins, csv, dataclasses, email.parser, email.policy
import email.utils, glob, hashlib, http.client, importlib, importlib.abc
import importlib.metadata, importlib.resources, importlib.util, io, ipaddress, json, os
import pathlib, packaging.requirements, packaging.specifiers, packaging.utils
import packaging.version, pkgutil, posixpath, re, shutil, site, socket, stat, struct
import subprocess, sys, sysconfig, tempfile, types, urllib.parse, urllib.request, zipfile

sources = json.loads(sys.stdin.read())
targets = tuple(sources)
if any(name in sys.modules for name in targets):
    raise AssertionError("target was pre-imported")

class GuardViolation(AssertionError):
    pass
def blocked(*args, **kwargs):
    raise GuardViolation("guarded operation attempted")
class BlockedEnvironment(dict):
    def __getitem__(self, key): return blocked(key)
    def __iter__(self): return blocked()
    def __len__(self): return blocked()
    def __contains__(self, key): return blocked(key)
    def get(self, key, default=None): return blocked(key, default)
    def items(self): return blocked()
    def keys(self): return blocked()
    def values(self): return blocked()
    def copy(self): return blocked()

for name in ("app", "app.fund_policy", "scripts"):
    module = types.ModuleType(name)
    module.__path__ = []
    sys.modules[name] = module

class MemoryLoader(importlib.abc.Loader):
    def create_module(self, spec): return None
    def exec_module(self, module):
        exec(compile(sources[module.__name__], "<authenticated-memory>", "exec"), module.__dict__)
class MemoryFinder(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname in sources:
            return importlib.util.spec_from_loader(fullname, MemoryLoader(), origin="authenticated-memory")
        if fullname.split(".", 1)[0] in {"pip", "ensurepip", "setuptools"}:
            raise GuardViolation("package-manager import attempted")
        return None
sys.meta_path.insert(0, MemoryFinder())

builtins.open = blocked
io.open = blocked
io.open_code = blocked
_io.open = blocked
_io.open_code = blocked
os.environ = BlockedEnvironment()
for name in (
    "getenv", "putenv", "unsetenv", "open", "listdir", "scandir", "stat", "lstat",
    "walk", "readlink", "access", "mkdir", "makedirs", "remove", "unlink", "rename",
    "replace", "rmdir", "chmod", "chown", "utime", "truncate",
):
    setattr(os, name, blocked)
for name in (
    "open", "read_bytes", "read_text", "write_bytes", "write_text", "glob", "rglob",
    "iterdir", "exists", "is_file", "is_dir", "stat", "resolve",
):
    setattr(pathlib.Path, name, blocked)
glob.glob = blocked
glob.iglob = blocked
for name in ("Popen", "run", "call", "check_call", "check_output"):
    setattr(subprocess, name, blocked)
for name in ("socket", "create_connection", "getaddrinfo", "gethostbyname", "gethostbyname_ex", "getnameinfo"):
    setattr(socket, name, blocked)
urllib.request.urlopen = blocked
urllib.request.build_opener = blocked
urllib.request.install_opener = blocked
http.client.HTTPConnection = blocked
http.client.HTTPSConnection = blocked
for name in ("distribution", "distributions", "files", "metadata", "packages_distributions", "version"):
    setattr(importlib.metadata, name, blocked)
for name in ("iter_modules", "walk_packages", "get_data"):
    setattr(pkgutil, name, blocked)
for name in ("files", "open_binary", "open_text", "read_binary", "read_text"):
    setattr(importlib.resources, name, blocked)
for name in ("mkstemp", "mkdtemp", "NamedTemporaryFile", "TemporaryFile", "SpooledTemporaryFile"):
    setattr(tempfile, name, blocked)
for name in ("copy", "copy2", "copyfile", "copytree", "move", "rmtree", "unpack_archive"):
    setattr(shutil, name, blocked)
site.getsitepackages = blocked
site.getusersitepackages = blocked
sysconfig.get_path = blocked
sysconfig.get_paths = blocked

for target in targets:
    module = importlib.import_module(target)
    if module.__spec__.origin != "authenticated-memory":
        raise AssertionError("target was not loaded from authenticated memory")

adapter_module = sys.modules["scripts.authenticated_wheel_prerun_live_adapter_v3"]
v2 = sys.modules["scripts.inventory_authenticated_wheel_prerun_evidence_v2"]
runtime = adapter_module.RuntimeConfig(
    "/evidence/runtime.json", "/runtime/python", "0" * 64, False,
    "cold-import-run", "cold-import-nonce", 100, 100,
)
config = adapter_module.AdapterConfig(
    "contact@example.com", "owner", "cold-import-run",
    v2.TargetRuntime("CPython", "3.13.12", "Darwin", "arm64"), (), ("/",),
    (), (), (), (), 100, 100, 10, runtime,
)
adapter_module.AuthenticatedWheelPrerunAdapter(config, object())
'''
    completed = subprocess.run(
        [sys.executable, "-I", "-B", "-c", harness],
        input=json.dumps(sources, sort_keys=True),
        text=True,
        capture_output=True,
        env={},
        check=False,
    )
    assert completed.returncode == 0, completed.stderr


def test_config_is_exact_canonical_and_replicable():
    config = _config()
    assert config.owner_identity == "contact@example.com"
    assert config.owner_profile_id == "replicable_owner"
    assert config.to_inventory_config().target_runtime.python_version == "3.13.12"
    assert config.direct_roots == ("packaging==25.0",)
    with pytest.raises(ConfigError, match="canonical"):
        parse_config(json.dumps(_value()).encode())


@pytest.mark.parametrize("field", ["owner_identity", "owner_profile_id", "run_id"])
def test_owner_and_run_fields_are_required_ascii(field):
    value = _value()
    value[field] = ""
    with pytest.raises(ConfigError):
        parse_config(canonical_bytes(value))


@pytest.mark.parametrize("bad", [0, 1, None, "false", [], {}])
def test_runtime_authority_requires_exact_booleans(bad):
    value = _value()
    value["runtime"]["authority_enabled"] = bad
    with pytest.raises(ConfigError, match="exact bool"):
        parse_config(canonical_bytes(value))


@pytest.mark.parametrize("bad", [None, 0, 1, True, False, "packaging==25.0", {}])
def test_direct_roots_requires_exact_list_before_iteration(bad):
    value = _value(direct_roots=bad)
    with pytest.raises(ConfigError, match="explicit array"):
        parse_config(canonical_bytes(value))


@pytest.mark.parametrize("roots", [
    [""],
    ["packaging"],
    ["==25.0"],
    ["packaging=="],
    [" packaging==25.0"],
    ["packaging ==25.0"],
    ["Packaging==25.0"],
    ["packaging_tools==25.0"],
    ["packaging== 25.0"],
    ["packaging==025.0"],
    ["packaging==1.0-1"],
    ["packaging==not a version"],
    ["packaging[extra]==25.0"],
    ["packaging==25.0;python_version>'3'"],
    ["packaging@https://example.test/a.whl==25.0"],
    ["packaging>=25.0"],
    ["packaging===25.0"],
    ["packaging==25.0", "packaging==25.0"],
    ["zeta==1.0", "alpha==1.0"],
])
def test_direct_roots_reject_noncanonical_or_non_pin_forms(roots):
    with pytest.raises(ConfigError):
        parse_config(canonical_bytes(_value(direct_roots=roots)))


def test_runtime_authority_binding_must_match_config_run_id():
    value = _value()
    value["runtime"]["authority_run_id"] = "different-run"
    with pytest.raises(ConfigError, match="run id differs"):
        parse_config(canonical_bytes(value))


def test_duplicate_and_overlapping_paths_are_rejected():
    value = _value()
    value["paths"]["project"] = [PROJECT, PROJECT]
    with pytest.raises(ConfigError, match="unique"):
        parse_config(canonical_bytes(value))
    value = _value()
    value["paths"]["existing_artifacts"] = [PROJECT]
    with pytest.raises(ConfigError, match="overlap"):
        parse_config(canonical_bytes(value))
    value = _value(read_roots=["/repo", "/repo/sub"])
    with pytest.raises(ConfigError, match="must not overlap"):
        parse_config(canonical_bytes(value))


def test_unconfigured_path_is_rejected_before_operations():
    operations = FakeOperations(_files())
    adapter = AuthenticatedWheelPrerunAdapter(_config(), operations)
    with pytest.raises(Exception, match="not configured"):
        adapter.read_bytes("/repo/other")
    assert operations.calls == []


def test_project_and_wheel_are_exact_raw_bytes_and_missing_is_none():
    operations = FakeOperations(_files())
    adapter = AuthenticatedWheelPrerunAdapter(_config(), operations)
    assert adapter.read_bytes(PROJECT) == b"project bytes"
    assert adapter.read_bytes(WHEEL) == b"wheel bytes"
    operations = FakeOperations({})
    assert AuthenticatedWheelPrerunAdapter(_config(), operations).read_bytes(PROJECT) is None


def test_no_follow_regular_file_and_race_checks_close_handles():
    operations = FakeOperations(_files())
    operations.identities[PROJECT] = FileIdentity(stat.S_IFLNK, 13, 1, 2)
    with pytest.raises(FileTypeError):
        AuthenticatedWheelPrerunAdapter(_config(), operations).read_bytes(PROJECT)
    assert not any(call[0] == "open_no_follow" for call in operations.calls)

    operations = FakeOperations(_files())
    operations.after_path[PROJECT] = FileIdentity(REGULAR, 13, 1, 999)
    with pytest.raises(FileRaceError):
        AuthenticatedWheelPrerunAdapter(_config(), operations).read_bytes(PROJECT)
    assert operations.calls[-1][0] == "close"


def test_open_substitution_and_fd_mutation_are_rejected():
    operations = FakeOperations(_files())
    original_fstat = operations.fstat
    first = True
    def substituted(handle):
        nonlocal first
        if first:
            first = False
            return FileIdentity(REGULAR, len(operations.handles[handle][1]), 8, 8)
        return original_fstat(handle)
    operations.fstat = substituted
    with pytest.raises(FileRaceError):
        AuthenticatedWheelPrerunAdapter(_config(), operations).read_bytes(PROJECT)

    operations = FakeOperations(_files())
    operations.after_fd[PROJECT] = FileIdentity(REGULAR, 13, 1, 99)
    with pytest.raises(FileRaceError):
        AuthenticatedWheelPrerunAdapter(_config(), operations).read_bytes(PROJECT)


def test_declared_actual_and_aggregate_limits_are_exact():
    operations = FakeOperations({PROJECT: b"12345"})
    operations.identities[PROJECT] = FileIdentity(REGULAR, 5, 1, 1)
    value = _value()
    value["limits"] = {"per_file_bytes": 4, "aggregate_bytes": 8, "read_chunk_bytes": 2}
    value["runtime"]["max_output_bytes"] = 4
    config = parse_config(canonical_bytes(value))
    with pytest.raises(LimitError, match="per-file"):
        AuthenticatedWheelPrerunAdapter(config, operations).read_bytes(PROJECT)

    operations = FakeOperations({PROJECT: b"1234", ARTIFACT: b"5678"})
    value = _value()
    value["limits"] = {"per_file_bytes": 4, "aggregate_bytes": 7, "read_chunk_bytes": 2}
    value["runtime"]["max_output_bytes"] = 4
    config = parse_config(canonical_bytes(value))
    adapter = AuthenticatedWheelPrerunAdapter(config, operations)
    assert adapter.read_bytes(PROJECT) == b"1234"
    with pytest.raises(LimitError, match="aggregate"):
        adapter.read_bytes(ARTIFACT)


def test_aggregate_boundary_and_boundary_plus_one_across_groups():
    files = {PROJECT: b"1234", ARTIFACT: b"5678"}
    value = _value()
    value["limits"] = {"per_file_bytes": 8, "aggregate_bytes": 8, "read_chunk_bytes": 3}
    value["runtime"]["max_output_bytes"] = 8
    adapter = AuthenticatedWheelPrerunAdapter(
        parse_config(canonical_bytes(value)), FakeOperations(files)
    )
    assert adapter.read_bytes(PROJECT) == b"1234"
    assert adapter.read_bytes(ARTIFACT) == b"5678"

    files = {PROJECT: b"1234", ARTIFACT: b"56789"}
    operations = FakeOperations(files)
    adapter = AuthenticatedWheelPrerunAdapter(
        parse_config(canonical_bytes(value)), operations
    )
    assert adapter.read_bytes(PROJECT) == b"1234"
    with pytest.raises(LimitError, match="declared file"):
        adapter.read_bytes(ARTIFACT)
    assert ("open_no_follow", ARTIFACT) not in operations.calls


@pytest.mark.parametrize("raw", [
    b"Name: packaging\nName: other\nVersion: 25.0\n",
    b"Name: packaging\nVersion: 25.0\nVersion: 1\n",
    b"Name: ../packaging\nVersion: 25.0\n",
    b"Name: packaging\nVersion: 25.0\x00\n",
    b"Name: packaging\nVersion: bad version\n",
    b"Name packaging\nVersion: 25.0\n",
])
def test_malicious_or_ambiguous_metadata_is_rejected(raw):
    with pytest.raises(MetadataError):
        project_metadata(raw)


def test_metadata_is_compact_canonical_and_does_not_import_distribution():
    before = set(sys.modules)
    raw = b"Metadata-Version: 2.4\nName: My_Package\nVersion: 1.2+local\nRequires-Dist: evil\n\nignored"
    assert project_metadata(raw) == canonical_bytes({"name": "my-package", "version": "1.2+local"})
    assert "my_package" not in set(sys.modules) - before


def test_runtime_disabled_never_touches_capabilities():
    value = _value()
    config = parse_config(canonical_bytes(value))
    operations = FakeOperations(_files())
    executor = FakeExecutor()
    authority = SharedAtomicAuthority()
    adapter = AuthenticatedWheelPrerunAdapter(config, operations, executor, authority)
    assert adapter.read_bytes(RUNTIME_EVIDENCE) is None
    assert executor.calls == []
    assert authority.calls == []
    assert operations.calls == []


def _runtime_enabled(**updates):
    value = _value()
    value["runtime"].update({
        "authority_enabled": True,
        **updates,
    })
    return parse_config(canonical_bytes(value))


def test_config_enablement_without_external_capability_is_insufficient():
    adapter = AuthenticatedWheelPrerunAdapter(
        _runtime_enabled(), FakeOperations(_files()), FakeExecutor()
    )
    with pytest.raises(RuntimeAuthorityError, match="one-shot authority is absent"):
        adapter.read_bytes(RUNTIME_EVIDENCE)


def test_runtime_binds_open_handle_identity_digest_and_closed_execution_spec():
    operations = FakeOperations(_files())
    executor = FakeExecutor()
    authority = SharedAtomicAuthority()
    adapter = AuthenticatedWheelPrerunAdapter(
        _runtime_enabled(), operations, executor, authority
    )
    evidence = adapter.read_bytes(RUNTIME_EVIDENCE)
    assert len(executor.calls) == 1
    request = executor.calls[0]
    handle = request.executable.handle
    assert handle in operations.handles
    assert handle in operations.closed
    assert request.argv == RUNTIME_FIXED_ARGV
    assert EXECUTABLE not in request.argv
    assert request.environment == ()
    assert request.inherit_environment is False
    assert request.close_inherited_descriptors is True
    assert request.deadline_ms == 250
    assert request.max_output_bytes == 512
    assert request.executable.identity_before_open == request.executable.identity_after_open
    assert request.executable.identity_after_open == request.executable.identity_after_hash
    assert request.executable.sha256 == hashlib.sha256(b"synthetic executable").hexdigest()
    assert json.loads(evidence)["executable_sha256"] == hashlib.sha256(b"synthetic executable").hexdigest()
    assert authority.calls == [("synthetic-v3", "synthetic-one-shot-nonce")]


def _runtime_budget_config(aggregate_bytes, max_output_bytes):
    value = _value()
    value["limits"] = {
        "per_file_bytes": aggregate_bytes,
        "aggregate_bytes": aggregate_bytes,
        "read_chunk_bytes": min(7, aggregate_bytes),
    }
    value["runtime"].update({
        "authority_enabled": True,
        "max_output_bytes": max_output_bytes,
    })
    return parse_config(canonical_bytes(value))


def test_runtime_output_budget_boundary_is_capped_before_atomic_consume():
    output = FakeExecutor().output
    executable_size = len(_files()[EXECUTABLE])
    aggregate = executable_size + len(output)
    executor = FakeExecutor(output)
    authority = SharedAtomicAuthority()
    adapter = AuthenticatedWheelPrerunAdapter(
        _runtime_budget_config(aggregate, aggregate),
        FakeOperations(_files()), executor, authority,
    )
    assert adapter.read_bytes(RUNTIME_EVIDENCE) is not None
    assert executor.calls[0].max_output_bytes == len(output)
    assert len(authority.calls) == 1


def test_runtime_output_budget_boundary_minus_one_rejects_before_consume():
    output = FakeExecutor().output
    executable_size = len(_files()[EXECUTABLE])
    aggregate = executable_size + len(output) - 1
    executor = FakeExecutor(output)
    authority = SharedAtomicAuthority()
    adapter = AuthenticatedWheelPrerunAdapter(
        _runtime_budget_config(aggregate, aggregate),
        FakeOperations(_files()), executor, authority,
    )
    with pytest.raises(LimitError, match="insufficient for runtime report"):
        adapter.read_bytes(RUNTIME_EVIDENCE)
    assert authority.calls == []
    assert executor.calls == []


def test_malicious_runtime_over_return_is_charged_once_and_exhausts_next_group():
    valid_output = FakeExecutor().output
    malicious_output = valid_output + b"x"
    executable_size = len(_files()[EXECUTABLE])
    aggregate = executable_size + len(malicious_output) + len(_files()[PROJECT]) - 1
    value = _value()
    value["limits"] = {
        "per_file_bytes": aggregate,
        "aggregate_bytes": aggregate,
        "read_chunk_bytes": 7,
    }
    value["runtime"].update({
        "authority_enabled": True,
        "max_output_bytes": len(valid_output),
    })
    operations = FakeOperations(_files())
    adapter = AuthenticatedWheelPrerunAdapter(
        parse_config(canonical_bytes(value)), operations,
        FakeExecutor(malicious_output), SharedAtomicAuthority(),
    )
    with pytest.raises(RuntimeEvidenceError, match="output is invalid"):
        adapter.read_bytes(RUNTIME_EVIDENCE)
    with pytest.raises(LimitError, match="declared file"):
        adapter.read_bytes(PROJECT)


def test_runtime_hash_mismatch_blocks_before_executor():
    executor = FakeExecutor()
    adapter = AuthenticatedWheelPrerunAdapter(
        _runtime_enabled(executable_sha256="0" * 64),
        FakeOperations(_files()), executor, SharedAtomicAuthority()
    )
    with pytest.raises(RuntimeEvidenceError, match="hash differs"):
        adapter.read_bytes(RUNTIME_EVIDENCE)
    assert executor.calls == []


def test_path_replacement_after_open_cannot_change_execution_handle():
    operations = FakeOperations(_files())
    seen = []
    def replace_path(request):
        seen.append(operations.handles[request.executable.handle][1])
        operations.files[EXECUTABLE] = b"replacement executable"
        operations.identities[EXECUTABLE] = FileIdentity(
            REGULAR, len(b"replacement executable"), 9, 9
        )
    executor = FakeExecutor(callback=replace_path)
    adapter = AuthenticatedWheelPrerunAdapter(
        _runtime_enabled(), operations, executor, SharedAtomicAuthority()
    )
    with pytest.raises(FileRaceError):
        adapter.read_bytes(RUNTIME_EVIDENCE)
    assert seen == [b"synthetic executable"]
    assert executor.calls[0].executable.handle in operations.closed


@pytest.mark.parametrize("output", [
    b'{"implementation":"CPython"}',
    b'{"implementation":"CPython", "platform_machine":"arm64","platform_system":"Darwin","python_version":"3.13.12"}',
    canonical_bytes({
        "implementation": "CPython", "platform_machine": "arm64",
        "platform_system": "Darwin", "python_version": "3.13.12", "extra": "x",
    }),
])
def test_runtime_report_schema_and_canonical_bytes_are_exact(output):
    adapter = AuthenticatedWheelPrerunAdapter(
        _runtime_enabled(), FakeOperations(_files()), FakeExecutor(output),
        SharedAtomicAuthority(),
    )
    with pytest.raises(RuntimeEvidenceError):
        adapter.read_bytes(RUNTIME_EVIDENCE)


def test_executor_receives_exact_frozen_request_not_path_authority():
    class ExactExecutor(FakeExecutor):
        def execute_verified(self, request):
            assert request.argv == RUNTIME_FIXED_ARGV
            assert request.environment == ()
            assert request.inherit_environment is False
            assert request.close_inherited_descriptors is True
            assert request.deadline_ms == 250
            assert request.max_output_bytes == 512
            assert not hasattr(request.executable, "path")
            return super().execute_verified(request)
    adapter = AuthenticatedWheelPrerunAdapter(
        _runtime_enabled(), FakeOperations(_files()), ExactExecutor(),
        SharedAtomicAuthority(),
    )
    assert adapter.read_bytes(RUNTIME_EVIDENCE) is not None


def test_shared_atomic_authority_prevents_replay_across_adapter_instances():
    authority = SharedAtomicAuthority()
    first_executor = FakeExecutor()
    second_executor = FakeExecutor()
    first = AuthenticatedWheelPrerunAdapter(
        _runtime_enabled(), FakeOperations(_files()), first_executor, authority
    )
    second = AuthenticatedWheelPrerunAdapter(
        _runtime_enabled(), FakeOperations(_files()), second_executor, authority
    )
    assert first.read_bytes(RUNTIME_EVIDENCE) is not None
    with pytest.raises(RuntimeAuthorityError, match="exhausted"):
        second.read_bytes(RUNTIME_EVIDENCE)
    assert len(first_executor.calls) == 1
    assert second_executor.calls == []


def test_atomic_consume_failure_remains_consumed_across_instances():
    authority = SharedAtomicAuthority()
    class FailingExecutor(FakeExecutor):
        def execute_verified(self, request):
            super().execute_verified(request)
            raise RuntimeError("synthetic executor failure")
    first = AuthenticatedWheelPrerunAdapter(
        _runtime_enabled(), FakeOperations(_files()), FailingExecutor(), authority
    )
    second_executor = FakeExecutor()
    second = AuthenticatedWheelPrerunAdapter(
        _runtime_enabled(), FakeOperations(_files()), second_executor, authority
    )
    with pytest.raises(RuntimeError, match="synthetic executor failure"):
        first.read_bytes(RUNTIME_EVIDENCE)
    with pytest.raises(RuntimeAuthorityError, match="exhausted"):
        second.read_bytes(RUNTIME_EVIDENCE)
    assert second_executor.calls == []


def test_atomic_authority_concurrency_allows_exactly_one_executor():
    authority = SharedAtomicAuthority()
    barrier = threading.Barrier(2)
    executed = []
    class RacingExecutor(FakeExecutor):
        def execute_verified(self, request):
            executed.append(request.executable.handle)
            return super().execute_verified(request)
    adapters = [
        AuthenticatedWheelPrerunAdapter(
            _runtime_enabled(), FakeOperations(_files()), RacingExecutor(), authority
        )
        for _ in range(2)
    ]
    outcomes = []
    def run(adapter):
        barrier.wait()
        try:
            adapter.read_bytes(RUNTIME_EVIDENCE)
            outcomes.append("executed")
        except RuntimeAuthorityError:
            outcomes.append("exhausted")
    threads = [threading.Thread(target=run, args=(adapter,)) for adapter in adapters]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sorted(outcomes) == ["executed", "exhausted"]
    assert len(executed) == 1


def test_interleaving_observes_consumed_before_first_executor_invocation():
    consumed = threading.Event()
    release = threading.Event()
    lock = threading.Lock()
    state = {"used": False}
    class InterleavingAuthority:
        def consume(self, run_id, nonce):
            with lock:
                if state["used"]:
                    return False
                state["used"] = True
                consumed.set()
            release.wait(timeout=2)
            return True
    authority = InterleavingAuthority()
    first_executor = FakeExecutor()
    second_executor = FakeExecutor()
    first = AuthenticatedWheelPrerunAdapter(
        _runtime_enabled(), FakeOperations(_files()), first_executor, authority
    )
    second = AuthenticatedWheelPrerunAdapter(
        _runtime_enabled(), FakeOperations(_files()), second_executor, authority
    )
    first_errors = []
    thread = threading.Thread(
        target=lambda: _capture_runtime_error(first, first_errors)
    )
    thread.start()
    assert consumed.wait(timeout=2)
    with pytest.raises(RuntimeAuthorityError, match="exhausted"):
        second.read_bytes(RUNTIME_EVIDENCE)
    assert first_executor.calls == []
    assert second_executor.calls == []
    release.set()
    thread.join(timeout=2)
    assert not thread.is_alive()
    assert first_errors == []
    assert len(first_executor.calls) == 1


def _capture_runtime_error(adapter, errors):
    try:
        adapter.read_bytes(RUNTIME_EVIDENCE)
    except BaseException as exc:
        errors.append(exc)


def test_authority_result_must_be_exact_bool_and_binding_is_exact():
    class InvalidAuthority:
        def consume(self, run_id, nonce):
            assert (run_id, nonce) == ("synthetic-v3", "synthetic-one-shot-nonce")
            return 1
    executor = FakeExecutor()
    adapter = AuthenticatedWheelPrerunAdapter(
        _runtime_enabled(), FakeOperations(_files()), executor, InvalidAuthority()
    )
    with pytest.raises(RuntimeAuthorityError, match="exact bool"):
        adapter.read_bytes(RUNTIME_EVIDENCE)
    assert executor.calls == []


def test_v2_protocol_integration_uses_only_configured_transformations():
    config = _config()
    adapter = AuthenticatedWheelPrerunAdapter(config, FakeOperations(_files()))
    inventory_config = config.to_inventory_config()
    inventory_config = inventory_config.__class__(
        **{**inventory_config.__dict__, "authority_present": True}
    )
    documents = inventory_prerun_evidence(inventory_config, adapter)
    assert documents.result["terminal_status"] == "BLOCKED"
    metadata = documents.result["observations"]["installed_packaging_metadata"]["records"]
    assert metadata[0]["name"] == "packaging"
    assert documents.result["observations"]["project_files"][0]["status"] == "PRESENT"


def test_low_level_contract_rejects_oversized_or_non_bytes_chunks():
    operations = FakeOperations(_files())
    operations.read = lambda handle, size: b"x" * (size + 1)
    with pytest.raises(AdapterError, match="contract violated"):
        AuthenticatedWheelPrerunAdapter(_config(), operations).read_bytes(PROJECT)
    operations = FakeOperations(_files())
    operations.read = lambda handle, size: "not bytes"
    with pytest.raises(AdapterError, match="contract violated"):
        AuthenticatedWheelPrerunAdapter(_config(), operations).read_bytes(PROJECT)


def test_malicious_file_over_return_conservatively_exhausts_cross_group_budget():
    files = {PROJECT: b"1234", ARTIFACT: b"5678"}
    value = _value()
    value["limits"] = {"per_file_bytes": 8, "aggregate_bytes": 8, "read_chunk_bytes": 4}
    value["runtime"]["max_output_bytes"] = 8
    operations = FakeOperations(files)
    original_read = operations.read
    first = True
    def oversized_once(handle, size):
        nonlocal first
        if first:
            first = False
            return b"x" * (size + 1)
        return original_read(handle, size)
    operations.read = oversized_once
    adapter = AuthenticatedWheelPrerunAdapter(
        parse_config(canonical_bytes(value)), operations
    )
    with pytest.raises(AdapterError, match="contract violated"):
        adapter.read_bytes(PROJECT)
    with pytest.raises(LimitError, match="declared file"):
        adapter.read_bytes(ARTIFACT)

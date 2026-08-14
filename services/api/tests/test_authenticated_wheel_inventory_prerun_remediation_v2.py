import json
from pathlib import Path
import subprocess
import sys

import pytest

from app.fund_policy.authenticated_wheel_inventory_acquisition_v1 import (
    ContractError,
    canonical_bytes,
    sha256_bytes,
)
from scripts import acquire_authenticated_fund_wheel_inventory_v1 as acquisition
from scripts.inventory_authenticated_wheel_prerun_evidence_v2 import (
    ACQUISITION_ENTRYPOINT,
    InventoryConfig,
    TargetRuntime,
    inventory_prerun_evidence,
)


class SyntheticAdapter:
    def __init__(self, files=None):
        self.files = dict(files or {})
        self.reads = []

    def read_bytes(self, path):
        self.reads.append(path)
        return self.files.get(path)


def _runtime(**changes):
    value = {
        "implementation": "CPython",
        "python_version": "3.13.12",
        "platform_system": "Darwin",
        "platform_machine": "arm64",
        "executable_path": "synthetic/python3.13",
        "executable_sha256": "a" * 64,
    }
    value.update(changes)
    return canonical_bytes(value)


def _config(**changes):
    value = {
        "owner_identity": "contact@example.com",
        "owner_profile_id": "replicable_owner",
        "run_id": "synthetic-run-001",
        "target_runtime": TargetRuntime("CPython", "3.13.12", "Darwin", "arm64"),
        "direct_roots": ("packaging==25.0",),
        "read_roots": ("services", "repo", "runtime", "metadata", "cache", "evidence"),
        "project_paths": (ACQUISITION_ENTRYPOINT, "repo/policy.py"),
        "target_runtime_candidate_paths": ("runtime/a.json",),
        "installed_metadata_paths": ("metadata/packaging.json",),
        "cache_wheel_paths": ("cache/packaging-25.0-py3-none-any.whl",),
        "existing_artifact_paths": ("evidence/prior.json",),
        "authority_present": True,
        "authority_exhausted": False,
    }
    value.update(changes)
    return InventoryConfig(**value)


def _complete_files():
    return {
        ACQUISITION_ENTRYPOINT: b"synthetic acquisition source",
        "repo/policy.py": b"synthetic policy source",
        "runtime/a.json": _runtime(),
        "metadata/packaging.json": canonical_bytes({"name": "packaging", "version": "25.0"}),
        "cache/packaging-25.0-py3-none-any.whl": b"synthetic wheel bytes",
        "evidence/prior.json": b"{}",
    }


def test_true_cold_import_and_dormant_main_touch_no_guarded_surface():
    api_root = Path(__file__).resolve().parents[1]
    sources = {
        "app.fund_policy.authenticated_wheel_inventory_acquisition_v1": (
            api_root / "app/fund_policy/authenticated_wheel_inventory_acquisition_v1.py"
        ).read_text(encoding="ascii"),
        "scripts.acquire_authenticated_fund_wheel_inventory_v1": (
            api_root / "scripts/acquire_authenticated_fund_wheel_inventory_v1.py"
        ).read_text(encoding="ascii"),
    }
    harness = r'''
import _io, ast, base64, builtins, csv, dataclasses, email.parser, email.policy
import email.utils, glob, hashlib, http.client, importlib, importlib.abc
import importlib.metadata, importlib.resources, importlib.util, io, ipaddress, json, os, pathlib
import packaging.requirements, packaging.specifiers, packaging.utils
import packaging.version, pkgutil, posixpath, re, site, socket, struct
import shutil, subprocess, sys, sysconfig, tempfile, types, urllib.parse
import urllib.request, zipfile

POLICY = "app.fund_policy.authenticated_wheel_inventory_acquisition_v1"
ENTRYPOINT = "scripts.acquire_authenticated_fund_wheel_inventory_v1"
sources = json.loads(sys.stdin.read())
if POLICY in sys.modules or ENTRYPOINT in sys.modules:
    raise AssertionError("target module was pre-imported")

class GuardViolation(AssertionError):
    pass

def blocked(*args, **kwargs):
    raise GuardViolation("guarded operation attempted")

class BlockedEnvironment(dict):
    def __getitem__(self, key):
        return blocked(key)
    def __iter__(self):
        return blocked()
    def __len__(self):
        return blocked()
    def __contains__(self, key):
        return blocked(key)
    def __setitem__(self, key, value):
        return blocked(key, value)
    def __delitem__(self, key):
        return blocked(key)
    def get(self, key, default=None):
        return blocked(key, default)
    def items(self):
        return blocked()
    def keys(self):
        return blocked()
    def values(self):
        return blocked()
    def copy(self):
        return blocked()
    def pop(self, key, default=None):
        return blocked(key, default)

for name in ("app", "app.fund_policy", "scripts"):
    module = types.ModuleType(name)
    module.__path__ = []
    sys.modules[name] = module

class MemoryLoader(importlib.abc.Loader):
    def create_module(self, spec):
        return None
    def exec_module(self, module):
        exec(compile(sources[module.__name__], "<authenticated-memory>", "exec"), module.__dict__)

class GuardedFinder(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname in sources:
            return importlib.util.spec_from_loader(fullname, MemoryLoader(), origin="authenticated-memory")
        if fullname.split(".", 1)[0] in {"pip", "ensurepip", "setuptools"}:
            raise GuardViolation("package-manager import attempted")
        return None

sys.meta_path.insert(0, GuardedFinder())
builtins.open = blocked
io.open = blocked
io.open_code = blocked
_io.open = blocked
_io.open_code = blocked
os.environ = BlockedEnvironment()
for name in (
    "getenv", "putenv", "unsetenv", "open", "listdir", "scandir", "stat",
    "lstat", "walk", "readlink", "access", "mkdir", "makedirs", "remove",
    "unlink", "rename", "replace", "rmdir", "removedirs", "chmod", "chown",
    "utime", "truncate",
):
    setattr(os, name, blocked)
for name in ("open", "read_bytes", "read_text", "write_bytes", "write_text", "glob", "rglob", "iterdir", "exists", "is_file", "is_dir", "stat"):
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

policy = importlib.import_module(POLICY)
entrypoint = importlib.import_module(ENTRYPOINT)
if policy.__spec__.origin != "authenticated-memory" or entrypoint.__spec__.origin != "authenticated-memory":
    raise AssertionError("target was not imported from authenticated memory")
try:
    entrypoint.main()
except entrypoint.DormantAcquisitionError as exc:
    if "exact external run authority" not in str(exc):
        raise
else:
    raise AssertionError("dormant main did not fail closed")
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


def test_external_integration_never_reaches_operational_activation(monkeypatch):
    calls = []
    monkeypatch.setattr(
        acquisition,
        "validate_resolution_evidence",
        lambda value, **kwargs: calls.append((value, kwargs)),
    )
    evidence = {"synthetic": True}
    with pytest.raises(acquisition.DormantAcquisitionError, match="activation is absent"):
        acquisition.require_external_run_integration(
            {"accepted": True, "single_bounded_run": True},
            evidence,
            {"synthetic": "manifest"},
            ["synthetic-tag"],
        )
    assert calls == [(evidence, {
        "manifest": {"synthetic": "manifest"},
        "ordered_tags": ["synthetic-tag"],
    })]


@pytest.mark.parametrize("authority", [
    {"authority_present": False},
    {"authority_present": True, "authority_exhausted": True},
])
def test_authority_absent_or_exhausted_reads_nothing(authority):
    adapter = SyntheticAdapter(_complete_files())
    result = inventory_prerun_evidence(_config(**authority), adapter)
    assert adapter.reads == []
    assert result.result["terminal_status"] == "BLOCKED"
    assert result.blocker_report["blockers"][0]["class"] in {
        "RUN_AUTHORITY_ABSENT", "RUN_AUTHORITY_EXHAUSTED"
    }
    assert result.result["authority"]["single_run_consumed"] is False


@pytest.mark.parametrize("authority_present,authority_exhausted", [
    (0, False),
    (1, False),
    ("true", False),
    (None, False),
    ([], False),
    (False, 0),
    (False, 1),
    (False, "false"),
    (False, None),
    (False, {}),
    (True, 0),
    (True, 1),
    (True, "false"),
    (True, None),
    (True, {}),
    (0, 1),
    ("true", "false"),
])
def test_non_bool_authority_is_rejected_before_adapter_and_consumption(
    authority_present, authority_exhausted
):
    adapter = SyntheticAdapter(_complete_files())
    config = _config(
        authority_present=authority_present,
        authority_exhausted=authority_exhausted,
    )
    with pytest.raises(ContractError, match="must be an exact bool"):
        inventory_prerun_evidence(config, adapter)
    assert adapter.reads == []
    assert config.authority_present is authority_present
    assert config.authority_exhausted is authority_exhausted


def test_missing_optional_runtime_search_roots_are_observations():
    files = _complete_files()
    files.pop("runtime/a.json")
    adapter = SyntheticAdapter(files)
    output = inventory_prerun_evidence(_config(), adapter)
    paths = output.result["observations"]["target_runtime_candidates"]["paths"]
    assert paths == [{"path": "runtime/a.json", "status": "MISSING"}]
    assert any(item["class"] == "TARGET_RUNTIME_ABSENT" for item in output.blocker_report["blockers"])


def test_missing_required_acquisition_entrypoint_is_canonical_blocker():
    files = _complete_files()
    files.pop(ACQUISITION_ENTRYPOINT)
    output = inventory_prerun_evidence(_config(), SyntheticAdapter(files))
    blocker = next(item for item in output.blocker_report["blockers"] if item["class"] == "MISSING_GOVERNED_PROJECT_FILE")
    assert blocker["path"] == ACQUISITION_ENTRYPOINT


def test_project_hash_capture_is_exact():
    files = _complete_files()
    output = inventory_prerun_evidence(_config(), SyntheticAdapter(files))
    record = next(item for item in output.result["observations"]["project_files"] if item["path"] == "repo/policy.py")
    assert record == {
        "path": "repo/policy.py",
        "sha256": sha256_bytes(files["repo/policy.py"]),
        "size": len(files["repo/policy.py"]),
        "status": "PRESENT",
    }


def test_runtime_candidates_are_deduplicated_by_identity():
    files = _complete_files()
    files["runtime/b.json"] = _runtime()
    config = _config(target_runtime_candidate_paths=("runtime/b.json", "runtime/a.json", "runtime/a.json"))
    output = inventory_prerun_evidence(config, SyntheticAdapter(files))
    candidates = output.result["observations"]["target_runtime_candidates"]["candidates"]
    assert len(candidates) == 1
    assert candidates[0]["candidate_paths"] == ["runtime/a.json", "runtime/b.json"]


@pytest.mark.parametrize("field,value", [
    ("implementation", "PyPy"),
    ("python_version", "3.12.9"),
    ("platform_system", "Linux"),
    ("platform_machine", "x86_64"),
])
def test_target_runtime_mismatch_is_blocking(field, value):
    files = _complete_files()
    files["runtime/a.json"] = _runtime(**{field: value})
    output = inventory_prerun_evidence(_config(), SyntheticAdapter(files))
    assert any(item["class"] == "TARGET_RUNTIME_MISMATCH" for item in output.blocker_report["blockers"])


def test_cache_wheel_absent_is_observed_and_blocking():
    files = _complete_files()
    files.pop("cache/packaging-25.0-py3-none-any.whl")
    output = inventory_prerun_evidence(_config(), SyntheticAdapter(files))
    assert output.result["observations"]["local_wheel_candidates"]["paths"] == [
        {"path": "cache/packaging-25.0-py3-none-any.whl", "status": "MISSING"}
    ]
    assert any(item["class"] == "DIRECT_ROOT_WHEEL_ABSENT" for item in output.blocker_report["blockers"])


def test_cache_wheel_present_is_hash_bound():
    files = _complete_files()
    output = inventory_prerun_evidence(_config(), SyntheticAdapter(files))
    record = output.result["observations"]["local_wheel_candidates"]["records"][0]
    assert record["matches_direct_root"] is True
    assert record["sha256"] == sha256_bytes(files[record["path"]])
    assert output.result["terminal_status"] == "COMPLETE"


def test_installed_metadata_models_direct_root_match():
    output = inventory_prerun_evidence(_config(), SyntheticAdapter(_complete_files()))
    record = output.result["observations"]["installed_packaging_metadata"]["records"][0]
    assert (record["name"], record["version"], record["matches_direct_root"]) == (
        "packaging", "25.0", True
    )


def test_deterministic_canonical_output_across_input_order():
    files = _complete_files()
    first = inventory_prerun_evidence(_config(), SyntheticAdapter(files))
    second = inventory_prerun_evidence(
        _config(
            read_roots=("runtime", "services", "repo", "metadata", "evidence", "cache", "repo"),
            project_paths=("repo/policy.py", ACQUISITION_ENTRYPOINT),
        ),
        SyntheticAdapter(dict(reversed(tuple(files.items())))),
    )
    assert first.result_bytes == second.result_bytes == canonical_bytes(first.result)
    assert first.blocker_report_bytes == second.blocker_report_bytes == canonical_bytes(first.blocker_report)


@pytest.mark.parametrize("bad", ["cache/*.whl", "cache/[ab].whl", "cache/../secret", "cache/~owner"])
def test_shell_glob_and_non_normal_paths_are_rejected_before_reads(bad):
    adapter = SyntheticAdapter(_complete_files())
    with pytest.raises(ContractError, match="exact path|normalized"):
        inventory_prerun_evidence(_config(cache_wheel_paths=(bad,)), adapter)
    assert adapter.reads == []


def test_path_outside_read_roots_is_rejected_before_reads():
    adapter = SyntheticAdapter(_complete_files())
    with pytest.raises(ContractError, match="outside"):
        inventory_prerun_evidence(_config(project_paths=("private/secret",)), adapter)
    assert adapter.reads == []


def test_absolute_exact_paths_are_supported_without_expansion():
    path = "/synthetic/cache/packaging-25.0-py3-none-any.whl"
    files = _complete_files()
    files[path] = files.pop("cache/packaging-25.0-py3-none-any.whl")
    config = _config(
        read_roots=("services", "repo", "runtime", "metadata", "evidence", "/synthetic/cache"),
        cache_wheel_paths=(path,),
    )
    output = inventory_prerun_evidence(config, SyntheticAdapter(files))
    assert output.result["observations"]["local_wheel_candidates"]["records"][0]["path"] == path


def test_only_explicit_paths_are_read_once_in_canonical_order():
    adapter = SyntheticAdapter(_complete_files())
    config = _config()
    inventory_prerun_evidence(config, adapter)
    expected = []
    for paths in (
        config.project_paths,
        config.target_runtime_candidate_paths,
        config.installed_metadata_paths,
        config.cache_wheel_paths,
        config.existing_artifact_paths,
    ):
        expected.extend(sorted(set(paths)))
    assert adapter.reads == expected
    assert all("*" not in path and "?" not in path for path in adapter.reads)


def test_adapter_cannot_return_non_bytes():
    files = _complete_files()
    files["repo/policy.py"] = "not bytes"
    with pytest.raises(ContractError, match="bytes or None"):
        inventory_prerun_evidence(_config(), SyntheticAdapter(files))


def test_noncanonical_runtime_or_metadata_is_rejected():
    for path in ("runtime/a.json", "metadata/packaging.json"):
        files = _complete_files()
        files[path] = b'{"z":1, "a":2}'
        with pytest.raises(ContractError):
            inventory_prerun_evidence(_config(), SyntheticAdapter(files))


def test_result_records_no_forbidden_actions_and_consumes_one_authority():
    output = inventory_prerun_evidence(_config(), SyntheticAdapter(_complete_files()))
    assert output.result["forbidden_actions_observed"] == []
    assert output.blocker_report["forbidden_actions_observed"] == []
    assert output.result["authority"] == {
        "present": True,
        "exhausted_before_invocation": False,
        "single_run_consumed": True,
    }
    assert output.result["blocker_report_sha256"] == sha256_bytes(output.blocker_report_bytes)

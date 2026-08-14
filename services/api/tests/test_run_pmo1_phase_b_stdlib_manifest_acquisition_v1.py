from __future__ import annotations

import ast
import builtins
import hashlib
import importlib.util
import importlib.machinery
import json
import stat
import sys
import types
import zipimport
from pathlib import Path

import pytest


PATH = Path(__file__).parents[1] / "scripts" / "run_pmo1_phase_b_stdlib_manifest_acquisition_v1.py"
SPEC = importlib.util.spec_from_file_location("pmo1_v27_launcher", PATH)
launcher = importlib.util.module_from_spec(SPEC)
assert SPEC and SPEC.loader
sys.modules[SPEC.name] = launcher
SPEC.loader.exec_module(launcher)


class FakeOrigin:
    def __init__(self, *, rewrite=None, symlink=False, nlink=1, replaced=False):
        self.rewrite = rewrite or {}
        self.symlink = symlink
        self.nlink = nlink
        self.replaced = replaced

    def authenticate_path(self, path, *, directory):
        real = self.rewrite.get(path, path)
        mode = (stat.S_IFDIR if directory else stat.S_IFREG) | 0o644
        pre = (1, abs(hash(path)) % 100000 + 1, mode, self.nlink)
        post = (pre[0], pre[1] + (1 if self.replaced else 0), pre[2], pre[3])
        return launcher.PathEvidence(path, real, pre[0], pre[1], mode, self.nlink, pre, post, self.symlink)


def _v16_handoff(launcher_bytes=b"synthetic-launcher"):
    def ref(mode, path, digit):
        return {"mode": mode, "path": path, "sha256": digit * 64}
    paths = launcher.V9_IMPLEMENTATION_PATHS
    document = {
        "acquisition_acceptance": ref("0600", "services/api/.fund-account-truth/pilot_project_owner_personal_fund/pmo1-phase-b-binding-publication-v28-manifest-acquisition-v16-owner-acceptance.json", "1"),
        "acquisition_request": ref("0644", "docs/fund/PMO1-phase-B-binding-publication-v28-manifest-acquisition-v16-owner-decision-request.json", "2"),
        "acquisition_review": ref("0644", "docs/fund/PMO1-phase-B-binding-publication-v28-manifest-acquisition-v16-owner-decision-request-independent-review.json", "3"),
        "artifact": "PMO1_PHASE_B_BINDING_PUBLICATION_V28_CHILD_ACTIVATION_HANDOFF_V16",
        "authority": {key: False for key in ("allocation", "deployment", "handoff_creation", "manifest_acquisition_one_attempt", "marker_creation", "network", "orders", "phase_c", "private_data_access", "runtime_execution", "trades")},
        "creation_authority": ref("0600", "services/api/.fund-account-truth/pilot_project_owner_personal_fund/pmo1-phase-b-binding-publication-v28-child-activation-handoff-creation-v16-owner-acceptance.json", "4"),
        "execution_activation": ref("0600", "services/api/.fund-account-truth/pilot_project_owner_personal_fund/pmo1-phase-b-binding-publication-v28-execution-activation-v16.json", "5"),
        "implementation_hashes": {path: hashlib.sha256(launcher_bytes).hexdigest() if index == 0 else str(index + 5) * 64 for index, path in enumerate(paths)},
        "lineage": dict(launcher.V16_LINEAGE),
        "run_id": "a" * 64,
        "schema_version": 1,
        "self_sha256": "0" * 64,
        "status": "HANDOFF_EVIDENCE_NO_RUN_AUTHORITY",
    }
    document["self_sha256"] = hashlib.sha256(launcher.canonical_bytes(document)).hexdigest()
    return launcher.canonical_bytes(document), launcher_bytes


def check_v16_launcher_accepts_exact_closed_handoff_and_self_binding():
    raw, launcher_bytes = _v16_handoff()
    value = launcher.validate_v16_child_handoff(raw, launcher_sha256=hashlib.sha256(launcher_bytes).hexdigest())
    assert value["artifact"].endswith("_V16") and value["lineage"] == launcher.V16_LINEAGE


@pytest.mark.parametrize("fault", ["artifact", "authority", "lineage", "launcher_hash", "self_hash", "extra"])
def check_v16_launcher_rejects_each_closed_handoff_fault(fault):
    raw, launcher_bytes = _v16_handoff()
    value = json.loads(raw)
    if fault == "artifact": value["artifact"] += "_BAD"
    elif fault == "authority": value["authority"]["runtime_execution"] = True
    elif fault == "lineage": value["lineage"]["v26_effective_sha256"] = "0" * 64
    elif fault == "launcher_hash": value["implementation_hashes"][launcher.V9_IMPLEMENTATION_PATHS[0]] = "0" * 64
    elif fault == "extra": value["extra"] = False
    else: value["self_sha256"] = "0" * 64
    if fault != "self_hash":
        value["self_sha256"] = "0" * 64
        value["self_sha256"] = hashlib.sha256(launcher.canonical_bytes(value)).hexdigest()
    with pytest.raises(launcher.ManifestKernelError):
        launcher.validate_v16_child_handoff(launcher.canonical_bytes(value), launcher_sha256=hashlib.sha256(launcher_bytes).hexdigest())

def test_import_is_dormant_and_all_authority_constants_are_none():
    assert launcher.ACQUISITION_ACCEPTANCE_PATH is None
    assert launcher.ACQUISITION_ACCEPTANCE_SHA256 is None
    assert launcher.EXECUTION_ACTIVATION_SHA256 is None
    assert launcher.ACQUISITION_RUN_ID is None
    assert launcher.LAUNCHER_PREFLIGHT_BUNDLE is None


def test_pure_manifest_is_canonical_and_deterministic():
    root = launcher.STDLIB_ROOTS[0]
    records = [
        launcher.ModuleRecord("json", "stdlib", "source", root + "/json/__init__.py", True, (root + "/json",), root + "/json/__init__.py"),
        launcher.ModuleRecord("sys", "builtin"),
        launcher.ModuleRecord("_frozen_importlib", "frozen"),
    ]
    raw = launcher.construct_manifest(reversed(records), acquisition_acceptance_sha256="a" * 64, run_id="b" * 64, origin_adapter=FakeOrigin())
    payload = json.loads(raw)
    assert raw == launcher.canonical_bytes(payload)
    assert [x["module_name"] for x in payload["baseline_entries"]] == ["_frozen_importlib", "sys"]
    assert payload["dependency_entries"][0]["module_name"] == "json"


@pytest.mark.parametrize("record", [
    lambda r: launcher.ModuleRecord("bad-name", "builtin"),
    lambda r: launcher.ModuleRecord("json", "stdlib", "source", "/tmp/escape.py"),
    lambda r: launcher.ModuleRecord("json", "stdlib", "unknown", r + "/json.py"),
    lambda r: launcher.ModuleRecord("sys", "builtin", normalized_origin="/tmp/sys"),
    lambda r: launcher.ModuleRecord("json", "stdlib", "source", r + "/json.py", False, (r + "/json",)),
])
def test_manifest_rejects_untrusted_or_inconsistent_records(record):
    with pytest.raises(launcher.ManifestKernelError):
        launcher.construct_manifest([record(launcher.STDLIB_ROOTS[0])], acquisition_acceptance_sha256="a" * 64, run_id="b" * 64, origin_adapter=FakeOrigin())


def test_manifest_rejects_duplicate_names_and_bad_identities():
    records = [launcher.ModuleRecord("sys", "builtin"), launcher.ModuleRecord("sys", "builtin")]
    with pytest.raises(launcher.ManifestKernelError, match="duplicate"):
        launcher.construct_manifest(records, acquisition_acceptance_sha256="a" * 64, run_id="b" * 64)
    with pytest.raises(launcher.ManifestKernelError, match="identity"):
        launcher.construct_manifest([], acquisition_acceptance_sha256="A" * 64, run_id="b" * 64)


def test_direct_allowlist_is_exact_ordered_and_closed():
    launcher.validate_direct_allowlist(launcher.DIRECT_ALLOWLIST)
    with pytest.raises(launcher.ManifestKernelError):
        launcher.validate_direct_allowlist(tuple(reversed(launcher.DIRECT_ALLOWLIST)))
    with pytest.raises(launcher.ManifestKernelError):
        launcher.validate_direct_allowlist(launcher.DIRECT_ALLOWLIST + ("subprocess",))


@pytest.mark.parametrize("value", [0, 1, "true", None, [], {}])
def test_is_package_requires_exact_json_boolean(value):
    root = launcher.STDLIB_ROOTS[0]
    record = launcher.ModuleRecord("json", "stdlib", "source", root + "/json.py", value, (), root + "/json.py")
    with pytest.raises(launcher.ManifestKernelError, match="exact bool"):
        launcher.construct_manifest([record], acquisition_acceptance_sha256="a" * 64, run_id="b" * 64, origin_adapter=FakeOrigin())


@pytest.mark.parametrize("real", [
    launcher.STDLIB_ROOTS[0] + "-evil/json.py",
    "/tmp/outside.py",
    launcher.STDLIB_ROOTS[0] + "/../outside.py",
])
def test_descriptor_realpath_containment_rejects_sibling_and_traversal(real):
    root = launcher.STDLIB_ROOTS[0]; requested = root + "/json.py"
    record = launcher.ModuleRecord("json", "stdlib", "source", requested, False, (), requested)
    with pytest.raises(launcher.ManifestKernelError):
        launcher.construct_manifest([record], acquisition_acceptance_sha256="a" * 64, run_id="b" * 64, origin_adapter=FakeOrigin(rewrite={requested: real}))


@pytest.mark.parametrize("adapter", [FakeOrigin(symlink=True), FakeOrigin(nlink=2), FakeOrigin(replaced=True)])
def test_origin_rejects_symlink_hardlink_and_replacement(adapter):
    root = launcher.STDLIB_ROOTS[0]; requested = root + "/json.py"
    record = launcher.ModuleRecord("json", "stdlib", "source", requested, False, (), requested)
    with pytest.raises(launcher.ManifestKernelError):
        launcher.construct_manifest([record], acquisition_acceptance_sha256="a" * 64, run_id="b" * 64, origin_adapter=adapter)


def _module(name,loader,origin,*,package=False):
    module=types.ModuleType(name);spec=importlib.machinery.ModuleSpec(name,loader,origin=origin,is_package=package);spec.submodule_search_locations=[origin.rsplit('/',1)[0]] if package else None;module.__spec__=spec
    if origin not in {"built-in","frozen"}:module.__file__=origin;module.__cached__=None
    return module


def _machinery():
    return launcher._synthetic_import_machinery()


def _direct_modules():
    root=launcher.STDLIB_ROOTS[0]
    return {name:_module(name,importlib.machinery.SourceFileLoader(name,root+f"/{name}.py"),root+f"/{name}.py") for name in launcher.DIRECT_ALLOWLIST}


def _file_finder(path=None):
    path=path or launcher.FIXED_PRELOAD_SYS_PATH[1]
    return importlib.machinery.FileFinder(path,*launcher._STANDARD_LOADER_DETAILS)


def _realistic_startup_machinery():
    machinery=_machinery();source=launcher.FIXED_PRELOAD_SYS_PATH[1];dynload=launcher.FIXED_PRELOAD_SYS_PATH[2]
    source_finder=_file_finder(source);source_finder._path_mtime=123.5;source_finder._path_cache={"hashlib.py","json.py","typing.py"}
    dynload_finder=_file_finder(dynload);dynload_finder._path_mtime=456.5;dynload_finder._path_cache={"_hashlib.so"}
    json_path=source+"/json";json_finder=_file_finder(json_path);json_finder._path_mtime=789.5;json_finder._path_cache={"__init__.py","decoder.py","encoder.py"}
    machinery.path_importer_cache.update({launcher.FIXED_PRELOAD_SYS_PATH[0]:None,source:source_finder,dynload:dynload_finder,json_path:json_finder})
    return machinery


class _BootstrapFlags:
    debug=0
    inspect=0
    interactive=0
    optimize=0
    isolated=1
    no_user_site=0
    no_site=1
    ignore_environment=1
    verbose=0
    bytes_warning=0
    quiet=0
    hash_randomization=1
    dont_write_bytecode=1
    dev_mode=False
    utf8_mode=0
    warn_default_encoding=0
    safe_path=True
    int_max_str_digits=-1


class _BootstrapNamespace:
    def __init__(self,machinery,modules=None):
        self.flags=_BootstrapFlags()
        self.modules=_isolated_baseline_modules() if modules is None else modules
        self.path=machinery.path
        self.meta_path=machinery.meta_path
        self.path_hooks=machinery.path_hooks
        self.path_importer_cache=machinery.path_importer_cache
        self._pmo1_path_authenticator=_synthetic_bootstrap_path_authenticator
        self._pmo1_launcher_descriptor_authenticator=_synthetic_launcher_descriptor_authenticator


def _isolated_baseline_modules():
    modules={name:sys.modules[name] for name in ("sys","builtins","_frozen_importlib","_frozen_importlib_external","zipimport","posix")}
    modules["__main__"]=_bootstrap_main_module()
    return modules


def _bootstrap_main_module():
    module=types.ModuleType("__main__")
    module.__spec__=None
    module.__package__=None
    module.__cached__=None
    module.__file__="/dev/fd/4"
    module.__loader__=importlib.machinery.SourceFileLoader("__main__","/dev/fd/4")
    return module


def _synthetic_launcher_descriptor_authenticator(fd,path):
    return (fd,path,9,4004,stat.S_IFREG|0o500,1,"a"*64)


def _synthetic_bootstrap_path_authenticator(path,directory):
    assert launcher._pmo1_bootstrap_path_admitted(path)
    mode=(stat.S_IFDIR if directory else stat.S_IFREG)|0o555
    return (path,1,abs(hash((path,directory)))%100000+1,mode,2 if directory else 1)


def _bootstrap_source_module(name,origin):
    module=_module(name,importlib.machinery.SourceFileLoader(name,origin),origin)
    module.__cached__=origin+"c"
    return module


def test_source_order_has_only_future_and_already_loaded_sys_before_bootstrap():
    tree=ast.parse(PATH.read_text(encoding="ascii"));guard_index=next(index for index,node in enumerate(tree.body) if isinstance(node,ast.Assign) and any(isinstance(target,ast.Name) and target.id=="_PMO1_PREIMPORT_GUARD" for target in node.targets))
    before=tree.body[:guard_index]
    imports=[]
    for node in before:
        if isinstance(node,ast.Import):imports.extend(alias.name for alias in node.names)
        elif isinstance(node,ast.ImportFrom):imports.append(node.module)
    assert imports==["__future__","sys"]
    for node in before:
        if isinstance(node,(ast.FunctionDef,ast.AsyncFunctionDef)):
            assert not node.decorator_list
            assert all(default is None for default in ([None]*(len(node.args.args)-len(node.args.defaults))+list(node.args.defaults)))
            assert all(arg.annotation is None for arg in (*node.args.posonlyargs,*node.args.args,*node.args.kwonlyargs))
            assert node.returns is None
            continue
        calls=[item for item in ast.walk(node) if isinstance(item,ast.Call)]
        assert calls==[]


def test_every_loadable_stdlib_import_is_after_bootstrap_and_immediately_checkpointed():
    tree=ast.parse(PATH.read_text(encoding="ascii"));guard_index=next(index for index,node in enumerate(tree.body) if isinstance(node,ast.Assign) and any(isinstance(target,ast.Name) and target.id=="_PMO1_PREIMPORT_GUARD" for target in node.targets))
    loadable=[(index,node) for index,node in enumerate(tree.body) if index>guard_index and isinstance(node,(ast.Import,ast.ImportFrom))]
    assert loadable
    for index,node in loadable:
        assert index+1<len(tree.body)
        following=tree.body[index+1]
        assert isinstance(following,ast.If)
        assert any(isinstance(item,ast.Call) and isinstance(item.func,ast.Name) and item.func.id=="_pmo1_bootstrap_checkpoint" for item in ast.walk(following))


def test_minimal_bootstrap_rejects_malicious_preproject_finder_before_execution():
    machinery=_realistic_startup_machinery();executed=[]
    class MaliciousFinder:
        def find_spec(self,*args):executed.append(args)
    machinery.meta_path.insert(0,MaliciousFinder())
    with pytest.raises(RuntimeError,match="meta_path identity"):
        launcher._pmo1_bootstrap(_BootstrapNamespace(machinery))
    assert executed==[]


def test_minimal_bootstrap_and_normal_guarded_import_model_are_stable():
    machinery=_realistic_startup_machinery();namespace=_BootstrapNamespace(machinery);guard=launcher._pmo1_bootstrap(namespace);direct=_direct_modules();loaded=[]
    for name in launcher.DIRECT_ALLOWLIST:
        loaded.append(direct[name])
        launcher._pmo1_bootstrap_checkpoint(guard)
    assert len(loaded)==len(launcher.DIRECT_ALLOWLIST)


def test_bootstrap_rejects_path_hook_index_one_replacement():
    machinery=_realistic_startup_machinery();guard=launcher._pmo1_bootstrap(_BootstrapNamespace(machinery))
    machinery.path_hooks[1]=importlib.machinery.FileFinder.path_hook(*launcher._STANDARD_LOADER_DETAILS)
    with pytest.raises(RuntimeError,match="path hooks changed"):
        launcher._pmo1_bootstrap_checkpoint(guard)


def test_bootstrap_rejects_coordinated_external_pathfinder_and_meta_replacement(monkeypatch):
    machinery=_realistic_startup_machinery();namespace=_BootstrapNamespace(machinery);guard=launcher._pmo1_bootstrap(namespace);external=sys.modules["_frozen_importlib_external"]
    class ReplacementPathFinder:
        pass
    monkeypatch.setattr(external,"PathFinder",ReplacementPathFinder)
    machinery.meta_path[2]=ReplacementPathFinder
    with pytest.raises(RuntimeError,match="external machinery anchor"):
        launcher._pmo1_bootstrap_checkpoint(guard)


def test_bootstrap_rejects_coordinated_loader_class_and_cache_table_replacement(monkeypatch):
    machinery=_realistic_startup_machinery();namespace=_BootstrapNamespace(machinery);guard=launcher._pmo1_bootstrap(namespace);external=sys.modules["_frozen_importlib_external"]
    original=external.SourceFileLoader
    class ReplacementSourceLoader(original):
        pass
    monkeypatch.setattr(external,"SourceFileLoader",ReplacementSourceLoader)
    for finder in machinery.path_importer_cache.values():
        if type(finder) is importlib.machinery.FileFinder:
            finder._loaders[:]=[(suffix,ReplacementSourceLoader if loader is original else loader) for suffix,loader in finder._loaders]
    with pytest.raises(RuntimeError,match="external machinery anchor"):
        launcher._pmo1_bootstrap_checkpoint(guard)


def test_bootstrap_stable_anchor_identity_matrix_passes():
    machinery=_realistic_startup_machinery();namespace=_BootstrapNamespace(machinery);guard=launcher._pmo1_bootstrap(namespace)
    launcher._pmo1_bootstrap_checkpoint(guard)
    assert tuple(machinery.meta_path)==guard["meta_anchors"]
    assert tuple(machinery.path_hooks)==guard["hook_anchors"]
    assert guard["classes"]["PathFinder"] is sys.modules["_frozen_importlib_external"].PathFinder
    assert guard["classes"]["SourceFileLoader"] is sys.modules["_frozen_importlib_external"].SourceFileLoader


@pytest.mark.parametrize("mutation",["replace","remove","replace_key"])
def test_bootstrap_rejects_baseline_module_replacement_removal_or_equal_key_substitution(mutation):
    machinery=_realistic_startup_machinery();namespace=_BootstrapNamespace(machinery);guard=launcher._pmo1_bootstrap(namespace);name="sys";original=namespace.modules[name]
    if mutation=="replace":namespace.modules[name]=types.ModuleType(name)
    elif mutation=="remove":del namespace.modules[name]
    else:
        del namespace.modules[name];replacement=("x"+name)[1:];namespace.modules[replacement]=original
    with pytest.raises(RuntimeError,match="removed|replaced|key identity"):
        launcher._pmo1_bootstrap_checkpoint(guard)


@pytest.mark.parametrize("kind",["none","custom_origin","custom_loader"])
def test_bootstrap_rejects_uninspected_new_module_additions(kind):
    machinery=_realistic_startup_machinery();namespace=_BootstrapNamespace(machinery);guard=launcher._pmo1_bootstrap(namespace);name="synthetic_untrusted"
    if kind=="none":module=None
    elif kind=="custom_origin":module=_module(name,importlib.machinery.SourceFileLoader(name,"/tmp/untrusted.py"),"/tmp/untrusted.py")
    else:
        class CustomLoader:pass
        module=_module(name,CustomLoader(),launcher.STDLIB_ROOTS[0]+"/synthetic_untrusted.py")
    namespace.modules[name]=module
    with pytest.raises(RuntimeError,match="None entry|outside canonical|not exact admitted"):
        launcher._pmo1_bootstrap_checkpoint(guard)


def test_bootstrap_admits_then_freezes_fully_inspected_new_closure_module():
    machinery=_realistic_startup_machinery();namespace=_BootstrapNamespace(machinery);guard=launcher._pmo1_bootstrap(namespace);name="synthetic_stdlib_probe";origin=launcher.STDLIB_ROOTS[0]+"/synthetic_stdlib_probe.py";module=_bootstrap_source_module(name,origin)
    namespace.modules[name]=module
    launcher._pmo1_bootstrap_checkpoint(guard)
    assert name in guard["new_module_names"] and guard["module_values"][name] is module
    launcher._pmo1_bootstrap_checkpoint(guard)
    namespace.modules[name]=_bootstrap_source_module(name,origin)
    with pytest.raises(RuntimeError,match="replaced"):
        launcher._pmo1_bootstrap_checkpoint(guard)


def test_bootstrap_preserves_exact_baseline_none_policy():
    machinery=_realistic_startup_machinery();modules=_isolated_baseline_modules();modules["synthetic_absent_baseline"]=None;namespace=_BootstrapNamespace(machinery,modules)
    with pytest.raises(RuntimeError,match="None entry is not an enumerated"):
        launcher._pmo1_bootstrap(namespace)


def test_bootstrap_rejects_in_place_baseline_module_spec_mutation():
    machinery=_realistic_startup_machinery();modules=_isolated_baseline_modules();name="synthetic_baseline_module";origin=launcher.STDLIB_ROOTS[0]+"/synthetic_baseline_module.py";module=_bootstrap_source_module(name,origin);modules[name]=module;namespace=_BootstrapNamespace(machinery,modules);guard=launcher._pmo1_bootstrap(namespace)
    module.__spec__.origin=("x"+origin)[1:]
    with pytest.raises(RuntimeError,match="module identity or state"):
        launcher._pmo1_bootstrap_checkpoint(guard)


@pytest.mark.parametrize("origin",["/tmp/preexisting.py","/site-packages/preexisting.py",launcher.STDLIB_ROOTS[0]+"-project/preexisting.py"])
def test_bootstrap_rejects_baseline_source_outside_authenticated_roots(origin):
    modules=_isolated_baseline_modules();modules["preexisting"]=_module("preexisting",importlib.machinery.SourceFileLoader("preexisting",origin),origin);namespace=_BootstrapNamespace(_realistic_startup_machinery(),modules)
    with pytest.raises(RuntimeError,match="outside canonical stdlib roots"):
        launcher._pmo1_bootstrap(namespace)


def test_bootstrap_rejects_opaque_baseline_entry():
    modules=_isolated_baseline_modules();modules["opaque_entry"]=object();namespace=_BootstrapNamespace(_realistic_startup_machinery(),modules)
    with pytest.raises(RuntimeError,match="opaque module entry is not an enumerated"):
        launcher._pmo1_bootstrap(namespace)


@pytest.mark.parametrize("fault",["wrong_module_name","wrong_spec_name","missing_spec","custom_loader"])
def test_bootstrap_rejects_baseline_name_spec_or_loader_fault(fault):
    modules=_isolated_baseline_modules();name="baseline_probe";origin=launcher.STDLIB_ROOTS[0]+"/baseline_probe.py";module=_bootstrap_source_module(name,origin)
    if fault=="wrong_module_name":module.__name__="alternate"
    elif fault=="wrong_spec_name":module.__spec__.name="alternate"
    elif fault=="missing_spec":module.__spec__=None
    else:
        class CustomLoader:pass
        module.__spec__.loader=CustomLoader()
    modules[name]=module;namespace=_BootstrapNamespace(_realistic_startup_machinery(),modules)
    with pytest.raises(RuntimeError,match="identity or spec|spec is absent|loader is not exact"):
        launcher._pmo1_bootstrap(namespace)


@pytest.mark.parametrize("category",["builtin","frozen","stdlib"])
def test_bootstrap_accepts_valid_authenticated_baseline_categories(category):
    modules=_isolated_baseline_modules()
    if category=="builtin":name="sys";expected=modules[name]
    elif category=="frozen":name="zipimport";expected=modules[name]
    else:
        name="baseline_stdlib";origin=launcher.STDLIB_ROOTS[0]+"/baseline_stdlib.py";expected=_bootstrap_source_module(name,origin);modules[name]=expected
    guard=launcher._pmo1_bootstrap(_BootstrapNamespace(_realistic_startup_machinery(),modules))
    assert guard["module_values"][name] is expected


def test_bootstrap_accepts_realistic_descriptor_bound_main_fixture():
    namespace=_BootstrapNamespace(_realistic_startup_machinery());guard=launcher._pmo1_bootstrap(namespace);state=guard["observed_module_states"]["__main__"]
    assert state["module"] is namespace.modules["__main__"]
    assert state["file"]=="/dev/fd/4"
    assert state["launcher_descriptor"]==(4,"/dev/fd/4",9,4004,stat.S_IFREG|0o500,1,"a"*64)
    launcher._pmo1_bootstrap_checkpoint(guard)


@pytest.mark.parametrize("fault",["name","spec","package","cached","file","loader_class","loader_name","loader_path"])
def test_bootstrap_rejects_forged_main_field_variants(fault):
    modules=_isolated_baseline_modules();main=modules["__main__"]
    if fault=="name":main.__name__="alternate"
    elif fault=="spec":main.__spec__=object()
    elif fault=="package":main.__package__="package"
    elif fault=="cached":main.__cached__="/tmp/cache.pyc"
    elif fault=="file":main.__file__="/dev/fd/5"
    elif fault=="loader_class":main.__loader__=object()
    elif fault=="loader_name":main.__loader__.name="alternate"
    else:main.__loader__.path="/dev/fd/5"
    with pytest.raises(RuntimeError,match="__main__"):
        launcher._pmo1_bootstrap(_BootstrapNamespace(_realistic_startup_machinery(),modules))


@pytest.mark.parametrize("fault",["fd","path","mode","nlink","hash"])
def test_bootstrap_rejects_forged_main_descriptor_relationship(fault):
    namespace=_BootstrapNamespace(_realistic_startup_machinery());values=[4,"/dev/fd/4",9,4004,stat.S_IFREG|0o500,1,"a"*64]
    if fault=="fd":values[0]=5
    elif fault=="path":values[1]="/dev/fd/5"
    elif fault=="mode":values[4]=stat.S_IFDIR|0o500
    elif fault=="nlink":values[5]=2
    else:values[6]="BAD"
    namespace._pmo1_launcher_descriptor_authenticator=lambda fd,path:tuple(values)
    with pytest.raises(RuntimeError,match="launcher descriptor"):
        launcher._pmo1_bootstrap(namespace)


def test_bootstrap_rejects_main_descriptor_identity_or_hash_change_after_freeze():
    namespace=_BootstrapNamespace(_realistic_startup_machinery());guard=launcher._pmo1_bootstrap(namespace)
    namespace._pmo1_launcher_descriptor_authenticator=lambda fd,path:(fd,path,9,4005,stat.S_IFREG|0o500,1,"b"*64)
    with pytest.raises(RuntimeError,match="launcher descriptor changed"):
        launcher._pmo1_bootstrap_checkpoint(guard)


def test_all_other_missing_spec_entries_remain_rejected_with_main_present():
    modules=_isolated_baseline_modules();other=types.ModuleType("other_missing_spec");other.__spec__=None;modules["other_missing_spec"]=other
    with pytest.raises(RuntimeError,match="module spec is absent"):
        launcher._pmo1_bootstrap(_BootstrapNamespace(_realistic_startup_machinery(),modules))


def test_bootstrap_rejects_equivalent_flags_object_substitution():
    machinery=_realistic_startup_machinery();namespace=_BootstrapNamespace(machinery);guard=launcher._pmo1_bootstrap(namespace);namespace.flags=_BootstrapFlags()
    with pytest.raises(RuntimeError,match="flags object identity"):
        launcher._pmo1_bootstrap_checkpoint(guard)


def test_bootstrap_rejects_in_place_flags_value_mutation():
    machinery=_realistic_startup_machinery();namespace=_BootstrapNamespace(machinery);guard=launcher._pmo1_bootstrap(namespace);namespace.flags.verbose=1
    with pytest.raises(RuntimeError,match="flags field value"):
        launcher._pmo1_bootstrap_checkpoint(guard)


def test_bootstrap_stable_startup_namespace_and_complete_module_baseline_pass():
    machinery=_realistic_startup_machinery();namespace=_BootstrapNamespace(machinery);guard=launcher._pmo1_bootstrap(namespace)
    launcher._pmo1_bootstrap_checkpoint(guard)
    assert guard["flag_state"][0] is namespace.flags
    assert set(guard["baseline_module_names"])==set(namespace.modules)
    assert all(guard["module_values"][name] is module for name,module in namespace.modules.items())


def test_minimal_bootstrap_establishment_itself_performs_no_import(monkeypatch):
    namespace=_BootstrapNamespace(_realistic_startup_machinery());calls=[]
    original_import=builtins.__import__
    def recording_import(*args,**kwargs):calls.append(args);return original_import(*args,**kwargs)
    monkeypatch.setattr(builtins,"__import__",recording_import)
    guard=launcher._pmo1_bootstrap(namespace)
    launcher._pmo1_bootstrap_checkpoint(guard)
    assert calls==[]


@pytest.mark.parametrize("field,value",[("isolated",True),("no_site",0),("ignore_environment",0),("dont_write_bytecode",0),("safe_path",1)])
def test_minimal_bootstrap_requires_exact_isolated_flag_types(field,value):
    namespace=_BootstrapNamespace(_realistic_startup_machinery());flags=_BootstrapFlags();setattr(flags,field,value);namespace.flags=flags
    with pytest.raises(RuntimeError,match="isolated flags"):
        launcher._pmo1_bootstrap(namespace)


def test_malicious_finder_that_would_execute_and_delete_is_rejected_before_import():
    machinery=_machinery();executed=[]
    class MaliciousFinder:
        pass
    malicious=MaliciousFinder();machinery.meta_path.insert(0,malicious)
    def importer(name):
        executed.append(name);machinery.meta_path.remove(malicious);return _direct_modules()[name]
    with pytest.raises(launcher.ManifestKernelError,match="custom or transient finder"):
        launcher.discover_records(origin_adapter=FakeOrigin(),modules={"sys":_module("sys",importlib.machinery.BuiltinImporter,"built-in")},importer=importer,import_machinery=machinery)
    assert executed==[]


@pytest.mark.parametrize("target",["hook","cache"])
def test_custom_path_hook_or_importer_cache_is_rejected_before_import(target):
    machinery=_machinery();executed=[]
    if target=="hook":machinery.path_hooks.append(lambda path: None)
    else:machinery.path_importer_cache[launcher.FIXED_PRELOAD_SYS_PATH[1]]=object()
    with pytest.raises(launcher.ManifestKernelError,match="path_hooks|importer[ _]cache"):
        launcher.discover_records(origin_adapter=FakeOrigin(),modules={"sys":_module("sys",importlib.machinery.BuiltinImporter,"built-in")},importer=lambda name:executed.append(name),import_machinery=machinery)
    assert executed==[]


def test_realistic_prepopulated_startup_cache_is_authenticated_and_stable():
    machinery=_realistic_startup_machinery();modules={"sys":_module("sys",importlib.machinery.BuiltinImporter,"built-in")};direct=_direct_modules();before=dict(machinery.path_importer_cache)
    records=launcher.discover_records(origin_adapter=FakeOrigin(),modules=modules,importer=lambda name:direct[name],import_machinery=machinery)
    assert set(launcher.DIRECT_ALLOWLIST)<=set(record.module_name for record in records)
    assert set(machinery.path_importer_cache)==set(before)
    assert all(machinery.path_importer_cache[path] is value for path,value in before.items())


@pytest.mark.parametrize("path,value",[
    ("/tmp/untrusted",None),
    ("/site-packages",object()),
    (launcher.FIXED_PRELOAD_SYS_PATH[0],object()),
    (launcher.STDLIB_ROOTS[0]+"-sibling/json",None),
    (launcher.STDLIB_ROOTS[0]+"/json/../re",None),
])
def test_unapproved_or_invalid_startup_cache_entry_fails_before_import(path,value):
    machinery=_realistic_startup_machinery();machinery.path_importer_cache[path]=value;executed=[]
    with pytest.raises(launcher.ManifestKernelError,match="unapproved path|custom or null finder"):
        launcher.discover_records(origin_adapter=FakeOrigin(),modules={"sys":_module("sys",importlib.machinery.BuiltinImporter,"built-in")},importer=lambda name:executed.append(name),import_machinery=machinery)
    assert executed==[]


def test_guard_establishment_performs_no_imports(monkeypatch):
    machinery=_realistic_startup_machinery();calls=[]
    def forbidden_import(*args,**kwargs):
        calls.append(args);raise AssertionError("guard establishment imported a module")
    monkeypatch.setattr(builtins,"__import__",forbidden_import)
    snapshot=launcher._establish_import_machinery(machinery)
    launcher._checkpoint_import_machinery(snapshot)
    assert calls==[]


@pytest.mark.parametrize("mutation",["remove","replace_none","replace_finder","replace_key","finder_state"])
def test_prepopulated_startup_cache_identity_or_state_mutation_fails(mutation):
    machinery=_realistic_startup_machinery();modules={"sys":_module("sys",importlib.machinery.BuiltinImporter,"built-in")};direct=_direct_modules();calls=0;zip_path=launcher.FIXED_PRELOAD_SYS_PATH[0];source=launcher.FIXED_PRELOAD_SYS_PATH[1]
    def importer(name):
        nonlocal calls
        calls+=1
        if calls==1:
            if mutation=="remove":del machinery.path_importer_cache[zip_path]
            elif mutation=="replace_none":machinery.path_importer_cache[zip_path]=_file_finder(source)
            elif mutation=="replace_finder":machinery.path_importer_cache[source]=_file_finder(source)
            elif mutation=="replace_key":
                value=machinery.path_importer_cache.pop(source);replacement=("x"+source)[1:];machinery.path_importer_cache[replacement]=value
            else:machinery.path_importer_cache[source]._path_cache.add("injected.py")
        return direct[name]
    with pytest.raises(launcher.ManifestKernelError,match="removed|finder identity|key identity|FileFinder"):
        launcher.discover_records(origin_adapter=FakeOrigin(),modules=modules,importer=importer,import_machinery=machinery)


def test_absent_approved_cache_entry_has_one_validated_first_transition_then_freezes():
    machinery=_machinery();machinery.path_importer_cache[launcher.FIXED_PRELOAD_SYS_PATH[0]]=None;modules={"sys":_module("sys",importlib.machinery.BuiltinImporter,"built-in")};direct=_direct_modules();source=launcher.FIXED_PRELOAD_SYS_PATH[1];finder=_file_finder(source);calls=0
    def importer(name):
        nonlocal calls
        calls+=1
        if calls==1:machinery.path_importer_cache[source]=finder
        return direct[name]
    records=launcher.discover_records(origin_adapter=FakeOrigin(),modules=modules,importer=importer,import_machinery=machinery)
    assert machinery.path_importer_cache[source] is finder
    assert set(launcher.DIRECT_ALLOWLIST)<=set(record.module_name for record in records)


def test_canonical_nested_stdlib_cache_entry_has_one_validated_transition():
    machinery=_realistic_startup_machinery();modules={"sys":_module("sys",importlib.machinery.BuiltinImporter,"built-in")};direct=_direct_modules();nested=launcher.STDLIB_ROOTS[0]+"/pathlib_support";finder=_file_finder(nested);calls=0
    def importer(name):
        nonlocal calls
        calls+=1
        if calls==1:machinery.path_importer_cache[nested]=finder
        return direct[name]
    launcher.discover_records(origin_adapter=FakeOrigin(),modules=modules,importer=importer,import_machinery=machinery)
    assert machinery.path_importer_cache[nested] is finder


def test_none_is_rejected_for_canonical_nonzip_stdlib_cache_path():
    machinery=_realistic_startup_machinery();machinery.path_importer_cache[launcher.STDLIB_ROOTS[0]+"/missing"]=None;executed=[]
    with pytest.raises(launcher.ManifestKernelError,match="only the fixed stdlib zip"):
        launcher.discover_records(origin_adapter=FakeOrigin(),modules={"sys":_module("sys",importlib.machinery.BuiltinImporter,"built-in")},importer=lambda name:executed.append(name),import_machinery=machinery)
    assert executed==[]


def test_non_filefinder_non_none_zip_entry_is_not_an_admitted_startup_value():
    machinery=_realistic_startup_machinery();executed=[]
    class ExactTypeStandIn:
        pass
    machinery.path_importer_cache[launcher.FIXED_PRELOAD_SYS_PATH[0]]=ExactTypeStandIn()
    with pytest.raises(launcher.ManifestKernelError,match="custom or null finder"):
        launcher.discover_records(origin_adapter=FakeOrigin(),modules={"sys":_module("sys",importlib.machinery.BuiltinImporter,"built-in")},importer=lambda name:executed.append(name),import_machinery=machinery)
    assert executed==[]


@pytest.mark.parametrize("mutation",["substitute","append"])
def test_sys_path_substitution_or_mutation_during_import_fails(mutation):
    machinery=_machinery();modules={"sys":_module("sys",importlib.machinery.BuiltinImporter,"built-in")};direct=_direct_modules();called=False
    def importer(name):
        nonlocal called
        if not called:
            called=True
            if mutation=="substitute":machinery.path=list(launcher.FIXED_PRELOAD_SYS_PATH)
            else:machinery.path.append("/tmp/untrusted")
        return direct[name]
    with pytest.raises(launcher.ManifestKernelError,match="container identity|fixed preload"):
        launcher.discover_records(origin_adapter=FakeOrigin(),modules=modules,importer=importer,import_machinery=machinery)


def test_exact_approved_import_machinery_passes_and_remains_stable():
    machinery=_machinery();modules={"sys":_module("sys",importlib.machinery.BuiltinImporter,"built-in")};direct=_direct_modules()
    records=launcher.discover_records(origin_adapter=FakeOrigin(),modules=modules,importer=lambda name:direct[name],import_machinery=machinery)
    assert set(launcher.DIRECT_ALLOWLIST)<=set(record.module_name for record in records)
    assert machinery.path==list(launcher.FIXED_PRELOAD_SYS_PATH)
    assert machinery.meta_path==[importlib.machinery.BuiltinImporter,importlib.machinery.FrozenImporter,importlib.machinery.PathFinder]
    assert machinery.path_hooks[0] is zipimport.zipimporter
    assert machinery.path_hooks[1] is launcher.STANDARD_FILE_FINDER_HOOK


def test_lookalike_file_finder_hook_with_alternate_code_is_rejected():
    machinery=_machinery();executed=[]
    original=machinery.path_hooks[1]
    def path_hook_for_FileFinder(path):
        executed.append(path)
    path_hook_for_FileFinder.__module__=original.__module__
    machinery.path_hooks[1]=path_hook_for_FileFinder
    with pytest.raises(launcher.ManifestKernelError,match="exact standard FileFinder hook"):
        launcher.discover_records(origin_adapter=FakeOrigin(),modules={"sys":_module("sys",importlib.machinery.BuiltinImporter,"built-in")},importer=lambda name:executed.append(name),import_machinery=machinery)
    assert executed==[]


@pytest.mark.parametrize("target",["meta","hook","cache"])
def test_importer_callback_machinery_mutation_is_detected(target):
    machinery=_machinery();modules={"sys":_module("sys",importlib.machinery.BuiltinImporter,"built-in")};direct=_direct_modules();called=False
    def importer(name):
        nonlocal called
        if not called:
            called=True
            if target=="meta":machinery.meta_path.append(object())
            elif target=="hook":machinery.path_hooks.append(lambda path: None)
            else:machinery.path_importer_cache["/tmp/transient"]=object()
        return direct[name]
    with pytest.raises(launcher.ManifestKernelError,match="finder set|path-hook set|unapproved path"):
        launcher.discover_records(origin_adapter=FakeOrigin(),modules=modules,importer=importer,import_machinery=machinery)


def test_exact_class_file_finder_with_custom_loader_table_is_rejected():
    machinery=_machinery();modules={"sys":_module("sys",importlib.machinery.BuiltinImporter,"built-in")};direct=_direct_modules();executed=[]
    class CustomSourceLoader(importlib.machinery.SourceFileLoader):
        pass
    finder=_file_finder();finder._loaders[-2]=(importlib.machinery.SOURCE_SUFFIXES[0],CustomSourceLoader)
    def importer(name):
        executed.append(name);machinery.path_importer_cache[launcher.FIXED_PRELOAD_SYS_PATH[1]]=finder;return direct[name]
    with pytest.raises(launcher.ManifestKernelError,match="exact approved suffix/class"):
        launcher.discover_records(origin_adapter=FakeOrigin(),modules=modules,importer=importer,import_machinery=machinery)
    assert executed==[launcher.DIRECT_ALLOWLIST[0]]


@pytest.mark.parametrize("mutation",["loader_class","loader_suffix","loader_order","loader_list_equal","loader_entry_equal"])
def test_file_finder_loader_table_in_place_mutation_during_import_fails(mutation):
    machinery=_machinery();modules={"sys":_module("sys",importlib.machinery.BuiltinImporter,"built-in")};direct=_direct_modules();finder=_file_finder();calls=0
    class CustomSourceLoader(importlib.machinery.SourceFileLoader):
        pass
    def importer(name):
        nonlocal calls
        calls+=1
        if calls==1:machinery.path_importer_cache[launcher.FIXED_PRELOAD_SYS_PATH[1]]=finder
        elif calls==2:
            if mutation=="loader_class":finder._loaders[-2]=(finder._loaders[-2][0],CustomSourceLoader)
            elif mutation=="loader_suffix":finder._loaders[-2]=( ".trusted-looking",finder._loaders[-2][1])
            elif mutation=="loader_order":finder._loaders[0],finder._loaders[1]=finder._loaders[1],finder._loaders[0]
            elif mutation=="loader_list_equal":finder._loaders=list(finder._loaders)
            else:finder._loaders[0]=tuple(list(finder._loaders[0]))
        return direct[name]
    with pytest.raises(launcher.ManifestKernelError,match="loader table"):
        launcher.discover_records(origin_adapter=FakeOrigin(),modules=modules,importer=importer,import_machinery=machinery)


@pytest.mark.parametrize("mutation",["path","path_equal","mtime","mtime_equal","path_cache","path_cache_equal","relaxed_cache","relaxed_cache_equal","cache_replace","cache_remove"])
def test_file_finder_security_state_and_cache_mutation_during_import_fails(mutation):
    machinery=_machinery();modules={"sys":_module("sys",importlib.machinery.BuiltinImporter,"built-in")};direct=_direct_modules();finder=_file_finder();finder._path_mtime=123.5;finder._path_cache={"json.py"};calls=0;cache_path=launcher.FIXED_PRELOAD_SYS_PATH[1]
    def importer(name):
        nonlocal calls
        calls+=1
        if calls==1:machinery.path_importer_cache[cache_path]=finder
        elif calls==2:
            if mutation=="path":finder.path=cache_path+"/alternate"
            elif mutation=="path_equal":finder.path=("x"+cache_path)[1:]
            elif mutation=="mtime":finder._path_mtime=-1
            elif mutation=="mtime_equal":finder._path_mtime=float(str(finder._path_mtime))
            elif mutation=="path_cache":finder._path_cache.add("injected.py")
            elif mutation=="path_cache_equal":finder._path_cache=set(finder._path_cache)
            elif mutation=="relaxed_cache":finder._relaxed_path_cache.add("injected.py")
            elif mutation=="relaxed_cache_equal":finder._relaxed_path_cache=set(finder._relaxed_path_cache)
            elif mutation=="cache_replace":machinery.path_importer_cache[cache_path]=_file_finder()
            else:del machinery.path_importer_cache[cache_path]
        return direct[name]
    with pytest.raises(launcher.ManifestKernelError,match="FileFinder|finder identity|cache entry was removed"):
        launcher.discover_records(origin_adapter=FakeOrigin(),modules=modules,importer=importer,import_machinery=machinery)


def test_valid_stable_file_finder_state_is_retained_through_final_checkpoint():
    machinery=_machinery();modules={"sys":_module("sys",importlib.machinery.BuiltinImporter,"built-in")};direct=_direct_modules();finder=_file_finder();finder._path_mtime=123.5;finder._path_cache={"json.py","typing.py"};cache_path=launcher.FIXED_PRELOAD_SYS_PATH[1]
    def importer(name):
        machinery.path_importer_cache.setdefault(cache_path,finder)
        return direct[name]
    records=launcher.discover_records(origin_adapter=FakeOrigin(),modules=modules,importer=importer,import_machinery=machinery)
    assert set(launcher.DIRECT_ALLOWLIST)<=set(record.module_name for record in records)
    assert machinery.path_importer_cache[cache_path] is finder


def test_file_finder_cache_invalidation_is_deterministically_rejected():
    machinery=_machinery();modules={"sys":_module("sys",importlib.machinery.BuiltinImporter,"built-in")};direct=_direct_modules();finder=_file_finder();finder._path_mtime=123.5;calls=0;cache_path=launcher.FIXED_PRELOAD_SYS_PATH[1]
    def importer(name):
        nonlocal calls
        calls+=1
        if calls==1:machinery.path_importer_cache[cache_path]=finder
        elif calls==2:finder.invalidate_caches()
        return direct[name]
    with pytest.raises(launcher.ManifestKernelError,match="cache invalidation"):
        launcher.discover_records(origin_adapter=FakeOrigin(),modules=modules,importer=importer,import_machinery=machinery)


def test_discovery_freezes_builtin_baseline_and_adds_sorted_transitive_closure():
    root=launcher.STDLIB_ROOTS[0];modules={"sys":_module("sys",importlib.machinery.BuiltinImporter,"built-in")}
    direct={name:_module(name,importlib.machinery.SourceFileLoader(name,root+f"/{name}.py"),root+f"/{name}.py") for name in launcher.DIRECT_ALLOWLIST}
    transitive=_module("json.decoder",importlib.machinery.SourceFileLoader("json.decoder",root+"/json/decoder.py"),root+"/json/decoder.py")
    def importer(name):
        modules["json.decoder"]=transitive
        return direct[name]
    records=launcher.discover_records(origin_adapter=FakeOrigin(),modules=modules,importer=importer)
    names=[record.module_name for record in records]
    assert names==sorted(names) and "sys" in names and "json.decoder" in names and set(launcher.DIRECT_ALLOWLIST)<=set(names)


def test_discovery_rejects_namespace_and_custom_loaders_under_stdlib_root():
    root=launcher.STDLIB_ROOTS[0]
    namespace=types.ModuleType("bad");namespace.__spec__=importlib.machinery.ModuleSpec("bad",None,origin=None,is_package=True)
    with pytest.raises(launcher.ManifestKernelError,match="namespace"):
        launcher._record_from_module("bad",namespace)
    class Custom:pass
    custom=_module("bad",Custom(),root+"/bad.py")
    with pytest.raises(launcher.ManifestKernelError,match="unrecognized|exactly admitted"):
        launcher._record_from_module("bad",custom)


def _closure_fixture(extra_name,extra_module):
    root=launcher.STDLIB_ROOTS[0];modules={"sys":_module("sys",importlib.machinery.BuiltinImporter,"built-in")}
    direct={name:_module(name,importlib.machinery.SourceFileLoader(name,root+f"/{name}.py"),root+f"/{name}.py") for name in launcher.DIRECT_ALLOWLIST}
    def importer(name):
        modules[extra_name]=extra_module
        return direct[name]
    return modules,importer


def test_discovery_aborts_on_null_spec_transitive_member():
    bad=types.ModuleType("bad");bad.__spec__=None
    modules,importer=_closure_fixture("bad",bad)
    with pytest.raises(launcher.ManifestKernelError,match="spec"):
        launcher.discover_records(origin_adapter=FakeOrigin(),modules=modules,importer=importer)


def test_discovery_aborts_on_missing_origin_transitive_member():
    bad=types.ModuleType("bad");bad.__spec__=importlib.machinery.ModuleSpec("bad",None,origin=None)
    modules,importer=_closure_fixture("bad",bad)
    with pytest.raises(launcher.ManifestKernelError,match="spec"):
        launcher.discover_records(origin_adapter=FakeOrigin(),modules=modules,importer=importer)


@pytest.mark.parametrize("origin",[launcher.STDLIB_ROOTS[0]+"/bad.py","/tmp/outside_custom.py"])
def test_discovery_aborts_on_custom_loader_inside_or_outside_roots(origin):
    class Custom:pass
    modules,importer=_closure_fixture("bad",_module("bad",Custom(),origin))
    with pytest.raises(launcher.ManifestKernelError,match="unrecognized|exactly admitted"):
        launcher.discover_records(origin_adapter=FakeOrigin(),modules=modules,importer=importer)


@pytest.mark.parametrize("origin",["/tmp/project.py","/site-packages/bad.py",launcher.STDLIB_ROOTS[0]+"-sibling/bad.py"])
def test_discovery_aborts_on_forbidden_transitive_origin(origin):
    modules,importer=_closure_fixture("bad",_module("bad",importlib.machinery.SourceFileLoader("bad",origin),origin))
    with pytest.raises(launcher.ManifestKernelError,match="outside canonical"):
        launcher.discover_records(origin_adapter=FakeOrigin(),modules=modules,importer=importer)


@pytest.mark.parametrize("adapter",[FakeOrigin(symlink=True),FakeOrigin(nlink=2),FakeOrigin(replaced=True)])
def test_discovery_propagates_transitive_provenance_failures(adapter):
    root=launcher.STDLIB_ROOTS[0];bad=_module("bad",importlib.machinery.SourceFileLoader("bad",root+"/bad.py"),root+"/bad.py")
    modules,importer=_closure_fixture("bad",bad)
    with pytest.raises(launcher.ManifestKernelError):
        launcher.discover_records(origin_adapter=adapter,modules=modules,importer=importer)


def test_discovery_rejects_missing_parent_package_for_dotted_transitive():
    root=launcher.STDLIB_ROOTS[0];bad=_module("bad.child",importlib.machinery.SourceFileLoader("bad.child",root+"/bad/child.py"),root+"/bad/child.py")
    modules,importer=_closure_fixture("bad.child",bad)
    with pytest.raises(launcher.ManifestKernelError,match="parent package"):
        launcher.discover_records(origin_adapter=FakeOrigin(),modules=modules,importer=importer)


def test_preexisting_nonbaseline_module_is_not_mislabeled_transitive():
    root=launcher.STDLIB_ROOTS[0];ambient=types.ModuleType("ambient");ambient.__spec__=None
    modules={"sys":_module("sys",importlib.machinery.BuiltinImporter,"built-in"),"ambient":ambient}
    direct={name:_module(name,importlib.machinery.SourceFileLoader(name,root+f"/{name}.py"),root+f"/{name}.py") for name in launcher.DIRECT_ALLOWLIST}
    records=launcher.discover_records(origin_adapter=FakeOrigin(),modules=modules,importer=lambda name:direct[name])
    assert "ambient" not in {record.module_name for record in records}


def test_preloaded_transitive_stdlib_is_included_with_baseline_and_direct_modules():
    root=launcher.STDLIB_ROOTS[0];transitive=_module("encodings.aliases",importlib.machinery.SourceFileLoader("encodings.aliases",root+"/encodings/aliases.py"),root+"/encodings/aliases.py");parent=_module("encodings",importlib.machinery.SourceFileLoader("encodings",root+"/encodings/__init__.py"),root+"/encodings/__init__.py",package=True)
    modules={"sys":_module("sys",importlib.machinery.BuiltinImporter,"built-in"),"encodings":parent,"encodings.aliases":transitive}
    direct={name:_module(name,importlib.machinery.SourceFileLoader(name,root+f"/{name}.py"),root+f"/{name}.py") for name in launcher.DIRECT_ALLOWLIST}
    records=launcher.discover_records(origin_adapter=FakeOrigin(),modules=modules,importer=lambda name:direct[name])
    assert {"sys","encodings","encodings.aliases",*launcher.DIRECT_ALLOWLIST}<={record.module_name for record in records}


@pytest.mark.parametrize("operation",["replace","remove"])
def test_preload_rejects_baseline_module_replacement_or_removal(operation):
    root=launcher.STDLIB_ROOTS[0];original=_module("sys",importlib.machinery.BuiltinImporter,"built-in");modules={"sys":original};direct={name:_module(name,importlib.machinery.SourceFileLoader(name,root+f"/{name}.py"),root+f"/{name}.py") for name in launcher.DIRECT_ALLOWLIST};called=False
    def importer(name):
        nonlocal called
        if not called:
            called=True
            if operation=="replace":modules["sys"]=_module("sys",importlib.machinery.BuiltinImporter,"built-in")
            else:modules.pop("sys")
        return direct[name]
    with pytest.raises(launcher.ManifestKernelError,match="preloaded module|observed module"):
        launcher.discover_records(origin_adapter=FakeOrigin(),modules=modules,importer=importer)


@pytest.mark.parametrize("operation",["replace","remove"])
def test_preload_rejects_direct_module_replacement_or_removal(operation):
    root=launcher.STDLIB_ROOTS[0];direct={name:_module(name,importlib.machinery.SourceFileLoader(name,root+f"/{name}.py"),root+f"/{name}.py") for name in launcher.DIRECT_ALLOWLIST};modules={"sys":_module("sys",importlib.machinery.BuiltinImporter,"built-in"),**direct};target=launcher.DIRECT_ALLOWLIST[0]
    def importer(name):
        if name==target:
            original=direct[name]
            if operation=="replace":modules[name]=_module(name,importlib.machinery.SourceFileLoader(name,root+f"/{name}.py"),root+f"/{name}.py")
            else:modules.pop(name)
            return modules.get(name,original)
        return direct[name]
    with pytest.raises(launcher.ManifestKernelError,match="direct module|preloaded module|observed module"):
        launcher.discover_records(origin_adapter=FakeOrigin(),modules=modules,importer=importer)


def test_preload_preserves_same_objects_and_provenance():
    root=launcher.STDLIB_ROOTS[0];direct={name:_module(name,importlib.machinery.SourceFileLoader(name,root+f"/{name}.py"),root+f"/{name}.py") for name in launcher.DIRECT_ALLOWLIST};modules={"sys":_module("sys",importlib.machinery.BuiltinImporter,"built-in"),**direct};before=dict(modules)
    records=launcher.discover_records(origin_adapter=FakeOrigin(),modules=modules,importer=lambda name:direct[name])
    assert all(modules[name] is module for name,module in before.items())
    assert {record.module_name for record in records}==set(modules)


def test_preload_rejects_same_object_provenance_mutation():
    root=launcher.STDLIB_ROOTS[0];victim=_module("encodings",importlib.machinery.SourceFileLoader("encodings",root+"/encodings.py"),root+"/encodings.py");modules={"sys":_module("sys",importlib.machinery.BuiltinImporter,"built-in"),"encodings":victim};direct={name:_module(name,importlib.machinery.SourceFileLoader(name,root+f"/{name}.py"),root+f"/{name}.py") for name in launcher.DIRECT_ALLOWLIST};called=False
    def importer(name):
        nonlocal called
        if not called:
            called=True;victim.__spec__.origin=root+"/changed.py";victim.__file__=root+"/changed.py"
        return direct[name]
    with pytest.raises(launcher.ManifestKernelError,match="provenance changed|loader path"):
        launcher.discover_records(origin_adapter=FakeOrigin(),modules=modules,importer=importer)


def test_preloaded_and_new_closure_is_deterministic_across_map_and_load_order():
    root=launcher.STDLIB_ROOTS[0]
    def run(reverse):
        base=[("sys",_module("sys",importlib.machinery.BuiltinImporter,"built-in")),("encodings",_module("encodings",importlib.machinery.SourceFileLoader("encodings",root+"/encodings/__init__.py"),root+"/encodings/__init__.py",package=True))]
        modules=dict(reversed(base) if reverse else base);direct={name:_module(name,importlib.machinery.SourceFileLoader(name,root+f"/{name}.py"),root+f"/{name}.py") for name in launcher.DIRECT_ALLOWLIST};extras=[("encodings.aliases",_module("encodings.aliases",importlib.machinery.SourceFileLoader("encodings.aliases",root+"/encodings/aliases.py"),root+"/encodings/aliases.py")),("json.decoder",_module("json.decoder",importlib.machinery.SourceFileLoader("json.decoder",root+"/json/decoder.py"),root+"/json/decoder.py"))]
        def importer(name):
            for key,value in (reversed(extras) if reverse else extras):modules[key]=value
            return direct[name]
        return launcher.discover_records(origin_adapter=FakeOrigin(),modules=modules,importer=importer)
    assert run(False)==run(True)


@pytest.mark.parametrize("operation",["replace","remove"])
def test_new_direct_module_is_frozen_against_later_allowlist_import(operation):
    root=launcher.STDLIB_ROOTS[0];modules={"sys":_module("sys",importlib.machinery.BuiltinImporter,"built-in")};direct={name:_module(name,importlib.machinery.SourceFileLoader(name,root+f"/{name}.py"),root+f"/{name}.py") for name in launcher.DIRECT_ALLOWLIST};first=launcher.DIRECT_ALLOWLIST[0];second=launcher.DIRECT_ALLOWLIST[1]
    def importer(name):
        if name==second:
            if operation=="replace":modules[first]=_module(first,importlib.machinery.SourceFileLoader(first,root+f"/{first}.py"),root+f"/{first}.py")
            else:modules.pop(first)
        return direct[name]
    with pytest.raises(launcher.ManifestKernelError,match="observed module"):
        launcher.discover_records(origin_adapter=FakeOrigin(),modules=modules,importer=importer)


class StatefulIdentityOrigin(FakeOrigin):
    def __init__(self,*,swap):super().__init__();self.swap=swap;self.calls={}
    def authenticate_path(self,path,*,directory):
        count=self.calls.get((path,directory),0);self.calls[(path,directory)]=count+1
        inode=1000+(count if self.swap else 0);mode=(stat.S_IFDIR if directory else stat.S_IFREG)|0o644;identity=(1,inode,mode,1)
        return launcher.PathEvidence(path,path,1,inode,mode,1,identity,identity,False)


def test_same_path_inode_swap_across_preload_is_rejected():
    root=launcher.STDLIB_ROOTS[0];victim=_module("encodings",importlib.machinery.SourceFileLoader("encodings",root+"/encodings.py"),root+"/encodings.py");modules={"sys":_module("sys",importlib.machinery.BuiltinImporter,"built-in"),"encodings":victim};direct={name:_module(name,importlib.machinery.SourceFileLoader(name,root+f"/{name}.py"),root+f"/{name}.py") for name in launcher.DIRECT_ALLOWLIST}
    with pytest.raises(launcher.ManifestKernelError,match="provenance changed|authenticated identity"):
        launcher.discover_records(origin_adapter=StatefulIdentityOrigin(swap=True),modules=modules,importer=lambda name:direct[name])


def test_stable_path_identity_survives_preload_and_discovery():
    root=launcher.STDLIB_ROOTS[0];victim=_module("encodings",importlib.machinery.SourceFileLoader("encodings",root+"/encodings.py"),root+"/encodings.py");modules={"sys":_module("sys",importlib.machinery.BuiltinImporter,"built-in"),"encodings":victim};direct={name:_module(name,importlib.machinery.SourceFileLoader(name,root+f"/{name}.py"),root+f"/{name}.py") for name in launcher.DIRECT_ALLOWLIST}
    records=launcher.discover_records(origin_adapter=StatefulIdentityOrigin(swap=False),modules=modules,importer=lambda name:direct[name])
    assert "encodings" in {record.module_name for record in records}


@pytest.mark.parametrize("mutation",["equivalent_spec","equivalent_loader","null_spec","null_loader","equal_package_container"])
def test_preloaded_spec_loader_and_package_container_identity_replacement_fails(mutation):
    root=launcher.STDLIB_ROOTS[0];origin=root+"/encodings/__init__.py";victim=_module("encodings",importlib.machinery.SourceFileLoader("encodings",origin),origin,package=True);modules={"sys":_module("sys",importlib.machinery.BuiltinImporter,"built-in"),"encodings":victim};direct={name:_module(name,importlib.machinery.SourceFileLoader(name,root+f"/{name}.py"),root+f"/{name}.py") for name in launcher.DIRECT_ALLOWLIST};called=False
    def importer(name):
        nonlocal called
        if not called:
            called=True;spec=victim.__spec__
            if mutation=="equivalent_spec":
                replacement=importlib.machinery.ModuleSpec(spec.name,spec.loader,origin=spec.origin,is_package=True);replacement.submodule_search_locations=list(spec.submodule_search_locations);victim.__spec__=replacement
            elif mutation=="equivalent_loader":spec.loader=importlib.machinery.SourceFileLoader("encodings",origin)
            elif mutation=="null_spec":victim.__spec__=None
            elif mutation=="null_loader":spec.loader=None
            else:spec.submodule_search_locations=list(spec.submodule_search_locations)
        return direct[name]
    with pytest.raises(launcher.ManifestKernelError,match="spec object|loader object|identity is absent|package-location"):
        launcher.discover_records(origin_adapter=FakeOrigin(),modules=modules,importer=importer)


@pytest.mark.parametrize("mutation",["equivalent_spec","equivalent_loader","null_spec","null_loader"])
def test_new_direct_identity_is_frozen_against_later_import_mutation(mutation):
    root=launcher.STDLIB_ROOTS[0];modules={"sys":_module("sys",importlib.machinery.BuiltinImporter,"built-in")};direct={name:_module(name,importlib.machinery.SourceFileLoader(name,root+f"/{name}.py"),root+f"/{name}.py") for name in launcher.DIRECT_ALLOWLIST};first,second=launcher.DIRECT_ALLOWLIST[:2]
    def importer(name):
        if name==second:
            victim=modules[first];spec=victim.__spec__
            if mutation=="equivalent_spec":victim.__spec__=importlib.machinery.ModuleSpec(spec.name,spec.loader,origin=spec.origin)
            elif mutation=="equivalent_loader":spec.loader=importlib.machinery.SourceFileLoader(first,spec.origin)
            elif mutation=="null_spec":victim.__spec__=None
            else:spec.loader=None
        return direct[name]
    with pytest.raises(launcher.ManifestKernelError,match="spec object|loader object|identity is absent"):
        launcher.discover_records(origin_adapter=FakeOrigin(),modules=modules,importer=importer)


def test_stable_module_spec_loader_and_package_container_identities_pass():
    root=launcher.STDLIB_ROOTS[0];origin=root+"/encodings/__init__.py";victim=_module("encodings",importlib.machinery.SourceFileLoader("encodings",origin),origin,package=True);module_id=id(victim);spec_id=id(victim.__spec__);loader_id=id(victim.__spec__.loader);locations_id=id(victim.__spec__.submodule_search_locations);modules={"sys":_module("sys",importlib.machinery.BuiltinImporter,"built-in"),"encodings":victim};direct={name:_module(name,importlib.machinery.SourceFileLoader(name,root+f"/{name}.py"),root+f"/{name}.py") for name in launcher.DIRECT_ALLOWLIST}
    records=launcher.discover_records(origin_adapter=FakeOrigin(),modules=modules,importer=lambda name:direct[name])
    assert "encodings" in {record.module_name for record in records}
    assert (id(victim),id(victim.__spec__),id(victim.__spec__.loader),id(victim.__spec__.submodule_search_locations))==(module_id,spec_id,loader_id,locations_id)


def _exact_loader_case(category):
    source_root,dyn_root=launcher.STDLIB_ROOTS
    if category=="source":cls=importlib.machinery.SourceFileLoader;path=source_root+"/probe.py"
    elif category=="bytecode":cls=importlib.machinery.SourcelessFileLoader;path=source_root+"/probe.pyc"
    else:cls=importlib.machinery.ExtensionFileLoader;path=dyn_root+"/probe.so"
    return cls,path


@pytest.mark.parametrize("category",["source","bytecode","extension"])
def test_custom_file_loader_subclasses_are_rejected(category):
    cls,path=_exact_loader_case(category)
    class CustomLoader(cls):pass
    module=_module("probe",CustomLoader("probe",path),path)
    with pytest.raises(launcher.ManifestKernelError,match="exactly admitted"):
        launcher._record_from_module("probe",module)


@pytest.mark.parametrize("category",["source","bytecode","extension"])
@pytest.mark.parametrize("field",["name","path"])
def test_in_place_file_loader_name_or_path_mutation_is_rejected(category,field):
    cls,path=_exact_loader_case(category);victim=_module("probe",cls("probe",path),path);modules={"sys":_module("sys",importlib.machinery.BuiltinImporter,"built-in"),"probe":victim};root=launcher.STDLIB_ROOTS[0];direct={name:_module(name,importlib.machinery.SourceFileLoader(name,root+f"/{name}.py"),root+f"/{name}.py") for name in launcher.DIRECT_ALLOWLIST};called=False
    def importer(name):
        nonlocal called
        if not called:called=True;setattr(victim.__spec__.loader,field,"alternate" if field=="name" else "/tmp/substituted")
        return direct[name]
    with pytest.raises(launcher.ManifestKernelError,match="loader name|loader path|security state"):
        launcher.discover_records(origin_adapter=FakeOrigin(),modules=modules,importer=importer)


@pytest.mark.parametrize("category",["source","bytecode","extension"])
def test_equivalent_file_loader_state_replacement_is_rejected(category):
    cls,path=_exact_loader_case(category);victim=_module("probe",cls("probe",path),path);modules={"sys":_module("sys",importlib.machinery.BuiltinImporter,"built-in"),"probe":victim};root=launcher.STDLIB_ROOTS[0];direct={name:_module(name,importlib.machinery.SourceFileLoader(name,root+f"/{name}.py"),root+f"/{name}.py") for name in launcher.DIRECT_ALLOWLIST};called=False
    def importer(name):
        nonlocal called
        if not called:called=True;victim.__spec__.loader=cls("probe",path)
        return direct[name]
    with pytest.raises(launcher.ManifestKernelError,match="loader object"):
        launcher.discover_records(origin_adapter=FakeOrigin(),modules=modules,importer=importer)


@pytest.mark.parametrize("category",["source","bytecode","extension"])
@pytest.mark.parametrize("mutation",["missing_path","alternate_field"])
def test_missing_or_alternate_loader_fields_are_rejected(category,mutation):
    cls,path=_exact_loader_case(category);loader=cls("probe",path)
    if mutation=="missing_path":del loader.path
    else:loader.alternate="x"
    module=_module("probe",loader,path)
    with pytest.raises(launcher.ManifestKernelError,match="missing or alternate"):
        launcher._record_from_module("probe",module)


@pytest.mark.parametrize("category",["source","bytecode","extension"])
def test_stable_exact_file_loaders_are_admitted(category):
    cls,path=_exact_loader_case(category);module=_module("probe",cls("probe",path),path);identity=launcher._live_module_identity(module,"probe")
    record=launcher._record_from_module("probe",module)
    launcher._validate_record(record,FakeOrigin(),{})
    assert launcher._live_module_identity(module,"probe")==identity


def test_builtin_and_frozen_require_exact_singleton_class_semantics():
    builtin=_module("probe",object(),"built-in");frozen=_module("probe",object(),"frozen")
    with pytest.raises(launcher.ManifestKernelError,match="exact singleton"):launcher._record_from_module("probe",builtin)
    with pytest.raises(launcher.ManifestKernelError,match="exact singleton"):launcher._record_from_module("probe",frozen)


@pytest.mark.parametrize("bad", ["bad-name", "also-bad!", ".leading", "trailing."])
def test_exact_module_grammar_rejects_all_alternate_names(bad):
    with pytest.raises(launcher.ManifestKernelError,match="module name"):
        launcher.construct_manifest([launcher.ModuleRecord(bad,"builtin")],acquisition_acceptance_sha256="a"*64,run_id="b"*64)


def test_discovery_preserves_loader_symlink_spelling_before_authentication():
    root=launcher.STDLIB_ROOTS[0]
    raw=root+"/alias/../json.py"
    module=_module("json",importlib.machinery.SourceFileLoader("json",raw),raw)
    record=launcher._record_from_module("json",module)
    assert record.normalized_origin==raw
    with pytest.raises(launcher.ManifestKernelError,match="noncanonical"):
        launcher.construct_manifest([record],acquisition_acceptance_sha256="a"*64,run_id="b"*64,origin_adapter=FakeOrigin())


@pytest.mark.parametrize("cached,adapter",[
    ("/tmp/untrusted.pyc",FakeOrigin()),
    (launcher.STDLIB_ROOTS[0]+"/json.pyc",FakeOrigin(symlink=True)),
    (launcher.STDLIB_ROOTS[0]+"/json.pyc",FakeOrigin(nlink=2)),
    (launcher.STDLIB_ROOTS[0]+"/json.pyc",FakeOrigin(replaced=True)),
    (launcher.STDLIB_ROOTS[0]+"//json.pyc",FakeOrigin()),
])
def test_source_loader_cached_provenance_is_retained_and_authenticated(cached,adapter):
    root=launcher.STDLIB_ROOTS[0];origin=root+"/json.py"
    module=_module("json",importlib.machinery.SourceFileLoader("json",origin),origin);module.__cached__=cached
    record=launcher._record_from_module("json",module)
    assert record.cached_file==cached
    with pytest.raises(launcher.ManifestKernelError):
        launcher.construct_manifest([record],acquisition_acceptance_sha256="a"*64,run_id="b"*64,origin_adapter=adapter)


def test_source_loader_valid_distinct_cache_is_admitted():
    root=launcher.STDLIB_ROOTS[0];origin=root+"/json.py";cached=root+"/__pycache__/json.pyc"
    record=launcher.ModuleRecord("json","stdlib","source",origin,False,(),origin,cached)
    launcher.construct_manifest([record],acquisition_acceptance_sha256="a"*64,run_id="b"*64,origin_adapter=FakeOrigin())


@pytest.mark.parametrize("record",[
    launcher.ModuleRecord("sys","builtin",cached_file="/tmp/sys.pyc"),
    launcher.ModuleRecord("json","stdlib","source",launcher.STDLIB_ROOTS[0]+"/json.py",False,(),launcher.STDLIB_ROOTS[0]+"/json.py",None,launcher.STDLIB_ROOTS[0]+"/json.so"),
    launcher.ModuleRecord("json","stdlib","bytecode",launcher.STDLIB_ROOTS[0]+"/json.pyc",False,(),launcher.STDLIB_ROOTS[0]+"/json.py",launcher.STDLIB_ROOTS[0]+"/json.pyc"),
    launcher.ModuleRecord("_json","stdlib","extension",launcher.STDLIB_ROOTS[1]+"/_json.so",False,(),None,launcher.STDLIB_ROOTS[1]+"/_json.pyc",launcher.STDLIB_ROOTS[1]+"/_json.so"),
])
def test_loader_categories_reject_inconsistent_provenance_fields(record):
    with pytest.raises(launcher.ManifestKernelError):
        launcher.construct_manifest([record],acquisition_acceptance_sha256="a"*64,run_id="b"*64,origin_adapter=FakeOrigin())


@pytest.mark.parametrize("category,field,bad",[
    ("builtin","__file__","/tmp/builtin.py"),
    ("builtin","__cached__","/tmp/builtin.pyc"),
    ("frozen","__file__","/tmp/frozen.py"),
    ("frozen","__cached__","/tmp/frozen.pyc"),
    ("source","__file__","/tmp/source.py"),
    ("bytecode","__file__","/tmp/bytecode.pyc"),
    ("bytecode","__cached__","/tmp/bytecode-cache.pyc"),
    ("extension","__file__","/tmp/extension.so"),
    ("extension","__cached__",launcher.STDLIB_ROOTS[1]+"/extension.pyc"),
])
def test_live_loader_fields_are_preserved_then_substitutions_rejected(category,field,bad):
    source_root,dyn_root=launcher.STDLIB_ROOTS
    if category=="builtin":module=_module("probe",importlib.machinery.BuiltinImporter,"built-in")
    elif category=="frozen":module=_module("probe",importlib.machinery.FrozenImporter,"frozen")
    elif category=="source":module=_module("probe",importlib.machinery.SourceFileLoader("probe",source_root+"/probe.py"),source_root+"/probe.py")
    elif category=="bytecode":module=_module("probe",importlib.machinery.SourcelessFileLoader("probe",source_root+"/probe.pyc"),source_root+"/probe.pyc")
    else:module=_module("probe",importlib.machinery.ExtensionFileLoader("probe",dyn_root+"/probe.so"),dyn_root+"/probe.so")
    setattr(module,field,bad)
    record=launcher._record_from_module("probe",module)
    assert getattr(record,"module_file" if field=="__file__" else "cached_file")==bad
    with pytest.raises(launcher.ManifestKernelError):
        launcher.construct_manifest([record],acquisition_acceptance_sha256="a"*64,run_id="b"*64,origin_adapter=FakeOrigin())


@pytest.mark.parametrize("category",["builtin","frozen","source","bytecode","extension"])
def test_live_package_location_substitutions_are_preserved_and_rejected(category):
    source_root,dyn_root=launcher.STDLIB_ROOTS
    if category=="builtin":module=_module("probe",importlib.machinery.BuiltinImporter,"built-in")
    elif category=="frozen":module=_module("probe",importlib.machinery.FrozenImporter,"frozen")
    elif category=="source":module=_module("probe",importlib.machinery.SourceFileLoader("probe",source_root+"/probe.py"),source_root+"/probe.py")
    elif category=="bytecode":module=_module("probe",importlib.machinery.SourcelessFileLoader("probe",source_root+"/probe.pyc"),source_root+"/probe.pyc")
    else:module=_module("probe",importlib.machinery.ExtensionFileLoader("probe",dyn_root+"/probe.so"),dyn_root+"/probe.so")
    module.__spec__.submodule_search_locations=["/tmp/substituted-package"]
    record=launcher._record_from_module("probe",module)
    assert record.package_search_locations==("/tmp/substituted-package",)
    with pytest.raises(launcher.ManifestKernelError):
        launcher.construct_manifest([record],acquisition_acceptance_sha256="a"*64,run_id="b"*64,origin_adapter=FakeOrigin())


def test_valid_frozen_live_fields_are_all_authenticated():
    root=launcher.STDLIB_ROOTS[0];module=_module("probe",importlib.machinery.FrozenImporter,"frozen")
    module.__file__=root+"/probe.py";module.__cached__=root+"/__pycache__/probe.pyc";module.__spec__.submodule_search_locations=[root+"/probe"]
    record=launcher._record_from_module("probe",module)
    raw=launcher.construct_manifest([record],acquisition_acceptance_sha256="a"*64,run_id="b"*64,origin_adapter=FakeOrigin())
    assert json.loads(raw)["baseline_entries"]==[{"module_name":"probe","origin_category":"frozen"}]


@pytest.mark.parametrize("category,field",[("builtin","__file__"),("builtin","__cached__"),("frozen","__file__"),("frozen","__cached__")])
def test_baseline_live_null_attributes_cannot_be_normalized_away(category,field):
    loader=importlib.machinery.BuiltinImporter if category=="builtin" else importlib.machinery.FrozenImporter
    module=_module("probe",loader,"built-in" if category=="builtin" else "frozen");setattr(module,field,None)
    record=launcher._record_from_module("probe",module)
    with pytest.raises(launcher.ManifestKernelError):
        launcher.construct_manifest([record],acquisition_acceptance_sha256="a"*64,run_id="b"*64,origin_adapter=FakeOrigin())


def _v9_ref(path, mode, digest="a" * 64):
    return {"mode": mode, "path": path, "sha256": digest}


def _v9_handoff(*, launcher_sha="1" * 64):
    hashes = {path: str(index + 1) * 64 for index, path in enumerate(launcher.V9_IMPLEMENTATION_PATHS)}
    hashes[launcher.V9_IMPLEMENTATION_PATHS[0]] = launcher_sha
    document = {
        "acquisition": {
            "owner_acceptance": _v9_ref("services/api/.fund-account-truth/pilot_project_owner_personal_fund/pmo1-phase-b-binding-publication-v28-manifest-acquisition-v9-owner-acceptance.json", "0600"),
            "request": _v9_ref("docs/fund/PMO1-phase-B-binding-publication-v28-manifest-acquisition-v9-owner-decision-request.json", "0644"),
            "request_review": _v9_ref("docs/fund/PMO1-phase-B-binding-publication-v28-manifest-acquisition-v9-owner-decision-request-independent-review.json", "0644"),
        },
        "artifact": "PMO1_PHASE_B_BINDING_PUBLICATION_V28_CHILD_ACTIVATION_HANDOFF_V9",
        "authority": {key: False for key in ("allocation", "deployment", "handoff_creation", "manifest_acquisition_one_attempt", "marker_creation", "network", "orders", "phase_c", "private_data_access", "runtime_execution", "trades")},
        "creation_authority": _v9_ref("services/api/.fund-account-truth/pilot_project_owner_personal_fund/pmo1-phase-b-binding-publication-v28-child-activation-handoff-creation-v9-owner-acceptance.json", "0600"),
        "execution_activation": _v9_ref("services/api/.fund-account-truth/pilot_project_owner_personal_fund/pmo1-phase-b-binding-publication-v28-execution-activation-v9.json", "0600"),
        "implementation": {
            "clean_review": _v9_ref("docs/fund/PMO1-phase-B-binding-publication-v28-child-activation-handoff-v9-implementation-independent-review.json", "0644"),
            "current_predecessor_hashes": dict(launcher.V9_PREDECESSOR_HASHES),
            "v9_hashes": hashes,
        },
        "lineage": dict(launcher.V9_LINEAGE),
        "run_id": "f" * 64,
        "schema_version": 1,
        "self_sha256": "0" * 64,
        "status": "HANDOFF_EVIDENCE_CONSTRUCTED_UNDER_SEPARATE_AUTHORITY_NO_RUN_AUTHORITY",
    }
    document["self_sha256"] = hashlib.sha256(launcher.canonical_bytes(document)).hexdigest()
    return launcher.canonical_bytes(document), document


def test_v9_exact_handoff_is_descriptor_only_and_accepts_stable_evidence():
    launcher_bytes = b"reviewed launcher bytes"
    raw, _ = _v9_handoff(launcher_sha=hashlib.sha256(launcher_bytes).hexdigest())
    identity = (7, 9, stat.S_IFREG | 0o600, 1, len(raw))
    parsed = launcher.authenticate_v9_handoff_bytes(raw, launcher_bytes=launcher_bytes, pre_identity=identity, post_identity=identity)
    assert parsed["lineage"] == launcher.V9_LINEAGE


V9_SEVENTEEN_GENERATION_LINEAGE_FIELDS = tuple(key for key in launcher.V9_LINEAGE if key.startswith("v28_"))


@pytest.mark.parametrize("field", V9_SEVENTEEN_GENERATION_LINEAGE_FIELDS)
def test_v9_all_seventeen_lineage_fields_reject_independently(field):
    launcher_bytes = b"reviewed launcher bytes"
    raw, document = _v9_handoff(launcher_sha=hashlib.sha256(launcher_bytes).hexdigest())
    assert len(V9_SEVENTEEN_GENERATION_LINEAGE_FIELDS) == 17
    changed = json.loads(raw)
    value = changed["lineage"][field]
    changed["lineage"][field] = ("0" if value[0] != "0" else "1") + value[1:]
    changed["self_sha256"] = "0" * 64
    changed["self_sha256"] = hashlib.sha256(launcher.canonical_bytes(changed)).hexdigest()
    with pytest.raises(launcher.ManifestKernelError, match="lineage"):
        launcher.validate_v9_child_handoff(launcher.canonical_bytes(changed), launcher_sha256=hashlib.sha256(launcher_bytes).hexdigest())


@pytest.mark.parametrize("mutator", [
    lambda raw: raw[:-1],
    lambda raw: raw + b"\n",
    lambda raw: b" " + raw,
    lambda raw: b"\xef\xbb\xbf" + raw,
    lambda raw: raw.replace(b'"artifact":', b'"artifact":"duplicate","artifact":', 1),
    lambda raw: raw.replace(b'":false', b'":0', 1),
])
def test_v9_canonical_handoff_rejects_framing_duplicates_and_bool_as_int(mutator):
    raw, _ = _v9_handoff()
    with pytest.raises(launcher.ManifestKernelError):
        launcher.validate_v9_child_handoff(mutator(raw), launcher_sha256="1" * 64)


@pytest.mark.parametrize("mutation", ["device", "inode", "mode", "nlink", "size", "access"])
def test_v9_handoff_observable_descriptor_mutations_fail(mutation):
    launcher_bytes = b"reviewed launcher bytes"
    raw, _ = _v9_handoff(launcher_sha=hashlib.sha256(launcher_bytes).hexdigest())
    before = [7, 9, stat.S_IFREG | 0o600, 1, len(raw)]
    after = list(before)
    access = "read_only"
    if mutation == "access":
        access = "read_write"
    else:
        index = {"device": 0, "inode": 1, "mode": 2, "nlink": 3, "size": 4}[mutation]
        after[index] += 1
    with pytest.raises(launcher.ManifestKernelError, match="descriptor evidence"):
        launcher.authenticate_v9_handoff_bytes(raw, launcher_bytes=launcher_bytes, pre_identity=tuple(before), post_identity=tuple(after), access=access)


def test_v9_handoff_has_no_path_or_open_history_input():
    parameters = set(__import__("inspect").signature(launcher.authenticate_v9_handoff_bytes).parameters)
    assert parameters == {"raw", "launcher_bytes", "pre_identity", "post_identity", "access"}


def test_v9_fd5_is_closed_after_successful_bounded_read(monkeypatch):
    launcher_bytes = b"reviewed launcher bytes"
    raw, _ = _v9_handoff(launcher_sha=hashlib.sha256(launcher_bytes).hexdigest())
    identities = {
        5: types.SimpleNamespace(st_dev=7, st_ino=5, st_mode=stat.S_IFREG | 0o600, st_nlink=1, st_size=len(raw)),
        4: types.SimpleNamespace(st_dev=7, st_ino=4, st_mode=stat.S_IFREG | 0o755, st_nlink=1, st_size=len(launcher_bytes)),
    }
    closed = []
    monkeypatch.setattr(launcher.os, "fstat", lambda fd: identities[fd])
    monkeypatch.setattr(launcher.os, "pread", lambda fd, size, offset: (raw if fd == 5 else launcher_bytes)[offset:offset + size])
    monkeypatch.setattr(launcher.os, "write", lambda fd, raw: (_ for _ in ()).throw(OSError(9, "bad descriptor")))
    monkeypatch.setattr(launcher.os, "close", closed.append)
    assert launcher.read_v9_handoff_fd()["run_id"] == "f" * 64
    assert closed == [5]


def test_v9_fd5_writable_probe_rejects_before_content_read(monkeypatch):
    raw, _ = _v9_handoff()
    info = types.SimpleNamespace(st_dev=7, st_ino=5, st_mode=stat.S_IFREG | 0o600, st_nlink=1, st_size=len(raw))
    reads = []
    monkeypatch.setattr(launcher.os, "fstat", lambda fd: info)
    monkeypatch.setattr(launcher.os, "write", lambda fd, raw: 0)
    monkeypatch.setattr(launcher.os, "pread", lambda *args: reads.append(args) or b"")
    monkeypatch.setattr(launcher.os, "close", lambda fd: None)
    with pytest.raises(launcher.ManifestKernelError, match="writable"):
        launcher.read_v9_handoff_fd()
    assert reads == []


def _v14_ref(path, mode):
    return {"mode": mode, "path": path, "sha256": "a" * 64}


def _v14_handoff(launcher_sha="1" * 64):
    document = {
        "acquisition_acceptance": _v14_ref("services/api/.fund-account-truth/pilot_project_owner_personal_fund/pmo1-phase-b-binding-publication-v28-manifest-acquisition-v14-owner-acceptance.json", "0600"),
        "acquisition_request": _v14_ref("docs/fund/PMO1-phase-B-binding-publication-v28-manifest-acquisition-v14-owner-decision-request.json", "0644"),
        "acquisition_review": _v14_ref("docs/fund/PMO1-phase-B-binding-publication-v28-manifest-acquisition-v14-owner-decision-request-independent-review.json", "0644"),
        "artifact": "PMO1_PHASE_B_BINDING_PUBLICATION_V28_CHILD_ACTIVATION_HANDOFF_V14",
        "authority": {key: False for key in ("allocation", "deployment", "handoff_creation", "manifest_acquisition_one_attempt", "marker_creation", "network", "orders", "phase_c", "private_data_access", "runtime_execution", "trades")},
        "creation_authority": _v14_ref("services/api/.fund-account-truth/pilot_project_owner_personal_fund/pmo1-phase-b-binding-publication-v28-child-activation-handoff-creation-v14-owner-acceptance.json", "0600"),
        "execution_activation": _v14_ref("services/api/.fund-account-truth/pilot_project_owner_personal_fund/pmo1-phase-b-binding-publication-v28-execution-activation-v14.json", "0600"),
        "implementation_hashes": {
            "services/api/scripts/run_pmo1_phase_b_stdlib_manifest_acquisition_v1.py": launcher_sha,
            "services/api/scripts/supervise_pmo1_phase_b_stdlib_manifest_acquisition_v1.py": "2" * 64,
            "services/api/tests/test_run_pmo1_phase_b_stdlib_manifest_acquisition_v1.py": "3" * 64,
            "services/api/tests/test_supervise_pmo1_phase_b_stdlib_manifest_acquisition_v1.py": "4" * 64,
        },
        "lineage": dict(launcher.V14_LINEAGE),
        "run_id": "f" * 64,
        "schema_version": 1,
        "self_sha256": "0" * 64,
        "status": "HANDOFF_EVIDENCE_NO_RUN_AUTHORITY",
    }
    document["self_sha256"] = hashlib.sha256(launcher.canonical_bytes(document)).hexdigest()
    return launcher.canonical_bytes(document), document


def test_v14_handoff_closed_schema_lineage_and_launcher_self_binding():
    launcher_bytes = b"synthetic reviewed launcher"
    raw, document = _v14_handoff(hashlib.sha256(launcher_bytes).hexdigest())
    identity = (1, 2, stat.S_IFREG | 0o600, 1, len(raw))
    assert launcher.authenticate_v14_handoff_bytes(raw, launcher_bytes=launcher_bytes, pre_identity=identity, post_identity=identity)["run_id"] == document["run_id"]


@pytest.mark.parametrize("mutation", ["extra", "authority", "lineage", "run_id", "self", "launcher_hash", "mode", "nlink", "size", "replacement", "access"])
def test_v14_handoff_adversarial_descriptor_and_content_matrix(mutation):
    launcher_bytes = b"synthetic reviewed launcher"
    raw, document = _v14_handoff(hashlib.sha256(launcher_bytes).hexdigest())
    before = [1, 2, stat.S_IFREG | 0o600, 1, len(raw)]; after = list(before); access = "read_only"
    if mutation in {"extra", "authority", "lineage", "run_id", "self", "launcher_hash"}:
        changed = json.loads(raw)
        if mutation == "extra": changed["extra"] = False
        elif mutation == "authority": changed["authority"]["network"] = True
        elif mutation == "lineage": changed["lineage"]["v28_v13_request_sha256"] = "0" * 64
        elif mutation == "run_id": changed["run_id"] = "bad"
        elif mutation == "self": changed["self_sha256"] = "0" * 64
        else: changed["implementation_hashes"]["services/api/scripts/run_pmo1_phase_b_stdlib_manifest_acquisition_v1.py"] = "0" * 64
        if mutation not in {"self", "extra"}:
            changed["self_sha256"] = "0" * 64
            changed["self_sha256"] = hashlib.sha256(launcher.canonical_bytes(changed)).hexdigest()
        raw = launcher.canonical_bytes(changed); before[4] = after[4] = len(raw)
    elif mutation == "mode": before[2] = after[2] = stat.S_IFREG | 0o644
    elif mutation == "nlink": before[3] = after[3] = 2
    elif mutation == "size": before[4] = after[4] = len(raw) + 1
    elif mutation == "replacement": after[1] += 1
    else: access = "read_write"
    with pytest.raises(launcher.ManifestKernelError):
        launcher.authenticate_v14_handoff_bytes(raw, launcher_bytes=launcher_bytes, pre_identity=tuple(before), post_identity=tuple(after), access=access)


def test_v14_handoff_cap_is_fixed_and_no_path_or_environment_fallback_exists():
    assert launcher.V14_HANDOFF_CAP == 1_048_576
    parameters = set(__import__("inspect").signature(launcher.authenticate_v14_handoff_bytes).parameters)
    assert parameters == {"raw", "launcher_bytes", "pre_identity", "post_identity", "access"}


def test_v14_launcher_authority_constants_are_still_literal_none():
    tree = ast.parse(PATH.read_text())
    expected = {"ACQUISITION_ACCEPTANCE_PATH", "ACQUISITION_ACCEPTANCE_SHA256", "ACQUISITION_RUN_ID", "EXECUTION_ACTIVATION_SHA256", "LAUNCHER_PREFLIGHT_BUNDLE", "V9_HANDOFF_PATH", "V9_HANDOFF_SHA256", "V9_RUN_GATE_SHA256"}
    assignments = {node.targets[0].id: node.value for node in tree.body if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name)}
    assert all(isinstance(assignments[name], ast.Constant) and assignments[name].value is None for name in expected)


def test_launcher_v34_evidence_identity_is_closed_and_dormant():
    evidence = launcher.v34_evidence_identity()
    assert launcher.validate_v34_launcher_evidence(evidence) == evidence
    assert evidence["design_request_sha256"] == "838c634bb72376e04f0178f6a13a565ec89947b340409105c30bd32ff93c8b79"
    assert evidence["design_review_sha256"] == "d00057d0e9763737fe491d3f557435e13f9eae0acb6a96c3fea520a4bbd4cd74"
    assert evidence["run_id_domain"] == "PMO1B_V28_V34_MANIFEST_ACQUISITION"
    assert set(evidence["authority_constants"].values()) == {None}


@pytest.mark.parametrize("field", ["design_request_sha256", "design_review_sha256", "effective_contract_sha256", "coverage_manifest_sha256", "delta_coverage_sha256", "run_id_domain"])
def test_launcher_v34_evidence_rejects_each_substitution(field):
    evidence = launcher.v34_evidence_identity()
    evidence[field] = "0" * 64
    with pytest.raises(launcher.ManifestKernelError, match="binding"):
        launcher.validate_v34_launcher_evidence(evidence)


def test_launcher_v38_evidence_identity_is_closed_and_dormant():
    evidence = launcher.v38_evidence_identity()
    assert launcher.validate_v38_launcher_evidence(evidence) == evidence
    assert evidence["design_request_sha256"] == "e73b981569d61f913fff38b6fd7271101f6791d66e9ff8ed7178da88bfafec63"
    assert evidence["design_review_sha256"] == "0bfc15b8296493213152c034d15206b739350bef3314f6804e0cc190d1c60d2a"
    assert evidence["construction_acceptance_sha256"] == "320b0454f41ca20889a917b18914414a009d3cd830784caa1608de0161958f12"
    assert evidence["run_id_domain"] == "PMO1B_V28_V38_MANIFEST_ACQUISITION"
    assert set(evidence["authority_constants"].values()) == {None}


@pytest.mark.parametrize("field", ["design_request_sha256", "design_review_sha256", "construction_acceptance_sha256", "effective_contract_sha256", "coverage_manifest_sha256", "delta_coverage_sha256", "run_id_domain"])
def test_launcher_v38_evidence_rejects_each_substitution(field):
    evidence = launcher.v38_evidence_identity()
    evidence[field] = "0" * 64
    with pytest.raises(launcher.ManifestKernelError, match="binding"):
        launcher.validate_v38_launcher_evidence(evidence)

#!/usr/bin/env python3
"""Dormant v27 stdlib-manifest launcher with a pure construction kernel."""

from __future__ import annotations

import sys


# This preamble intentionally uses only builtins, already-loaded sys, and the
# frozen/builtin import machinery recovered from sys.modules.
_PMO1_FIXED_PRELOAD_PATH = (
    "/opt/homebrew/Cellar/python@3.12/3.12.13/Frameworks/Python.framework/Versions/3.12/lib/python312.zip",
    "/opt/homebrew/Cellar/python@3.12/3.12.13/Frameworks/Python.framework/Versions/3.12/lib/python3.12",
    "/opt/homebrew/Cellar/python@3.12/3.12.13/Frameworks/Python.framework/Versions/3.12/lib/python3.12/lib-dynload",
)
_PMO1_BASELINE_NONE_EXCEPTIONS = ()
_PMO1_BASELINE_OPAQUE_EXCEPTIONS = ()
_PMO1_MAIN_KEY = "__main__"
_PMO1_MAIN_FILE = "/dev/fd/4"
_PMO1_MAIN_DESCRIPTOR_FD = 4
_PMO1_FROZEN_NAME_EXCEPTIONS = {
    "_frozen_importlib": ("importlib._bootstrap", "_frozen_importlib"),
    "_frozen_importlib_external": ("importlib._bootstrap_external", "_frozen_importlib_external"),
}


def _pmo1_bootstrap_path_admitted(path):
    if type(path) is not str or not path.startswith("/") or "\\" in path or "\x00" in path or "//" in path:
        return False
    parts = path.split("/")[1:]
    if not parts or any(part in {"", ".", ".."} for part in parts):
        return False
    if path == _PMO1_FIXED_PRELOAD_PATH[0]:
        return True
    for root in _PMO1_FIXED_PRELOAD_PATH[1:]:
        root_parts = root.split("/")[1:]
        if len(parts) >= len(root_parts) and parts[:len(root_parts)] == root_parts:
            return True
    return False


def _pmo1_bootstrap_posix(namespace, modules, classes):
    posix = modules.get("posix")
    if posix is None or type(posix) is not type(sys) or posix.__name__ != "posix":
        raise RuntimeError("bootstrap builtin posix module is absent")
    spec = posix.__spec__
    if spec is None or spec.name != "posix" or spec.origin != "built-in" or spec.loader is not classes["BuiltinImporter"]:
        raise RuntimeError("bootstrap builtin posix provenance mismatch")
    return posix


def _pmo1_bootstrap_authenticate_path(namespace, modules, classes, path, directory):
    if not _pmo1_bootstrap_path_admitted(path):
        raise RuntimeError("bootstrap module path is outside canonical stdlib roots")
    synthetic = getattr(namespace, "_pmo1_path_authenticator", None)
    if synthetic is not None:
        evidence = synthetic(path, directory)
        if type(evidence) is not tuple or len(evidence) != 5:
            raise RuntimeError("bootstrap synthetic path evidence schema mismatch")
        if evidence[0] != path or type(evidence[1]) is not int or type(evidence[2]) is not int or type(evidence[3]) is not int or type(evidence[4]) is not int:
            raise RuntimeError("bootstrap synthetic path evidence type mismatch")
        expected_type = 0o040000 if directory else 0o100000
        if evidence[3] & 0o170000 != expected_type or (not directory and evidence[4] != 1):
            raise RuntimeError("bootstrap synthetic path evidence identity mismatch")
        return evidence
    posix = _pmo1_bootstrap_posix(namespace, modules, classes)
    components = path.split("/")[1:]
    current = posix.open("/", posix.O_RDONLY | posix.O_DIRECTORY | posix.O_NOFOLLOW | posix.O_CLOEXEC)
    try:
        for index, component in enumerate(components):
            flags = posix.O_RDONLY | posix.O_NOFOLLOW | posix.O_CLOEXEC
            if index < len(components) - 1 or directory:
                flags |= posix.O_DIRECTORY
            before = posix.fstat(current)
            child = posix.open(component, flags, dir_fd=current)
            after = posix.fstat(current)
            before_id = (before.st_dev, before.st_ino, before.st_mode, before.st_nlink)
            after_id = (after.st_dev, after.st_ino, after.st_mode, after.st_nlink)
            if before_id != after_id:
                posix.close(child)
                raise RuntimeError("bootstrap module path parent changed during walk")
            posix.close(current)
            current = child
        first = posix.fstat(current)
        second = posix.fstat(current)
        identity = (first.st_dev, first.st_ino, first.st_mode, first.st_nlink)
        if identity != (second.st_dev, second.st_ino, second.st_mode, second.st_nlink):
            raise RuntimeError("bootstrap module path identity changed")
        expected_type = 0o040000 if directory else 0o100000
        if first.st_mode & 0o170000 != expected_type or (not directory and first.st_nlink != 1):
            raise RuntimeError("bootstrap module path type or link count mismatch")
        return (path, first.st_dev, first.st_ino, first.st_mode, first.st_nlink)
    except OSError as exc:
        raise RuntimeError("bootstrap descriptor path authentication failed") from exc
    finally:
        try:
            posix.close(current)
        except OSError:
            pass


def _pmo1_bootstrap_launcher_descriptor(namespace, modules, classes):
    synthetic = getattr(namespace, "_pmo1_launcher_descriptor_authenticator", None)
    if synthetic is not None:
        evidence = synthetic(_PMO1_MAIN_DESCRIPTOR_FD, _PMO1_MAIN_FILE)
    else:
        posix = _pmo1_bootstrap_posix(namespace, modules, classes)
        value = posix.fstat(_PMO1_MAIN_DESCRIPTOR_FD)
        evidence = (
            _PMO1_MAIN_DESCRIPTOR_FD, _PMO1_MAIN_FILE, value.st_dev, value.st_ino,
            value.st_mode, value.st_nlink, None,
        )
    if type(evidence) is not tuple or len(evidence) != 7:
        raise RuntimeError("bootstrap launcher descriptor evidence schema mismatch")
    fd, path, device, inode, mode, nlink, digest = evidence
    if (
        type(fd) is not int or fd != _PMO1_MAIN_DESCRIPTOR_FD
        or type(path) is not str or path != _PMO1_MAIN_FILE
        or type(device) is not int or type(inode) is not int or type(mode) is not int
        or type(nlink) is not int or mode & 0o170000 != 0o100000 or nlink != 1
    ):
        raise RuntimeError("bootstrap launcher descriptor identity mismatch")
    if digest is not None and (
        type(digest) is not str or len(digest) != 64
        or any(character not in "0123456789abcdef" for character in digest)
    ):
        raise RuntimeError("bootstrap launcher descriptor hash binding mismatch")
    return evidence


def _pmo1_bootstrap_main_state(module, module_type, classes, namespace, modules):
    if type(module) is not module_type or module.__name__ != _PMO1_MAIN_KEY:
        raise RuntimeError("bootstrap __main__ module identity mismatch")
    if not hasattr(module, "__spec__") or module.__spec__ is not None:
        raise RuntimeError("bootstrap __main__ spec must be exactly None")
    if not hasattr(module, "__package__") or module.__package__ is not None:
        raise RuntimeError("bootstrap __main__ package must be exactly None")
    if not hasattr(module, "__cached__") or module.__cached__ is not None:
        raise RuntimeError("bootstrap __main__ cached field must be exactly None")
    if not hasattr(module, "__file__") or type(module.__file__) is not str or module.__file__ != _PMO1_MAIN_FILE:
        raise RuntimeError("bootstrap __main__ file spelling mismatch")
    loader = getattr(module, "__loader__", None)
    if type(loader) is not classes["SourceFileLoader"]:
        raise RuntimeError("bootstrap __main__ loader class mismatch")
    fields = vars(loader)
    if set(fields) != {"name", "path"} or fields["name"] != _PMO1_MAIN_KEY or fields["path"] != _PMO1_MAIN_FILE:
        raise RuntimeError("bootstrap __main__ loader state mismatch")
    descriptor = _pmo1_bootstrap_launcher_descriptor(namespace, modules, classes)
    return {
        "module": module, "module_name": module.__name__, "spec": None,
        "package": module.__package__, "cached": module.__cached__, "file": module.__file__,
        "loader": loader, "loader_fields": fields, "loader_name": fields["name"],
        "loader_path": fields["path"], "launcher_descriptor": descriptor,
        "hash_authority": "supervisor_authenticated_launcher_descriptor",
    }


def _pmo1_bootstrap_finder_state(path, finder, file_finder_class, loader_details):
    if type(finder) is not file_finder_class or path == _PMO1_FIXED_PRELOAD_PATH[0]:
        raise RuntimeError("bootstrap importer cache value is not an exact admitted FileFinder")
    fields = vars(finder)
    if set(fields) != {"_loaders", "path", "_path_mtime", "_path_cache", "_relaxed_path_cache"}:
        raise RuntimeError("bootstrap FileFinder state schema mismatch")
    loaders = fields["_loaders"]
    expected = tuple((suffix, loader) for loader, suffixes in loader_details for suffix in suffixes)
    if type(loaders) is not list or len(loaders) != len(expected):
        raise RuntimeError("bootstrap FileFinder loader table mismatch")
    for actual, wanted in zip(loaders, expected):
        if type(actual) is not tuple or len(actual) != 2 or type(actual[0]) is not str or actual[0] != wanted[0] or actual[1] is not wanted[1]:
            raise RuntimeError("bootstrap FileFinder loader mapping mismatch")
    if type(fields["path"]) is not str or fields["path"] != path:
        raise RuntimeError("bootstrap FileFinder path mismatch")
    mtime = fields["_path_mtime"]
    if type(mtime) not in {int, float} or mtime != mtime:
        raise RuntimeError("bootstrap FileFinder mtime mismatch")
    path_cache = fields["_path_cache"]
    relaxed_cache = fields["_relaxed_path_cache"]
    if type(path_cache) is not set or type(relaxed_cache) is not set:
        raise RuntimeError("bootstrap FileFinder cache type mismatch")
    for values in (path_cache, relaxed_cache):
        if any(type(value) is not str or not value or "/" in value or "\x00" in value for value in values):
            raise RuntimeError("bootstrap FileFinder cache entry mismatch")
    path_values = tuple(sorted(path_cache))
    relaxed_values = tuple(sorted(relaxed_cache))
    return (
        finder, fields, loaders, tuple(loaders), fields["path"], mtime,
        path_cache, path_values, tuple(next(value for value in path_cache if value == item) for item in path_values),
        relaxed_cache, relaxed_values, tuple(next(value for value in relaxed_cache if value == item) for item in relaxed_values),
    )


def _pmo1_bootstrap_validate_cache_entry(path, finder, file_finder_class, loader_details):
    if not _pmo1_bootstrap_path_admitted(path):
        raise RuntimeError("bootstrap importer cache path is not admitted")
    if finder is None:
        if path != _PMO1_FIXED_PRELOAD_PATH[0]:
            raise RuntimeError("bootstrap None cache value is restricted to fixed zip entry")
        return None
    return _pmo1_bootstrap_finder_state(path, finder, file_finder_class, loader_details)


def _pmo1_bootstrap_require_finder_state(current, prior):
    if current[0] is not prior[0] or current[1] is not prior[1] or current[2] is not prior[2]:
        raise RuntimeError("bootstrap FileFinder object or container identity changed")
    if len(current[3]) != len(prior[3]) or any(actual is not expected for actual, expected in zip(current[3], prior[3])):
        raise RuntimeError("bootstrap FileFinder loader entry identity changed")
    if current[4] is not prior[4] or current[5] is not prior[5]:
        raise RuntimeError("bootstrap FileFinder path or mtime identity changed")
    for offset in (6, 9):
        if current[offset] is not prior[offset] or current[offset + 1] != prior[offset + 1]:
            raise RuntimeError("bootstrap FileFinder cache state changed")
        if len(current[offset + 2]) != len(prior[offset + 2]) or any(actual is not expected for actual, expected in zip(current[offset + 2], prior[offset + 2])):
            raise RuntimeError("bootstrap FileFinder cache element identity changed")


def _pmo1_bootstrap_class_state(value):
    fields = vars(value)
    state = {}
    function_type = type(_pmo1_bootstrap)
    for name, member in fields.items():
        target = member if type(member) is function_type else getattr(member, "__func__", None)
        if type(target) is function_type:
            defaults = target.__defaults__
            kwdefaults = target.__kwdefaults__
            closure = target.__closure__
            state[name] = (
                member, target, target.__code__, defaults, tuple(defaults or ()),
                kwdefaults, tuple(sorted((key, value) for key, value in (kwdefaults or {}).items())),
                closure, tuple(closure or ()), tuple(cell.cell_contents for cell in (closure or ())),
            )
        else:
            state[name] = (member, None)
    return state


def _pmo1_bootstrap_require_class_state(value, expected):
    fields = vars(value)
    if set(fields) != set(expected):
        raise RuntimeError("bootstrap frozen machinery class state changed")
    current = _pmo1_bootstrap_class_state(value)
    for name, prior in expected.items():
        now = current[name]
        if len(now) != len(prior) or now[0] is not prior[0] or now[1] is not prior[1]:
            raise RuntimeError("bootstrap frozen machinery class state changed")
        if len(prior) > 2:
            for index in (2, 3, 5, 7):
                if now[index] is not prior[index]:
                    raise RuntimeError("bootstrap frozen machinery method identity changed")
            for index in (4, 8, 9):
                if len(now[index]) != len(prior[index]) or any(actual is not original for actual, original in zip(now[index], prior[index])):
                    raise RuntimeError("bootstrap frozen machinery method state changed")
            if len(now[6]) != len(prior[6]) or any(
                actual[0] is not original[0] or actual[1] is not original[1]
                for actual, original in zip(now[6], prior[6])
            ):
                raise RuntimeError("bootstrap frozen machinery method keyword state changed")


def _pmo1_bootstrap_spec_state(module):
    spec = module.__spec__
    locations = spec.submodule_search_locations
    return (
        spec, spec.name, spec.origin, spec.loader, locations,
        tuple(locations or ()), module.__name__,
    )


def _pmo1_bootstrap_require_spec_state(module, expected):
    current = _pmo1_bootstrap_spec_state(module)
    for index in (0, 1, 2, 3, 4, 6):
        if current[index] is not expected[index]:
            raise RuntimeError("bootstrap trusted module spec state changed")
    if len(current[5]) != len(expected[5]) or any(actual is not original for actual, original in zip(current[5], expected[5])):
        raise RuntimeError("bootstrap trusted module package state changed")


_PMO1_FLAG_FIELDS = (
    "debug", "inspect", "interactive", "optimize", "dont_write_bytecode",
    "no_user_site", "no_site", "ignore_environment", "verbose", "bytes_warning",
    "quiet", "hash_randomization", "isolated", "dev_mode", "utf8_mode",
    "warn_default_encoding", "safe_path", "int_max_str_digits",
)


def _pmo1_bootstrap_flags_state(flags):
    values = []
    for name in _PMO1_FLAG_FIELDS:
        value = getattr(flags, name)
        if type(value) not in {int, bool}:
            raise RuntimeError("bootstrap flags field type mismatch")
        values.append((name, value))
    return (flags, type(flags), tuple(values))


def _pmo1_bootstrap_require_flags_state(flags, expected):
    if flags is not expected[0] or type(flags) is not expected[1]:
        raise RuntimeError("bootstrap flags object identity changed")
    current = _pmo1_bootstrap_flags_state(flags)
    if len(current[2]) != len(expected[2]) or any(
        actual[0] != prior[0] or type(actual[1]) is not type(prior[1]) or actual[1] != prior[1]
        for actual, prior in zip(current[2], expected[2])
    ):
        raise RuntimeError("bootstrap flags field value changed")


def _pmo1_bootstrap_module_name(name):
    return type(name) is str and bool(name) and all(part.isidentifier() for part in name.split("."))


def _pmo1_bootstrap_module_state(name, module, module_type, classes, namespace, modules, allow_main_exception):
    if not _pmo1_bootstrap_module_name(name):
        raise RuntimeError("bootstrap module key grammar mismatch")
    if module is None:
        if name not in _PMO1_BASELINE_NONE_EXCEPTIONS:
            raise RuntimeError("bootstrap module None entry is not an enumerated Python 3.12 exception")
        return {"module": None, "exception": "enumerated_none"}
    if type(module) is not module_type:
        if name not in _PMO1_BASELINE_OPAQUE_EXCEPTIONS:
            raise RuntimeError("bootstrap opaque module entry is not an enumerated Python 3.12 exception")
        return {"module": module, "opaque_type": type(module), "exception": "enumerated_opaque"}
    if name == _PMO1_MAIN_KEY:
        if not allow_main_exception:
            raise RuntimeError("bootstrap __main__ exception is baseline-only")
        return _pmo1_bootstrap_main_state(module, module_type, classes, namespace, modules)
    spec = getattr(module, "__spec__", None)
    module_name = getattr(module, "__name__", None)
    module_file_present = hasattr(module, "__file__")
    cached_present = hasattr(module, "__cached__")
    module_file = getattr(module, "__file__", None)
    cached = getattr(module, "__cached__", None)
    if spec is None:
        raise RuntimeError("bootstrap module spec is absent")
    spec_name = getattr(spec, "name", None)
    origin = getattr(spec, "origin", None)
    loader = getattr(spec, "loader", None)
    locations = getattr(spec, "submodule_search_locations", None)
    location_values = tuple(locations or ())
    loader_state = None
    expected_names = _PMO1_FROZEN_NAME_EXCEPTIONS.get(name, (name, name))
    if module_name != expected_names[0] or spec_name != expected_names[1] or loader is None or origin is None:
        raise RuntimeError("bootstrap module identity or spec mismatch")
    evidence = {}
    if origin == "built-in":
        if loader is not classes["BuiltinImporter"] or module_file_present or cached_present or (locations is not None and tuple(locations) != ()):
            raise RuntimeError("bootstrap builtin module state mismatch")
    elif origin == "frozen":
        if loader is not classes["FrozenImporter"]:
            raise RuntimeError("bootstrap frozen loader mismatch")
    else:
        admitted_loaders = (classes["SourceFileLoader"], classes["SourcelessFileLoader"], classes["ExtensionFileLoader"])
        if type(loader) not in admitted_loaders:
            raise RuntimeError("bootstrap loadable module loader is not exact admitted class")
        fields = vars(loader)
        if set(fields) != {"name", "path"} or fields["name"] != name or fields["path"] != origin:
            raise RuntimeError("bootstrap loadable module loader state mismatch")
        loader_state = (fields, fields["name"], fields["path"])
        evidence[("origin", origin)] = _pmo1_bootstrap_authenticate_path(namespace, modules, classes, origin, False)
    for label, present, value in (("file", module_file_present, module_file), ("cached", cached_present, cached)):
        if present and value is None:
            raise RuntimeError("bootstrap module present path field is null")
        if value is not None:
            if type(value) is not str:
                raise RuntimeError("bootstrap module path field type mismatch")
            evidence[(label, value)] = _pmo1_bootstrap_authenticate_path(namespace, modules, classes, value, False)
    if locations is not None and type(locations) not in {list, tuple}:
        raise RuntimeError("bootstrap namespace package is prohibited")
    for value in location_values:
        if type(value) is not str:
            raise RuntimeError("bootstrap package location type mismatch")
        evidence[("package", value)] = _pmo1_bootstrap_authenticate_path(namespace, modules, classes, value, True)
    return {
        "module": module, "spec": spec, "module_name": module_name,
        "spec_name": spec_name, "origin": origin, "loader": loader,
        "locations": locations, "location_values": location_values,
        "module_file_present": module_file_present, "module_file": module_file,
        "cached_present": cached_present, "cached": cached, "loader_state": loader_state,
        "path_evidence": evidence,
    }


def _pmo1_bootstrap_require_module_state(name, module, expected, module_type, classes, namespace, modules, allow_main_exception):
    current = _pmo1_bootstrap_module_state(name, module, module_type, classes, namespace, modules, allow_main_exception)
    if set(current) != set(expected):
        raise RuntimeError("bootstrap observed module state schema changed")
    for key, prior in expected.items():
        now = current[key]
        if key == "location_values":
            if len(now) != len(prior) or any(actual is not original for actual, original in zip(now, prior)):
                raise RuntimeError("bootstrap observed module package state changed")
        elif key == "loader_state" and prior is not None:
            if now is None or now[0] is not prior[0] or now[1] is not prior[1] or now[2] is not prior[2]:
                raise RuntimeError("bootstrap observed module loader state changed")
        elif key == "path_evidence":
            if now != prior:
                raise RuntimeError("bootstrap observed module descriptor provenance changed")
        elif key == "launcher_descriptor":
            if now != prior:
                raise RuntimeError("bootstrap __main__ launcher descriptor changed")
        elif now is not prior:
            raise RuntimeError("bootstrap observed module identity or state changed")


def _pmo1_bootstrap(namespace):
    flags = namespace.flags
    if not (
        type(flags.isolated) is int and flags.isolated == 1
        and type(flags.no_site) is int and flags.no_site == 1
        and type(flags.ignore_environment) is int and flags.ignore_environment == 1
        and type(flags.dont_write_bytecode) is int and flags.dont_write_bytecode == 1
        and type(flags.safe_path) is bool and flags.safe_path is True
    ):
        raise RuntimeError("bootstrap isolated flags mismatch")
    modules = namespace.modules
    if type(modules) is not dict:
        raise RuntimeError("bootstrap sys.modules is not exact dict")
    frozen = modules.get("_frozen_importlib")
    external = modules.get("_frozen_importlib_external")
    zip_module = modules.get("zipimport")
    if frozen is None or external is None or zip_module is None:
        raise RuntimeError("bootstrap trusted frozen machinery is absent")
    module_type = type(sys)
    if any(type(module) is not module_type for module in (frozen, external, zip_module)):
        raise RuntimeError("bootstrap trusted machinery module type mismatch")
    if (
        frozen.__name__ not in {"_frozen_importlib", "importlib._bootstrap"}
        or frozen.__spec__.name != "_frozen_importlib" or frozen.__spec__.origin != "frozen"
        or external.__name__ not in {"_frozen_importlib_external", "importlib._bootstrap_external"}
        or external.__spec__.name != "_frozen_importlib_external" or external.__spec__.origin != "frozen"
        or zip_module.__name__ != "zipimport" or zip_module.__spec__.name != "zipimport" or zip_module.__spec__.origin != "frozen"
        or frozen.__spec__.loader is not frozen.FrozenImporter
        or external.__spec__.loader is not frozen.FrozenImporter
        or zip_module.__spec__.loader is not frozen.FrozenImporter
    ):
        raise RuntimeError("bootstrap frozen machinery provenance mismatch")
    for value, module_name, class_name in (
        (frozen.BuiltinImporter, "_frozen_importlib", "BuiltinImporter"),
        (frozen.FrozenImporter, "_frozen_importlib", "FrozenImporter"),
        (external.PathFinder, "_frozen_importlib_external", "PathFinder"),
        (external.FileFinder, "_frozen_importlib_external", "FileFinder"),
    ):
        if value.__module__ not in {module_name, "importlib._bootstrap" if module_name == "_frozen_importlib" else "importlib._bootstrap_external"} or value.__name__ != class_name:
            raise RuntimeError("bootstrap frozen machinery class identity mismatch")
    meta = namespace.meta_path
    expected_meta = (frozen.BuiltinImporter, frozen.FrozenImporter, external.PathFinder)
    if type(meta) is not list or len(meta) != 3 or any(actual is not expected for actual, expected in zip(meta, expected_meta)):
        raise RuntimeError("bootstrap meta_path identity mismatch")
    path = namespace.path
    if type(path) is not list or tuple(path) != _PMO1_FIXED_PRELOAD_PATH:
        raise RuntimeError("bootstrap fixed sys.path mismatch")
    loader_details = (
        (external.ExtensionFileLoader, tuple(external.EXTENSION_SUFFIXES)),
        (external.SourceFileLoader, tuple(external.SOURCE_SUFFIXES)),
        (external.SourcelessFileLoader, tuple(external.BYTECODE_SUFFIXES)),
    )
    hooks = namespace.path_hooks
    if type(hooks) is not list or len(hooks) != 2 or hooks[0] is not zip_module.zipimporter:
        raise RuntimeError("bootstrap path hook identity mismatch")
    hook = hooks[1]
    code_type = type(external.FileFinder.path_hook.__code__)
    trusted_codes = tuple(item for item in external.FileFinder.path_hook.__code__.co_consts if type(item) is code_type and item.co_name == "path_hook_for_FileFinder")
    if len(trusted_codes) != 1 or type(hook) is not type(_pmo1_bootstrap) or hook.__code__ is not trusted_codes[0]:
        raise RuntimeError("bootstrap FileFinder hook code identity mismatch")
    closure = hook.__closure__
    if type(closure) is not tuple or len(closure) != 2 or closure[0].cell_contents is not external.FileFinder:
        raise RuntimeError("bootstrap FileFinder hook closure identity mismatch")
    actual_details = closure[1].cell_contents
    if type(actual_details) is not tuple or tuple((item[0], tuple(item[1])) for item in actual_details) != loader_details:
        raise RuntimeError("bootstrap FileFinder hook loader details mismatch")
    cache = namespace.path_importer_cache
    if type(cache) is not dict:
        raise RuntimeError("bootstrap importer cache is not exact dict")
    class_anchors = {
        "BuiltinImporter": frozen.BuiltinImporter,
        "FrozenImporter": frozen.FrozenImporter,
        "PathFinder": external.PathFinder,
        "FileFinder": external.FileFinder,
        "SourceFileLoader": external.SourceFileLoader,
        "SourcelessFileLoader": external.SourcelessFileLoader,
        "ExtensionFileLoader": external.ExtensionFileLoader,
        "zipimporter": zip_module.zipimporter,
    }
    suffix_anchors = {
        "EXTENSION_SUFFIXES": (external.EXTENSION_SUFFIXES, tuple(external.EXTENSION_SUFFIXES)),
        "SOURCE_SUFFIXES": (external.SOURCE_SUFFIXES, tuple(external.SOURCE_SUFFIXES)),
        "BYTECODE_SUFFIXES": (external.BYTECODE_SUFFIXES, tuple(external.BYTECODE_SUFFIXES)),
    }
    snapshot = {
        "namespace": namespace, "path": path, "meta": meta, "hooks": hooks, "cache": cache,
        "modules": modules, "frozen": frozen, "external": external, "zip": zip_module,
        "module_states": {"frozen": _pmo1_bootstrap_spec_state(frozen), "external": _pmo1_bootstrap_spec_state(external), "zip": _pmo1_bootstrap_spec_state(zip_module)},
        "classes": class_anchors,
        "class_states": {name: _pmo1_bootstrap_class_state(value) for name, value in class_anchors.items()},
        "suffixes": suffix_anchors,
        "zipimporter": zip_module.zipimporter,
        "meta_anchors": tuple(meta),
        "hook_anchors": tuple(hooks),
        "hook_code": hook.__code__, "hook_closure": closure,
        "hook_cells": tuple(cell for cell in closure), "hook_cell_values": tuple(cell.cell_contents for cell in closure),
        "hook_details": actual_details, "hook_detail_entries": tuple(actual_details),
        "loader_details": loader_details,
        "flags": flags, "flag_state": _pmo1_bootstrap_flags_state(flags),
        "module_type": module_type,
        "module_keys": {}, "module_values": {}, "observed_module_states": {},
        "baseline_module_names": tuple(modules), "new_module_names": set(),
        "keys": {}, "values": {}, "finders": {},
    }
    for module_name, module in modules.items():
        state = _pmo1_bootstrap_module_state(module_name, module, module_type, class_anchors, namespace, modules, True)
        snapshot["module_keys"][module_name] = module_name
        snapshot["module_values"][module_name] = module
        snapshot["observed_module_states"][module_name] = state
    for cache_path, finder in cache.items():
        state = _pmo1_bootstrap_validate_cache_entry(cache_path, finder, class_anchors["FileFinder"], loader_details)
        snapshot["keys"][cache_path] = cache_path
        snapshot["values"][cache_path] = finder
        if state is not None:
            snapshot["finders"][cache_path] = state
    return snapshot


def _pmo1_bootstrap_checkpoint(snapshot):
    namespace = snapshot["namespace"]
    if namespace.modules is not snapshot["modules"] or namespace.path is not snapshot["path"] or namespace.meta_path is not snapshot["meta"] or namespace.path_hooks is not snapshot["hooks"] or namespace.path_importer_cache is not snapshot["cache"]:
        raise RuntimeError("bootstrap import container identity changed")
    _pmo1_bootstrap_require_flags_state(namespace.flags, snapshot["flag_state"])
    modules = snapshot["modules"]
    for name, expected_module in tuple(snapshot["module_values"].items()):
        if name not in modules:
            raise RuntimeError("bootstrap observed module was removed")
        current_key = next(key for key in modules if key == name)
        if current_key is not snapshot["module_keys"][name]:
            raise RuntimeError("bootstrap observed module key identity changed")
        if modules[name] is not expected_module:
            raise RuntimeError("bootstrap observed module object was replaced")
        _pmo1_bootstrap_require_module_state(
            name, modules[name], snapshot["observed_module_states"][name],
            snapshot["module_type"], snapshot["classes"], namespace, modules,
            name in snapshot["baseline_module_names"],
        )
    for name in tuple(modules):
        if name in snapshot["module_values"]:
            continue
        module = modules[name]
        state = _pmo1_bootstrap_module_state(name, module, snapshot["module_type"], snapshot["classes"], namespace, modules, False)
        parts = name.split(".")
        for length in range(1, len(parts)):
            parent = ".".join(parts[:length])
            if parent not in modules or modules[parent] is None:
                raise RuntimeError("new bootstrap module parent package is absent")
        snapshot["module_keys"][name] = name
        snapshot["module_values"][name] = module
        snapshot["observed_module_states"][name] = state
        snapshot["new_module_names"].add(name)
    for key, expected in (("_frozen_importlib", snapshot["frozen"]), ("_frozen_importlib_external", snapshot["external"]), ("zipimport", snapshot["zip"])):
        if modules.get(key) is not expected:
            raise RuntimeError("bootstrap trusted module identity changed")
    for name, module in (("frozen", snapshot["frozen"]), ("external", snapshot["external"]), ("zip", snapshot["zip"])):
        _pmo1_bootstrap_require_spec_state(module, snapshot["module_states"][name])
    frozen = snapshot["frozen"]
    external = snapshot["external"]
    classes = snapshot["classes"]
    if frozen.BuiltinImporter is not classes["BuiltinImporter"] or frozen.FrozenImporter is not classes["FrozenImporter"]:
        raise RuntimeError("bootstrap frozen importer anchor changed")
    for name in ("PathFinder", "FileFinder", "SourceFileLoader", "SourcelessFileLoader", "ExtensionFileLoader"):
        if getattr(external, name) is not classes[name]:
            raise RuntimeError("bootstrap external machinery anchor changed")
    if snapshot["zip"].zipimporter is not classes["zipimporter"]:
        raise RuntimeError("bootstrap zipimporter anchor changed")
    for name, value in classes.items():
        _pmo1_bootstrap_require_class_state(value, snapshot["class_states"][name])
    for name, (suffix_object, suffix_values) in snapshot["suffixes"].items():
        if getattr(external, name) is not suffix_object or tuple(suffix_object) != suffix_values:
            raise RuntimeError("bootstrap suffix anchor changed")
    if snapshot["zip"].zipimporter is not snapshot["zipimporter"]:
        raise RuntimeError("bootstrap zipimporter anchor changed")
    if tuple(snapshot["path"]) != _PMO1_FIXED_PRELOAD_PATH:
        raise RuntimeError("bootstrap sys.path changed")
    if len(snapshot["meta"]) != len(snapshot["meta_anchors"]) or any(actual is not expected for actual, expected in zip(snapshot["meta"], snapshot["meta_anchors"])):
        raise RuntimeError("bootstrap meta_path changed")
    if len(snapshot["hooks"]) != len(snapshot["hook_anchors"]) or any(actual is not expected for actual, expected in zip(snapshot["hooks"], snapshot["hook_anchors"])):
        raise RuntimeError("bootstrap path hooks changed")
    hook = snapshot["hook_anchors"][1]
    if hook.__code__ is not snapshot["hook_code"] or hook.__closure__ is not snapshot["hook_closure"]:
        raise RuntimeError("bootstrap FileFinder hook state changed")
    closure = hook.__closure__
    if len(closure) != len(snapshot["hook_cells"]) or any(cell is not expected for cell, expected in zip(closure, snapshot["hook_cells"])) or any(cell.cell_contents is not expected for cell, expected in zip(closure, snapshot["hook_cell_values"])):
        raise RuntimeError("bootstrap FileFinder hook closure changed")
    details = closure[1].cell_contents
    if details is not snapshot["hook_details"] or len(details) != len(snapshot["hook_detail_entries"]) or any(actual is not expected for actual, expected in zip(details, snapshot["hook_detail_entries"])):
        raise RuntimeError("bootstrap FileFinder hook loader details changed")
    cache = snapshot["cache"]
    for path, finder in cache.items():
        state = _pmo1_bootstrap_validate_cache_entry(path, finder, classes["FileFinder"], snapshot["loader_details"])
        if path in snapshot["keys"] and path is not snapshot["keys"][path]:
            raise RuntimeError("bootstrap importer cache key identity changed")
        if path in snapshot["values"] and finder is not snapshot["values"][path]:
            raise RuntimeError("bootstrap importer cache value identity changed")
        snapshot["keys"].setdefault(path, path)
        snapshot["values"].setdefault(path, finder)
        if state is not None:
            if path in snapshot["finders"]:
                _pmo1_bootstrap_require_finder_state(state, snapshot["finders"][path])
            else:
                snapshot["finders"][path] = state
    if set(snapshot["keys"]) != set(cache) or set(snapshot["values"]) != set(cache):
        raise RuntimeError("bootstrap importer cache entry was removed")


_PMO1_PREIMPORT_GUARD = _pmo1_bootstrap(sys) if __name__ == "__main__" else None

import hashlib
if _PMO1_PREIMPORT_GUARD is not None: _pmo1_bootstrap_checkpoint(_PMO1_PREIMPORT_GUARD)
import importlib
if _PMO1_PREIMPORT_GUARD is not None: _pmo1_bootstrap_checkpoint(_PMO1_PREIMPORT_GUARD)
import importlib.machinery
if _PMO1_PREIMPORT_GUARD is not None: _pmo1_bootstrap_checkpoint(_PMO1_PREIMPORT_GUARD)
import json
if _PMO1_PREIMPORT_GUARD is not None: _pmo1_bootstrap_checkpoint(_PMO1_PREIMPORT_GUARD)
import os
if _PMO1_PREIMPORT_GUARD is not None: _pmo1_bootstrap_checkpoint(_PMO1_PREIMPORT_GUARD)
import re
if _PMO1_PREIMPORT_GUARD is not None: _pmo1_bootstrap_checkpoint(_PMO1_PREIMPORT_GUARD)
import stat
if _PMO1_PREIMPORT_GUARD is not None: _pmo1_bootstrap_checkpoint(_PMO1_PREIMPORT_GUARD)
import zipimport
if _PMO1_PREIMPORT_GUARD is not None: _pmo1_bootstrap_checkpoint(_PMO1_PREIMPORT_GUARD)
from dataclasses import dataclass
if _PMO1_PREIMPORT_GUARD is not None: _pmo1_bootstrap_checkpoint(_PMO1_PREIMPORT_GUARD)
from typing import Callable, Iterable, Protocol, Sequence
if _PMO1_PREIMPORT_GUARD is not None: _pmo1_bootstrap_checkpoint(_PMO1_PREIMPORT_GUARD)


PROTOCOL_VERSION = "27.0"
SCHEMA_VERSION = "1.0"
ARTIFACT = "PMO1_phase_B_binding_publication_v27_stdlib_dependency_manifest"
DIRECT_ALLOWLIST = ("dataclasses", "hashlib", "json", "os", "pathlib", "re", "stat", "typing")
PYTHON_VERSION = "3.12.13"
PYTHON_EXECUTABLE_SHA256 = "31b9c9a8d50289f3a13f014b3efd8ea3534fc3eea7ca7d9809e166139910b805"
STDLIB_ROOTS = (
    "/opt/homebrew/Cellar/python@3.12/3.12.13/Frameworks/Python.framework/Versions/3.12/lib/python3.12",
    "/opt/homebrew/Cellar/python@3.12/3.12.13/Frameworks/Python.framework/Versions/3.12/lib/python3.12/lib-dynload",
)
FIXED_PRELOAD_SYS_PATH = (
    "/opt/homebrew/Cellar/python@3.12/3.12.13/Frameworks/Python.framework/Versions/3.12/lib/python312.zip",
    *STDLIB_ROOTS,
)
_FILE_FINDER_CLASS = importlib.machinery.FileFinder
_STANDARD_LOADER_DETAILS = (
    (importlib.machinery.ExtensionFileLoader, tuple(importlib.machinery.EXTENSION_SUFFIXES)),
    (importlib.machinery.SourceFileLoader, tuple(importlib.machinery.SOURCE_SUFFIXES)),
    (importlib.machinery.SourcelessFileLoader, tuple(importlib.machinery.BYTECODE_SUFFIXES)),
)
STANDARD_FILE_FINDER_HOOK = _FILE_FINDER_CLASS.path_hook(*_STANDARD_LOADER_DETAILS)
V26_EFFECTIVE_SHA256 = "f8ec08c025d569afec2e024cc9958c6836e0c3931ffbb067f7f41408a9c6e6d4"
V26_REQUEST_SHA256 = "a765cbf06572c6b5e8953ed59838a9cc0d237d006ff1435268d33773de54e15a"
V26_REVIEW_SHA256 = "30f562f15081d1b2eb1e969289e415ef622681b8f5a67bf4e5ca0ec4c069c46f"
V27_REQUEST_SHA256 = "cf38eb803ab21672fc5fb8e43b35de87a2810021bbf3fa8482e135f884d15dbe"
V27_EFFECTIVE_SHA256 = "286696ba4427a6666418a8f325f9dc020affd5f8f45f2282a280e52024e5d7a5"
V27_DESIGN_REVIEW_SHA256 = "e75b36e379795346b41b465b1faf63ec774bd41a74dbd1afbdc1d596ff93424e"
ACQUISITION_ACCEPTANCE_PATH = None
ACQUISITION_ACCEPTANCE_SHA256 = None
EXECUTION_ACTIVATION_SHA256 = None
ACQUISITION_RUN_ID = None
LAUNCHER_PREFLIGHT_BUNDLE = None
V9_HANDOFF_PATH = None
V9_HANDOFF_SHA256 = None
V9_RUN_GATE_SHA256 = None

V9_DESIGN_REQUEST_SHA256 = "b2661ff48f972cbacc570060f6fc7ee22cd2b443281d0ecb5176027410788c40"
V9_HANDOFF_FD = 5
V9_HANDOFF_CAP = 1_048_576
V9_IMPLEMENTATION_PATHS = (
    "services/api/scripts/run_pmo1_phase_b_stdlib_manifest_acquisition_v1.py",
    "services/api/scripts/supervise_pmo1_phase_b_stdlib_manifest_acquisition_v1.py",
    "services/api/tests/test_run_pmo1_phase_b_stdlib_manifest_acquisition_v1.py",
    "services/api/tests/test_supervise_pmo1_phase_b_stdlib_manifest_acquisition_v1.py",
)
V9_PREDECESSOR_HASHES = {
    "services/api/scripts/run_pmo1_phase_b_stdlib_manifest_acquisition_v1.py": "89139e378fbe49221234604faa450dafba576039414165219a343a2777876bdd",
    "services/api/scripts/supervise_pmo1_phase_b_stdlib_manifest_acquisition_v1.py": "0c74b91cf7adbca227129800e566a2cb55c2ff229ce0221c13a6fb89f57ab238",
    "services/api/tests/test_run_pmo1_phase_b_stdlib_manifest_acquisition_v1.py": "6b20f1536132634d649034b61eac0654be431c64bfc5a9c32ced1169d4631e79",
    "services/api/tests/test_supervise_pmo1_phase_b_stdlib_manifest_acquisition_v1.py": "bf2fa8cd0937990c08c6f007d9aa6f97507f64b65e360817a284ca8fe469f95d",
}
V9_LINEAGE = {
    "v26_effective_sha256": "f8ec08c025d569afec2e024cc9958c6836e0c3931ffbb067f7f41408a9c6e6d4",
    "v27_effective_sha256": "286696ba4427a6666418a8f325f9dc020affd5f8f45f2282a280e52024e5d7a5",
    "v28_v1_request_sha256": "2ee5cd836019211d2183e99f2a9ff87dd1a91dcdb00f67644ee5345c219dc5c3",
    "v28_v1_review_sha256": "e955a48d3640afbfa33f845b887fb71d7b3c7245249e2dd457db98d8c44cb8aa",
    "v28_v2_request_sha256": "9b64d6a491cec49327c545eadfd9a8709aeee837a3d16f5fb82373a1c056fe36",
    "v28_v2_review_sha256": "9181cc6da75c39fdc5d79ff5cdf020cdb95c5a1f50e9beac9a23fabdfd967afc",
    "v28_v3_request_sha256": "2c7032b8f7e0e39344b93a3ed1f380b6979d9f59e9d7c68ad3d418e1adcc6845",
    "v28_v3_review_sha256": "cac3c0f61f5720cdd7ab74ece7feea88877af9c7348d6c2eb7cafb5944be8ef8",
    "v28_v4_request_sha256": "ae1e69d4f600ee6cd2448f4998585b7c5ef5bcb80d6154bd2df6e39b1619a51e",
    "v28_v4_review_sha256": "49e810a414e74714974d566c73248d17c61f6b21966071582a59bd307cda9615",
    "v28_v5_request_sha256": "41b2221ba7595bf112ed9427b4ef25a76221d5a7f260592b3e0de094edabad83",
    "v28_v5_review_sha256": "6854e6f2a0a7d6b5383df6976a102c7c378e558bb001e0760377e7cdd1045987",
    "v28_v6_request_sha256": "ace58d0d18a2078bff23c23c79da1805b2f287350d6ef60289ae7a0ac79e94a1",
    "v28_v6_review_sha256": "6343b10cf85d52a3c7a937cc5fedcfa48f2bf8f63dc44a7598f1f14de22e6778",
    "v28_v7_request_sha256": "9b451b2a51ccc9da244f94a4f10e390e926199ec49416ef32fa52294322cb792",
    "v28_v7_review_sha256": "3676557ef80d7bca9839bbe101820e6c3b3c7ded827bcb87c973984d8644cd01",
    "v28_v8_request_sha256": "482ae5dbf58b633c2fe8f9b0cd80eec81f01e8c7314b791e6dd69e04c85956ab",
    "v28_v8_review_sha256": "1eb25f3ffa20cf72c76dab87fa859a481bce643217d399e05d91cabd2216c3a5",
    "v28_v9_request_sha256": V9_DESIGN_REQUEST_SHA256,
}

V14_HANDOFF_CAP = 1_048_576
V14_LINEAGE = {
    "v26_effective_sha256": "f8ec08c025d569afec2e024cc9958c6836e0c3931ffbb067f7f41408a9c6e6d4",
    "v27_effective_sha256": "286696ba4427a6666418a8f325f9dc020affd5f8f45f2282a280e52024e5d7a5",
    "v28_v10_request_sha256": "f31a8a3d9b02cb02e222d2daca70117a5c9dd2d59ba1c34a5f3102fca4bb2867",
    "v28_v10_review_sha256": "9636eb88fe3545b2586f8329fe920a2c56df0784d9cb7cc376e499bb10a47fe6",
    "v28_v11_request_sha256": "cb3ace2a5b3fde01680e16e81863dbb9a518c0c10c25b3e980cdf5f78526148e",
    "v28_v11_review_sha256": "b82697965244489666b81cc537333c15ec93f9e0f1091794edc064a20aea9f40",
    "v28_v12_request_sha256": "3a7b217acb11ba7d6d526fdc9049905a764d91e1d997f01aa779a2b999b96501",
    "v28_v12_review_sha256": "654d31bed6305ff41ec2cf589343c87599663aa7eb8b9045c31bf3e26d19060d",
    "v28_v13_request_sha256": "57a73158f93102ee8039137bb94c304e25ad3afaf274180a40af9b3d8b127ed4",
    "v28_v13_review_sha256": "7ada158787aca21e4f42f21f164a0921bdb7219466629b9071c613d19a93bc4d",
    "v28_v1_request_sha256": "2ee5cd836019211d2183e99f2a9ff87dd1a91dcdb00f67644ee5345c219dc5c3",
    "v28_v1_review_sha256": "e955a48d3640afbfa33f845b887fb71d7b3c7245249e2dd457db98d8c44cb8aa",
    "v28_v2_request_sha256": "9b64d6a491cec49327c545eadfd9a8709aeee837a3d16f5fb82373a1c056fe36",
    "v28_v2_review_sha256": "9181cc6da75c39fdc5d79ff5cdf020cdb95c5a1f50e9beac9a23fabdfd967afc",
    "v28_v3_request_sha256": "2c7032b8f7e0e39344b93a3ed1f380b6979d9f59e9d7c68ad3d418e1adcc6845",
    "v28_v3_review_sha256": "cac3c0f61f5720cdd7ab74ece7feea88877af9c7348d6c2eb7cafb5944be8ef8",
    "v28_v4_request_sha256": "ae1e69d4f600ee6cd2448f4998585b7c5ef5bcb80d6154bd2df6e39b1619a51e",
    "v28_v4_review_sha256": "49e810a414e74714974d566c73248d17c61f6b21966071582a59bd307cda9615",
    "v28_v5_request_sha256": "41b2221ba7595bf112ed9427b4ef25a76221d5a7f260592b3e0de094edabad83",
    "v28_v5_review_sha256": "6854e6f2a0a7d6b5383df6976a102c7c378e558bb001e0760377e7cdd1045987",
    "v28_v6_request_sha256": "ace58d0d18a2078bff23c23c79da1805b2f287350d6ef60289ae7a0ac79e94a1",
    "v28_v6_review_sha256": "6343b10cf85d52a3c7a937cc5fedcfa48f2bf8f63dc44a7598f1f14de22e6778",
    "v28_v7_request_sha256": "9b451b2a51ccc9da244f94a4f10e390e926199ec49416ef32fa52294322cb792",
    "v28_v7_review_sha256": "3676557ef80d7bca9839bbe101820e6c3b3c7ded827bcb87c973984d8644cd01",
    "v28_v8_request_sha256": "482ae5dbf58b633c2fe8f9b0cd80eec81f01e8c7314b791e6dd69e04c85956ab",
    "v28_v8_review_sha256": "1eb25f3ffa20cf72c76dab87fa859a481bce643217d399e05d91cabd2216c3a5",
    "v28_v9_request_sha256": "b2661ff48f972cbacc570060f6fc7ee22cd2b443281d0ecb5176027410788c40",
    "v28_v9_review_sha256": "74b548f2323a71ab765ef7eac13b21faf4185dff162ae6c30407d4238b3836bc",
}

V16_HANDOFF_CAP = 1_048_576
V16_LINEAGE = dict(V14_LINEAGE)

V34_DESIGN_REQUEST_SHA256 = "838c634bb72376e04f0178f6a13a565ec89947b340409105c30bd32ff93c8b79"
V34_DESIGN_REVIEW_SHA256 = "d00057d0e9763737fe491d3f557435e13f9eae0acb6a96c3fea520a4bbd4cd74"
V34_EFFECTIVE_CONTRACT_SHA256 = "954d3aac08f35d4e9b02af2503ec0a0d0220481f6ad8a6719abc225c8a0c8dde"
V34_COVERAGE_MANIFEST_SHA256 = "ac434ed904d9c5ddd030b5b5ca6d85299dd8ccd1972d22ea43de58f8d9eb89d5"
V34_DELTA_COVERAGE_SHA256 = "effc33f903e2150b0aaa307ef6f12b8ca77bdf3a3407dcee8b5ba2563d1cfcc5"
V34_RUN_ID_DOMAIN = "PMO1B_V28_V34_MANIFEST_ACQUISITION"

V38_DESIGN_REQUEST_SHA256 = "e73b981569d61f913fff38b6fd7271101f6791d66e9ff8ed7178da88bfafec63"
V38_DESIGN_REVIEW_SHA256 = "0bfc15b8296493213152c034d15206b739350bef3314f6804e0cc190d1c60d2a"
V38_CONSTRUCTION_ACCEPTANCE_SHA256 = "320b0454f41ca20889a917b18914414a009d3cd830784caa1608de0161958f12"
V38_EFFECTIVE_CONTRACT_SHA256 = "84e929eee53423730125c3e6e8697d855ddc70cd7e7f43f8df2d95ff6c214028"
V38_COVERAGE_MANIFEST_SHA256 = "ac434ed904d9c5ddd030b5b5ca6d85299dd8ccd1972d22ea43de58f8d9eb89d5"
V38_DELTA_COVERAGE_SHA256 = "81d68fc4b4e168e9299cddb81e1827e5bdf4c57b562b92ef7a8740895491c53d"
V38_RUN_ID_DOMAIN = "PMO1B_V28_V38_MANIFEST_ACQUISITION"

_SHA = re.compile(r"[0-9a-f]{64}\Z")
_MODULE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*\Z")


class ManifestKernelError(ValueError):
    pass


@dataclass(frozen=True)
class ModuleRecord:
    module_name: str
    origin_category: str
    loader_category: str | None = None
    normalized_origin: str | None = None
    is_package: bool = False
    package_search_locations: tuple[str, ...] = ()
    module_file: str | None = None
    cached_file: str | None = None
    loader_file: str | None = None
    module_file_present: bool = False
    cached_file_present: bool = False


@dataclass(frozen=True)
class PathEvidence:
    requested_path: str
    real_path: str
    device: int
    inode: int
    mode: int
    nlink: int
    pre_identity: tuple[int, int, int, int]
    post_identity: tuple[int, int, int, int]
    symlink_seen: bool = False


@dataclass(frozen=True)
class LiveModuleIdentity:
    module: object
    spec: object
    loader: object
    package_locations: object
    loader_state: tuple[str, str | None, str | None]


@dataclass
class ImportMachineryNamespace:
    """Injectable stand-in for the four mutable import state containers."""

    path: object
    meta_path: object
    path_hooks: object
    path_importer_cache: object


@dataclass
class ImportMachinerySnapshot:
    namespace: object
    path: list[object]
    meta_path: list[object]
    path_hooks: list[object]
    path_importer_cache: dict[object, object]
    cache_key_identities: dict[str, object]
    cache_identities: dict[str, object]
    file_finder_states: dict[str, "FileFinderSecurityState"]


@dataclass(frozen=True)
class FileFinderSecurityState:
    finder: object
    state_dict: dict[str, object]
    loaders: list[object]
    loader_entries: tuple[object, ...]
    loader_table: tuple[tuple[str, object], ...]
    path: str
    path_object: object
    path_mtime: int | float
    path_mtime_object: object
    path_cache: set[object]
    path_cache_values: tuple[str, ...]
    path_cache_objects: tuple[object, ...]
    relaxed_path_cache: set[object]
    relaxed_path_cache_values: tuple[str, ...]
    relaxed_path_cache_objects: tuple[object, ...]


class OriginAdapter(Protocol):
    def authenticate_path(self, path: str, *, directory: bool) -> PathEvidence: ...


def _standard_file_finder_hook_state(hook: object) -> tuple[object, tuple[tuple[object, tuple[str, ...]], ...]]:
    if (
        type(hook) is not type(lambda: None)
        or getattr(hook, "__module__", None) not in {"_frozen_importlib_external", "importlib._bootstrap_external"}
        or getattr(hook, "__name__", None) != "path_hook_for_FileFinder"
        or getattr(hook, "__code__", None) is not STANDARD_FILE_FINDER_HOOK.__code__
    ):
        raise ManifestKernelError("path hook is not the exact standard FileFinder hook")
    closure = getattr(hook, "__closure__", None)
    if type(closure) is not tuple or len(closure) != 2:
        raise ManifestKernelError("standard FileFinder hook closure is invalid")
    cells = tuple(cell.cell_contents for cell in closure)
    if cells[0] is not _FILE_FINDER_CLASS or type(cells[1]) is not tuple:
        raise ManifestKernelError("standard FileFinder hook identity is invalid")
    expected = _STANDARD_LOADER_DETAILS
    actual = []
    for item in cells[1]:
        if type(item) is not tuple or len(item) != 2 or type(item[1]) not in {list, tuple}:
            raise ManifestKernelError("standard FileFinder loader details are invalid")
        actual.append((item[0], tuple(item[1])))
    if tuple(actual) != expected:
        raise ManifestKernelError("standard FileFinder loader details changed")
    return cells[0], tuple(actual)


def _file_finder_security_state(path: str, finder: object) -> FileFinderSecurityState:
    try:
        fields = vars(finder)
    except TypeError as exc:
        raise ManifestKernelError("FileFinder state is not inspectable") from exc
    expected_keys = {"_loaders", "path", "_path_mtime", "_path_cache", "_relaxed_path_cache"}
    if set(fields) != expected_keys:
        raise ManifestKernelError("FileFinder has missing or alternate internal state")
    loaders = fields["_loaders"]
    expected_table = tuple(
        (suffix, loader_class)
        for loader_class, suffixes in _STANDARD_LOADER_DETAILS
        for suffix in suffixes
    )
    if type(loaders) is not list or len(loaders) != len(expected_table):
        raise ManifestKernelError("FileFinder loader table length or type changed")
    loader_table = []
    for entry, expected in zip(loaders, expected_table):
        if (
            type(entry) is not tuple
            or len(entry) != 2
            or type(entry[0]) is not str
            or entry[0] != expected[0]
            or entry[1] is not expected[1]
        ):
            raise ManifestKernelError("FileFinder loader table is not the exact approved suffix/class sequence")
        loader_table.append((entry[0], entry[1]))
    finder_path = fields["path"]
    if type(finder_path) is not str or finder_path != path:
        raise ManifestKernelError("FileFinder cache path mismatch")
    mtime = fields["_path_mtime"]
    if type(mtime) not in {int, float} or mtime != mtime:
        raise ManifestKernelError("FileFinder path mtime state is invalid")
    path_cache = fields["_path_cache"]
    relaxed_cache = fields["_relaxed_path_cache"]
    if type(path_cache) is not set or type(relaxed_cache) is not set:
        raise ManifestKernelError("FileFinder cache sets are not exact sets")
    for cache_set in (path_cache, relaxed_cache):
        if any(type(value) is not str or not value or "/" in value or "\x00" in value for value in cache_set):
            raise ManifestKernelError("FileFinder cache set contains an invalid entry")
    path_values = tuple(sorted(path_cache))
    relaxed_values = tuple(sorted(relaxed_cache))
    return FileFinderSecurityState(
        finder,
        fields,
        loaders,
        tuple(loaders),
        tuple(loader_table),
        finder_path,
        finder_path,
        mtime,
        mtime,
        path_cache,
        path_values,
        tuple(next(value for value in path_cache if value == expected) for expected in path_values),
        relaxed_cache,
        relaxed_values,
        tuple(next(value for value in relaxed_cache if value == expected) for expected in relaxed_values),
    )


def _require_file_finder_state(path: str, finder: object, expected: FileFinderSecurityState) -> None:
    current = _file_finder_security_state(path, finder)
    if current.finder is not expected.finder or current.state_dict is not expected.state_dict:
        raise ManifestKernelError("FileFinder object or state dictionary identity changed")
    if current.loaders is not expected.loaders or len(current.loader_entries) != len(expected.loader_entries) or any(
        actual is not prior for actual, prior in zip(current.loader_entries, expected.loader_entries)
    ):
        raise ManifestKernelError("FileFinder loader table identity changed")
    if current.loader_table != expected.loader_table:
        raise ManifestKernelError("FileFinder loader table state changed")
    if current.path_object is not expected.path_object or current.path != expected.path:
        raise ManifestKernelError("FileFinder path identity changed")
    if current.path_mtime_object is not expected.path_mtime_object or current.path_mtime != expected.path_mtime:
        raise ManifestKernelError("FileFinder cache invalidation or path mtime mutation detected")
    for label, current_set, prior_set, current_values, prior_values, current_objects, prior_objects in (
        ("path", current.path_cache, expected.path_cache, current.path_cache_values, expected.path_cache_values, current.path_cache_objects, expected.path_cache_objects),
        ("relaxed", current.relaxed_path_cache, expected.relaxed_path_cache, current.relaxed_path_cache_values, expected.relaxed_path_cache_values, current.relaxed_path_cache_objects, expected.relaxed_path_cache_objects),
    ):
        if current_set is not prior_set or current_values != prior_values or len(current_objects) != len(prior_objects) or any(
            actual is not prior for actual, prior in zip(current_objects, prior_objects)
        ):
            raise ManifestKernelError(f"FileFinder {label} cache state or identity changed")


def _validate_cache_entry(path: object, finder: object) -> FileFinderSecurityState | None:
    if not _canonical_absolute_path(path):
        raise ManifestKernelError("importer cache contains an unapproved path")
    is_zip_entry = path == FIXED_PRELOAD_SYS_PATH[0]
    is_stdlib_directory = any(_component_contained(path, root) for root in STDLIB_ROOTS)
    if not is_zip_entry and not is_stdlib_directory:
        raise ManifestKernelError("importer cache contains an unapproved path")
    if finder is None:
        if not is_zip_entry:
            raise ManifestKernelError("only the fixed stdlib zip entry may cache None")
        return None
    if type(finder) is _FILE_FINDER_CLASS:
        if is_zip_entry:
            raise ManifestKernelError("stdlib zip cache entry cannot use FileFinder")
        return _file_finder_security_state(path, finder)
    raise ManifestKernelError("importer cache contains a custom or null finder")


def _establish_import_machinery(namespace: object) -> ImportMachinerySnapshot:
    path = getattr(namespace, "path", None)
    meta_path = getattr(namespace, "meta_path", None)
    path_hooks = getattr(namespace, "path_hooks", None)
    cache = getattr(namespace, "path_importer_cache", None)
    if type(path) is not list or tuple(path) != FIXED_PRELOAD_SYS_PATH:
        raise ManifestKernelError("sys.path is not the exact fixed preload path")
    expected_meta = (
        importlib.machinery.BuiltinImporter,
        importlib.machinery.FrozenImporter,
        importlib.machinery.PathFinder,
    )
    if type(meta_path) is not list or len(meta_path) != len(expected_meta) or any(
        actual is not expected for actual, expected in zip(meta_path, expected_meta)
    ):
        raise ManifestKernelError("sys.meta_path contains a custom or transient finder")
    if type(path_hooks) is not list or len(path_hooks) != 2 or path_hooks[0] is not zipimport.zipimporter:
        raise ManifestKernelError("sys.path_hooks is not the exact standard hook set")
    _standard_file_finder_hook_state(path_hooks[1])
    path_hooks[1] = STANDARD_FILE_FINDER_HOOK
    if type(cache) is not dict:
        raise ManifestKernelError("sys.path_importer_cache is not an exact dict")
    snapshot = ImportMachinerySnapshot(namespace, path, meta_path, path_hooks, cache, {}, {}, {})
    for cache_path, finder in cache.items():
        finder_state = _validate_cache_entry(cache_path, finder)
        snapshot.cache_key_identities[cache_path] = cache_path
        snapshot.cache_identities[cache_path] = finder
        if finder_state is not None:
            snapshot.file_finder_states[cache_path] = finder_state
    return snapshot


def _checkpoint_import_machinery(snapshot: ImportMachinerySnapshot) -> None:
    namespace = snapshot.namespace
    if (
        getattr(namespace, "path", None) is not snapshot.path
        or getattr(namespace, "meta_path", None) is not snapshot.meta_path
        or getattr(namespace, "path_hooks", None) is not snapshot.path_hooks
        or getattr(namespace, "path_importer_cache", None) is not snapshot.path_importer_cache
    ):
        raise ManifestKernelError("import machinery container identity changed")
    if tuple(snapshot.path) != FIXED_PRELOAD_SYS_PATH:
        raise ManifestKernelError("fixed preload sys.path changed")
    expected_meta = (importlib.machinery.BuiltinImporter, importlib.machinery.FrozenImporter, importlib.machinery.PathFinder)
    if len(snapshot.meta_path) != 3 or any(actual is not expected for actual, expected in zip(snapshot.meta_path, expected_meta)):
        raise ManifestKernelError("approved finder set changed")
    if len(snapshot.path_hooks) != 2 or snapshot.path_hooks[0] is not zipimport.zipimporter or snapshot.path_hooks[1] is not STANDARD_FILE_FINDER_HOOK:
        raise ManifestKernelError("approved path-hook set changed")
    _standard_file_finder_hook_state(snapshot.path_hooks[1])
    for path, finder in snapshot.path_importer_cache.items():
        finder_state = _validate_cache_entry(path, finder)
        if path in snapshot.cache_key_identities and path is not snapshot.cache_key_identities[path]:
            raise ManifestKernelError("importer cache key identity changed")
        if path in snapshot.cache_identities and finder is not snapshot.cache_identities[path]:
            raise ManifestKernelError("importer cache finder identity changed")
        snapshot.cache_key_identities.setdefault(path, path)
        snapshot.cache_identities.setdefault(path, finder)
        if finder_state is not None:
            if path in snapshot.file_finder_states:
                _require_file_finder_state(path, finder, snapshot.file_finder_states[path])
            else:
                snapshot.file_finder_states[path] = finder_state
    if set(snapshot.cache_key_identities) != set(snapshot.path_importer_cache) or set(snapshot.cache_identities) != set(snapshot.path_importer_cache):
        raise ManifestKernelError("importer cache entry was removed")


def _synthetic_import_machinery() -> ImportMachineryNamespace:
    return ImportMachineryNamespace(
        list(FIXED_PRELOAD_SYS_PATH),
        [importlib.machinery.BuiltinImporter, importlib.machinery.FrozenImporter, importlib.machinery.PathFinder],
        [zipimport.zipimporter, STANDARD_FILE_FINDER_HOOK],
        {},
    )


def _loader_security_state(spec: object, expected_name: str) -> tuple[str, str | None, str | None]:
    loader = getattr(spec, "loader", None)
    if type(getattr(spec, "name", None)) is not str or spec.name != expected_name:
        raise ManifestKernelError("module spec name mismatch")
    origin = getattr(spec, "origin", None)
    if origin == "built-in":
        if loader is not importlib.machinery.BuiltinImporter:
            raise ManifestKernelError("builtin loader is not the exact singleton class")
        return ("builtin", None, None)
    if origin == "frozen":
        if loader is not importlib.machinery.FrozenImporter:
            raise ManifestKernelError("frozen loader is not the exact singleton class")
        return ("frozen", None, None)
    exact = {
        importlib.machinery.SourceFileLoader: "source",
        importlib.machinery.SourcelessFileLoader: "bytecode",
        importlib.machinery.ExtensionFileLoader: "extension",
    }
    category = exact.get(type(loader))
    if category is None:
        raise ManifestKernelError("loader class is not exactly admitted")
    try:
        fields = vars(loader)
    except TypeError as exc:
        raise ManifestKernelError("loader state is not inspectable") from exc
    if set(fields) != {"name", "path"} or type(fields["name"]) is not str or type(fields["path"]) is not str:
        raise ManifestKernelError("loader fields are missing or alternate")
    if fields["name"] != expected_name or fields["name"] != spec.name:
        raise ManifestKernelError("loader name mismatch")
    if type(origin) is not str or fields["path"] != origin:
        raise ManifestKernelError("loader path and spec origin mismatch")
    return (category, fields["name"], fields["path"])


def _live_module_identity(module: object, expected_name: str) -> LiveModuleIdentity:
    spec = getattr(module, "__spec__", None)
    if spec is None:
        raise ManifestKernelError("module spec identity is absent")
    loader = getattr(spec, "loader", None)
    if loader is None:
        raise ManifestKernelError("module loader identity is absent")
    state = _loader_security_state(spec, expected_name)
    return LiveModuleIdentity(module, spec, loader, getattr(spec, "submodule_search_locations", None), state)


def _require_live_identity(module_map: dict[str, object], name: str, expected: LiveModuleIdentity) -> None:
    if name not in module_map or module_map[name] is None:
        raise ManifestKernelError("observed module or identity was removed")
    current = _live_module_identity(module_map[name], name)
    if current.module is not expected.module:
        raise ManifestKernelError("observed module object was replaced")
    if current.spec is not expected.spec:
        raise ManifestKernelError("observed module spec object was replaced")
    if current.loader is not expected.loader:
        raise ManifestKernelError("observed module loader object was replaced")
    if current.package_locations is not expected.package_locations:
        raise ManifestKernelError("observed package-location container was replaced")
    if current.loader_state != expected.loader_state:
        raise ManifestKernelError("observed loader security state changed")


class PosixOriginAdapter:
    """Descriptor-backed component authenticator used only after future activation."""

    def authenticate_path(self, path: str, *, directory: bool) -> PathEvidence:
        if not path.startswith("/") or os.path.normpath(path) != path or "//" in path:
            raise ManifestKernelError("noncanonical origin path")
        components = path.split("/")[1:]
        current = os.open("/", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
        symlink_seen = False
        try:
            for index, component in enumerate(components):
                flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC
                if index < len(components) - 1 or directory:
                    flags |= os.O_DIRECTORY
                before = os.fstat(current)
                child = os.open(component, flags, dir_fd=current)
                after = os.fstat(current)
                if (before.st_dev, before.st_ino, before.st_mode, before.st_nlink) != (after.st_dev, after.st_ino, after.st_mode, after.st_nlink):
                    os.close(child); raise ManifestKernelError("parent replaced during component walk")
                os.close(current); current = child
            pre = os.fstat(current)
            post = os.fstat(current)
            identity = (pre.st_dev, pre.st_ino, pre.st_mode, pre.st_nlink)
            return PathEvidence(path, path, pre.st_dev, pre.st_ino, pre.st_mode, pre.st_nlink, identity, (post.st_dev, post.st_ino, post.st_mode, post.st_nlink), symlink_seen)
        except OSError as exc:
            symlink_seen = exc.errno in {40, 62}
            raise ManifestKernelError("descriptor component authentication failed") from exc
        finally:
            try: os.close(current)
            except OSError: pass


def _record_from_module(name: str, module: object) -> ModuleRecord:
    spec = getattr(module, "__spec__", None)
    if spec is None or spec.origin is None:
        raise ManifestKernelError("module lacks exact spec or is a namespace package")
    _live_module_identity(module, name)
    locations = tuple(sorted(spec.submodule_search_locations or ()))
    module_file_present = hasattr(module, "__file__")
    cached_file_present = hasattr(module, "__cached__")
    module_file = getattr(module, "__file__", None)
    cached_file = getattr(module, "__cached__", None)
    if spec.origin == "built-in":
        if spec.loader is not importlib.machinery.BuiltinImporter:
            raise ManifestKernelError("builtin loader mismatch")
        return ModuleRecord(name, "builtin", package_search_locations=locations, module_file=module_file, cached_file=cached_file, module_file_present=module_file_present, cached_file_present=cached_file_present)
    if spec.origin == "frozen":
        if spec.loader is not importlib.machinery.FrozenImporter:
            raise ManifestKernelError("frozen loader mismatch")
        return ModuleRecord(name, "frozen", is_package=bool(locations), package_search_locations=locations, module_file=module_file, cached_file=cached_file, module_file_present=module_file_present, cached_file_present=cached_file_present)
    if type(spec.loader) is importlib.machinery.SourceFileLoader:
        category = "source"
    elif type(spec.loader) is importlib.machinery.SourcelessFileLoader:
        category = "bytecode"
    elif type(spec.loader) is importlib.machinery.ExtensionFileLoader:
        category = "extension"
    else:
        raise ManifestKernelError("unrecognized or namespace loader")
    # Keep loader spellings intact until the descriptor walk proves that no
    # symlink or alternate path spelling was used.
    origin = spec.origin
    loader_file = origin if category == "extension" else None
    return ModuleRecord(name, "stdlib", category, origin, bool(locations), locations, module_file, cached_file, loader_file, module_file_present, cached_file_present)


def discover_records(*, origin_adapter: OriginAdapter, modules: dict[str, object] | None = None, importer: Callable[[str], object] = importlib.import_module, import_machinery: object | None = None) -> tuple[ModuleRecord, ...]:
    module_map = sys.modules if modules is None else modules
    machinery_namespace = sys if import_machinery is None and modules is None else (import_machinery or _synthetic_import_machinery())
    machinery_snapshot = _establish_import_machinery(machinery_namespace)
    _checkpoint_import_machinery(machinery_snapshot)
    preloaded_objects = dict(module_map)
    preloaded_admissible: dict[str, ModuleRecord] = {}
    first_records: dict[str, ModuleRecord] = {}
    first_evidence: dict[str, dict[tuple[str, bool], PathEvidence]] = {}
    live_identities: dict[str, LiveModuleIdentity] = {}
    for name, module in preloaded_objects.items():
        if module is None:
            continue
        try:
            record = _record_from_module(name, module)
            if record.origin_category == "stdlib" and not any(_component_contained(record.normalized_origin or "", root) for root in STDLIB_ROOTS):
                continue
            evidence: dict[tuple[str, bool], PathEvidence] = {}
            preloaded_admissible[name] = _validate_record(record, origin_adapter,evidence)
            first_records[name]=record;first_evidence[name]=evidence
            live_identities[name]=_live_module_identity(module,name)
        except ManifestKernelError:
            continue
    observed_objects=dict(preloaded_objects);new_names:set[str]=set()
    for name in DIRECT_ALLOWLIST:
        module = importer(name)
        _checkpoint_import_machinery(machinery_snapshot)
        if name in preloaded_objects and name not in module_map:
            raise ManifestKernelError("preloaded direct module was removed")
        if modules is not None and name not in module_map:
            module_map[name] = module
        if name not in module_map or module_map[name] is not module:
            raise ManifestKernelError("direct module object identity changed during preload")
        if name not in live_identities:
            direct_record=_record_from_module(name,module);direct_evidence={}
            _validate_record(direct_record,origin_adapter,direct_evidence)
            first_records[name]=direct_record;first_evidence[name]=direct_evidence
            live_identities[name]=_live_module_identity(module,name)
        for observed_name, observed_module in observed_objects.items():
            if observed_name not in module_map:
                raise ManifestKernelError("observed module was removed during preload")
            if module_map[observed_name] is not observed_module:
                raise ManifestKernelError("observed module object was replaced during preload")
        for observed_name, identity in live_identities.items():
            _require_live_identity(module_map,observed_name,identity)
        for new_name in sorted(set(module_map)-set(observed_objects)):
            new_module=module_map[new_name]
            if new_module is None:raise ManifestKernelError("new closure member is null")
            raw_record=_record_from_module(new_name,new_module)
            if raw_record.origin_category=="stdlib" and not any(_component_contained(raw_record.normalized_origin or "",root) for root in STDLIB_ROOTS):raise ManifestKernelError("recognized module origin is outside canonical stdlib roots")
            evidence={};_validate_record(raw_record,origin_adapter,evidence)
            observed_objects[new_name]=new_module;first_records[new_name]=raw_record;first_evidence[new_name]=evidence;live_identities[new_name]=_live_module_identity(new_module,new_name);new_names.add(new_name)
    for name, module in preloaded_objects.items():
        if name not in module_map:
            raise ManifestKernelError("preloaded module was removed during preload")
        if module_map[name] is not module:
            raise ManifestKernelError("preloaded module object was replaced during preload")
    for name, before in preloaded_admissible.items():
        _require_live_identity(module_map,name,live_identities[name])
        evidence={};after = _validate_record(_record_from_module(name, module_map[name]), origin_adapter,evidence)
        if after != before or evidence!=first_evidence[name]:
            raise ManifestKernelError("preloaded module provenance changed during preload")
    post_names = frozenset(module_map)
    closure_names = set(preloaded_admissible) | set(DIRECT_ALLOWLIST) | new_names | set(post_names - set(preloaded_objects))
    for name in tuple(closure_names):
        components = name.split(".")
        for length in range(1, len(components)):
            parent = ".".join(components[:length])
            if parent not in module_map:
                raise ManifestKernelError("transitive closure parent package is missing")
            closure_names.add(parent)
    admitted_names = tuple(sorted(closure_names))
    records = []
    closure_objects = {name: module_map.get(name) for name in admitted_names}
    for name in admitted_names:
        if name not in module_map or module_map[name] is None:
            raise ManifestKernelError("transitive closure member is absent or null")
        record = _record_from_module(name, module_map[name])
        if name not in live_identities:
            live_identities[name]=_live_module_identity(module_map[name],name);first_records[name]=record
        if record.origin_category == "stdlib" and not any(_component_contained(record.normalized_origin or "", root) for root in STDLIB_ROOTS):
            raise ManifestKernelError("recognized module origin is outside canonical stdlib roots")
        evidence={};records.append(_validate_record(record, origin_adapter,evidence))
        if name not in first_evidence:first_evidence[name]=evidence
        if name in first_records and (record!=first_records[name] or evidence!=first_evidence[name]):
            raise ManifestKernelError("closure member authenticated identity changed during discovery")
        _require_live_identity(module_map,name,live_identities[name])
        if module_map.get(name) is not closure_objects[name] or _record_from_module(name, module_map[name]) != record:
            raise ManifestKernelError("closure member identity or provenance changed during inspection")
    for name in admitted_names:_require_live_identity(module_map,name,live_identities[name])
    _checkpoint_import_machinery(machinery_snapshot)
    return tuple(records)


def execute_runtime_launcher(*, origin_adapter: OriginAdapter, records: Iterable[ModuleRecord], acceptance_sha256: str, run_id: str, write: Callable[[int, bytes], int]) -> int:
    raw = construct_manifest(records, acquisition_acceptance_sha256=acceptance_sha256, run_id=run_id, origin_adapter=origin_adapter)
    offset = 0
    while offset < len(raw):
        count = write(1, raw[offset:])
        if type(count) is not int or count <= 0 or count > len(raw) - offset:
            raise ManifestKernelError("invalid launcher output progress")
        offset += count
    return offset


def canonical_bytes(value: object) -> bytes:
    return (
        json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False) + "\n"
    ).encode("ascii")


def sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _parse_v9_canonical(raw: bytes) -> dict[str, object]:
    if type(raw) is not bytes or not 2 <= len(raw) <= V9_HANDOFF_CAP or raw.count(b"\n") != 1 or not raw.endswith(b"\n"):
        raise ManifestKernelError("v9 handoff framing mismatch")
    try:
        value = json.loads(raw.decode("ascii"), object_pairs_hook=_unique_object)
    except (UnicodeDecodeError, json.JSONDecodeError, ManifestKernelError) as exc:
        raise ManifestKernelError("v9 handoff JSON mismatch") from exc
    if type(value) is not dict or canonical_bytes(value) != raw:
        raise ManifestKernelError("v9 handoff is noncanonical")
    return value


def _require_ref(value: object, *, mode: str, path: str) -> None:
    if type(value) is not dict or set(value) != {"mode", "path", "sha256"} or value.get("mode") != mode or value.get("path") != path or type(value.get("sha256")) is not str or _SHA.fullmatch(value["sha256"]) is None:
        raise ManifestKernelError("v9 handoff reference mismatch")


def validate_v9_child_handoff(raw: bytes, *, launcher_sha256: str) -> dict[str, object]:
    document = _parse_v9_canonical(raw)
    expected_keys = {"acquisition", "artifact", "authority", "creation_authority", "execution_activation", "implementation", "lineage", "run_id", "schema_version", "self_sha256", "status"}
    if set(document) != expected_keys or document["artifact"] != "PMO1_PHASE_B_BINDING_PUBLICATION_V28_CHILD_ACTIVATION_HANDOFF_V9" or document["schema_version"] != 1 or document["status"] != "HANDOFF_EVIDENCE_CONSTRUCTED_UNDER_SEPARATE_AUTHORITY_NO_RUN_AUTHORITY":
        raise ManifestKernelError("v9 handoff schema mismatch")
    authority_keys = {"allocation", "deployment", "handoff_creation", "manifest_acquisition_one_attempt", "marker_creation", "network", "orders", "phase_c", "private_data_access", "runtime_execution", "trades"}
    if type(document["authority"]) is not dict or set(document["authority"]) != authority_keys or any(type(value) is not bool or value for value in document["authority"].values()):
        raise ManifestKernelError("v9 handoff authority mismatch")
    acquisition = document["acquisition"]
    if type(acquisition) is not dict or set(acquisition) != {"owner_acceptance", "request", "request_review"}:
        raise ManifestKernelError("v9 acquisition references mismatch")
    _require_ref(acquisition["request"], mode="0644", path="docs/fund/PMO1-phase-B-binding-publication-v28-manifest-acquisition-v9-owner-decision-request.json")
    _require_ref(acquisition["request_review"], mode="0644", path="docs/fund/PMO1-phase-B-binding-publication-v28-manifest-acquisition-v9-owner-decision-request-independent-review.json")
    _require_ref(acquisition["owner_acceptance"], mode="0600", path="services/api/.fund-account-truth/pilot_project_owner_personal_fund/pmo1-phase-b-binding-publication-v28-manifest-acquisition-v9-owner-acceptance.json")
    _require_ref(document["creation_authority"], mode="0600", path="services/api/.fund-account-truth/pilot_project_owner_personal_fund/pmo1-phase-b-binding-publication-v28-child-activation-handoff-creation-v9-owner-acceptance.json")
    _require_ref(document["execution_activation"], mode="0600", path="services/api/.fund-account-truth/pilot_project_owner_personal_fund/pmo1-phase-b-binding-publication-v28-execution-activation-v9.json")
    implementation = document["implementation"]
    if type(implementation) is not dict or set(implementation) != {"clean_review", "current_predecessor_hashes", "v9_hashes"} or implementation["current_predecessor_hashes"] != V9_PREDECESSOR_HASHES:
        raise ManifestKernelError("v9 handoff implementation schema mismatch")
    _require_ref(implementation["clean_review"], mode="0644", path="docs/fund/PMO1-phase-B-binding-publication-v28-child-activation-handoff-v9-implementation-independent-review.json")
    hashes = implementation["v9_hashes"]
    if type(hashes) is not dict or set(hashes) != set(V9_IMPLEMENTATION_PATHS) or any(type(value) is not str or _SHA.fullmatch(value) is None for value in hashes.values()) or hashes[V9_IMPLEMENTATION_PATHS[0]] != launcher_sha256:
        raise ManifestKernelError("v9 launcher implementation hash mismatch")
    if document["lineage"] != V9_LINEAGE:
        raise ManifestKernelError("v9 handoff lineage mismatch")
    if type(document["run_id"]) is not str or _SHA.fullmatch(document["run_id"]) is None or type(document["self_sha256"]) is not str or _SHA.fullmatch(document["self_sha256"]) is None:
        raise ManifestKernelError("v9 handoff identity mismatch")
    normalized = dict(document)
    normalized["self_sha256"] = "0" * 64
    if hashlib.sha256(canonical_bytes(normalized)).hexdigest() != document["self_sha256"]:
        raise ManifestKernelError("v9 handoff normalized self hash mismatch")
    return document


def authenticate_v9_handoff_bytes(
    raw: bytes,
    *,
    launcher_bytes: bytes,
    pre_identity: tuple[int, int, int, int, int],
    post_identity: tuple[int, int, int, int, int],
    access: str = "read_only",
) -> dict[str, object]:
    mode, nlink, size = pre_identity[2], pre_identity[3], pre_identity[4]
    if pre_identity != post_identity or access != "read_only" or not stat.S_ISREG(mode) or stat.S_IMODE(mode) != 0o600 or nlink != 1 or size != len(raw):
        raise ManifestKernelError("v9 handoff descriptor evidence mismatch")
    return validate_v9_child_handoff(raw, launcher_sha256=hashlib.sha256(launcher_bytes).hexdigest())


def read_v9_handoff_fd(fd: int = V9_HANDOFF_FD, launcher_fd: int = 4) -> dict[str, object]:
    if fd != 5 or launcher_fd != 4:
        raise ManifestKernelError("v9 handoff descriptor fallback is forbidden")
    try:
        before = os.fstat(fd)
        if not stat.S_ISREG(before.st_mode) or stat.S_IMODE(before.st_mode) != 0o600 or before.st_nlink != 1 or not 2 <= before.st_size <= V9_HANDOFF_CAP:
            raise ManifestKernelError("v9 handoff descriptor metadata mismatch")
        try:
            os.write(fd, b"")
        except OSError as exc:
            if exc.errno != 9:  # EBADF is the required O_RDONLY result.
                raise ManifestKernelError("v9 handoff access probe failed") from exc
        else:
            raise ManifestKernelError("v9 handoff descriptor is writable")
        raw = bytearray()
        offset = 0
        while offset < before.st_size:
            chunk = os.pread(fd, min(4096, before.st_size - offset), offset)
            if not chunk:
                raise ManifestKernelError("v9 handoff short read")
            raw.extend(chunk)
            offset += len(chunk)
        launcher_before = os.fstat(launcher_fd)
        if not stat.S_ISREG(launcher_before.st_mode) or stat.S_IMODE(launcher_before.st_mode) != 0o755 or launcher_before.st_nlink != 1 or launcher_before.st_size <= 0:
            raise ManifestKernelError("v9 launcher descriptor metadata mismatch")
        launcher_size = launcher_before.st_size
        launcher = bytearray()
        offset = 0
        while offset < launcher_size:
            chunk = os.pread(launcher_fd, min(4096, launcher_size - offset), offset)
            if not chunk:
                raise ManifestKernelError("v9 launcher short read")
            launcher.extend(chunk)
            offset += len(chunk)
        after = os.fstat(fd)
        launcher_after = os.fstat(launcher_fd)
        identity = lambda item: (item.st_dev, item.st_ino, item.st_mode, item.st_nlink, item.st_size)
        if identity(launcher_before) != identity(launcher_after):
            raise ManifestKernelError("v9 launcher descriptor changed during hash")
        return authenticate_v9_handoff_bytes(bytes(raw), launcher_bytes=bytes(launcher), pre_identity=identity(before), post_identity=identity(after))
    finally:
        os.close(fd)


def validate_v14_child_handoff(raw: bytes, *, launcher_sha256: str) -> dict[str, object]:
    document = _parse_v9_canonical(raw)
    expected_keys = {
        "acquisition_acceptance", "acquisition_request", "acquisition_review", "artifact",
        "authority", "creation_authority", "execution_activation", "implementation_hashes",
        "lineage", "run_id", "schema_version", "self_sha256", "status",
    }
    if set(document) != expected_keys:
        raise ManifestKernelError("v14 handoff closed keys mismatch")
    if document["artifact"] != "PMO1_PHASE_B_BINDING_PUBLICATION_V28_CHILD_ACTIVATION_HANDOFF_V14" or document["schema_version"] != 1 or document["status"] != "HANDOFF_EVIDENCE_NO_RUN_AUTHORITY":
        raise ManifestKernelError("v14 handoff fixed field mismatch")
    authority_keys = {
        "allocation", "deployment", "handoff_creation", "manifest_acquisition_one_attempt",
        "marker_creation", "network", "orders", "phase_c", "private_data_access",
        "runtime_execution", "trades",
    }
    if type(document["authority"]) is not dict or set(document["authority"]) != authority_keys or any(type(value) is not bool or value for value in document["authority"].values()):
        raise ManifestKernelError("v14 handoff authority mismatch")
    refs = {
        "acquisition_request": ("0644", "docs/fund/PMO1-phase-B-binding-publication-v28-manifest-acquisition-v14-owner-decision-request.json"),
        "acquisition_review": ("0644", "docs/fund/PMO1-phase-B-binding-publication-v28-manifest-acquisition-v14-owner-decision-request-independent-review.json"),
        "acquisition_acceptance": ("0600", "services/api/.fund-account-truth/pilot_project_owner_personal_fund/pmo1-phase-b-binding-publication-v28-manifest-acquisition-v14-owner-acceptance.json"),
        "creation_authority": ("0600", "services/api/.fund-account-truth/pilot_project_owner_personal_fund/pmo1-phase-b-binding-publication-v28-child-activation-handoff-creation-v14-owner-acceptance.json"),
        "execution_activation": ("0600", "services/api/.fund-account-truth/pilot_project_owner_personal_fund/pmo1-phase-b-binding-publication-v28-execution-activation-v14.json"),
    }
    for key, (mode, path) in refs.items():
        _require_ref(document[key], mode=mode, path=path)
    hashes = document["implementation_hashes"]
    if type(hashes) is not dict or set(hashes) != set(V9_IMPLEMENTATION_PATHS) or any(type(value) is not str or _SHA.fullmatch(value) is None for value in hashes.values()):
        raise ManifestKernelError("v14 implementation hash map mismatch")
    if hashes[V9_IMPLEMENTATION_PATHS[0]] != launcher_sha256:
        raise ManifestKernelError("v14 launcher self hash mismatch")
    if document["lineage"] != V14_LINEAGE:
        raise ManifestKernelError("v14 lineage mismatch")
    if type(document["run_id"]) is not str or _SHA.fullmatch(document["run_id"]) is None:
        raise ManifestKernelError("v14 run-id mismatch")
    normalized = dict(document)
    claimed = normalized.get("self_sha256")
    normalized["self_sha256"] = "0" * 64
    if type(claimed) is not str or hashlib.sha256(canonical_bytes(normalized)).hexdigest() != claimed:
        raise ManifestKernelError("v14 handoff self hash mismatch")
    return document


def authenticate_v14_handoff_bytes(
    raw: bytes, *, launcher_bytes: bytes,
    pre_identity: tuple[int, int, int, int, int],
    post_identity: tuple[int, int, int, int, int], access: str = "read_only",
) -> dict[str, object]:
    if pre_identity != post_identity or access != "read_only":
        raise ManifestKernelError("v14 handoff descriptor changed")
    mode, nlink, size = pre_identity[2], pre_identity[3], pre_identity[4]
    if not stat.S_ISREG(mode) or stat.S_IMODE(mode) != 0o600 or nlink != 1 or size != len(raw) or not 2 <= size <= V14_HANDOFF_CAP:
        raise ManifestKernelError("v14 handoff descriptor metadata mismatch")
    return validate_v14_child_handoff(raw, launcher_sha256=hashlib.sha256(launcher_bytes).hexdigest())


def read_v14_handoff_fd(fd: int = 5, launcher_fd: int = 4) -> dict[str, object]:
    if fd != 5 or launcher_fd != 4:
        raise ManifestKernelError("v14 descriptor fallback is forbidden")
    try:
        before = os.fstat(fd)
        if not stat.S_ISREG(before.st_mode) or stat.S_IMODE(before.st_mode) != 0o600 or before.st_nlink != 1 or not 2 <= before.st_size <= V14_HANDOFF_CAP:
            raise ManifestKernelError("v14 handoff cap or metadata mismatch")
        try:
            os.write(fd, b"")
        except OSError as exc:
            if exc.errno != 9:
                raise ManifestKernelError("v14 handoff access probe failed") from exc
        else:
            raise ManifestKernelError("v14 handoff is writable")
        raw = bytearray()
        for offset in range(0, before.st_size, 4096):
            chunk = os.pread(fd, min(4096, before.st_size - offset), offset)
            if not chunk:
                raise ManifestKernelError("v14 handoff short read")
            raw.extend(chunk)
        launcher_before = os.fstat(launcher_fd)
        if not stat.S_ISREG(launcher_before.st_mode) or stat.S_IMODE(launcher_before.st_mode) != 0o755 or launcher_before.st_nlink != 1 or launcher_before.st_size <= 0:
            raise ManifestKernelError("v14 launcher metadata mismatch")
        launcher = bytearray()
        for offset in range(0, launcher_before.st_size, 4096):
            chunk = os.pread(launcher_fd, min(4096, launcher_before.st_size - offset), offset)
            if not chunk:
                raise ManifestKernelError("v14 launcher short read")
            launcher.extend(chunk)
        after = os.fstat(fd)
        launcher_after = os.fstat(launcher_fd)
        identity = lambda item: (item.st_dev, item.st_ino, item.st_mode, item.st_nlink, item.st_size)
        if identity(launcher_before) != identity(launcher_after):
            raise ManifestKernelError("v14 launcher changed during hash")
        return authenticate_v14_handoff_bytes(bytes(raw), launcher_bytes=bytes(launcher), pre_identity=identity(before), post_identity=identity(after))
    finally:
        os.close(fd)


def validate_v16_child_handoff(
    raw: bytes, *, launcher_sha256: str, event_sink: list[str] | None = None,
) -> dict[str, object]:
    events = event_sink if event_sink is not None else []
    if type(raw) is not bytes or not 2 <= len(raw) <= V16_HANDOFF_CAP:
        raise ManifestKernelError("v16 handoff bounded input mismatch")
    events.append("bounded_read_before_parse")
    document = _parse_v9_canonical(raw)
    events.append("canonical_parse_before_schema")
    expected_keys = {
        "acquisition_acceptance", "acquisition_request", "acquisition_review", "artifact",
        "authority", "creation_authority", "execution_activation", "implementation_hashes",
        "lineage", "run_id", "schema_version", "self_sha256", "status",
    }
    if set(document) != expected_keys:
        raise ManifestKernelError("v16 handoff closed keys mismatch")
    events.append("closed_schema_before_binding")
    if document["artifact"] != "PMO1_PHASE_B_BINDING_PUBLICATION_V28_CHILD_ACTIVATION_HANDOFF_V16" or document["schema_version"] != 1 or document["status"] != "HANDOFF_EVIDENCE_NO_RUN_AUTHORITY":
        raise ManifestKernelError("v16 handoff fixed field mismatch")
    authority_keys = {
        "allocation", "deployment", "handoff_creation", "manifest_acquisition_one_attempt",
        "marker_creation", "network", "orders", "phase_c", "private_data_access",
        "runtime_execution", "trades",
    }
    if type(document["authority"]) is not dict or set(document["authority"]) != authority_keys or any(type(value) is not bool or value for value in document["authority"].values()):
        raise ManifestKernelError("v16 handoff authority mismatch")
    refs = {
        "acquisition_request": ("0644", "docs/fund/PMO1-phase-B-binding-publication-v28-manifest-acquisition-v16-owner-decision-request.json"),
        "acquisition_review": ("0644", "docs/fund/PMO1-phase-B-binding-publication-v28-manifest-acquisition-v16-owner-decision-request-independent-review.json"),
        "acquisition_acceptance": ("0600", "services/api/.fund-account-truth/pilot_project_owner_personal_fund/pmo1-phase-b-binding-publication-v28-manifest-acquisition-v16-owner-acceptance.json"),
        "creation_authority": ("0600", "services/api/.fund-account-truth/pilot_project_owner_personal_fund/pmo1-phase-b-binding-publication-v28-child-activation-handoff-creation-v16-owner-acceptance.json"),
        "execution_activation": ("0600", "services/api/.fund-account-truth/pilot_project_owner_personal_fund/pmo1-phase-b-binding-publication-v28-execution-activation-v16.json"),
    }
    for key, (mode, path) in refs.items():
        _require_ref(document[key], mode=mode, path=path)
    hashes = document["implementation_hashes"]
    if type(hashes) is not dict or set(hashes) != set(V9_IMPLEMENTATION_PATHS) or any(type(value) is not str or _SHA.fullmatch(value) is None for value in hashes.values()):
        raise ManifestKernelError("v16 implementation hash map mismatch")
    if hashes[V9_IMPLEMENTATION_PATHS[0]] != launcher_sha256 or document["lineage"] != V16_LINEAGE:
        raise ManifestKernelError("v16 implementation or lineage mismatch")
    events.append("implementation_and_lineage_binding")
    if type(document["run_id"]) is not str or _SHA.fullmatch(document["run_id"]) is None:
        raise ManifestKernelError("v16 run-id mismatch")
    normalized = dict(document); claimed = normalized.get("self_sha256"); normalized["self_sha256"] = "0" * 64
    if type(claimed) is not str or hashlib.sha256(canonical_bytes(normalized)).hexdigest() != claimed:
        raise ManifestKernelError("v16 handoff self hash mismatch")
    events.append("self_hash_terminal")
    return document


def validate_v16_launcher_binding(
    raw: bytes, *, launcher_bytes: bytes,
    pre_identity: tuple[int, int, int, int, int],
    post_identity: tuple[int, int, int, int, int],
    expected_implementation_hashes: Mapping[str, str] | None = None,
    event_sink: list[str] | None = None,
) -> dict[str, object]:
    """Pure descriptor/content binding used by the contained v16 probes."""
    if pre_identity != post_identity:
        raise ManifestKernelError("v16 launcher descriptor replacement")
    mode, nlink, size = pre_identity[2], pre_identity[3], pre_identity[4]
    if (not stat.S_ISREG(mode) or stat.S_IMODE(mode) != 0o755 or nlink != 1
            or size != len(launcher_bytes) or size <= 0):
        raise ManifestKernelError("v16 launcher descriptor metadata mismatch")
    if event_sink is not None:
        event_sink.append("launcher_metadata_before_handoff")
    document = validate_v16_child_handoff(
        raw, launcher_sha256=hashlib.sha256(launcher_bytes).hexdigest(),
        event_sink=event_sink,
    )
    if expected_implementation_hashes is not None and document["implementation_hashes"] != dict(expected_implementation_hashes):
        raise ManifestKernelError("v16 reviewed implementation hash binding mismatch")
    return document


def authenticate_v16_handoff_bytes(
    raw: bytes, *, launcher_bytes: bytes,
    pre_identity: tuple[int, int, int, int, int],
    post_identity: tuple[int, int, int, int, int], access: str = "read_only",
) -> dict[str, object]:
    if pre_identity != post_identity or access != "read_only":
        raise ManifestKernelError("v16 handoff descriptor changed")
    mode, nlink, size = pre_identity[2], pre_identity[3], pre_identity[4]
    if not stat.S_ISREG(mode) or stat.S_IMODE(mode) != 0o600 or nlink != 1 or size != len(raw) or not 2 <= size <= V16_HANDOFF_CAP:
        raise ManifestKernelError("v16 handoff descriptor metadata mismatch")
    return validate_v16_child_handoff(raw, launcher_sha256=hashlib.sha256(launcher_bytes).hexdigest())


def read_v16_handoff_fd(fd: int = 5, launcher_fd: int = 4) -> dict[str, object]:
    if fd != 5 or launcher_fd != 4:
        raise ManifestKernelError("v16 descriptor fallback is forbidden")
    try:
        before = os.fstat(fd)
        if not stat.S_ISREG(before.st_mode) or stat.S_IMODE(before.st_mode) != 0o600 or before.st_nlink != 1 or not 2 <= before.st_size <= V16_HANDOFF_CAP:
            raise ManifestKernelError("v16 handoff cap or metadata mismatch")
        try:
            os.write(fd, b"")
        except OSError as exc:
            if exc.errno != 9:
                raise ManifestKernelError("v16 handoff access probe failed") from exc
        else:
            raise ManifestKernelError("v16 handoff must be read-only")
        raw = bytearray()
        for offset in range(0, before.st_size, 4096):
            chunk = os.pread(fd, min(4096, before.st_size - offset), offset)
            if not chunk: raise ManifestKernelError("v16 handoff short read")
            raw.extend(chunk)
        launcher_before = os.fstat(launcher_fd)
        if not stat.S_ISREG(launcher_before.st_mode) or stat.S_IMODE(launcher_before.st_mode) != 0o755 or launcher_before.st_nlink != 1 or launcher_before.st_size <= 0:
            raise ManifestKernelError("v16 launcher metadata mismatch")
        launcher = bytearray()
        for offset in range(0, launcher_before.st_size, 4096):
            chunk = os.pread(launcher_fd, min(4096, launcher_before.st_size - offset), offset)
            if not chunk: raise ManifestKernelError("v16 launcher short read")
            launcher.extend(chunk)
        identity = lambda item: (item.st_dev, item.st_ino, item.st_mode, item.st_nlink, item.st_size)
        return authenticate_v16_handoff_bytes(bytes(raw), launcher_bytes=bytes(launcher), pre_identity=identity(before), post_identity=identity(os.fstat(fd)))
    finally:
        os.close(fd)


def _component_contained(path: str, root: str) -> bool:
    if not _canonical_absolute_path(path) or not _canonical_absolute_path(root):
        return False
    path_parts = tuple(path.split("/")[1:])
    root_parts = tuple(root.split("/")[1:])
    return len(path_parts) >= len(root_parts) and path_parts[: len(root_parts)] == root_parts


def _canonical_absolute_path(path: object) -> bool:
    return (
        type(path) is str
        and path.startswith("/")
        and "\\" not in path
        and "\x00" not in path
        and "//" not in path
        and os.path.normpath(path) == path
        and all(part not in {"", ".", ".."} for part in path.split("/")[1:])
    )


def _authenticate_stdlib_path(adapter: OriginAdapter, path: str, *, directory: bool, roots: tuple[str, ...] = STDLIB_ROOTS, evidence_sink: dict[tuple[str, bool], PathEvidence] | None = None) -> str:
    if not _canonical_absolute_path(path):
        raise ManifestKernelError("noncanonical origin path")
    evidence = adapter.authenticate_path(path, directory=directory)
    if evidence.requested_path != path or not _canonical_absolute_path(evidence.real_path):
        raise ManifestKernelError("origin adapter changed requested identity")
    if evidence.symlink_seen or evidence.pre_identity != evidence.post_identity:
        raise ManifestKernelError("path replaced or traversed through symlink")
    expected_type = stat.S_ISDIR if directory else stat.S_ISREG
    if not expected_type(evidence.mode) or evidence.nlink != 1:
        raise ManifestKernelError("path type or link count is not admitted")
    if evidence.pre_identity[:2] != (evidence.device, evidence.inode):
        raise ManifestKernelError("descriptor/path identity mismatch")
    if not any(_component_contained(evidence.real_path, root) for root in roots):
        raise ManifestKernelError("resolved path escapes authenticated roots")
    if evidence_sink is not None:
        key=(path,directory)
        if key in evidence_sink and evidence_sink[key]!=evidence:
            raise ManifestKernelError("path evidence changed within one inspection")
        evidence_sink[key]=evidence
    return evidence.real_path


def _validate_record(record: ModuleRecord, adapter: OriginAdapter | None, evidence_sink: dict[tuple[str, bool], PathEvidence] | None = None) -> ModuleRecord:
    if not _MODULE.fullmatch(record.module_name):
        raise ManifestKernelError("invalid module name")
    if record.origin_category in {"builtin", "frozen"}:
        if record.loader_category is not None or record.normalized_origin is not None or record.loader_file is not None:
            raise ManifestKernelError("baseline record carries loader fields")
        if type(record.is_package) is not bool:
            raise ManifestKernelError("is_package must be an exact bool")
        if record.origin_category == "builtin":
            if record.module_file_present or record.cached_file_present or record.module_file is not None or record.cached_file is not None or record.package_search_locations or record.is_package:
                raise ManifestKernelError("builtin record carries forbidden live provenance")
            return record
        if tuple(sorted(set(record.package_search_locations))) != record.package_search_locations or bool(record.package_search_locations) != record.is_package:
            raise ManifestKernelError("frozen package locations mismatch")
        if any((record.module_file, record.cached_file, record.package_search_locations)) and adapter is None:
            raise ManifestKernelError("frozen provenance authentication adapter is required")
        authenticated_file = _authenticate_stdlib_path
        if record.module_file_present and record.module_file is None or record.cached_file_present and record.cached_file is None:
            raise ManifestKernelError("frozen live provenance is null")
        module_file = authenticated_file(adapter, record.module_file, directory=False, roots=(STDLIB_ROOTS[0],),evidence_sink=evidence_sink) if record.module_file is not None else None
        cached_file = authenticated_file(adapter, record.cached_file, directory=False, roots=(STDLIB_ROOTS[0],),evidence_sink=evidence_sink) if record.cached_file is not None else None
        locations = tuple(authenticated_file(adapter, item, directory=True, roots=(STDLIB_ROOTS[0],),evidence_sink=evidence_sink) for item in record.package_search_locations)
        return ModuleRecord(record.module_name, "frozen", is_package=record.is_package, package_search_locations=locations, module_file=module_file, cached_file=cached_file, module_file_present=record.module_file_present, cached_file_present=record.cached_file_present)
    if record.origin_category != "stdlib":
        raise ManifestKernelError("origin category is not admitted")
    if record.loader_category not in {"source", "bytecode", "extension"}:
        raise ManifestKernelError("loader category is not admitted")
    if type(record.is_package) is not bool:
        raise ManifestKernelError("is_package must be an exact bool")
    if adapter is None:
        raise ManifestKernelError("stdlib origin authentication adapter is required")
    if not isinstance(record.normalized_origin, str) or not record.normalized_origin.startswith("/"):
        raise ManifestKernelError("stdlib origin must be absolute")
    roots = (STDLIB_ROOTS[1],) if record.loader_category == "extension" else (STDLIB_ROOTS[0],)
    origin = _authenticate_stdlib_path(adapter, record.normalized_origin, directory=False, roots=roots,evidence_sink=evidence_sink)
    authenticated_files = {record.normalized_origin: origin}
    for candidate in (record.module_file, record.cached_file, record.loader_file):
        if candidate is not None and candidate not in authenticated_files:
            authenticated_files[candidate] = _authenticate_stdlib_path(adapter, candidate, directory=False, roots=roots,evidence_sink=evidence_sink)
    if tuple(sorted(set(record.package_search_locations))) != record.package_search_locations:
        raise ManifestKernelError("package locations must be sorted and unique")
    package_locations = tuple(_authenticate_stdlib_path(adapter, location, directory=True, roots=roots,evidence_sink=evidence_sink) for location in record.package_search_locations)
    if bool(record.package_search_locations) != record.is_package:
        raise ManifestKernelError("package locations disagree with package flag")
    if record.loader_category == "source" and (record.module_file is None or authenticated_files[record.module_file] != origin):
        raise ManifestKernelError("source loader module file and origin disagree")
    if record.loader_category == "source" and record.loader_file is not None:
        raise ManifestKernelError("source loader carries extension provenance")
    if record.loader_category == "source" and record.cached_file is not None:
        cached = authenticated_files[record.cached_file]
        if cached == origin or not cached.endswith(".pyc"):
            raise ManifestKernelError("source loader cache relationship mismatch")
    if record.loader_category == "bytecode" and (record.module_file is None or authenticated_files[record.module_file] != origin):
        raise ManifestKernelError("bytecode module file and origin disagree")
    if record.loader_category == "bytecode" and record.cached_file is not None and authenticated_files[record.cached_file] != origin:
        raise ManifestKernelError("bytecode cache and origin disagree")
    if record.loader_category == "bytecode" and record.loader_file is not None:
        raise ManifestKernelError("bytecode loader carries extension provenance")
    if record.loader_category == "extension" and (record.loader_file is None or authenticated_files[record.loader_file] != origin or record.module_file is None or authenticated_files[record.module_file] != origin):
        raise ManifestKernelError("extension loader file and origin disagree")
    if record.loader_category == "extension" and (record.cached_file is not None or record.package_search_locations or record.is_package):
        raise ManifestKernelError("extension loader carries Python cache provenance")
    return ModuleRecord(record.module_name, record.origin_category, record.loader_category, origin, record.is_package, package_locations, record.module_file, record.cached_file, record.loader_file, record.module_file_present, record.cached_file_present)


def construct_manifest(
    records: Iterable[ModuleRecord], *, acquisition_acceptance_sha256: str, run_id: str,
    origin_adapter: OriginAdapter | None = None,
) -> bytes:
    if not _SHA.fullmatch(acquisition_acceptance_sha256) or not _SHA.fullmatch(run_id):
        raise ManifestKernelError("invalid governed identity")
    ordered = sorted(records, key=lambda item: item.module_name)
    if [item.module_name for item in ordered] != sorted(set(item.module_name for item in ordered)):
        raise ManifestKernelError("duplicate module name")
    ordered = [_validate_record(record, origin_adapter) for record in ordered]
    baseline = [
        {"module_name": item.module_name, "origin_category": item.origin_category}
        for item in ordered
        if item.origin_category in {"builtin", "frozen"}
    ]
    dependencies = [
        {
            "is_package": item.is_package,
            "loader_category": item.loader_category,
            "module_name": item.module_name,
            "normalized_origin": item.normalized_origin,
            "origin_category": item.origin_category,
            "package_search_locations": list(item.package_search_locations),
        }
        for item in ordered
        if item.origin_category == "stdlib"
    ]
    payload = {
        "acquisition_acceptance_sha256": acquisition_acceptance_sha256,
        "artifact": ARTIFACT,
        "baseline_entries": baseline,
        "dependency_entries": dependencies,
        "direct_allowlist": list(DIRECT_ALLOWLIST),
        "python_executable_sha256": PYTHON_EXECUTABLE_SHA256,
        "python_version": PYTHON_VERSION,
        "run_id": run_id,
        "schema_version": SCHEMA_VERSION,
        "status": "completed_pending_independent_review",
        "stdlib_roots": list(STDLIB_ROOTS),
    }
    return canonical_bytes(payload)


def validate_direct_allowlist(imported_names: Sequence[str]) -> None:
    if tuple(imported_names) != DIRECT_ALLOWLIST:
        raise ManifestKernelError("direct allowlist mismatch")


def validate_launcher_preflight(bundle: dict[str, object]) -> None:
    if set(bundle)!={"acceptance_bytes","acceptance_sha256","execution_activation_bytes","execution_activation_sha256","implementation_hashes","implementation_review_sha256","run_id"}:raise ManifestKernelError("launcher preflight keys mismatch")
    for bytes_key,hash_key in (("acceptance_bytes","acceptance_sha256"),("execution_activation_bytes","execution_activation_sha256")):
        raw=bundle[bytes_key]
        if type(raw) is not bytes or hashlib.sha256(raw).hexdigest()!=bundle[hash_key]:raise ManifestKernelError("launcher preflight hash mismatch")
        try:value=json.loads(raw.decode("ascii"),object_pairs_hook=lambda pairs:_unique_object(pairs))
        except Exception as exc:raise ManifestKernelError("launcher preflight JSON mismatch") from exc
        if raw!=canonical_bytes(value):raise ManifestKernelError("launcher preflight noncanonical")
    acceptance=json.loads(bundle["acceptance_bytes"]);execution=json.loads(bundle["execution_activation_bytes"])
    governance={"v26_effective_sha256","v26_request_sha256","v26_review_sha256","v27_design_review_sha256","v27_effective_sha256","v27_request_sha256"}
    acceptance_keys={"artifact","authority","bootstrap_implementation_hashes","bootstrap_implementation_review_sha256","consumed_marker_path","request_review_sha256","request_sha256","run_id","schema_version","status",*governance}
    execution_keys={"artifact","authority","acceptance_sha256","implementation_hashes","implementation_review_sha256","request_review_sha256","request_sha256","run_id","schema_version","status"}
    if set(acceptance)!=acceptance_keys or acceptance.get("artifact")!="PMO1_phase_B_binding_publication_v27_stdlib_manifest_acquisition_owner_acceptance" or acceptance.get("schema_version")!="1.0" or acceptance.get("status")!="accepted_for_one_initial_runtime_attempt_and_same_consumed_attempt_verification_recovery":raise ManifestKernelError("launcher acceptance schema mismatch")
    if set(execution)!=execution_keys or execution.get("artifact")!="PMO1_phase_B_binding_publication_v27_stdlib_manifest_acquisition_execution_activation" or execution.get("schema_version")!="1.0" or execution.get("status")!="accepted_for_exactly_one_v27_manifest_acquisition_attempt":raise ManifestKernelError("launcher activation schema mismatch")
    if set(bundle["implementation_hashes"])!={"services/api/scripts/run_pmo1_phase_b_stdlib_manifest_acquisition_v1.py","services/api/scripts/supervise_pmo1_phase_b_stdlib_manifest_acquisition_v1.py","services/api/tests/test_run_pmo1_phase_b_stdlib_manifest_acquisition_v1.py","services/api/tests/test_supervise_pmo1_phase_b_stdlib_manifest_acquisition_v1.py"}:raise ManifestKernelError("launcher implementation map mismatch")
    if bundle["acceptance_sha256"]!=ACQUISITION_ACCEPTANCE_SHA256 or bundle["execution_activation_sha256"]!=EXECUTION_ACTIVATION_SHA256 or bundle["run_id"]!=ACQUISITION_RUN_ID:raise ManifestKernelError("launcher fixed binding mismatch")
    if acceptance.get("run_id")!=ACQUISITION_RUN_ID or acceptance.get("bootstrap_implementation_hashes")!=bundle["implementation_hashes"] or acceptance.get("bootstrap_implementation_review_sha256")!=bundle["implementation_review_sha256"]:raise ManifestKernelError("launcher acceptance mismatch")
    if execution.get("acceptance_sha256")!=ACQUISITION_ACCEPTANCE_SHA256 or execution.get("implementation_hashes")!=bundle["implementation_hashes"] or execution.get("implementation_review_sha256")!=bundle["implementation_review_sha256"] or execution.get("run_id")!=ACQUISITION_RUN_ID:raise ManifestKernelError("launcher activation mismatch")


def v34_evidence_identity() -> dict[str, object]:
    """Return the reviewed v34 evidence identity without granting run authority."""
    return {
        "authority_constants": {
            "acquisition_acceptance": ACQUISITION_ACCEPTANCE_SHA256,
            "activation": EXECUTION_ACTIVATION_SHA256,
            "run_id": ACQUISITION_RUN_ID,
        },
        "coverage_manifest_sha256": V34_COVERAGE_MANIFEST_SHA256,
        "delta_coverage_sha256": V34_DELTA_COVERAGE_SHA256,
        "design_request_sha256": V34_DESIGN_REQUEST_SHA256,
        "design_review_sha256": V34_DESIGN_REVIEW_SHA256,
        "effective_contract_sha256": V34_EFFECTIVE_CONTRACT_SHA256,
        "run_id_domain": V34_RUN_ID_DOMAIN,
    }


def validate_v34_launcher_evidence(value: object) -> dict[str, object]:
    """Authenticate the pure v34 binding consumed by synthetic launcher tests."""
    expected = v34_evidence_identity()
    if type(value) is not dict or set(value) != set(expected):
        raise ManifestKernelError("v34 launcher evidence schema mismatch")
    if value != expected:
        raise ManifestKernelError("v34 launcher evidence binding mismatch")
    if any(item is not None for item in value["authority_constants"].values()):
        raise ManifestKernelError("v34 launcher evidence unexpectedly grants authority")
    return dict(value)


def v38_evidence_identity() -> dict[str, object]:
    """Return the accepted v38 implementation boundary without run authority."""
    return {
        "authority_constants": {
            "acquisition_acceptance": ACQUISITION_ACCEPTANCE_SHA256,
            "activation": EXECUTION_ACTIVATION_SHA256,
            "run_id": ACQUISITION_RUN_ID,
        },
        "construction_acceptance_sha256": V38_CONSTRUCTION_ACCEPTANCE_SHA256,
        "coverage_manifest_sha256": V38_COVERAGE_MANIFEST_SHA256,
        "delta_coverage_sha256": V38_DELTA_COVERAGE_SHA256,
        "design_request_sha256": V38_DESIGN_REQUEST_SHA256,
        "design_review_sha256": V38_DESIGN_REVIEW_SHA256,
        "effective_contract_sha256": V38_EFFECTIVE_CONTRACT_SHA256,
        "run_id_domain": V38_RUN_ID_DOMAIN,
    }


def validate_v38_launcher_evidence(value: object) -> dict[str, object]:
    expected = v38_evidence_identity()
    if type(value) is not dict or set(value) != set(expected):
        raise ManifestKernelError("v38 launcher evidence schema mismatch")
    if value != expected:
        raise ManifestKernelError("v38 launcher evidence binding mismatch")
    if any(item is not None for item in value["authority_constants"].values()):
        raise ManifestKernelError("v38 launcher evidence unexpectedly grants authority")
    return dict(value)


def _unique_object(pairs):
    result={}
    for key,value in pairs:
        if key in result:raise ManifestKernelError("duplicate key")
        result[key]=value
    return result


def main() -> int:
    try:
        handoff = read_v16_handoff_fd()
    except (OSError, ManifestKernelError) as exc:
        raise SystemExit("dormant: exact v16 fd5 activation handoff is absent or invalid") from exc
    origin_adapter = PosixOriginAdapter()
    records = discover_records(origin_adapter=origin_adapter)
    return execute_runtime_launcher(
        origin_adapter=origin_adapter,
        records=records,
        acceptance_sha256=handoff["acquisition_acceptance"]["sha256"],
        run_id=handoff["run_id"],
        write=os.write,
    )


if __name__ == "__main__":
    main()

"""Persistent import authentication for the dormant metadata live-run path."""

from __future__ import annotations

import hashlib
import importlib.abc
import importlib.machinery
import importlib.util
import json
import os
import stat
import sys
from collections.abc import Mapping
from pathlib import Path
from types import ModuleType
from typing import Any


ZERO_HASH = "0" * 64
HASH_KEYS = {"sha256", "size", "mode"}


def _canonical_bytes(value: Any) -> bytes:
    return json.dumps(value, allow_nan=False, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("utf-8")


def policy_sha256(runtime_authentication: Mapping[str, Any]) -> str:
    """Return the non-circular v14 policy hash."""

    value = json.loads(_canonical_bytes(runtime_authentication))
    try:
        value["import_guard"]["policy_sha256"] = ZERO_HASH
    except (KeyError, TypeError) as exc:
        raise ValueError("import guard policy schema differs") from exc
    return hashlib.sha256(_canonical_bytes(value)).hexdigest()


def _file_identity(path: Path) -> dict[str, Any]:
    metadata = path.lstat()
    if path.is_symlink() or not path.is_file() or metadata.st_nlink != 1:
        raise ImportError("import origin is not an authenticated regular file")
    return {
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "size": metadata.st_size,
        "mode": stat.S_IMODE(metadata.st_mode),
    }


def _normalized_origin(origin: str) -> str:
    if not isinstance(origin, str) or not os.path.isabs(origin):
        raise ImportError("import origin is not absolute")
    path = Path(origin)
    if path.is_symlink():
        raise ImportError("import origin is a symlink")
    return str(path.resolve(strict=True))


class _AuthenticatedLoader(importlib.abc.Loader):
    def __init__(self, guard: "AuthenticatedImportGuard", fullname: str, spec: Any) -> None:
        self._guard = guard
        self._fullname = fullname
        self._spec = spec
        self._delegate = spec.loader

    def create_module(self, spec: Any) -> ModuleType | None:
        creator = getattr(self._delegate, "create_module", None)
        return creator(self._spec) if creator is not None else None

    def exec_module(self, module: ModuleType) -> None:
        self._guard.assert_healthy()
        self._guard.validate_spec(self._fullname, self._spec)
        executor = getattr(self._delegate, "exec_module", None)
        if executor is None:
            raise ImportError("legacy import loader prohibited")
        origin = self._guard._begin_execution(self, self._fullname, self._spec)
        try:
            executor(module)
        finally:
            self._guard._end_execution(self, self._fullname, origin)
        self._guard.validate_loaded_module(self._fullname, module, self._spec)


class AuthenticatedImportGuard(importlib.abc.MetaPathFinder):
    """A fail-closed finder that authenticates every import before and after load."""

    def __init__(
        self,
        policy: Mapping[str, Any],
        project_origins: Mapping[str, Mapping[str, Any]] | None = None,
        module_origins: Mapping[str, str] | None = None,
    ) -> None:
        self._policy = json.loads(_canonical_bytes(policy))
        self._builtin = frozenset(self._policy["builtin_modules"])
        self._frozen = frozenset(self._policy["frozen_modules"])
        self._project_origins = dict(project_origins or {})
        self._module_origins = dict(module_origins or {})
        self._origins = self._build_origins()
        self._authenticated_paths = self._build_authenticated_paths()
        self._installed = False
        self._installing = False
        self._compromised: str | None = None
        self._validation_depth = 0
        self._execution_permits: list[tuple[str, str]] = []
        self._authorized_loaders: set[int] = set()

    def _build_origins(self) -> dict[str, tuple[str, Mapping[str, Any]]]:
        origins: dict[str, tuple[str, Mapping[str, Any]]] = {}
        root = Path(self._policy["site_packages_root"])
        for module, record in self._policy["stdlib_files"].items():
            origins[module] = (record["normalized_absolute_path"], record)
        for relative, record in self._policy["site_packages_files"].items():
            origins[str((root / relative).resolve(strict=False))] = (str((root / relative).resolve(strict=False)), record)
        for path, record in self._project_origins.items():
            origins[path] = (path, record)
        return origins

    def _build_authenticated_paths(self) -> frozenset[str]:
        paths = set(self._project_origins)
        paths.update(self._module_origins.values())
        paths.update(record["normalized_absolute_path"] for record in self._policy["stdlib_files"].values())
        return frozenset(paths)

    def _compromise(self, message: str) -> None:
        if self._compromised is None:
            self._compromised = message
        raise RuntimeError(f"import guard compromised: {self._compromised}")

    def _assert_retained(self) -> None:
        if not self._installed or not sys.meta_path or sys.meta_path[0] is not self:
            self._compromise("removed, reordered, or bypassed")
        if sum(item is self for item in sys.meta_path) != 1:
            self._compromise("multiplicity differs")

    def install(self) -> None:
        if self._installed or any(isinstance(item, AuthenticatedImportGuard) for item in sys.meta_path):
            raise RuntimeError("import guard already installed")
        self._installing = True
        sys.addaudithook(self._audit)
        sys.meta_path.insert(0, self)
        self._installed = True
        self._installing = False
        self.assert_healthy()

    def assert_installed(self) -> None:
        self.assert_healthy()

    def assert_healthy(self) -> None:
        if self._compromised is not None:
            raise RuntimeError(f"import guard compromised: {self._compromised}")
        self._assert_retained()

    def _begin_execution(self, loader: Any, fullname: str, spec: Any) -> str:
        self.assert_healthy()
        if id(loader) not in self._authorized_loaders or getattr(spec, "loader", None) is not loader:
            self._compromise("unregistered loader requested execution permit")
        origin = _normalized_origin(getattr(spec, "origin", ""))
        if origin not in self._authenticated_paths:
            self._compromise("execution permit origin differs")
        self._execution_permits.append((fullname, origin))
        return origin

    def _end_execution(self, loader: Any, fullname: str, origin: str) -> None:
        if id(loader) not in self._authorized_loaders:
            self._compromise("unregistered loader ended execution permit")
        if not self._execution_permits or self._execution_permits[-1] != (fullname, origin):
            self._compromise("execution permit stack differs")
        self._execution_permits.pop()

    def _permitted_origin(self, filename: Any) -> bool:
        if not isinstance(filename, (str, bytes, os.PathLike)):
            return False
        rendered = os.fsdecode(filename)
        if rendered.startswith("<") and rendered.endswith(">"):
            return False
        try:
            normalized = _normalized_origin(rendered)
        except (ImportError, OSError):
            return False
        if self._validation_depth and normalized in self._authenticated_paths:
            return True
        return bool(self._execution_permits and self._execution_permits[-1][1] == normalized)

    def _permitted_missing_bytecode_probe(self, filename: Any) -> bool:
        if not self._execution_permits or not isinstance(filename, (str, bytes, os.PathLike)):
            return False
        rendered = os.fsdecode(filename)
        try:
            expected = importlib.util.cache_from_source(self._execution_permits[-1][1])
        except (NotImplementedError, ValueError):
            return False
        return os.path.normpath(rendered) == os.path.normpath(expected) and not os.path.lexists(rendered)

    def _audit(self, event: str, args: tuple[Any, ...]) -> None:
        if self._installing:
            self._compromise("audited execution raced guard installation")
        if event in {"import", "open", "compile", "exec", "ctypes.dlopen", "importlib.resources.path"}:
            self.assert_healthy()
        if event == "import":
            origin = args[1] if len(args) > 1 else None
            if origin not in {None, "built-in", "frozen"} and not self._permitted_origin(origin):
                self._compromise("import event origin lacks execution permit")
        elif event == "open":
            path = args[0] if args else None
            if isinstance(path, (str, bytes, os.PathLike)):
                rendered = os.fsdecode(path).casefold()
                permitted = self._permitted_origin(path) or (
                    rendered.endswith((".pyc", ".pyo")) and self._permitted_missing_bytecode_probe(path)
                )
                if rendered.endswith((".py", ".pyc", ".pyo", ".so", ".pyd", ".dylib")) and not permitted:
                    self._compromise("executable open lacks execution permit")
        elif event == "compile":
            filename = args[1] if len(args) > 1 else None
            if not self._permitted_origin(filename):
                self._compromise("compile lacks execution permit")
        elif event == "exec":
            code = args[0] if args else None
            if not self._permitted_origin(getattr(code, "co_filename", None)):
                self._compromise("exec lacks execution permit")
        if event in {"ctypes.dlopen", "importlib.resources.path"}:
            self._compromise("dynamic loading prohibited")

    def _expected_file(self, fullname: str, origin: str) -> Mapping[str, Any]:
        normalized = _normalized_origin(origin)
        stdlib = self._policy["stdlib_files"].get(fullname)
        if stdlib is not None:
            if normalized != stdlib["normalized_absolute_path"]:
                raise ImportError("standard-library origin differs")
            return stdlib
        pair = self._origins.get(normalized)
        if pair is None:
            raise ImportError("unlisted import origin")
        if normalized not in self._project_origins and self._module_origins.get(fullname) != normalized:
            raise ImportError("module-to-origin binding differs")
        return pair[1]

    def validate_spec(self, fullname: str, spec: Any) -> None:
        if self._installed:
            self.assert_healthy()
        origin = getattr(spec, "origin", None)
        if origin == "built-in":
            if fullname not in self._builtin:
                raise ImportError("unlisted builtin module")
            return
        if origin == "frozen":
            if fullname not in self._frozen:
                raise ImportError("unlisted frozen module")
            return
        locations = getattr(spec, "submodule_search_locations", None)
        if origin is None and locations is not None:
            raise ImportError("namespace packages are prohibited without an exact contributor manifest")
        if not isinstance(origin, str):
            raise ImportError("loader origin differs")
        expected = self._expected_file(fullname, origin)
        self._validation_depth += 1
        try:
            observed = _file_identity(Path(origin))
        finally:
            self._validation_depth -= 1
        if any(observed[key] != expected[key] for key in HASH_KEYS):
            raise ImportError("import origin content differs")

    def validate_loaded_module(self, fullname: str, module: ModuleType, prior_spec: Any) -> None:
        current_spec = getattr(module, "__spec__", None)
        if current_spec is None or getattr(current_spec, "origin", None) != getattr(prior_spec, "origin", None):
            raise ImportError("loaded module origin changed")
        if getattr(module, "__loader__", None) not in {self, prior_spec.loader, current_spec.loader}:
            raise ImportError("loaded module loader changed")
        self.validate_spec(fullname, current_spec)

    def find_spec(self, fullname: str, path: Any = None, target: Any = None) -> Any:
        self.assert_healthy()
        if fullname in self._builtin:
            spec = importlib.machinery.BuiltinImporter.find_spec(fullname, path, target)
        elif fullname in self._frozen:
            spec = importlib.machinery.FrozenImporter.find_spec(fullname, path, target)
        else:
            spec = importlib.machinery.PathFinder.find_spec(fullname, path, target)
        if spec is None:
            raise ImportError("unresolved import prohibited")
        self.validate_spec(fullname, spec)
        if spec.origin not in {"built-in", "frozen", None}:
            if not isinstance(spec.loader, (importlib.machinery.SourceFileLoader, importlib.machinery.ExtensionFileLoader)):
                raise ImportError("unlisted loader prohibited")
            wrapped = _AuthenticatedLoader(self, fullname, spec)
            self._authorized_loaders.add(id(wrapped))
            spec.loader = wrapped
        return spec


def install_import_guard(
    runtime_authentication: Mapping[str, Any],
    project_origins: Mapping[str, Mapping[str, Any]] | None = None,
    module_origins: Mapping[str, str] | None = None,
) -> AuthenticatedImportGuard:
    guard = AuthenticatedImportGuard(runtime_authentication, project_origins, module_origins)
    guard.install()
    return guard

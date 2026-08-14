"""Exact local runtime identity for the synthetic-only PMO1 Phase B gate."""

from __future__ import annotations

import hashlib
import math
import os
import platform
import stat
import sys
from pathlib import Path
from typing import Mapping

import numpy as np

from app.fund_policy.pmo1_phase_b_kernel_v1 import PMO1PhaseBError


EXPECTED_EXECUTABLE_REALPATH = "/opt/homebrew/Cellar/python@3.12/3.12.13/Frameworks/Python.framework/Versions/3.12/bin/python3.12"
EXPECTED_EXECUTABLE_SHA256 = "31b9c9a8d50289f3a13f014b3efd8ea3534fc3eea7ca7d9809e166139910b805"
EXPECTED_PYTHON_VERSION = "3.12.13"
EXPECTED_NUMPY_VERSION = "2.1.3"
EXPECTED_NUMPY_TREE_SHA256 = "cefdd8ddc007d78a7bb5a014722252c9975275b4d9cb172dd5dcc84c9d07d84f"
EXPECTED_MATH_EXTENSION_SHA256 = "9e66f43574ae40fb361b243c4288c841398999db8198895ec0d06be7f9273a8a"
EXPECTED_PYTHON_NATIVE_TREE_SHA256 = "ece46c7ab0a0122b51770ff9a6186c86c5af5dcdcddb296926e5cea3d62fecdc"
EXPECTED_OS_IDENTITY = "26.3.1|Darwin|25.3.0|Darwin Kernel Version 25.3.0: Wed Jan 28 20:56:42 PST 2026; root:xnu-12377.91.3~2/RELEASE_ARM64_T8142|arm64"


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _tree_sha256(root: Path) -> tuple[str, int]:
    if not root.is_dir() or root.is_symlink():
        raise PMO1PhaseBError("NumPy package root differs")
    entries: list[bytes] = []
    count = 0
    for directory, names, files in os.walk(root, followlinks=False):
        names.sort()
        files.sort()
        parent = Path(directory)
        for name in (*names, *files):
            path = parent / name
            relative = path.relative_to(root).as_posix()
            metadata = path.lstat()
            mode = stat.S_IMODE(metadata.st_mode)
            if path.is_symlink():
                kind, payload = "L", os.readlink(path)
            elif path.is_dir():
                kind, payload = "D", ""
            elif path.is_file():
                kind, payload = "F", _file_sha256(path)
            else:
                raise PMO1PhaseBError("NumPy tree entry type differs")
            entries.append(f"{kind}\0{relative}\0{mode:04o}\0{metadata.st_size}\0{payload}\n".encode("utf-8"))
            count += 1
    return hashlib.sha256(b"".join(entries)).hexdigest(), count


def _native_tree_sha256(root: Path) -> tuple[str, int]:
    entries = []
    for path in sorted(root.rglob("*"), key=lambda item: item.relative_to(root).as_posix()):
        if not path.is_file() or path.is_symlink():
            continue
        relative = path.relative_to(root).as_posix()
        if path.suffix not in {".so", ".dylib"} and relative != "Python":
            continue
        metadata = path.stat()
        entries.append(
            f"F\0{relative}\0{stat.S_IMODE(metadata.st_mode):04o}\0{metadata.st_size}\0{_file_sha256(path)}\n".encode("utf-8")
        )
    if not entries:
        raise PMO1PhaseBError("Python native runtime tree is empty")
    return hashlib.sha256(b"".join(entries)).hexdigest(), len(entries)


def runtime_identity() -> Mapping[str, str | int]:
    executable = Path(os.path.realpath(sys.executable))
    python_prefix = executable.parent.parent
    math_extension = Path(math.__file__).resolve()
    numpy_root = Path(np.__file__).resolve().parent
    numpy_tree_sha256, numpy_tree_entries = _tree_sha256(numpy_root)
    python_native_tree_sha256, python_native_tree_entries = _native_tree_sha256(python_prefix)
    uname = os.uname()
    os_identity = f"{platform.mac_ver()[0]}|{uname.sysname}|{uname.release}|{uname.version}|{uname.machine}"
    return {
        "executable_realpath": str(executable),
        "executable_sha256": _file_sha256(executable),
        "python_version": f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}",
        "numpy_version": np.__version__,
        "numpy_root": str(numpy_root),
        "numpy_tree_sha256": numpy_tree_sha256,
        "numpy_tree_entries": numpy_tree_entries,
        "math_extension": str(math_extension),
        "math_extension_sha256": _file_sha256(math_extension),
        "python_native_tree_sha256": python_native_tree_sha256,
        "python_native_tree_entries": python_native_tree_entries,
        "os_identity": os_identity,
    }


def authenticate_runtime() -> Mapping[str, str | int]:
    identity = runtime_identity()
    expected = {
        "executable_realpath": EXPECTED_EXECUTABLE_REALPATH,
        "executable_sha256": EXPECTED_EXECUTABLE_SHA256,
        "python_version": EXPECTED_PYTHON_VERSION,
        "numpy_version": EXPECTED_NUMPY_VERSION,
        "numpy_tree_sha256": EXPECTED_NUMPY_TREE_SHA256,
        "math_extension_sha256": EXPECTED_MATH_EXTENSION_SHA256,
        "python_native_tree_sha256": EXPECTED_PYTHON_NATIVE_TREE_SHA256,
        "os_identity": EXPECTED_OS_IDENTITY,
    }
    if any(identity[key] != value for key, value in expected.items()):
        raise PMO1PhaseBError("Phase B authenticated runtime differs")
    return identity

"""Independent exact-byte gate for strategic foundation disposition v3."""

from __future__ import annotations

import hashlib
import os
import stat
import types
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
MAX_BYTES = 2_000_000
REVIEWED_PACKAGE = {
    "disposition": (
        "docs/fund/stage4-strategic-foundation-disposition-v3-2026-08-08.json",
        "45cd1f4d8a66157d4bcdfd2a41dd9f1d23a62cf683ff0f9bcf9fc75efe672f0e",
    ),
    "validator": (
        "services/api/app/fund_policy/strategic_foundation_disposition_v3.py",
        "ca3583c9d2ba4e3a435180f5aeb0d48f95d9c97c52e894c971c80c8a5208ab3f",
    ),
    "tests": (
        "services/api/tests/test_strategic_foundation_disposition_v3.py",
        "c3eb48f82377253d7cf4a0436e5fc15c9e36e80a9cc5cf85c23e1d1e1db6f5ee",
    ),
}
VERDICT = {
    "exact_package_accepted": True,
    "baseline_preregistration_development_authorized": True,
    "weights_authorized": False,
    "outcome_access_authorized": False,
    "power_or_calibration_authorized": False,
    "capacity_pilot_authorized": False,
    "empirical_winner_selection_authorized": False,
    "allocation_authorized": False,
    "capital_deployment_authorized": False,
    "orders_authorized": False,
    "trades_authorized": False,
    "acceptance_rule_applied": "no_P0_or_P1_accepts_baseline_preregistration_development_only",
}


def _read_beneath(repo_root: Path, relative: str) -> bytes:
    parts = Path(relative).parts
    if not parts or Path(relative).is_absolute() or any(part in {"", ".", ".."} for part in parts):
        raise ValueError("unsafe review path")
    flags = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
    directory = os.open(repo_root.resolve(), flags | getattr(os, "O_DIRECTORY", 0))
    try:
        for part in parts[:-1]:
            child = os.open(part, flags | getattr(os, "O_DIRECTORY", 0), dir_fd=directory)
            os.close(directory)
            directory = child
        fd = os.open(parts[-1], flags | getattr(os, "O_NONBLOCK", 0), dir_fd=directory)
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_BYTES:
                raise ValueError("reviewed file must be a bounded regular file")
            raw = b""
            while len(raw) <= MAX_BYTES:
                chunk = os.read(fd, min(65536, MAX_BYTES + 1 - len(raw)))
                if not chunk:
                    break
                raw += chunk
            if len(raw) != info.st_size or len(raw) > MAX_BYTES:
                raise ValueError("reviewed file changed or exceeds size bound")
            return raw
        finally:
            os.close(fd)
    finally:
        os.close(directory)


def validate_reviewed_package(*, repo_root: Path = REPO_ROOT) -> Mapping[str, Any]:
    captured: dict[str, bytes] = {}
    for key, (relative, expected_sha256) in REVIEWED_PACKAGE.items():
        raw = _read_beneath(repo_root, relative)
        if hashlib.sha256(raw).hexdigest() != expected_sha256:
            raise ValueError(f"reviewed {key} bytes differ")
        captured[key] = raw

    module = types.ModuleType("_authenticated_strategic_foundation_disposition_v3")
    module.__file__ = str(repo_root / REVIEWED_PACKAGE["validator"][0])
    exec(compile(captured["validator"], module.__file__, "exec"), module.__dict__)
    result = module.validate_raw(captured["disposition"], repo_root=repo_root)
    expected = {
        "valid": True,
        "baseline_development_authorized": True,
        "weights_authorized": False,
        "power_program_closed": True,
    }
    if result != expected:
        raise ValueError("reviewed validator result differs")
    return dict(VERDICT)

"""Exact integrated hybrid foundation v4 with nested authority ceilings."""

from __future__ import annotations

import hashlib
import json
import os
import stat
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / "docs/fund/stage4-hybrid-foundation-manifest-v4-2026-08-08.json"
ARTIFACT_SHA256 = "4e795b7742ed697743cee92e66726f0d031a2406f0c74810919c26435df64b3c"
MAX_BYTES = 2_000_000
ALLOWED_TRUE = {"methodology_remediation_authorized", "static_research_anchors_declared", "methodology_remediation_declared", "synthetic_execution_authorized", "synthetic_fixture_compilation_authorized", "synthetic_fixture_execution_authorized", "synthetic_lineage_adapter_execution_authorized", "synthetic_sealed_inference_authorized", "research_method_development_authorized"}
ARTIFACT_PACKAGE_KEYS = ("owner_direction_artifact", "static_frontier_artifact", "active_v2_artifact", "optimizer_v2_artifact", "lineage_artifact", "joint_v2_artifact", "pareto_v2_artifact", "dormant_gates_artifact")


def _read_beneath(root: Path, relative: str) -> bytes:
    parts = Path(relative).parts
    if not parts or Path(relative).is_absolute() or any(part in {"", ".", ".."} for part in parts):
        raise ValueError("unsafe v4 package path")
    flags = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
    directory = os.open(root.resolve(), flags | getattr(os, "O_DIRECTORY", 0))
    try:
        for part in parts[:-1]:
            child = os.open(part, flags | getattr(os, "O_DIRECTORY", 0), dir_fd=directory)
            os.close(directory)
            directory = child
        fd = os.open(parts[-1], flags | getattr(os, "O_NONBLOCK", 0), dir_fd=directory)
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= MAX_BYTES:
                raise ValueError("v4 package must be bounded regular file")
            raw = b""
            while len(raw) <= MAX_BYTES:
                chunk = os.read(fd, min(65536, MAX_BYTES + 1 - len(raw)))
                if not chunk:
                    break
                raw += chunk
            if len(raw) != info.st_size or len(raw) > MAX_BYTES:
                raise ValueError("v4 package changed or exceeds size bound")
            return raw
        finally:
            os.close(fd)
    finally:
        os.close(directory)


def _strict_json(raw: bytes) -> Mapping[str, Any]:
    def pairs(items):
        value = {}
        for key, item in items:
            if key in value:
                raise ValueError("duplicate JSON key")
            value[key] = item
        return value
    value = json.loads(raw.decode("ascii"), object_pairs_hook=pairs, parse_constant=lambda token: (_ for _ in ()).throw(ValueError(token)))
    if not isinstance(value, dict):
        raise ValueError("JSON object required")
    return value


def validate_raw(raw: bytes, *, repo_root: Path = REPO_ROOT) -> Mapping[str, Any]:
    if hashlib.sha256(raw).hexdigest() != ARTIFACT_SHA256:
        raise ValueError("v4 manifest exact artifact differs")
    payload = _strict_json(raw)
    if set(payload) != {"schema_version", "artifact", "as_of_date", "owner_profile_id", "status", "packages", "v3_P1_remediation", "authority_vocabulary", "pre_outcome_gate", "post_acceptance_sequence"}:
        raise ValueError("v4 manifest schema differs")
    if (payload["schema_version"], payload["artifact"], payload["owner_profile_id"]) != ("4.0", "stage4_hybrid_foundation_manifest_v4", "pilot_project_owner_personal_fund"):
        raise ValueError("v4 manifest identity differs")
    if len(payload["packages"]) != 25 or set(payload["authority_vocabulary"]["allowed_true_nested_keys"]) != ALLOWED_TRUE:
        raise ValueError("v4 manifest package or authority vocabulary differs")
    package_bytes = {}
    for key, binding in payload["packages"].items():
        if set(binding) != {"path", "sha256"}:
            raise ValueError("v4 binding schema differs")
        data = _read_beneath(repo_root, binding["path"])
        if hashlib.sha256(data).hexdigest() != binding["sha256"]:
            raise ValueError("v4 bound package differs")
        package_bytes[key] = data
    for key in ARTIFACT_PACKAGE_KEYS:
        nested = _strict_json(package_bytes[key])
        authority = nested.get("authority")
        if not isinstance(authority, dict):
            raise ValueError("v4 nested authority missing")
        true_keys = {name for name, value in authority.items() if value is True}
        if not true_keys <= ALLOWED_TRUE:
            raise ValueError("v4 nested authority exceeds synthetic ceiling")
    vocabulary = payload["authority_vocabulary"]
    if vocabulary["synthetic_method_execution_authorized"] is not True:
        raise ValueError("v4 synthetic method authority differs")
    for key, value in vocabulary.items():
        if key not in {"allowed_true_nested_keys", "synthetic_method_execution_authorized"} and value is not False:
            raise ValueError("v4 real or capital authority opened")
    if payload["pre_outcome_gate"]["real_outcomes_or_real_priors_before_both"] is not False:
        raise ValueError("v4 pre-outcome gate opened")
    return {"valid": True, "bound_file_count": 25, "synthetic_method_execution_authorized": True, "real_outcome_access_authorized": False, "owner_consideration_authorized": False}


def load_and_validate(path: Path = DEFAULT_PATH) -> Mapping[str, Any]:
    relative = path.resolve().relative_to(REPO_ROOT.resolve()).as_posix()
    return validate_raw(_read_beneath(REPO_ROOT, relative))

"""Exact-byte manifest for the complete pre-outcome hybrid foundation."""

from __future__ import annotations

import hashlib
import json
import os
import stat
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / "docs/fund/stage4-hybrid-foundation-manifest-v3-2026-08-08.json"
ARTIFACT_SHA256 = "35f3565a100fd24656ba042a700a4dd216f9a23390b9af0650d8d3ced3e0ee86"
MAX_BYTES = 2_000_000
AUTHORITY = {"owner_consideration_authorized": False, "outcome_access_authorized": False, "real_prior_access_authorized": False, "optimizer_execution_authorized": False, "policy_weights_approved": False, "active_overlay_approved": False, "instrument_selection_authorized": False, "allocation_authorized": False, "capital_deployment_authorized": False, "orders_authorized": False, "trades_authorized": False}


def _read_beneath(root: Path, relative: str) -> bytes:
    parts = Path(relative).parts
    if not parts or Path(relative).is_absolute() or any(part in {"", ".", ".."} for part in parts):
        raise ValueError("unsafe hybrid package path")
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
                raise ValueError("hybrid package must be bounded regular file")
            raw = b""
            while len(raw) <= MAX_BYTES:
                chunk = os.read(fd, min(65536, MAX_BYTES + 1 - len(raw)))
                if not chunk:
                    break
                raw += chunk
            if len(raw) != info.st_size or len(raw) > MAX_BYTES:
                raise ValueError("hybrid package changed or exceeds size bound")
            return raw
        finally:
            os.close(fd)
    finally:
        os.close(directory)


def validate_raw(raw: bytes, *, repo_root: Path = REPO_ROOT) -> Mapping[str, Any]:
    if hashlib.sha256(raw).hexdigest() != ARTIFACT_SHA256:
        raise ValueError("hybrid manifest exact artifact differs")
    payload = json.loads(raw.decode("ascii"))
    required = {"schema_version", "artifact", "as_of_date", "owner_profile_id", "status", "packages", "v2_review_remediation", "named_separate_future_gates", "pre_outcome_gate", "post_acceptance_sequence", "authority"}
    if not isinstance(payload, dict) or set(payload) != required:
        raise ValueError("hybrid manifest schema differs")
    if (payload["schema_version"], payload["artifact"], payload["owner_profile_id"]) != ("3.0", "stage4_hybrid_foundation_manifest_v3", "pilot_project_owner_personal_fund"):
        raise ValueError("hybrid manifest identity differs")
    if payload["authority"] != AUTHORITY or len(payload["packages"]) != 18:
        raise ValueError("hybrid manifest boundary differs")
    for binding in payload["packages"].values():
        if set(binding) != {"path", "sha256"}:
            raise ValueError("hybrid manifest binding schema differs")
        package = _read_beneath(repo_root, binding["path"])
        if hashlib.sha256(package).hexdigest() != binding["sha256"]:
            raise ValueError("hybrid manifest package differs")
    if payload["pre_outcome_gate"]["real_outcome_or_prior_access_before_both"] is not False:
        raise ValueError("hybrid manifest pre-outcome gate opened")
    if any(gate["current_status"] != "paper_only_zero_capital_weight" for gate in payload["named_separate_future_gates"].values()):
        raise ValueError("hybrid manifest future gate differs")
    return {"valid": True, "bound_file_count": 18, "owner_consideration_authorized": False, "outcome_access_authorized": False}


def load_and_validate(path: Path = DEFAULT_PATH) -> Mapping[str, Any]:
    return validate_raw(path.read_bytes())

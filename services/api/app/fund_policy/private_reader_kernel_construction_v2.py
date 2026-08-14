"""Exact metadata validator for reader/kernel construction v2."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[4]
MANIFEST_PATH = REPO_ROOT / "docs/fund/stage4-private-reader-kernel-construction-v2-2026-08-08.json"
MANIFEST_SHA256 = "8c48a028ec74c7498b7908605af69e6f43cc86eb47242b205bce0880a9b327c4"


def load_and_validate():
    raw = MANIFEST_PATH.read_bytes()
    if hashlib.sha256(raw).hexdigest() != MANIFEST_SHA256:
        raise ValueError("v2 construction manifest bytes differ")
    payload = json.loads(raw.decode("ascii"))
    if (payload.get("schema_version"), payload.get("artifact")) != ("2.0", "stage4_private_reader_kernel_construction_v2"):
        raise ValueError("v2 construction identity differs")
    for registry in (payload["bindings"], payload["constructed_files"]):
        for binding in registry.values():
            if hashlib.sha256((REPO_ROOT / binding["path"]).read_bytes()).hexdigest() != binding["sha256"]:
                raise ValueError("v2 construction binding differs")
    if set(payload["v1_finding_remediation"]) != {"public_private_provenance_mint", "forged_private_matrix_execution", "reader_to_kernel_route", "check_use_race"}:
        raise ValueError("v1 finding closure differs")
    boundary = payload["reader_boundary"]
    if boundary["private_access_authority"] is not False or boundary["private_kernel_capability_authority"] is not False or boundary["private_path_opened_statted_or_read_during_construction"] is not False:
        raise ValueError("v2 private boundary opened")
    authority = payload["authority"]
    if authority["reader_and_kernel_constructed"] is not True or authority["independent_review_required"] is not True:
        raise ValueError("v2 construction status differs")
    if any(value is not False for key, value in authority.items() if key not in {"reader_and_kernel_constructed", "independent_review_required"}):
        raise ValueError("v2 private or capital authority opened")
    return {"valid": True, "v1_findings_closed": True, "private_access": False, "real_execution": False, "trades": False}


__all__ = ["load_and_validate"]

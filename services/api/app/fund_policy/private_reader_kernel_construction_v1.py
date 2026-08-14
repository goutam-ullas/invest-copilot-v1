"""Exact metadata validator for the constructed private reader/kernel package."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[4]
MANIFEST_PATH = REPO_ROOT / "docs/fund/stage4-private-reader-kernel-construction-v1-2026-08-08.json"
MANIFEST_SHA256 = "0c3bb79a60848307032783696ad08ea0b7c2d2a28fb86108915b5c80c1c141df"


def load_and_validate():
    raw = MANIFEST_PATH.read_bytes()
    if MANIFEST_SHA256 == "TO_BE_BOUND" or hashlib.sha256(raw).hexdigest() != MANIFEST_SHA256:
        raise ValueError("reader/kernel manifest bytes differ")
    payload = json.loads(raw.decode("ascii"))
    if (payload.get("schema_version"), payload.get("artifact")) != ("1.0", "stage4_private_reader_kernel_construction_v1"):
        raise ValueError("reader/kernel identity differs")
    for registry in (payload["bindings"], payload["constructed_files"]):
        for binding in registry.values():
            if hashlib.sha256((REPO_ROOT / binding["path"]).read_bytes()).hexdigest() != binding["sha256"]:
                raise ValueError("reader/kernel package binding differs")
    if payload["kernel_boundary"]["imports_runtime_v3_private_helpers"] is not False or payload["kernel_boundary"]["real_relabelled_as_synthetic"] is not False:
        raise ValueError("kernel boundary opened")
    if payload["reader_protocol"]["private_access_authority_constant"] is not False or payload["construction_evidence"]["private_path_opened_statted_or_read"] is not False:
        raise ValueError("private reader boundary opened")
    authority = payload["authority"]
    if authority["reader_and_kernel_constructed"] is not True or authority["independent_review_required"] is not True:
        raise ValueError("construction status differs")
    if any(value is not False for key, value in authority.items() if key not in {"reader_and_kernel_constructed", "independent_review_required"}):
        raise ValueError("private or capital authority opened")
    return {"valid": True, "equivalence_complete": True, "private_path_access": False, "real_inference": False, "trades": False}


__all__ = ["load_and_validate"]

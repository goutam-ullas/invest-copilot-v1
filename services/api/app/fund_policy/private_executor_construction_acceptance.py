"""Exact validator for the owner's executor-construction-only acceptance."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[4]
ACCEPTANCE_PATH = REPO_ROOT / "docs/fund/stage4-private-executor-construction-owner-acceptance-2026-08-08.json"
ACCEPTANCE_SHA256 = "2b705dfe234db405896a802c8db6c8b8cf4ebc315c05f42125845e8f5b711f53"


def load_and_validate():
    raw = ACCEPTANCE_PATH.read_bytes()
    if ACCEPTANCE_SHA256 == "TO_BE_BOUND" or hashlib.sha256(raw).hexdigest() != ACCEPTANCE_SHA256:
        raise ValueError("executor construction acceptance bytes differ")
    payload = json.loads(raw.decode("ascii"))
    if payload.get("owner_response") != "accepted both":
        raise ValueError("owner acceptance response differs")
    for binding in (payload["accepted_proposal"], payload["accepted_review"]):
        if hashlib.sha256((REPO_ROOT / binding["path"]).read_bytes()).hexdigest() != binding["sha256"]:
            raise ValueError("owner acceptance binding differs")
    scope = payload["accepted_scope"]
    if not all(scope[key] is True for key in ("executor_source_tests_and_schemas_construction", "second_private_access_gate_construction", "independent_review_of_constructed_package")):
        raise ValueError("construction scope not accepted")
    if any(value is not False for key, value in scope.items() if key not in {"executor_source_tests_and_schemas_construction", "second_private_access_gate_construction", "independent_review_of_constructed_package"}):
        raise ValueError("owner acceptance scope opened")
    authority = payload["authority"]
    if authority["executor_construction_authorized"] is not True or any(value is not False for key, value in authority.items() if key != "executor_construction_authorized"):
        raise ValueError("owner authority differs")
    return {"valid": True, "executor_construction": True, "private_access": False, "real_execution": False, "result_use": False, "trades": False}


__all__ = ["load_and_validate"]

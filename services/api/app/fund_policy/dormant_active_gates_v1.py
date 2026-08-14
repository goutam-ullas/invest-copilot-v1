"""Exact zero-weight contracts for dormant active programs."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / "docs/fund/stage4-dormant-active-gates-contract-v1-2026-08-08.json"
ARTIFACT_SHA256 = "f6520094a1c2ada404ca4e1643440f8ca4f08633a834c716576a26f231f47210"
GATE_IDS = ("G_REGIME_TIMING_V1", "G_VALUATION_TIMING_V1", "G_MANAGED_FUTURES_V1")
AUTHORITY = {"research_method_development_authorized": True, "real_outcome_access_authorized": False, "regime_tilt_authorized": False, "valuation_tilt_authorized": False, "managed_futures_weight_authorized": False, "derivatives_authorized": False, "allocation_authorized": False, "capital_deployment_authorized": False, "orders_authorized": False, "trades_authorized": False}


def validate_raw(raw: bytes, *, repo_root: Path = REPO_ROOT) -> Mapping[str, Any]:
    if hashlib.sha256(raw).hexdigest() != ARTIFACT_SHA256:
        raise ValueError("dormant gate exact artifact differs")
    payload = json.loads(raw.decode("ascii"))
    if set(payload) != {"schema_version", "artifact", "as_of_date", "owner_profile_id", "status", "bindings", "gates", "transition_rule", "authority"}:
        raise ValueError("dormant gate schema differs")
    if payload["authority"] != AUTHORITY:
        raise ValueError("dormant gate authority differs")
    if tuple(gate["gate_id"] for gate in payload["gates"].values()) != GATE_IDS:
        raise ValueError("dormant gate identities differ")
    for gate in payload["gates"].values():
        if gate["maximum_pre_gate_capital_weight"] != 0.0 or gate["independent_review_required"] is not True or gate["owner_acceptance_required"] is not True:
            raise ValueError("dormant gate transition differs")
    for binding in payload["bindings"].values():
        if hashlib.sha256((repo_root / binding["path"]).read_bytes()).hexdigest() != binding["sha256"]:
            raise ValueError("dormant gate binding differs")
    if payload["transition_rule"]["passing_research_gate_alone_grants_capital_weight"] is not False:
        raise ValueError("dormant gate opened capital authority")
    return {"valid": True, "gate_count": 3, "all_current_capital_weights_zero": True}


def load_and_validate(path: Path = DEFAULT_PATH) -> Mapping[str, Any]:
    return validate_raw(path.read_bytes())

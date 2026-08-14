"""Fail-closed V2 validation for the frozen pilot trusted-owner protocol."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from app.fund_policy.private_execution_trust_model import (
    CONFIG_PATH,
    OWNER_DIRECTION_PATH,
    PROTOCOL_PATH,
    SCHEMA_PATH,
    V5_REVIEW_PATH,
    PrivateExecutionTrustModelError,
    load_and_validate as validate_v1,
)


EXPECTED_SHA256 = {
    "config": "69fdea78d2a67ad8bebcbb95741e94f5f040f44bb2eb319193297f15e5aab00a",
    "schema": "0927b79bb5485997d0350e809bc0f00c833594fa925b5354e5a5d8d0329d75df",
    "protocol": "3a556ef3884feddb6df0077c5293959abb87160aa7673071c564b262e67bb83d",
    "owner_direction": "933f13d1dbd14281ccd17a6b6f072e51ec824ee6efe953ccbd4b1c14607ef215",
    "v5_review": "4fc0c3b316499fd9c9aee572f6d561e7c55b66e9e414262cb91e723669c1a236",
}

EXPECTED_AUTHORITY = {
    "protocol_construction_complete": True,
    "private_path_access_authorized": False,
    "private_evidence_consumption_authorized": False,
    "real_execution_or_inference_authorized": False,
    "result_use_authorized": False,
    "candidate_selection_or_Pareto_authorized": False,
    "allocation_capital_orders_or_trades_authorized": False,
}

EXPECTED_RECOMPUTATION = {
    "mandatory": True,
    "reviewer_identity": "independent_codex_reviewer",
    "required_checks": [
        "independently hash the exact authorized input and frozen executable package",
        "recompute all ten candidate outputs from the exact input using the frozen package",
        "compare complete private result bytes or canonical semantic equality",
        "verify schemas, candidate order, ledgers, uncertainty fields, and all authority closures",
        "record discrepancies and reject on any unexplained mismatch",
    ],
    "review_output": "private post-execution review plus hash-only public disposition",
    "result_use_opens_automatically": False,
    "separate_result_use_proposal_review_and_owner_acceptance_required": True,
}


def _exact(path: Path, expected: str) -> dict[str, Any]:
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != expected:
        raise PrivateExecutionTrustModelError(f"frozen artifact differs: {path.name}")
    payload = json.loads(raw.decode("ascii"))
    if not isinstance(payload, dict):
        raise PrivateExecutionTrustModelError(f"object required: {path.name}")
    return payload


def load_and_validate(
    *,
    config_path: Path = CONFIG_PATH,
    schema_path: Path = SCHEMA_PATH,
    protocol_path: Path = PROTOCOL_PATH,
    owner_direction_path: Path = OWNER_DIRECTION_PATH,
    v5_review_path: Path = V5_REVIEW_PATH,
) -> dict[str, Any]:
    result = validate_v1(
        config_path=config_path,
        schema_path=schema_path,
        protocol_path=protocol_path,
        owner_direction_path=owner_direction_path,
        v5_review_path=v5_review_path,
    )
    _exact(config_path, EXPECTED_SHA256["config"])
    _exact(schema_path, EXPECTED_SHA256["schema"])
    protocol = _exact(protocol_path, EXPECTED_SHA256["protocol"])
    direction = _exact(owner_direction_path, EXPECTED_SHA256["owner_direction"])
    _exact(v5_review_path, EXPECTED_SHA256["v5_review"])
    if direction.get("decision") != {
        "selected_option": "A",
        "private_execution_trust_model": "trusted_owner_administrator",
        "owner_controlled_OS_account_is_in_trusted_computing_base": True,
        "anti_owner_administrator_process_attestation_required": False,
        "execution_artifacts_are_operational_traces_not_anti_owner_attestations": True,
        "independent_recomputation_before_result_use_required": True,
    }:
        raise PrivateExecutionTrustModelError("exact owner direction differs")
    if protocol.get("independent_recomputation_gate") != EXPECTED_RECOMPUTATION:
        raise PrivateExecutionTrustModelError("exact independent recomputation gate differs")
    if protocol.get("authority") != EXPECTED_AUTHORITY:
        raise PrivateExecutionTrustModelError("exact protocol authority differs")
    return result


__all__ = ["load_and_validate"]

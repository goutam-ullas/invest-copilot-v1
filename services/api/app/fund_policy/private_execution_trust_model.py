"""Validate the selected per-owner private-execution trust model and protocol."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator


REPO_ROOT = Path(__file__).resolve().parents[4]
CONFIG_PATH = REPO_ROOT / "services/api/config/fund_execution/pilot_project_owner_private_execution_trust.json"
SCHEMA_PATH = REPO_ROOT / "services/api/config/fund_execution/private_execution_trust.schema.json"
PROTOCOL_PATH = REPO_ROOT / "docs/fund/stage4-trusted-owner-private-execution-protocol-v1-2026-08-08.json"
OWNER_DIRECTION_PATH = REPO_ROOT / "docs/fund/stage4-private-execution-trust-boundary-owner-direction-2026-08-08.json"
V5_REVIEW_PATH = REPO_ROOT / "docs/fund/stage4-private-ten-candidate-executor-construction-v5-independent-review-2026-08-08.json"


class PrivateExecutionTrustModelError(ValueError):
    pass


def _read(path: Path) -> tuple[dict[str, Any], str]:
    raw = path.read_bytes()
    try:
        payload = json.loads(raw.decode("ascii"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise PrivateExecutionTrustModelError(f"invalid JSON: {path.name}") from exc
    if not isinstance(payload, dict):
        raise PrivateExecutionTrustModelError(f"object required: {path.name}")
    return payload, hashlib.sha256(raw).hexdigest()


def load_and_validate(
    *,
    config_path: Path = CONFIG_PATH,
    schema_path: Path = SCHEMA_PATH,
    protocol_path: Path = PROTOCOL_PATH,
    owner_direction_path: Path = OWNER_DIRECTION_PATH,
    v5_review_path: Path = V5_REVIEW_PATH,
) -> dict[str, Any]:
    config, config_sha = _read(config_path)
    schema, schema_sha = _read(schema_path)
    protocol, _protocol_sha = _read(protocol_path)
    direction, direction_sha = _read(owner_direction_path)
    review, review_sha = _read(v5_review_path)
    errors = sorted(Draft202012Validator(schema).iter_errors(config), key=lambda error: list(error.path))
    if errors:
        raise PrivateExecutionTrustModelError(errors[0].message)
    if config["owner_profile_id"] != protocol.get("owner_profile_id") or config["owner_profile_id"] != direction.get("owner_profile_id"):
        raise PrivateExecutionTrustModelError("owner profile differs")
    if direction.get("decision", {}).get("private_execution_trust_model") != config["private_execution_trust_model"]:
        raise PrivateExecutionTrustModelError("owner trust-model decision differs")
    bindings = protocol.get("bindings", {})
    expected = {
        "owner_direction": ("docs/fund/stage4-private-execution-trust-boundary-owner-direction-2026-08-08.json", direction_sha),
        "rejected_v5_review": ("docs/fund/stage4-private-ten-candidate-executor-construction-v5-independent-review-2026-08-08.json", review_sha),
        "trust_configuration": ("services/api/config/fund_execution/pilot_project_owner_private_execution_trust.json", config_sha),
        "trust_configuration_schema": ("services/api/config/fund_execution/private_execution_trust.schema.json", schema_sha),
    }
    for name, (relative, digest) in expected.items():
        binding = bindings.get(name)
        if binding != {"path": relative, "sha256": digest}:
            raise PrivateExecutionTrustModelError(f"{name} binding differs")
    if review.get("severity_counts", {}).get("P1", 0) < 1 or review.get("verdict", {}).get("executor_construction_accepted") is not False:
        raise PrivateExecutionTrustModelError("rejected V5 review disposition differs")
    if protocol.get("threat_model", {}).get("explicitly_not_claimed") != [
        "anti-owner process identity attestation",
        "privilege separation",
        "unforgeability against the owner administrator",
    ]:
        raise PrivateExecutionTrustModelError("trusted-owner limitations differ")
    recomputation = protocol.get("independent_recomputation_gate", {})
    if recomputation.get("mandatory") is not True or recomputation.get("result_use_opens_automatically") is not False:
        raise PrivateExecutionTrustModelError("independent recomputation gate differs")
    authority = protocol.get("authority", {})
    closed = [key for key in authority if key != "protocol_construction_complete"]
    if authority.get("protocol_construction_complete") is not True or any(authority[key] is not False for key in closed):
        raise PrivateExecutionTrustModelError("protocol authority differs")
    return {
        "valid": True,
        "trust_model": config["private_execution_trust_model"],
        "anti_administrator_attestation": False,
        "independent_recomputation_required": True,
        "private_access": False,
        "result_use": False,
        "trades": False,
    }


__all__ = ["load_and_validate"]

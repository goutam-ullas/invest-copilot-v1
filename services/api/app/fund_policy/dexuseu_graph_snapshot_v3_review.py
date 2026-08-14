"""Strict validator for the independent DEXUSEU graph snapshot v3 review."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / "docs/fund/stage3-dexuseu-graph-snapshot-v3-independent-review-2026-08-08.json"
CANONICAL_FILE_SHA256 = "39e7c784542ae38919ae66a4f3d75b0316b1a912a83246fe7311c9d54f796d1a"
CANONICAL_SEMANTIC_SHA256 = "4e501c504f55a63d90747a787f6a58a8a17d04c8ba9ca9e31717c1c9df872500"

EXPECTED_IDENTITY = {
    "schema_version": "1.0",
    "artifact": "stage3_dexuseu_graph_snapshot_v3_independent_review",
    "review_version": "dexuseu-graph-snapshot-v3-independent-review:v1",
    "as_of_date": "2026-08-08",
    "status": "rejected_provider_retrieval_closed",
}

EXPECTED_BINDINGS = {
    "contract": (
        "docs/fund/stage3-dexuseu-graph-snapshot-contract-v3-2026-08-08.json",
        "f46c7789469ced7908d7c5cb751bf2d8a74591aee2df812006b0d1c1b469d93d",
        "reviewed_v3_contract",
    ),
    "implementation": (
        "services/api/app/fund_policy/dexuseu_graph_snapshot_v3.py",
        "c6994033e8e5cd3a4c622cb44fa6bf54e21caaef75dbb2c9589809c3d6844b6c",
        "reviewed_v3_implementation",
    ),
    "tests": (
        "services/api/tests/test_dexuseu_graph_snapshot_v3.py",
        "9f8108c4889403422c5d5f824cc007b1e185a14e01ac2c8c253414c3bd4f85fa",
        "reviewed_v3_tests",
    ),
    "v2_independent_review": (
        "docs/fund/stage3-dexuseu-graph-snapshot-v2-independent-review-2026-08-08.json",
        "84e7c2dd4dc6c02854d7d1f5e3b05cabf1c5bff74f077fe8f8872840b93222c2",
        "bound_predecessor_review",
    ),
    "v2_review_validator": (
        "services/api/app/fund_policy/dexuseu_graph_snapshot_v2_review.py",
        "ef0149a4b0e4ab80fd4c6a295e25405e11f1789dd7184057f0d3f327066946bd",
        "bound_predecessor_review_validator",
    ),
}

EXPECTED_FINDINGS = [
    ("P1_COMPLETENESS_BUDGET_ACCEPTS_287_DISTRIBUTED_DELETIONS", "P1"),
    ("P1_OWNER_PREFLIGHT_EXECUTES_VALIDATOR_BEFORE_OWNER_TRUST_EXISTS", "P1"),
    ("P1_DURABLE_PUBLICATION_CAN_LACK_RECOVERABLE_ATTEMPT_STATE", "P1"),
    ("P2_RECEIPT_SEMANTICS_ARE_ONLY_PARTIALLY_VALIDATED", "P2"),
    ("P2_GRAPH_LINEAGE_REMAINS_PROVISIONAL", "P2"),
    ("P2_APPEND_ONLY_ATTEMPT_STATE_IS_NOT_TAMPER_EVIDENT", "P2"),
    ("P2_HARD_CRASH_STAGING_RECOVERY_IS_UNDEFINED", "P2"),
]

EXPECTED_FINDING_HASHES = [
    "db1a93389b1d04858ac24c694e80e57bfa5e3ecbcf67df5d9bad03e75d2c9cb6",
    "13c2979d124538cb975e89f37990c72ef8fd48ebbe286fb05a2603efc851988f",
    "68d4232ac432ec78e0ba73302344836a95f3363bf1bffeb725cc171927f76541",
    "52f6362153f6dfca0324ede026808a763f058fcbc4aae68ea7544ce4c3d0dabb",
    "eb081fc611067cb1c9e6a3b15a92d3b9ade0d44cfaf8ccafcb710750bb741c69",
    "983270b2715e64ca69dced6c32eb000eeffbae4ff22aec44e41cd254f8e09bb8",
    "b7c9578a2b3f7a3d7e3498345805282f5979347c4ae0141e0262b970d7bb5f55",
]

EXPECTED_VERDICT = {
    "material_findings_present": True,
    "provider_retrieval_execution_accepted": False,
    "owner_acceptance_creation_accepted": False,
    "raw_snapshot_foundation_accepted": False,
    "date_projection_foundation_accepted": False,
    "secure_publication_and_recovery_foundation_accepted": False,
    "downstream_date_use_accepted": False,
    "required_disposition": "do_not_create_owner_acceptance_private_token_or_perform_provider_GET_retrieval_build_and_independently_review_an_additive_successor",
}

AUTHORITY_FIELDS = {
    "provider_retrieval_authorized",
    "live_GET_response_body_access_authorized",
    "live_observation_or_FX_value_access_authorized",
    "owner_acceptance_creation_authorized",
    "private_one_shot_token_creation_authorized",
    "downstream_date_use_authorized",
    "historical_PIT_authorized",
    "macro_feature_authorized",
    "outcome_translation_authorized",
    "return_computation_authorized",
    "model_or_calibration_authorized",
    "holdout_access_authorized",
    "winner_selection_authorized",
    "allocation_authorized",
    "capital_deployment_authorized",
    "orders_authorized",
    "trades_authorized",
}


def _canonical(value: Any) -> bytes:
    return json.dumps(
        value,
        allow_nan=False,
        ensure_ascii=True,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("ascii")


def _strict(actual: Any, expected: Any) -> bool:
    if type(actual) is not type(expected):
        return False
    if isinstance(expected, dict):
        return set(actual) == set(expected) and all(
            _strict(actual[key], value) for key, value in expected.items()
        )
    return actual == expected


def _validate_bindings(bindings: Any, repo_root: Path) -> dict[str, str]:
    if not isinstance(bindings, Mapping) or set(bindings) != set(EXPECTED_BINDINGS):
        raise ValueError("DEXUSEU graph v3 review binding registry differs")
    root = repo_root.resolve()
    digests: dict[str, str] = {}
    for key, (relative_name, digest, role) in EXPECTED_BINDINGS.items():
        expected = {"path": relative_name, "sha256": digest, "role": role}
        if not _strict(bindings[key], expected):
            raise ValueError("DEXUSEU graph v3 review binding identity differs")
        relative = Path(relative_name)
        candidate = repo_root / relative
        resolved = candidate.resolve()
        if (
            relative.is_absolute()
            or ".." in relative.parts
            or candidate.is_symlink()
            or root not in resolved.parents
            or not resolved.is_file()
            or hashlib.sha256(resolved.read_bytes()).hexdigest() != digest
        ):
            raise ValueError("DEXUSEU graph v3 reviewed package is missing or changed")
        digests[key] = digest
    return digests


def validate_review(payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT) -> dict[str, Any]:
    expected_fields = {
        *EXPECTED_IDENTITY,
        "bindings",
        "review_boundary",
        "severity_counts",
        "findings",
        "v2_finding_reassessment",
        "positive_controls",
        "verdict",
        "preserved_authority",
    }
    if not isinstance(payload, Mapping) or set(payload) != expected_fields:
        raise ValueError("DEXUSEU graph v3 review fields differ")
    if not _strict({key: payload[key] for key in EXPECTED_IDENTITY}, EXPECTED_IDENTITY):
        raise ValueError("DEXUSEU graph v3 review identity differs")
    package_hashes = _validate_bindings(payload["bindings"], repo_root)
    if not _strict(payload["severity_counts"], {"P0": 0, "P1": 3, "P2": 4, "P3": 0}):
        raise ValueError("DEXUSEU graph v3 review severity counts differ")

    findings = payload["findings"]
    if (
        not isinstance(findings, list)
        or [(item.get("id"), item.get("severity")) for item in findings] != EXPECTED_FINDINGS
        or any(
            set(item)
            != {"id", "severity", "finding", "attack_evidence", "required_remediation"}
            for item in findings
        )
    ):
        raise ValueError("DEXUSEU graph v3 review findings differ")
    if [hashlib.sha256(_canonical(item)).hexdigest() for item in findings] != EXPECTED_FINDING_HASHES:
        raise ValueError("DEXUSEU graph v3 review finding semantics differ")
    if not _strict(payload["verdict"], EXPECTED_VERDICT):
        raise ValueError("DEXUSEU graph v3 review verdict differs")
    authority = payload["preserved_authority"]
    if not isinstance(authority, Mapping) or set(authority) != AUTHORITY_FIELDS:
        raise ValueError("DEXUSEU graph v3 review authority fields differ")
    if any(value is not False for value in authority.values()):
        raise ValueError("DEXUSEU graph v3 review authority differs")
    if hashlib.sha256(_canonical(payload)).hexdigest() != CANONICAL_SEMANTIC_SHA256:
        raise ValueError("DEXUSEU graph v3 review complete semantics differ")
    return {
        "valid": True,
        "provider_retrieval_execution_accepted": False,
        "owner_acceptance_creation_accepted": False,
        "downstream_use_accepted": False,
        "open_P0_findings": 0,
        "open_P1_findings": 3,
        "package_sha256s": package_hashes,
    }


def load_and_validate_review(path: Path = DEFAULT_PATH) -> dict[str, Any]:
    if path.resolve() != DEFAULT_PATH.resolve():
        raise ValueError("DEXUSEU graph v3 review must use the canonical path")
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != CANONICAL_FILE_SHA256:
        raise ValueError("DEXUSEU graph v3 review exact bytes differ")
    try:
        payload = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("DEXUSEU graph v3 review is invalid JSON") from exc
    return validate_review(payload)

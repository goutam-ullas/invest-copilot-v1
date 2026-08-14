"""Strict validator for the independent DEXUSEU graph snapshot v2 review."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / "docs/fund/stage3-dexuseu-graph-snapshot-v2-independent-review-2026-08-08.json"
CANONICAL_FILE_SHA256 = "84e7c2dd4dc6c02854d7d1f5e3b05cabf1c5bff74f077fe8f8872840b93222c2"
CANONICAL_SEMANTIC_SHA256 = "587fa264a83ed4765dae9039f6fdd9871860c493a0ee5792dcbf2a4237b4d31b"

EXPECTED_IDENTITY = {
    "schema_version": "1.0",
    "artifact": "stage3_dexuseu_graph_snapshot_v2_independent_review",
    "review_version": "dexuseu-graph-snapshot-v2-independent-review:v1",
    "as_of_date": "2026-08-08",
    "status": "rejected_provider_retrieval_closed",
}

EXPECTED_BINDINGS = {
    "contract": (
        "docs/fund/stage3-dexuseu-graph-snapshot-contract-v2-2026-08-08.json",
        "2512f467d8e79ff72610bf5f2f0c49b44b84ac1fd132f8c83c87c1708e14e2a8",
        "reviewed_v2_contract",
    ),
    "implementation": (
        "services/api/app/fund_policy/dexuseu_graph_snapshot_v2.py",
        "70f90fec36bacbdc4ed477ad09f5585958d38b4f0d045b683e71f0809b1aca70",
        "reviewed_v2_implementation",
    ),
    "tests": (
        "services/api/tests/test_dexuseu_graph_snapshot_v2.py",
        "9f12bb4adb40148f6b183858d2f332c62fe617e70e93d1ebb5a8794ffb7e97f5",
        "reviewed_v2_tests",
    ),
    "v1_independent_review": (
        "docs/fund/stage3-dexuseu-graph-snapshot-v1-independent-review-2026-08-08.json",
        "d15886229e1c429183d7dc130a8c777bc340ca4a01564fca2509d201b5b3d507",
        "bound_predecessor_review",
    ),
}

EXPECTED_FINDINGS = [
    ("P1_STATIC_OWNER_ACCEPTANCE_IS_REUSABLE_FOR_MULTIPLE_GETS", "P1"),
    ("P1_REVIEW_VALIDATOR_EXECUTES_BEFORE_TRUST_AUTHENTICATION", "P1"),
    ("P1_COMPLETENESS_RULES_ACCEPT_MATERIAL_ROW_OMISSION", "P1"),
    ("P1_CONNECTION_CLOSE_CAN_REMOVE_REQUIRED_TLS_SOCKET_EVIDENCE", "P1"),
    ("P2_GRAPH_ENDPOINT_SEMANTICS_REMAIN_UNVERSIONED_AND_SELF_ASSERTED", "P2"),
    ("P2_POST_PUBLICATION_FAILURE_AND_RETRY_STATE_IS_AMBIGUOUS", "P2"),
    ("P2_VERIFIER_IS_PATH_BASED_RATHER_THAN_DESCRIPTOR_RELATIVE", "P2"),
    ("P2_TLS_RECEIPT_IS_LOCAL_EVIDENCE_WITH_LIMITED_REPLAYABILITY", "P2"),
]

EXPECTED_FINDING_HASHES = [
    "336f12cc4faca5b5e7a4b6524cc0d2daf7b12bc346f92a0d9da7952ff1db7dfe",
    "8625913be373c691bcd26724d606e0433807fd6af64b06587d90aae6c72a5018",
    "777c77a67202f30cef973a0c173763229777dfd36130f400365c1553d6e5420e",
    "090a4a828977789a135fab1bcf52a1017a1e4e938b19e6c7650c420fe094fecf",
    "a7bd19b2fb888c99e6e905de4b494807804dcbfa3b228eee8b5f10ee04c03ed1",
    "3606df57e9ea742ac7cfe2e9a93bdd45b4f5300e182f8d2d94a328ba369fbe20",
    "0c71bf12fb667ec79f03aed6387ce56bfa2f70c87f2e0071ddcedb95a632bf66",
    "30315db69f83beb617ddc6bb36c648abf632823b21d3abbcd96dd8fa9fd19af7",
]

EXPECTED_VERDICT = {
    "material_findings_present": True,
    "provider_retrieval_execution_accepted": False,
    "owner_acceptance_creation_accepted": False,
    "raw_snapshot_foundation_accepted": False,
    "date_projection_foundation_accepted": False,
    "secure_publication_foundation_accepted": False,
    "downstream_date_use_accepted": False,
    "required_disposition": "do_not_create_owner_acceptance_or_perform_provider_GET_retrieval_build_and_independently_review_an_additive_successor",
}

AUTHORITY_FIELDS = {
    "provider_retrieval_authorized",
    "live_GET_response_body_access_authorized",
    "live_observation_or_FX_value_access_authorized",
    "owner_acceptance_creation_authorized",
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
        raise ValueError("DEXUSEU graph v2 review binding registry differs")
    root = repo_root.resolve()
    digests: dict[str, str] = {}
    for key, (relative_name, digest, role) in EXPECTED_BINDINGS.items():
        expected = {"path": relative_name, "sha256": digest, "role": role}
        if not _strict(bindings[key], expected):
            raise ValueError("DEXUSEU graph v2 review binding identity differs")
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
            raise ValueError("DEXUSEU graph v2 reviewed package is missing or changed")
        digests[key] = digest
    return digests


def validate_review(payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT) -> dict[str, Any]:
    expected_fields = {
        *EXPECTED_IDENTITY,
        "bindings",
        "review_boundary",
        "severity_counts",
        "findings",
        "v1_finding_reassessment",
        "positive_controls",
        "verdict",
        "preserved_authority",
    }
    if not isinstance(payload, Mapping) or set(payload) != expected_fields:
        raise ValueError("DEXUSEU graph v2 review fields differ")
    if not _strict({key: payload[key] for key in EXPECTED_IDENTITY}, EXPECTED_IDENTITY):
        raise ValueError("DEXUSEU graph v2 review identity differs")
    package_hashes = _validate_bindings(payload["bindings"], repo_root)
    if not _strict(payload["severity_counts"], {"P0": 0, "P1": 4, "P2": 4, "P3": 0}):
        raise ValueError("DEXUSEU graph v2 review severity counts differ")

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
        raise ValueError("DEXUSEU graph v2 review findings differ")
    finding_hashes = [hashlib.sha256(_canonical(item)).hexdigest() for item in findings]
    if finding_hashes != EXPECTED_FINDING_HASHES:
        raise ValueError("DEXUSEU graph v2 review finding semantics differ")
    if not _strict(payload["verdict"], EXPECTED_VERDICT):
        raise ValueError("DEXUSEU graph v2 review verdict differs")
    authority = payload["preserved_authority"]
    if not isinstance(authority, Mapping) or set(authority) != AUTHORITY_FIELDS:
        raise ValueError("DEXUSEU graph v2 review authority fields differ")
    if any(value is not False for value in authority.values()):
        raise ValueError("DEXUSEU graph v2 review authority differs")
    if hashlib.sha256(_canonical(payload)).hexdigest() != CANONICAL_SEMANTIC_SHA256:
        raise ValueError("DEXUSEU graph v2 review complete semantics differ")
    return {
        "valid": True,
        "provider_retrieval_execution_accepted": False,
        "owner_acceptance_creation_accepted": False,
        "downstream_use_accepted": False,
        "open_P0_findings": 0,
        "open_P1_findings": 4,
        "package_sha256s": package_hashes,
    }


def load_and_validate_review(path: Path = DEFAULT_PATH) -> dict[str, Any]:
    if path.resolve() != DEFAULT_PATH.resolve():
        raise ValueError("DEXUSEU graph v2 review must use the canonical path")
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != CANONICAL_FILE_SHA256:
        raise ValueError("DEXUSEU graph v2 review exact bytes differ")
    try:
        payload = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("DEXUSEU graph v2 review is invalid JSON") from exc
    return validate_review(payload)

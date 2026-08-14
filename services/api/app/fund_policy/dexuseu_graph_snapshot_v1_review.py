"""Strict validator for the independent DEXUSEU graph snapshot v1 review."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / "docs/fund/stage3-dexuseu-graph-snapshot-v1-independent-review-2026-08-08.json"
CANONICAL_FILE_SHA256 = "d15886229e1c429183d7dc130a8c777bc340ca4a01564fca2509d201b5b3d507"

EXPECTED_IDENTITY = {
    "schema_version": "1.0",
    "artifact": "stage3_dexuseu_graph_snapshot_v1_independent_review",
    "review_version": "dexuseu-graph-snapshot-v1-independent-review:v1",
    "as_of_date": "2026-08-08",
    "status": "rejected_provider_retrieval_closed",
}

EXPECTED_BINDINGS = {
    "contract": (
        "docs/fund/stage3-dexuseu-graph-snapshot-contract-v1-2026-08-08.json",
        "e9803fa53a1e36812987eebbcd457d39e5240faca398acefff81695a2c44e8c4",
        "reviewed_contract",
    ),
    "implementation": (
        "services/api/app/fund_policy/dexuseu_graph_snapshot_v1.py",
        "10a8e9a22c235ba13b6822a608c53383d2714f3da311aedc9bb967f846b5a442",
        "reviewed_implementation",
    ),
    "tests": (
        "services/api/tests/test_dexuseu_graph_snapshot_v1.py",
        "07b0c2f82e72a201869736c7294c02ef17c473013b1aa4e221db61cc9b05535b",
        "reviewed_tests",
    ),
}

EXPECTED_FINDINGS = [
    ("P1_BATCH_ID_PATH_ESCAPE_ON_PUBLICATION", "P1"),
    ("P1_INCOMPLETE_OR_SEMANTICALLY_DRIFTED_HISTORY_ACCEPTED", "P1"),
    ("P1_REVIEW_AND_OWNER_ACCEPTANCE_GATE_IS_SELECTIVELY_FORGEABLE", "P1"),
    ("P1_PUBLISHED_ARCHIVE_HAS_NO_AUTHENTIC_SEMANTIC_VERIFIER", "P1"),
    ("P2_RESPONSE_CONTENT_TYPE_POLICY_EXCEEDS_CONTRACT", "P2"),
    ("P2_FAILED_PUBLICATION_LEAVES_STAGING_PAYLOADS", "P2"),
    ("P2_CRASH_DURABILITY_AND_ROOT_MODE_ARE_INCOMPLETE", "P2"),
    ("P2_TRANSPORT_ATTESTATION_IS_NOT_A_REPLAYABLE_RECEIPT", "P2"),
]

EXPECTED_FINDING_HASHES = [
    "aa2dd6735ab756dca41d5fb556564bd2fe87b42a738678e35083a5bf2db69de1",
    "189472f6a5fa952aea35cfec613bd5381f588d4dd2e892bd17e8cb09281dc786",
    "6c05a6970e6c820bc17f2fcce5fafb22cfcda188c4ef75357232f3dbd6eddadd",
    "1b22efdca36507d05c4a7aa55e967a23e3484a3874a84f75fc7eb8844c748fef",
    "870ab1530222248cc2b9bf3072588f39e7e4438dec599fa669d78273e65bbc3f",
    "fcd076d3db91a82a8580bfb8a475c54dcb438f7b6ac0cdeb4fd28faef198f2ff",
    "3d183e9503a045ba368a049595040568028d1b570e8491c909be0c7cb31527b3",
    "0741f91f3e6be8034971f1fc8349e33de84cca4727a90b9672d6222857a0997c",
]

EXPECTED_POSITIVE_CONTROLS = {
    "exact_package_hashes_bound": True,
    "baseline_focused_tests_passed": 15,
    "redirect_handler_and_final_URL_equality_fail_closed": True,
    "maximum_body_size_enforced": True,
    "CSV_header_field_count_UTF8_date_order_duplicate_future_and_decimal_checks_fail_closed": True,
    "missing_marker_rows_excluded_from_eligible_dates": True,
    "raw_bytes_written_before_date_projection_in_normal_path": True,
    "staging_names_cryptographically_unpredictable": True,
    "file_writes_are_exclusive_no_follow_and_fsynced": True,
    "normal_publication_is_directory_atomic": True,
    "no_values_are_returned_by_parse_or_execute_results": True,
    "all_declared_operational_authority_is_false": True,
}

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


def _strict(actual: Any, expected: Any) -> bool:
    if type(actual) is not type(expected):
        return False
    if isinstance(expected, dict):
        return set(actual) == set(expected) and all(
            _strict(actual[key], value) for key, value in expected.items()
        )
    if isinstance(expected, list):
        return len(actual) == len(expected) and all(
            _strict(left, right) for left, right in zip(actual, expected)
        )
    return actual == expected


def _validate_bindings(bindings: Any, repo_root: Path) -> None:
    if not isinstance(bindings, Mapping) or set(bindings) != set(EXPECTED_BINDINGS):
        raise ValueError("DEXUSEU graph v1 review binding registry differs")
    root = repo_root.resolve()
    for key, (relative_name, digest, role) in EXPECTED_BINDINGS.items():
        expected = {"path": relative_name, "sha256": digest, "role": role}
        if not _strict(bindings[key], expected):
            raise ValueError("DEXUSEU graph v1 review binding identity differs")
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
            raise ValueError("DEXUSEU graph v1 reviewed package is missing or changed")


def validate_review(payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT) -> dict[str, Any]:
    expected_fields = {
        *EXPECTED_IDENTITY,
        "bindings",
        "review_boundary",
        "official_endpoint_assessment",
        "severity_counts",
        "findings",
        "positive_controls",
        "verdict",
        "preserved_authority",
    }
    if not isinstance(payload, Mapping) or set(payload) != expected_fields:
        raise ValueError("DEXUSEU graph v1 review fields differ")
    if not _strict({key: payload[key] for key in EXPECTED_IDENTITY}, EXPECTED_IDENTITY):
        raise ValueError("DEXUSEU graph v1 review identity differs")
    _validate_bindings(payload["bindings"], repo_root)
    if not _strict(payload["severity_counts"], {"P0": 0, "P1": 4, "P2": 4, "P3": 0}):
        raise ValueError("DEXUSEU graph v1 review severity counts differ")

    findings = payload["findings"]
    if (
        not isinstance(findings, list)
        or len(findings) != len(EXPECTED_FINDINGS)
        or [(item.get("id"), item.get("severity")) for item in findings] != EXPECTED_FINDINGS
        or any(
            set(item)
            != {"id", "severity", "finding", "attack_evidence", "required_remediation"}
            for item in findings
        )
    ):
        raise ValueError("DEXUSEU graph v1 review findings differ")
    finding_hashes = [
        hashlib.sha256(
            json.dumps(
                item,
                allow_nan=False,
                ensure_ascii=True,
                sort_keys=True,
                separators=(",", ":"),
            ).encode("ascii")
        ).hexdigest()
        for item in findings
    ]
    if finding_hashes != EXPECTED_FINDING_HASHES:
        raise ValueError("DEXUSEU graph v1 review finding semantics differ")

    boundary = payload["review_boundary"]
    required_boundary = {
        "reviewed_files_edited": False,
        "live_GET_request_performed": False,
        "live_GET_response_body_accessed": False,
        "live_observation_or_FX_values_accessed": False,
        "prior_value_free_HEAD_preflight_relied_on_as_context_only": True,
        "official_documentation_consulted": True,
        "synthetic_CSV_fixtures_used": True,
        "private_temporary_storage_attacks_used": True,
    }
    if not _strict(boundary, required_boundary):
        raise ValueError("DEXUSEU graph v1 review boundary differs")

    endpoint = payload["official_endpoint_assessment"]
    required_endpoint = {
        "exact_URL": "https://fred.stlouisfed.org/graph/fredgraph.csv?coed=2026-07-31&cosd=1999-01-04&id=DEXUSEU",
        "URL_is_credential_free": True,
        "URL_scheme_host_path_and_query_are_literal_in_code": True,
        "redirects_are_rejected_by_handler_and_final_URL_check": True,
        "graph_download_is_officially_described_as_a_FRED_CSV_download": True,
        "graph_query_parameter_semantics_are_not_bound_to_a_published_versioned_API_contract": True,
        "native_daily_linear_current_snapshot_semantics_are_not_explicitly_attested": True,
        "official_FRED_API_observation_documentation": "https://fred.stlouisfed.org/docs/api/fred/series_observations.html",
        "official_FRED_graph_download_documentation": "https://fredhelp.stlouisfed.org/fred/data/downloading/using-the-download-data-link/",
    }
    if not _strict(endpoint, required_endpoint):
        raise ValueError("DEXUSEU graph v1 endpoint assessment differs")

    if not _strict(payload["positive_controls"], EXPECTED_POSITIVE_CONTROLS):
        raise ValueError("DEXUSEU graph v1 positive controls differ")
    if not _strict(payload["verdict"], EXPECTED_VERDICT):
        raise ValueError("DEXUSEU graph v1 review verdict differs")
    authority = payload["preserved_authority"]
    if not isinstance(authority, Mapping) or set(authority) != AUTHORITY_FIELDS:
        raise ValueError("DEXUSEU graph v1 review authority fields differ")
    if any(value is not False for value in authority.values()):
        raise ValueError("DEXUSEU graph v1 review authority differs")
    return {
        "valid": True,
        "provider_retrieval_execution_accepted": False,
        "owner_acceptance_creation_accepted": False,
        "downstream_use_accepted": False,
        "open_P1_findings": 4,
        "open_P2_findings": 4,
        "trades_authorized": False,
    }


def load_and_validate_review(path: Path = DEFAULT_PATH) -> dict[str, Any]:
    if path.resolve() != DEFAULT_PATH.resolve():
        raise ValueError("DEXUSEU graph v1 review must use the canonical path")
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != CANONICAL_FILE_SHA256:
        raise ValueError("DEXUSEU graph v1 review exact bytes differ")
    try:
        payload = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("DEXUSEU graph v1 review is invalid JSON") from exc
    return validate_review(payload)

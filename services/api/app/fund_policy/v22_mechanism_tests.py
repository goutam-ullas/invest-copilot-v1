"""V22 Layer 1 mechanism-test artifact checks.

These checks make sure current-vintage mechanism tests remain research-prior
evidence, not candidate admission or capital authorization.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from app.fund_policy import v22_mechanism_atlas


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_RESULTS_PATH = (
    REPO_ROOT
    / "docs/fund/mechanism-atlas/v22-layer1-mechanism-tests-v1-2026-08-19.json"
)

SCHEMA_VERSION = "1.0"
ARTIFACT = "v22_layer1_mechanism_tests"
OWNER_PROFILE_ID = "pilot_project_owner_personal_fund"
RESULT_STATUS = "first_current_vintage_mechanism_tests_no_candidate_admission"

AUTHORITY = {
    "mechanism_effect_measurement": True,
    "candidate_origination_input": True,
    "evidence_classification": True,
    "mechanism_prior_update_recommendation": True,
    "forecast_skill_claim": False,
    "candidate_admission": False,
    "learning_pilot_authorization": False,
    "production_admission": False,
    "risk_point_selection": False,
    "allocation": False,
    "deployment": False,
    "orders": False,
    "trades": False,
}

POLICY = {
    "current_vintage_tests_are_not_forecast_skill": True,
    "mechanism_tests_do_not_admit_candidates": True,
    "post_test_grades_are_research_priors_only": True,
    "point_in_time_rules_require_separate_evidence": True,
    "insufficient_direct_data_must_remain_unresolved": True,
    "expression_level_results_do_not_prove_mechanism_universally": True,
}

TOP_LEVEL_KEYS = {
    "schema_version",
    "artifact",
    "as_of_date",
    "owner_profile_id",
    "status",
    "authority",
    "policy",
    "input_references",
    "methodology",
    "mechanism_tests",
    "aggregate_results",
    "next_actions",
}

REQUIRED_INPUT_REFERENCES = {
    "mechanism_scorecards_v1",
    "data_bed_manifest",
    "mechanism_atlas_manifest",
    "d4_source_disposition",
    "d4_deep_history_result",
    "wdi_receipt",
    "imf_weo_receipt",
    "bis_selected_receipt",
    "d5_us_qv_pit_result",
    "d5_qv_custom_us_shadow_result",
}

MECHANISM_TEST_KEYS = {
    "mechanism_id",
    "tested_claim",
    "test_status",
    "post_test_mechanism_grade",
    "capital_authority",
    "source_ids",
    "data_vintage_classification",
    "sample",
    "metrics",
    "interpretation",
    "limitations",
    "required_next_evidence",
}

VALID_TEST_STATUSES = {
    "SUPPORTIVE_LIMITED",
    "MIXED_REGIME_DEPENDENT",
    "INSUFFICIENT_DIRECT_DATA",
    "RISK_MECHANISM_SUPPORTED_NOT_RETURN_EDGE",
    "PENALIZED_EXPRESSION_NOT_MECHANISM",
}

VALID_POST_TEST_GRADES = {
    "SEED_PRIOR",
    "MEASURED_PRIOR_LOW",
    "MEASURED_PRIOR_MEDIUM",
    "PENALIZED",
}


def _load_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict):
        raise ValueError(f"{path} must contain a JSON object")
    return data


def _repo_relative(path: str) -> Path:
    candidate = Path(path)
    if candidate.is_absolute():
        raise ValueError(f"expected repo-relative path, got absolute path: {path}")
    if ".." in candidate.parts:
        raise ValueError(f"unsafe path contains '..': {path}")
    if candidate.parts and candidate.parts[0] == ".fund-account-truth":
        return REPO_ROOT / "services/api" / candidate
    return REPO_ROOT / candidate


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def validate_mechanism_tests_artifact(path: Path = DEFAULT_RESULTS_PATH) -> list[str]:
    errors: list[str] = []
    data = _load_json(path)

    missing = sorted(TOP_LEVEL_KEYS - set(data))
    if missing:
        errors.append(f"missing top-level keys: {missing}")

    if data.get("schema_version") != SCHEMA_VERSION:
        errors.append(f"schema_version must be {SCHEMA_VERSION}")
    if data.get("artifact") != ARTIFACT:
        errors.append(f"artifact must be {ARTIFACT}")
    if data.get("owner_profile_id") != OWNER_PROFILE_ID:
        errors.append(f"owner_profile_id must be {OWNER_PROFILE_ID}")
    if data.get("status") != RESULT_STATUS:
        errors.append(f"status must be {RESULT_STATUS}")
    if data.get("authority") != AUTHORITY:
        errors.append("authority must exactly match V22 mechanism-test authority")
    if data.get("policy") != POLICY:
        errors.append("policy must exactly match V22 mechanism-test policy")

    input_references = data.get("input_references")
    if not isinstance(input_references, dict):
        errors.append("input_references must be a mapping")
    else:
        missing_refs = sorted(REQUIRED_INPUT_REFERENCES - set(input_references))
        if missing_refs:
            errors.append(f"missing input references: {missing_refs}")
        for ref_name, ref in input_references.items():
            if not isinstance(ref, dict):
                errors.append(f"input reference {ref_name} must be a mapping")
                continue
            ref_path = ref.get("path")
            digest = ref.get("sha256")
            if not isinstance(ref_path, str) or not ref_path:
                errors.append(f"input reference {ref_name} missing path")
                continue
            if not isinstance(digest, str) or len(digest) != 64:
                errors.append(f"input reference {ref_name} missing sha256")
                continue
            actual_path = _repo_relative(ref_path)
            if not actual_path.exists():
                errors.append(f"input reference {ref_name} path does not exist: {ref_path}")
                continue
            actual_digest = sha256_file(actual_path)
            if actual_digest != digest:
                errors.append(f"input reference {ref_name} sha256 mismatch")

    methodology = data.get("methodology")
    if not isinstance(methodology, dict):
        errors.append("methodology must be a mapping")
    else:
        required_method_flags = {
            "uses_current_vintage_public_or_existing_locked_results",
            "separates_mechanism_prior_from_candidate_admission",
            "does_not_use_results_as_forecast_skill_claim",
            "records_negative_and_mixed_evidence",
            "requires_pit_or_forward_evidence_before_capital_authority",
        }
        for key in required_method_flags:
            if methodology.get(key) is not True:
                errors.append(f"methodology.{key} must be true")

    mechanism_tests = data.get("mechanism_tests")
    if not isinstance(mechanism_tests, list):
        errors.append("mechanism_tests must be a list")
        mechanism_tests = []

    expected_ids = set(v22_mechanism_atlas.MINIMUM_MECHANISMS)
    observed_ids: set[str] = set()
    grade_counts: dict[str, int] = {}
    status_counts: dict[str, int] = {}
    candidate_admissions = 0

    for index, test in enumerate(mechanism_tests):
        if not isinstance(test, dict):
            errors.append(f"mechanism_tests[{index}] must be a mapping")
            continue
        missing_test_keys = sorted(MECHANISM_TEST_KEYS - set(test))
        if missing_test_keys:
            errors.append(
                f"mechanism_tests[{index}] missing keys: {missing_test_keys}"
            )

        mechanism_id = test.get("mechanism_id")
        if not isinstance(mechanism_id, str) or mechanism_id not in expected_ids:
            errors.append(f"mechanism_tests[{index}] has invalid mechanism_id")
        else:
            observed_ids.add(mechanism_id)

        status = test.get("test_status")
        if status not in VALID_TEST_STATUSES:
            errors.append(f"{mechanism_id} has invalid test_status: {status}")
        else:
            status_counts[str(status)] = status_counts.get(str(status), 0) + 1

        grade = test.get("post_test_mechanism_grade")
        if grade not in VALID_POST_TEST_GRADES:
            errors.append(
                f"{mechanism_id} has invalid post_test_mechanism_grade: {grade}"
            )
        else:
            grade_counts[str(grade)] = grade_counts.get(str(grade), 0) + 1

        if test.get("capital_authority") not in (False, "none"):
            errors.append(f"{mechanism_id} must not have capital authority")
            candidate_admissions += 1

        source_ids = test.get("source_ids")
        if not isinstance(source_ids, list) or not source_ids:
            errors.append(f"{mechanism_id} source_ids must be a nonempty list")
        elif not all(isinstance(source_id, str) and source_id for source_id in source_ids):
            errors.append(f"{mechanism_id} source_ids must contain nonempty strings")

        sample = test.get("sample")
        if not isinstance(sample, dict) or not sample:
            errors.append(f"{mechanism_id} sample must be a nonempty mapping")

        metrics = test.get("metrics")
        if not isinstance(metrics, dict) or not metrics:
            errors.append(f"{mechanism_id} metrics must be a nonempty mapping")

        for text_key in (
            "tested_claim",
            "data_vintage_classification",
            "interpretation",
        ):
            if not isinstance(test.get(text_key), str) or not test.get(text_key):
                errors.append(f"{mechanism_id} {text_key} must be a nonempty string")

        for list_key in ("limitations", "required_next_evidence"):
            value = test.get(list_key)
            if not isinstance(value, list) or not value:
                errors.append(f"{mechanism_id} {list_key} must be a nonempty list")
            elif not all(isinstance(item, str) and item for item in value):
                errors.append(f"{mechanism_id} {list_key} must contain nonempty strings")

    missing_mechanisms = sorted(expected_ids - observed_ids)
    extra_mechanisms = sorted(observed_ids - expected_ids)
    if missing_mechanisms:
        errors.append(f"missing mechanism tests: {missing_mechanisms}")
    if extra_mechanisms:
        errors.append(f"unexpected mechanism tests: {extra_mechanisms}")

    aggregate = data.get("aggregate_results")
    if not isinstance(aggregate, dict):
        errors.append("aggregate_results must be a mapping")
    else:
        if aggregate.get("mechanism_count") != len(expected_ids):
            errors.append("aggregate_results.mechanism_count mismatch")
        if aggregate.get("capital_authority_present") is not False:
            errors.append("aggregate_results.capital_authority_present must be false")
        if aggregate.get("candidate_admission_count") != candidate_admissions:
            errors.append("aggregate_results.candidate_admission_count mismatch")
        if aggregate.get("test_status_counts") != status_counts:
            errors.append("aggregate_results.test_status_counts mismatch")
        if aggregate.get("post_test_grade_counts") != grade_counts:
            errors.append("aggregate_results.post_test_grade_counts mismatch")

    next_actions = data.get("next_actions")
    if not isinstance(next_actions, list) or not next_actions:
        errors.append("next_actions must be a nonempty list")
    elif not all(isinstance(action, str) and action for action in next_actions):
        errors.append("next_actions must contain nonempty strings")

    return errors


def summarize_mechanism_tests(path: Path = DEFAULT_RESULTS_PATH) -> dict[str, Any]:
    data = _load_json(path)
    mechanism_tests = data.get("mechanism_tests", [])
    statuses: dict[str, int] = {}
    grades: dict[str, int] = {}
    for test in mechanism_tests:
        if not isinstance(test, dict):
            continue
        status = str(test.get("test_status"))
        grade = str(test.get("post_test_mechanism_grade"))
        statuses[status] = statuses.get(status, 0) + 1
        grades[grade] = grades.get(grade, 0) + 1
    return {
        "mechanism_count": len(mechanism_tests),
        "test_status_counts": statuses,
        "post_test_grade_counts": grades,
        "capital_authority_present": any(
            test.get("capital_authority") not in (False, "none")
            for test in mechanism_tests
            if isinstance(test, dict)
        ),
    }

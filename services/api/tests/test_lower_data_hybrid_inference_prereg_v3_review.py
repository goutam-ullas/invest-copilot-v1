from __future__ import annotations

import inspect
import json
from pathlib import Path

import pytest

from app.fund_policy import lower_data_hybrid_inference_prereg_v3_review as review


def _copy_public_bindings(destination_root: Path) -> None:
    unique_paths = {
        relative
        for relative, _ in (
            *review.REVIEWED_FILES.values(),
            *review.EXPECTED_DEPENDENCIES.values(),
        )
    }
    for relative in unique_paths:
        destination = destination_root / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes((review.REPO_ROOT / relative).read_bytes())


def test_v3_independent_review_is_exact_and_fail_closed():
    assert review.load_and_validate_review() == {
        "valid": True,
        "verdict": "rejected_pending_results_blind_v4_remediation",
        "P0_findings": 0,
        "P1_findings": 2,
        "P2_findings": 5,
        "all_three_v2_P1_findings_closed": True,
        "optimizer_runtime_construction_may_proceed": True,
        "static_runtime_construction_may_proceed": False,
        "combined_static_optimizer_runtime_construction_may_proceed": False,
        "private_evidence_consumption_authorized": False,
        "runtime_execution_authorized": False,
        "trades_authorized": False,
    }


def test_all_three_v2_p1_findings_are_reassessed_and_closed():
    payload = json.loads(review.REVIEW_PATH.read_text(encoding="ascii"))
    assessments = payload["v2_P1_remediation_assessment"]
    assert len(assessments) == 3
    assert {item["v2_finding_id"] for item in assessments} == review.V2_P1_FINDING_IDS
    assert all(item["disposition"].startswith("closed") for item in assessments)


def test_new_findings_and_split_construction_verdict_are_exact():
    payload = json.loads(review.REVIEW_PATH.read_text(encoding="ascii"))
    assert {
        item["finding_id"]: item["severity"] for item in payload["findings"]
    } == review.EXPECTED_FINDINGS
    assert payload["severity_counts"] == {"P0": 0, "P1": 2, "P2": 5}
    verdict = payload["verdict"]
    assert verdict["optimizer_runtime_construction_may_proceed"] is True
    assert verdict["static_runtime_construction_may_proceed"] is False
    assert verdict["combined_static_optimizer_runtime_construction_may_proceed"] is False
    assert verdict["private_evidence_consumption_may_proceed"] is False
    assert verdict["runtime_execution_or_inference_may_proceed"] is False


def test_review_validator_does_not_import_or_execute_reviewed_or_private_runtime():
    source = inspect.getsource(review)
    forbidden = (
        "from app.fund_policy import lower_data_hybrid_inference_prereg_v3",
        "import app.fund_policy.lower_data_hybrid_inference_prereg_v3",
        "canonical_real_evidence",
        "perform_replay",
        "subprocess",
        "importlib",
        "psycopg",
        "sqlalchemy",
        "requests",
        "httpx",
    )
    assert all(token not in source for token in forbidden)


def test_reviewed_files_and_public_dependencies_are_hash_bound():
    review.verify_public_bindings()
    payload = json.loads(review.REVIEW_PATH.read_text(encoding="ascii"))
    assert payload["bound_v2_rejection"] == {
        "path": review.BOUND_V2_REJECTION[0],
        "sha256": review.BOUND_V2_REJECTION[1],
    }


def test_reviewed_file_tampering_fails_closed(tmp_path: Path):
    _copy_public_bindings(tmp_path)
    tampered = tmp_path / review.REVIEWED_FILES["validator"][0]
    tampered.write_bytes(tampered.read_bytes() + b"\n")
    with pytest.raises(
        review.LowerDataHybridInferencePreregV3ReviewError,
        match="bound public bytes drifted: validator",
    ):
        review.verify_public_bindings(repo_root=tmp_path)


def test_review_rejects_duplicate_keys_nonfinite_values_and_private_paths(tmp_path: Path):
    with pytest.raises(
        review.LowerDataHybridInferencePreregV3ReviewError,
        match="duplicate JSON key",
    ):
        review._strict_json(b'{"a": 1, "a": 2}')
    with pytest.raises(
        review.LowerDataHybridInferencePreregV3ReviewError,
        match="non-finite JSON constant",
    ):
        review._strict_json(b'{"a": NaN}')
    with pytest.raises(
        review.LowerDataHybridInferencePreregV3ReviewError,
        match="private binding is forbidden",
    ):
        review._resolve_public_file(tmp_path, ".fund-account-truth/evidence.json")


def test_only_review_completion_remediation_and_optimizer_construction_are_true():
    payload = json.loads(review.REVIEW_PATH.read_text(encoding="ascii"))
    authority = payload["authority"]
    assert {key for key, value in authority.items() if value is True} == (
        review.ALLOWED_TRUE_AUTHORITY
    )
    assert authority["private_evidence_consumption_authorized"] is False
    assert authority["optimizer_execution_authorized"] is False
    assert authority["static_or_active_strategy_execution_authorized"] is False
    assert authority["bootstrap_or_inference_execution_authorized"] is False
    assert authority["policy_weights_approved"] is False
    assert authority["allocation_authorized"] is False
    assert authority["capital_deployment_authorized"] is False
    assert authority["orders_authorized"] is False
    assert authority["trades_authorized"] is False

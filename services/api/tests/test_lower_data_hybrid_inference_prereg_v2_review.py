from __future__ import annotations

import inspect
import json
from pathlib import Path

import pytest

from app.fund_policy import lower_data_hybrid_inference_prereg_v2_review as review


def test_v2_independent_review_is_hash_bound_and_rejects_runtime():
    assert review.load_and_validate() == {
        "valid": True,
        "P0": 0,
        "P1": 3,
        "P2": 4,
        "static_optimizer_runtime_construction_may_proceed": False,
        "private_evidence_consumption_may_proceed": False,
        "results_blind_v3_remediation_design_may_proceed": True,
        "trades_authorized": False,
    }


def test_review_validator_never_imports_or_executes_reviewed_or_private_runtime():
    source = inspect.getsource(review)
    assert "from app.fund_policy import lower_data_hybrid_inference_prereg_v2" not in source
    assert "canonical_real_evidence" not in source
    assert "perform_replay" not in source
    assert "subprocess" not in source
    assert "importlib" not in source


def test_all_nine_v1_p1_findings_have_exactly_one_disposition():
    payload = json.loads(review.REVIEW_PATH.read_text(encoding="ascii"))
    assessments = payload["v1_P1_remediation_assessment"]
    assert len(assessments) == 9
    assert {item["v1_finding_id"] for item in assessments} == review.V1_P1_FINDING_IDS


def test_reviewed_file_tampering_fails_closed(tmp_path: Path):
    for relative_path in review.REVIEWED_FILES:
        destination = tmp_path / relative_path
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes((review.REPO_ROOT / relative_path).read_bytes())
    v1_destination = tmp_path / review.V1_REVIEW["path"]
    v1_destination.parent.mkdir(parents=True, exist_ok=True)
    v1_destination.write_bytes((review.REPO_ROOT / review.V1_REVIEW["path"]).read_bytes())

    tampered = tmp_path / next(iter(review.REVIEWED_FILES))
    tampered.write_bytes(tampered.read_bytes() + b"\n")
    with pytest.raises(ValueError, match="reviewed file hash differs"):
        review.verify_reviewed_files(repo_root=tmp_path)


def test_rejection_preserves_all_operational_and_investment_authority():
    payload = json.loads(review.REVIEW_PATH.read_text(encoding="ascii"))
    authority = payload["authority"]
    assert authority["results_blind_v3_remediation_design_authorized"] is True
    assert all(authority[key] is False for key in review.FALSE_AUTHORITY)
    assert payload["verdict"]["blocked_Pareto_disposition_accepted"] is True
    assert payload["verdict"]["active_execution_or_admission_accepted"] is False

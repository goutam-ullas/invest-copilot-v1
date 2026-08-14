from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.fund_policy import lower_data_hybrid_inference_prereg_v1_review as review


def test_review_rejects_runtime_but_accepts_chronology_and_risk_options():
    assert review.load_and_validate_lower_data_hybrid_inference_prereg_v1_review() == {
        "valid": True,
        "verdict": "rejected_pending_results_blind_v2_remediation",
        "P0_findings": 0,
        "P1_findings": 9,
        "P2_findings": 3,
        "chronology_182_60_122_accepted": True,
        "above_10_percent_research_options_handling_accepted": True,
        "runtime_construction_may_proceed": False,
        "private_evidence_consumption_authorized": False,
        "trades_authorized": False,
    }


def test_review_binds_exact_public_package_and_dependencies_only():
    payload = json.loads(review.DEFAULT_PATH.read_text(encoding="ascii"))
    review.validate_lower_data_hybrid_inference_prereg_v1_review(payload)
    paths = [item["path"] for item in payload["reviewed_files"].values()]
    paths.extend(item["path"] for item in payload["verified_public_dependency_bindings"].values())
    assert len(paths) == 11
    assert all(".fund-account-truth" not in path for path in paths)


def test_review_records_all_blocking_dimensions():
    payload = json.loads(review.DEFAULT_PATH.read_text(encoding="ascii"))
    dimensions = {
        finding["dimension"]
        for finding in payload["findings"]
        if finding["severity"] == "P1"
    }
    assert dimensions == {
        "results_blindness_and_evidence_gate",
        "lookahead_chronology_and_common_window",
        "estimator_specification_and_numerical_completeness",
        "optimizer_turnover_and_execution_state",
        "active_matched_risk_path",
        "cost_and_tax_parity",
        "bootstrap_validity",
        "multiplicity_and_admission",
        "common_window_comparability_and_Pareto",
    }


def test_review_keeps_every_operational_authority_closed():
    payload = json.loads(review.DEFAULT_PATH.read_text(encoding="ascii"))
    authority = payload["authority"]
    assert authority["independent_review_complete"] is True
    assert authority["results_blind_remediation_design_authorized"] is True
    assert all(
        value is False
        for key, value in authority.items()
        if key not in {"independent_review_complete", "results_blind_remediation_design_authorized"}
    )


def test_review_rejects_any_finding_downgrade():
    payload = json.loads(review.DEFAULT_PATH.read_text(encoding="ascii"))
    payload["findings"][0]["severity"] = "P2"
    with pytest.raises(review.LowerDataHybridInferencePreregV1ReviewError):
        review.validate_lower_data_hybrid_inference_prereg_v1_review(
            payload,
            require_exact_canonical=False,
            verify_bound_files=False,
        )


def test_review_rejects_runtime_or_trade_authority():
    payload = json.loads(review.DEFAULT_PATH.read_text(encoding="ascii"))
    payload["verdict"]["runtime_construction_may_proceed"] = True
    with pytest.raises(review.LowerDataHybridInferencePreregV1ReviewError):
        review.validate_lower_data_hybrid_inference_prereg_v1_review(
            payload,
            require_exact_canonical=False,
            verify_bound_files=False,
        )

    payload = json.loads(review.DEFAULT_PATH.read_text(encoding="ascii"))
    payload["authority"]["trades_authorized"] = True
    with pytest.raises(review.LowerDataHybridInferencePreregV1ReviewError):
        review.validate_lower_data_hybrid_inference_prereg_v1_review(
            payload,
            require_exact_canonical=False,
            verify_bound_files=False,
        )


def test_review_rejects_private_or_unsafe_binding():
    payload = json.loads(review.DEFAULT_PATH.read_text(encoding="ascii"))
    payload["reviewed_files"]["preregistration"]["path"] = (
        "services/api/.fund-account-truth/private.csv"
    )
    with pytest.raises(review.LowerDataHybridInferencePreregV1ReviewError):
        review.validate_lower_data_hybrid_inference_prereg_v1_review(
            payload,
            require_exact_canonical=False,
        )


def test_review_module_does_not_import_or_execute_reviewed_runtime():
    source = Path(review.__file__).read_text(encoding="ascii")
    assert "from app.fund_policy import lower_data_hybrid_inference_prereg_v1" not in source
    assert "from app.fund_policy import reviewed_real_evidence_gate_v1" not in source
    assert "canonical_real_evidence" not in source
    assert "perform_replay=True" not in source

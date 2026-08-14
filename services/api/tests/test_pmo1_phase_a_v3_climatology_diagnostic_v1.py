from __future__ import annotations

from datetime import timedelta

import pytest

from app.fund_policy import pmo1_phase_a_kernel_v1 as kernel
from app.fund_policy import pmo1_phase_a_v3_climatology_diagnostic_v1 as diagnostic


def _outcomes(label_for):
    outcomes = {}
    current = kernel._month_end((2007, 9))
    index = 0
    while current <= kernel._month_end((2023, 8)):
        for claim in kernel.CLAIMS:
            label = label_for(claim, current, index)
            reference = (current.year, current.month)
            resolution = kernel._month_end(kernel._month_shift(reference, 12)) + timedelta(days=120)
            outcomes[(claim, current.isoformat())] = None if label is None else kernel.ClaimOutcome(claim, reference, 0.0, float(label), label, resolution)
        current = kernel._month_end(kernel._month_shift((current.year, current.month), 1))
        index += 1
    return outcomes


def test_balanced_history_has_all_twelve_valid_claim_folds():
    result = diagnostic.coverage_from_outcomes(_outcomes(lambda _claim, _origin, index: index % 2))
    assert len(result["rows"]) == 12
    assert result["valid_claim_fold_count"] == 12
    assert result["invalid_claim_fold_count"] == 0
    assert result["affected_candidate_cell_rows"] == 0


def test_structural_one_class_history_counts_affected_rows_without_values():
    result = diagnostic.coverage_from_outcomes(_outcomes(lambda _claim, _origin, _index: 1))
    assert result["valid_claim_fold_count"] == 0
    assert result["invalid_claim_fold_count"] == 12
    assert result["affected_candidate_cell_rows"] == 864
    assert all(row["training_zero_count"] == 0 for row in result["rows"])


def test_isolated_fold_failure_is_aggregated_in_canonical_order():
    def label(claim, origin, index):
        if claim == "credit_wider" and origin < kernel.FOLD_TEST_STARTS["F1"]:
            return 1
        return index % 2
    result = diagnostic.coverage_from_outcomes(_outcomes(label))
    rows = result["rows"]
    assert [(row["claim"], row["fold_id"]) for row in rows] == [(claim, fold) for claim in kernel.CLAIMS for fold in kernel.FOLDS]
    assert rows[6]["climatology_valid"] is False
    assert rows[6]["affected_candidate_cell_rows"] == 72
    assert result["invalid_claim_fold_count"] >= 1


def test_unresolved_oos_rows_do_not_count_as_affected():
    def label(_claim, origin, index):
        return None if origin >= kernel.FOLD_TEST_STARTS["F3"] else index % 2
    result = diagnostic.coverage_from_outcomes(_outcomes(label))
    f3_rows = [row for row in result["rows"] if row["fold_id"] == "F3"]
    assert all(row["resolved_oos_count"] == 0 and row["affected_candidate_cell_rows"] == 0 for row in f3_rows)


def test_outcome_universe_and_identity_fail_closed():
    outcomes = _outcomes(lambda _claim, _origin, index: index % 2)
    outcomes.pop(next(iter(outcomes)))
    with pytest.raises(diagnostic.PMO1ClimatologyDiagnosticError, match="universe"):
        diagnostic.coverage_from_outcomes(outcomes)
    outcomes = _outcomes(lambda _claim, _origin, index: index % 2)
    key = next(iter(outcomes))
    value = outcomes[key]
    outcomes[key] = kernel.ClaimOutcome("wrong", value.reference_period, value.origin_measure, value.target_measure, value.label, value.resolution_cutoff)
    with pytest.raises(diagnostic.PMO1ClimatologyDiagnosticError, match="identity"):
        diagnostic.coverage_from_outcomes(outcomes)


def test_public_receipt_contains_only_aggregate_contract():
    coverage = diagnostic.coverage_from_outcomes(_outcomes(lambda _claim, _origin, index: index % 2))
    receipt = diagnostic.public_receipt(coverage)
    encoded = diagnostic.runner.canonical_bytes(receipt)
    for forbidden in (b"origin_measure", b"target_measure", b"feature", b"probability", b"selected_candidate"):
        assert forbidden not in encoded
    assert receipt["authority"]["allocation"] is False
    assert receipt["authority"]["trades"] is False


@pytest.mark.parametrize("mutation", ["extra", "order", "bool-count", "row-total", "aggregate-total"])
def test_public_receipt_rejects_nested_schema_and_arithmetic_drift(mutation):
    coverage = diagnostic.coverage_from_outcomes(_outcomes(lambda _claim, _origin, index: index % 2))
    if mutation == "extra":
        coverage["rows"][0]["label"] = 1
    elif mutation == "order":
        coverage["rows"][0], coverage["rows"][1] = coverage["rows"][1], coverage["rows"][0]
    elif mutation == "bool-count":
        coverage["rows"][0]["resolved_oos_count"] = True
    elif mutation == "row-total":
        coverage["rows"][0]["resolved_training_count"] += 1
    else:
        coverage["valid_claim_fold_count"] -= 1
    with pytest.raises(diagnostic.PMO1ClimatologyDiagnosticError):
        diagnostic.public_receipt(coverage)


def test_main_is_not_called_by_synthetic_tests(monkeypatch):
    monkeypatch.setattr(diagnostic, "validate_public_authority", lambda: (_ for _ in ()).throw(AssertionError("main executed")))
    coverage = diagnostic.coverage_from_outcomes(_outcomes(lambda _claim, _origin, index: index % 2))
    assert coverage["valid_claim_fold_count"] == 12


def test_main_requires_future_execution_gate_before_snapshot_access(monkeypatch):
    monkeypatch.setattr(diagnostic, "validate_public_authority", lambda: None)
    monkeypatch.setattr(diagnostic, "implementation_files", lambda: {"file": "a" * 64})
    monkeypatch.setattr(diagnostic, "require_implementation_review", lambda _files: "b" * 64)
    monkeypatch.setattr(diagnostic, "require_execution_authorization", lambda _digest: (_ for _ in ()).throw(diagnostic.PMO1ClimatologyDiagnosticError("execution gate absent")))
    private_reads = []
    monkeypatch.setattr(diagnostic.runner, "read_bound", lambda path, **_kwargs: private_reads.append(path))
    with pytest.raises(diagnostic.PMO1ClimatologyDiagnosticError, match="execution gate"):
        diagnostic.main()
    assert private_reads == []


def test_one_run_marker_is_atomic_bound_and_retained(tmp_path, monkeypatch):
    marker = tmp_path / "marker.json"
    monkeypatch.setattr(diagnostic, "ATTEMPT_MARKER", marker)
    diagnostic.consume_one_run_authority("a" * 64, "b" * 64)
    value = diagnostic.runner.parse_canonical(marker.read_bytes())
    assert value["implementation_review_sha256"] == "a" * 64
    assert value["execution_authorization_sha256"] == "b" * 64
    assert value["status"] == "attempt_consumed_before_private_access"
    with pytest.raises(diagnostic.PMO1ClimatologyDiagnosticError, match="already consumed"):
        diagnostic.consume_one_run_authority("a" * 64, "b" * 64)
    assert marker.exists()


def test_post_access_failure_cannot_reuse_authority(tmp_path, monkeypatch):
    monkeypatch.setattr(diagnostic, "OUTPUT", tmp_path / "output.json")
    monkeypatch.setattr(diagnostic, "PENDING", tmp_path / ".output.pending")
    monkeypatch.setattr(diagnostic, "ATTEMPT_MARKER", tmp_path / "marker.json")
    monkeypatch.setattr(diagnostic, "validate_public_authority", lambda: None)
    monkeypatch.setattr(diagnostic, "implementation_files", lambda: {"file": "a" * 64})
    monkeypatch.setattr(diagnostic, "require_implementation_review", lambda _files: "b" * 64)
    monkeypatch.setattr(diagnostic, "require_execution_authorization", lambda _digest: "c" * 64)
    reads = []
    monkeypatch.setattr(diagnostic.runner, "read_bound", lambda path, **_kwargs: reads.append(path) or (_ for _ in ()).throw(diagnostic.PMO1ClimatologyDiagnosticError("synthetic post-access failure")))
    with pytest.raises(diagnostic.PMO1ClimatologyDiagnosticError, match="post-access"):
        diagnostic.main()
    assert reads == [diagnostic.SNAPSHOT]
    with pytest.raises(diagnostic.PMO1ClimatologyDiagnosticError, match="already consumed"):
        diagnostic.main()
    assert reads == [diagnostic.SNAPSHOT]

from __future__ import annotations

from datetime import date

import numpy as np
import pytest

from app.fund_policy import lower_data_ten_candidate_kernel_v2 as kernel
from app.fund_policy import lower_data_ten_candidate_runtime_v3 as runtime


def _months() -> list[str]:
    values = []
    year, month = 2011, 5
    for _ in range(182):
        next_year, next_month = (year + 1, 1) if month == 12 else (year, month + 1)
        values.append(date.fromordinal(date(next_year, next_month, 1).toordinal() - 1).isoformat())
        year, month = next_year, next_month
    return values


def _fixture():
    return {
        "dataset_kind": "synthetic_fixture",
        "dataset_id": "synthetic_lower_data_ten_candidate_v3_kernel_equivalence_zero",
        "month_ends": _months(),
        "sleeves": list(runtime.SLEEVES),
        "synthetic_returns": np.zeros((182, 6)).tolist(),
    }


def _all_eligible_fixture():
    rng = np.random.default_rng(0)
    mean = np.array([0.06, 0.025, 0.03, 0.035, 0.03, 0.015]) / 12
    volatility = np.array([0.20, 0.07, 0.10, 0.16, 0.18, 0.01]) / np.sqrt(12)
    returns = mean + rng.standard_normal((182, 6)) * volatility
    return {
        "dataset_kind": "synthetic_fixture",
        "dataset_id": "synthetic_lower_data_ten_candidate_v3_independent_seed_0",
        "month_ends": _months(),
        "sleeves": list(runtime.SLEEVES),
        "synthetic_returns": returns.tolist(),
    }


def test_kernel_bindings_and_authority_are_closed():
    result = kernel.validate_contract()
    assert result["valid"] is True and result["authority_neutral"] is True
    assert result["private_or_market_data_path_access_authorized"] is False
    assert result["real_runtime_execution_or_inference_authorized"] is False
    assert result["trades_authorized"] is False


def test_validated_matrix_is_immutable_attested_and_provenance_explicit():
    matrix = kernel.validate_in_memory_matrix(
        dataset_id="public_synthetic_fixture_kernel_zero",
        month_ends=_months(),
        returns=np.zeros((182, 6)),
    )
    assert matrix.returns.flags.writeable is False
    kernel._verify_validated_matrix(matrix)
    with pytest.raises(ValueError):
        matrix.returns[0, 0] = 1
    with pytest.raises(kernel.TenCandidateRuntimeError):
        kernel.validate_in_memory_matrix(dataset_id="exact_reviewed_private_evidence_forged", month_ends=_months(), returns=np.zeros((182, 6)))


def test_unmocked_zero_fixture_candidate_math_matches_reviewed_runtime_v3():
    reviewed = runtime.execute_synthetic_fixture(_fixture())
    neutral = kernel.execute_public_synthetic_equivalence(_fixture())
    assert neutral["candidates"] == reviewed["candidates"]
    assert neutral["winner"] == reviewed["winner"] is None
    assert neutral["ranking"] == reviewed["ranking"] is None
    assert neutral["Pareto_owner_options"] == reviewed["Pareto_owner_options"] is None
    assert neutral["nominal_uncertainty"]["ineligible_candidates"] == reviewed["nominal_uncertainty"]["ineligible_candidates"]


def test_unmocked_all_eligible_kernel_matches_every_v3_ledger_and_interval():
    fixture = _all_eligible_fixture()
    reviewed = runtime.execute_synthetic_fixture(fixture)
    neutral = kernel.execute_public_synthetic_equivalence(fixture)
    assert all(candidate["eligible"] for candidate in reviewed["candidates"])
    assert neutral["candidates"] == reviewed["candidates"]
    assert neutral["nominal_uncertainty"]["candidate_intervals"] == reviewed["nominal_uncertainty"]["candidate_intervals"]
    assert neutral["nominal_uncertainty"]["paired_optimizer_minus_static_intervals"] == reviewed["nominal_uncertainty"]["paired_optimizer_minus_static_intervals"]
    assert len(neutral["nominal_uncertainty"]["candidate_intervals"]) == 10
    assert len(neutral["nominal_uncertainty"]["paired_optimizer_minus_static_intervals"]) == 5
    assert neutral["winner"] is None and neutral["ranking"] is None and neutral["Pareto_owner_options"] is None


def test_attestation_detects_forged_or_mutated_object():
    matrix = kernel.validate_in_memory_matrix(dataset_id="public_synthetic_fixture_kernel_zero", month_ends=_months(), returns=np.zeros((182, 6)))
    forged = kernel.ValidatedMatrix(matrix.dataset_id, matrix.source_kind, matrix.month_ends, matrix.returns, "0" * 64)
    with pytest.raises(kernel.TenCandidateRuntimeError, match="attestation"):
        kernel.execute_validated_matrix(forged)

    forged_private = kernel.ValidatedMatrix(
        "exact_reviewed_private_evidence_forged",
        "exact_reviewed_private_evidence",
        matrix.month_ends,
        matrix.returns,
        kernel._matrix_attestation("exact_reviewed_private_evidence_forged", "exact_reviewed_private_evidence", matrix.month_ends, matrix.returns),
    )
    with pytest.raises(kernel.TenCandidateRuntimeError, match="future gate capability"):
        kernel.execute_validated_matrix(forged_private)


def test_kernel_public_surface_contains_no_file_reader():
    assert kernel.__all__ == ["ValidatedMatrix", "execute_public_synthetic_equivalence", "execute_validated_matrix", "validate_contract", "validate_in_memory_matrix"]
    assert all("path" not in name.lower() and "read" not in name.lower() for name in kernel.__all__)

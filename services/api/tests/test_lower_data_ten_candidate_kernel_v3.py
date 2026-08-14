from __future__ import annotations

from datetime import date

import numpy as np
import pytest

from app.fund_policy import lower_data_ten_candidate_kernel_v3 as kernel
from app.fund_policy.private_execution_authority_v1 import PrivateExecutionAuthority


def _months() -> list[str]:
    values = []
    year, month = 2011, 5
    for _ in range(182):
        next_year, next_month = (year + 1, 1) if month == 12 else (year, month + 1)
        values.append(date.fromordinal(date(next_year, next_month, 1).toordinal() - 1).isoformat())
        year, month = next_year, next_month
    return values


def _fixture() -> dict:
    return {
        "dataset_kind": "synthetic_fixture",
        "dataset_id": "synthetic_lower_data_ten_candidate_v3_kernel_capability_zero",
        "month_ends": _months(),
        "sleeves": list(kernel.SLEEVES),
        "synthetic_returns": np.zeros((182, 6)).tolist(),
    }


def test_public_synthetic_route_remains_closed_to_selection():
    result = kernel.execute_public_synthetic_equivalence(_fixture())
    assert len(result["candidates"]) == 10
    assert result["source_kind"] == "public_synthetic_fixture"
    assert result["winner"] is None and result["ranking"] is None and result["Pareto_owner_options"] is None


def test_private_route_rejects_forged_capability_before_candidate_execution(monkeypatch):
    called = []

    def forbidden(*_args, **_kwargs):
        called.append(True)
        raise AssertionError("candidate execution reached")

    monkeypatch.setattr(kernel, "_execute_matrix", forbidden)
    forged = PrivateExecutionAuthority("0" * 64, "1" * 64, "2" * 64, object())
    with pytest.raises(ValueError, match="capability differs"):
        kernel.execute_authorized_private_matrix(
            dataset_id=f"exact_reviewed_private_evidence_{kernel.EXACT_PRIVATE_INPUT_SHA256}",
            month_ends=_months(),
            returns=np.zeros((182, 6)),
            authority=forged,
        )
    assert called == []


def test_kernel_public_surface_separates_public_and_capability_routes():
    assert "execute_authorized_private_matrix" in kernel.__all__
    assert "execute_public_synthetic_equivalence" in kernel.__all__

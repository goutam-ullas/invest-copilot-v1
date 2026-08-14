from __future__ import annotations

import hashlib
import json
from datetime import date

import numpy as np
import pytest

from app.fund_policy import private_execution_authority_v1 as authority
from app.fund_policy import private_ten_candidate_executor_v1 as executor
from app.fund_policy.lower_data_ten_candidate_kernel_v3 import SLEEVES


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
        "dataset_id": "synthetic_lower_data_ten_candidate_v3_executor_golden_zero",
        "month_ends": _months(),
        "sleeves": list(SLEEVES),
        "synthetic_returns": np.zeros((182, 6)).tolist(),
    }


def test_exact_entry_fails_at_gate_before_reader(monkeypatch, tmp_path):
    reached_reader = []

    def forbidden(*_args, **_kwargs):
        reached_reader.append(True)
        raise AssertionError("private reader reached")

    monkeypatch.setattr(authority, "GATE_REVIEW_PATH", tmp_path / "missing-review.json")
    monkeypatch.setattr(authority, "OWNER_ACCEPTANCE_PATH", tmp_path / "missing-acceptance.json")
    monkeypatch.setattr(authority, "EXECUTION_CLAIM_PATH", tmp_path / "claim.lock")
    monkeypatch.setattr(executor, "read_exact_private_panel", forbidden)
    with pytest.raises(ValueError, match="gate is absent"):
        executor.execute_exact_private_once()
    assert reached_reader == []


def test_public_golden_is_canonical_hash_bound_and_private_free(tmp_path):
    fixture = _fixture()
    result_path = tmp_path / "result.json"
    receipt_path = tmp_path / "receipt.json"
    receipt = executor.execute_public_golden(fixture, result_path=result_path, receipt_path=receipt_path)

    result_raw = result_path.read_bytes()
    receipt_raw = receipt_path.read_bytes()
    result = json.loads(result_raw)
    assert result_raw.endswith(b"\n") and not result_raw.endswith(b"\n\n")
    assert receipt_raw.endswith(b"\n") and not receipt_raw.endswith(b"\n\n")
    assert receipt["result_SHA256"] == hashlib.sha256(result_raw).hexdigest()
    assert receipt["input_SHA256"] == hashlib.sha256(executor._canonical_json(fixture)).hexdigest()
    assert receipt["input_SHA256"] != executor.PRIVATE_INPUT_SHA256
    assert set(receipt) == {
        "input_SHA256", "reader_SHA256", "kernel_SHA256", "executor_SHA256",
        "private_result_schema_SHA256", "public_receipt_schema_SHA256", "result_SHA256", "authority",
    }
    assert result["source_kind"] == "public_synthetic_fixture"
    assert result["winner"] is None and result["ranking"] is None and result["Pareto_owner_options"] is None


def test_atomic_write_refuses_preexisting_temporary_file(tmp_path):
    target = tmp_path / "result.json"
    target.with_name("result.json.tmp").write_bytes(b"occupied")
    with pytest.raises(FileExistsError):
        executor._atomic_write(target, b"{}\n")

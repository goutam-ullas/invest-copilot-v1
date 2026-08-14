from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

import pytest

from app.fund_policy import private_evidence_parser_v5 as parser
from app.fund_policy import private_result_recomputation_v1 as v1
from app.fund_policy import private_result_recomputation_v2 as v2
from tests.test_private_executor_v5_boundary import _public_csv


ROOT = Path(__file__).resolve().parents[3]


def _prepared(monkeypatch, tmp_path):
    raw = _public_csv()
    input_hash = hashlib.sha256(raw).hexdigest()
    monkeypatch.setattr(parser, "PRIVATE_SHA256", input_hash)
    monkeypatch.setattr(parser, "PRIVATE_BYTES", len(raw))
    result = v1._canonical(__import__("tests.test_private_result_recomputation_v1", fromlist=["_result"])._result(raw))
    parser_source = (ROOT / "services/api/app/fund_policy/private_evidence_parser_v5.py").read_bytes()
    parser_source = parser_source.replace(v2.EXPECTED_INPUT_SHA256.encode(), input_hash.encode()).replace(b"PRIVATE_BYTES = 63_884", f"PRIVATE_BYTES = {len(raw)}".encode())
    parser_path = tmp_path / "parser.py"
    input_path = tmp_path / "input.csv"
    result_path = tmp_path / "result.json"
    parser_path.write_bytes(parser_source)
    input_path.write_bytes(raw)
    result_path.write_bytes(result)
    monkeypatch.setattr(v2, "PARSER_PATH", parser_path)
    monkeypatch.setattr(v2, "EXPECTED_PARSER_SHA256", hashlib.sha256(parser_source).hexdigest())
    monkeypatch.setattr(v2, "EXPECTED_INPUT_SHA256", input_hash)
    monkeypatch.setattr(v2, "EXPECTED_INPUT_BYTES", len(raw))
    monkeypatch.setattr(v2, "EXPECTED_RESULT_SHA256", hashlib.sha256(result).hexdigest())
    return input_path, result_path


def test_v2_exact_recomputation_is_hash_only_and_fully_closed(monkeypatch, tmp_path):
    input_path, result_path = _prepared(monkeypatch, tmp_path)
    receipt = v2.verify_exact_result(input_path=input_path, result_path=result_path)
    assert receipt["exact_match"] is True
    assert set(receipt["authority"]) == {"recomputation_complete", "result_use_authorized", "selection_authorized", "Pareto_authorized", "allocation_authorized", "capital_deployment_authorized", "orders_authorized", "trades_authorized"}
    assert all(value is False for key, value in receipt["authority"].items() if key != "recomputation_complete")


def test_schema_valid_result_value_mutation_fails_committed_identity(monkeypatch, tmp_path):
    input_path, result_path = _prepared(monkeypatch, tmp_path)
    result = json.loads(result_path.read_text())
    result["candidates"][0]["canonical_ledger"][0]["net_return"] += 0.01
    result_path.write_bytes(v2._canonical(result))
    with pytest.raises(v2.PrivateResultRecomputationV2Error, match="committed result identity differs"):
        v2.verify_exact_result(input_path=input_path, result_path=result_path)


def test_modified_dependency_fails_before_private_inputs(monkeypatch, tmp_path):
    input_path, result_path = _prepared(monkeypatch, tmp_path)
    changed = tmp_path / "kernel.py"
    changed.write_bytes(v2.KERNEL_PATH.read_bytes() + b"\n")
    monkeypatch.setattr(v2, "KERNEL_PATH", changed)
    input_path.unlink()
    with pytest.raises(v2.PrivateResultRecomputationV2Error, match="dependency differs"):
        v2.verify_exact_result(input_path=input_path, result_path=result_path)


@pytest.mark.parametrize("name", ["missing-input-secret.csv", "missing-result-secret.json"])
def test_filesystem_errors_are_path_free(tmp_path, name):
    supplied = tmp_path / name
    with pytest.raises(v2.PrivateResultRecomputationV2Error) as error:
        v2._read_regular(supplied)
    assert str(supplied) not in str(error.value) and name not in str(error.value)


def test_fifo_fails_promptly_without_blocking(tmp_path):
    fifo = tmp_path / "input-secret.fifo"
    os.mkfifo(fifo)
    with pytest.raises(v2.PrivateResultRecomputationV2Error, match="descriptor differs"):
        v2._read_regular(fifo)


def test_v2_has_no_private_input_or_result_path():
    assert not hasattr(v2, "PRIVATE_INPUT_PATH")
    assert not hasattr(v2, "PRIVATE_RESULT_PATH")

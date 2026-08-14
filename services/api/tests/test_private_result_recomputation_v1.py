from __future__ import annotations

import hashlib
import json

import pytest

from app.fund_policy import private_evidence_parser_v5 as parser
from app.fund_policy import private_result_recomputation_v1 as verifier
from tests.test_private_executor_v5_boundary import _public_csv


def _result(raw: bytes) -> dict:
    panel = parser.parse_exact_private_buffer(raw)
    fixture = {
        "dataset_kind": "synthetic_fixture",
        "dataset_id": "synthetic_lower_data_ten_candidate_v3_exact_transport",
        "month_ends": list(panel.month_ends),
        "sleeves": list(verifier.kernel.SLEEVES),
        "synthetic_returns": panel.returns.tolist(),
    }
    result = dict(verifier.kernel.execute_public_synthetic_equivalence(fixture))
    result["dataset_id"] = panel.dataset_id
    result["source_kind"] = "exact_reviewed_private_evidence"
    result["authority"] = {"private_execution_performed": True, "result_use_authorized": False, "selection_authorized": False, "Pareto_authorized": False, "trades_authorized": False}
    return result


def test_independent_recomputation_returns_hashes_only(monkeypatch, tmp_path):
    raw = _public_csv()
    monkeypatch.setattr(parser, "PRIVATE_SHA256", hashlib.sha256(raw).hexdigest())
    monkeypatch.setattr(parser, "PRIVATE_BYTES", len(raw))
    input_path = tmp_path / "input.csv"
    result_path = tmp_path / "result.json"
    schema_path = tmp_path / "schema.json"
    input_path.write_bytes(raw)
    result_path.write_bytes(verifier._canonical(_result(raw)))
    schema_path.write_bytes((verifier.Path(__file__).resolve().parents[3] / "docs/fund/schemas/stage4-ten-candidate-private-result-v5.schema.json").read_bytes())
    receipt = verifier.verify_exact_result(input_path=input_path, result_path=result_path, result_schema_path=schema_path)
    assert receipt["exact_match"] is True
    assert receipt["observed_result_SHA256"] == receipt["recomputed_result_SHA256"]
    assert set(receipt) == {"artifact", "input_SHA256", "observed_result_SHA256", "recomputed_result_SHA256", "exact_match", "authority"}
    assert receipt["authority"]["result_use_authorized"] is False


def test_modified_private_result_fails_closed(monkeypatch, tmp_path):
    raw = _public_csv()
    monkeypatch.setattr(parser, "PRIVATE_SHA256", hashlib.sha256(raw).hexdigest())
    monkeypatch.setattr(parser, "PRIVATE_BYTES", len(raw))
    input_path = tmp_path / "input.csv"
    result_path = tmp_path / "result.json"
    schema_path = tmp_path / "schema.json"
    input_path.write_bytes(raw)
    result = _result(raw)
    result["candidates"][0]["candidate"] = "static_substituted"
    result_path.write_bytes(verifier._canonical(result))
    schema_path.write_bytes((verifier.Path(__file__).resolve().parents[3] / "docs/fund/schemas/stage4-ten-candidate-private-result-v5.schema.json").read_bytes())
    with pytest.raises(verifier.PrivateResultRecomputationError):
        verifier.verify_exact_result(input_path=input_path, result_path=result_path, result_schema_path=schema_path)


def test_import_has_no_private_path_constant():
    assert not hasattr(verifier, "PRIVATE_INPUT_PATH")
    assert not hasattr(verifier, "PRIVATE_RESULT_PATH")

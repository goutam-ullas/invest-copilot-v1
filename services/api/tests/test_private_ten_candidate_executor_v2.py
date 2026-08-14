from __future__ import annotations

import calendar
import csv
import hashlib
import io

import pytest

from app.fund_policy import private_execution_gate_v2 as gate
from app.fund_policy import private_ten_candidate_executor_v2 as executor


def _public_golden_csv() -> bytes:
    stream = io.StringIO(newline="")
    writer = csv.writer(stream, lineterminator="\n")
    writer.writerow(executor.reader.HEADER)
    prior_anchor = "2011-05-31"
    year, month = 2011, 6
    for index in range(182):
        month_end = f"{year:04d}-{month:02d}-{calendar.monthrange(year, month)[1]:02d}"
        current_anchor = "2026-07-24" if index == 181 else month_end
        writer.writerow((month_end, prior_anchor, current_anchor, *(["0"] * 6)))
        prior_anchor = current_anchor
        year, month = ((year + 1, 1) if month == 12 else (year, month + 1))
    return stream.getvalue().encode("ascii")


def test_exact_entry_fails_at_gate_before_private_reader(monkeypatch, tmp_path):
    reached = []
    monkeypatch.setattr(gate, "GATE_PATH", tmp_path / "missing-gate.json")
    monkeypatch.setattr(gate, "REVIEW_PATH", tmp_path / "missing-review.json")
    monkeypatch.setattr(gate, "ACCEPTANCE_PATH", tmp_path / "missing-acceptance.json")
    monkeypatch.setattr(gate, "CLAIM_PATH", tmp_path / "claim.json")
    monkeypatch.setattr(executor, "_read_exact_private_input", lambda: reached.append(True))

    with pytest.raises(ValueError, match="required gate document is absent"):
        executor.execute_exact_private_once()
    assert reached == []


def test_arbitrary_buffer_cannot_acquire_private_provenance(monkeypatch):
    monkeypatch.setattr(executor, "EXPECTED_INPUT_SHA256", "0" * 64)
    with pytest.raises(executor.PrivateTenCandidateExecutorV2Error, match="unverified private buffer"):
        executor._execute_verified_buffer(_public_golden_csv())


def test_public_golden_exercises_exact_internal_transport_and_frozen_schema(monkeypatch):
    raw = _public_golden_csv()
    golden_hash = hashlib.sha256(raw).hexdigest()
    monkeypatch.setattr(executor, "EXPECTED_INPUT_SHA256", golden_hash)
    result = executor._execute_verified_buffer(raw)
    result_raw = executor._canonical(result)
    files = {
        "reader_parser": {"sha256": "1" * 64},
        "candidate_kernel": {"sha256": "2" * 64},
        "executor": {"sha256": "3" * 64},
        "private_result_schema": {"sha256": hashlib.sha256(executor.PRIVATE_RESULT_SCHEMA_PATH.read_bytes()).hexdigest()},
        "public_receipt_schema": {"sha256": hashlib.sha256(executor.PUBLIC_RECEIPT_SCHEMA_PATH.read_bytes()).hexdigest()},
    }
    receipt = executor._receipt(result_raw, files)
    executor._validate_frozen_schemas(result, receipt, files)
    assert len(result["candidates"]) == 10
    assert result["winner"] is None and result["ranking"] is None and result["Pareto_owner_options"] is None


def test_no_public_golden_or_raw_private_matrix_entrypoint_is_exported():
    assert executor.__all__ == ["execute_exact_private_once"]
    assert not hasattr(executor, "execute_public_golden")
    assert not hasattr(executor, "execute_authorized_private_matrix")


def test_recovery_path_never_rereads_or_recomputes_private_evidence(monkeypatch):
    bundle = {"result": {}, "receipt": {}}
    monkeypatch.setattr(executor, "claim_or_recover_execution", lambda: {"recovery_only": True})
    monkeypatch.setattr(executor, "_read_existing", lambda path: executor._canonical(bundle) if path == executor.PRIVATE_BUNDLE_PATH else None)
    monkeypatch.setattr(executor, "_read_exact_private_input", lambda: (_ for _ in ()).throw(AssertionError("private reread")))
    monkeypatch.setattr(executor, "_execute_verified_buffer", lambda _raw: (_ for _ in ()).throw(AssertionError("private recompute")))
    monkeypatch.setattr(executor, "_publish_bundle", lambda payload: {"recovered": payload == bundle})
    assert executor.execute_exact_private_once() == {"recovered": True}


def test_no_clobber_publication_accepts_identical_recovery_and_rejects_change(tmp_path):
    target = tmp_path / "artifact.json"
    executor._publish_no_clobber(target, b"{\"a\":1}\n")
    executor._publish_no_clobber(target, b"{\"a\":1}\n")
    with pytest.raises(executor.PrivateTenCandidateExecutorV2Error, match="existing output bytes differ"):
        executor._publish_no_clobber(target, b"{\"a\":2}\n")

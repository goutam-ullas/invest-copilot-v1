from __future__ import annotations

import calendar
import csv
import hashlib
import io
from pathlib import Path

import pytest

from app.fund_policy import private_evidence_reader_kernel_v1 as reader


def _public_golden_csv() -> bytes:
    stream = io.StringIO(newline="")
    writer = csv.writer(stream, lineterminator="\n")
    writer.writerow(reader.HEADER)
    prior_anchor = "2011-05-31"
    year, month = 2011, 6
    for index in range(182):
        month_end = f"{year:04d}-{month:02d}-{calendar.monthrange(year, month)[1]:02d}"
        current_anchor = "2026-07-24" if index == 181 else month_end
        writer.writerow((month_end, prior_anchor, current_anchor, *(["0"] * 6)))
        prior_anchor = current_anchor
        year, month = ((year + 1, 1) if month == 12 else (year, month + 1))
    return stream.getvalue().encode("ascii")


def test_public_buffer_parser_builds_private_provenance_without_io_or_execution():
    matrix = reader._parse_verified_buffer(_public_golden_csv())
    assert matrix.source_kind == "exact_reviewed_private_evidence"
    assert matrix.dataset_id == f"exact_reviewed_private_evidence_{reader.PRIVATE_SHA256}"
    assert matrix.returns.shape == (182, 6)
    assert matrix.returns.flags.writeable is False


def test_reader_rejects_anchor_chain_whitespace_and_decimal_grammar():
    raw = _public_golden_csv()
    with pytest.raises(reader.PrivateEvidenceReaderError):
        reader._parse_verified_buffer(raw.replace(b"2011-06-30,0,0", b"2011-06-30, 0,0", 1))
    with pytest.raises(reader.PrivateEvidenceReaderError):
        reader._parse_verified_buffer(raw.replace(b",0,0,0,0,0,0\n", b",1e-3,0,0,0,0,0\n", 1))
    with pytest.raises(reader.PrivateEvidenceReaderError):
        reader._parse_verified_buffer(raw.replace(b"2011-06-30,2011-05-31", b"2011-06-30,2011-05-30", 1))


def test_production_entry_fails_before_any_filesystem_operation(monkeypatch):
    called = []

    def forbidden(*_args, **_kwargs):
        called.append(True)
        raise AssertionError("filesystem operation reached")

    monkeypatch.setattr(Path, "is_symlink", forbidden)
    monkeypatch.setattr(Path, "read_bytes", forbidden)
    with pytest.raises(reader.PrivateEvidenceReaderError, match="not authorized"):
        reader.execute_exact_reviewed_private_evidence()
    assert called == []


def test_future_reader_protocol_uses_one_verified_public_buffer(monkeypatch, tmp_path):
    raw = _public_golden_csv()
    path = tmp_path / "public-golden.csv"
    path.write_bytes(raw)
    reads = []
    original = Path.read_bytes

    def counted(target):
        reads.append(target)
        return original(target)

    monkeypatch.setattr(reader, "PRIVATE_ACCESS_AUTHORIZED", True)
    monkeypatch.setattr(reader, "PRIVATE_PATH", path)
    monkeypatch.setattr(reader, "PRIVATE_BYTES", len(raw))
    monkeypatch.setattr(reader, "PRIVATE_SHA256", hashlib.sha256(raw).hexdigest())
    monkeypatch.setattr(Path, "read_bytes", counted)
    matrix = reader._read_exact_single_buffer_and_compile()
    assert reads.count(path) == 1
    assert matrix.returns.shape == (182, 6)
    assert matrix.source_kind == "exact_reviewed_private_evidence"


def test_reader_identity_and_authority_are_code_controlled_and_closed():
    assert reader.PRIVATE_PATH.is_absolute()
    assert reader.PRIVATE_SHA256 == "55b23421e81940bf6966fcc59cb9df0c36f6617c3a0e296f5d929372587fec0f"
    assert reader.PRIVATE_BYTES == 63884 and reader.PRIVATE_ROWS == 182
    assert reader.PRIVATE_ACCESS_AUTHORIZED is False
    assert reader.AUTHORITY["private_path_access_authorized"] is False
    assert reader.AUTHORITY["real_execution_or_inference_authorized"] is False
    assert reader.AUTHORITY["allocation_capital_orders_or_trades_authorized"] is False
    assert reader.__all__ == ["execute_exact_reviewed_private_evidence"]

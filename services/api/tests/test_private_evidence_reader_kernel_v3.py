from __future__ import annotations

import calendar
import csv
import io

import pytest

from app.fund_policy import private_evidence_reader_kernel_v3 as reader
from app.fund_policy.private_execution_authority_v1 import PrivateExecutionAuthority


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


def test_public_buffer_parser_remains_io_free_and_immutable():
    panel = reader._parse_verified_buffer(_public_golden_csv())
    assert panel.dataset_id == f"exact_reviewed_private_evidence_{reader.PRIVATE_SHA256}"
    assert panel.returns.shape == (182, 6)
    assert panel.returns.flags.writeable is False


def test_forged_capability_is_rejected_before_private_open(monkeypatch):
    opened = []

    def forbidden(*_args, **_kwargs):
        opened.append(True)
        raise AssertionError("private open reached")

    monkeypatch.setattr(reader.os, "open", forbidden)
    forged = PrivateExecutionAuthority("0" * 64, "1" * 64, "2" * 64, object())
    with pytest.raises(ValueError, match="capability differs"):
        reader.read_exact_private_panel(forged)
    assert opened == []


def test_reader_public_surface_has_no_unscoped_entrypoint():
    assert reader.__all__ == ["ParsedPrivatePanel", "read_exact_private_panel"]
    assert reader.PRIVATE_PATH.is_absolute()
    assert reader.PRIVATE_SHA256 == "55b23421e81940bf6966fcc59cb9df0c36f6617c3a0e296f5d929372587fec0f"

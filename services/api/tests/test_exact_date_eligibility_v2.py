import hashlib
from datetime import date

import pytest

from app.fund_policy import exact_date_eligibility_v2 as policy


def _digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_scanner_supports_quoted_newlines_without_decoding_opaque_field(tmp_path):
    path = tmp_path / "source.csv"
    path.write_bytes(
        b'date,value\r\n2026-01-30,"opaque\r\nsecret"\r\n2026-02-27,"x"\r\n'
    )
    assert policy.scan_date_column(
        path, expected_sha256=_digest(path), projected_field="date"
    ) == frozenset({date(2026, 1, 30), date(2026, 2, 27)})


def test_scanner_rejects_normalized_duplicate_headers(tmp_path):
    path = tmp_path / "source.csv"
    path.write_bytes(b"date, DATE ,value\r\n2026-01-30,2026-01-30,x\r\n")
    with pytest.raises(ValueError, match="collide after normalization"):
        policy.scan_date_column(path, expected_sha256=_digest(path), projected_field="date")


def test_scanner_rejects_hash_change_before_parse(tmp_path):
    path = tmp_path / "source.csv"
    path.write_bytes(b"date,value\r\nnot-a-date,secret\r\n")
    with pytest.raises(ValueError, match="byte hash differs"):
        policy.scan_date_column(path, expected_sha256="0" * 64, projected_field="date")


def test_non_date_projection_is_forbidden(tmp_path):
    path = tmp_path / "source.csv"
    path.write_bytes(b"date,value\r\n2026-01-30,secret\r\n")
    with pytest.raises(PermissionError, match="date-field"):
        policy.scan_date_column(path, expected_sha256=_digest(path), projected_field="value")


def test_exact_assessment_uses_joint_longest_contiguous_run():
    required = (*policy.SLEEVES, "DEXUSEU")
    anchors = {date(2011 + index // 12, index % 12 + 1, 28) for index in range(182)}
    result = policy.assess({source_id: anchors for source_id in required})
    assert result["exact_eligible_return_months"] == 181
    assert result["strategic_v4_date_only_outer_folds"] == 5
    assert result["pit_v4_date_only_outer_folds"] == 0


def test_exact_source_set_is_mandatory():
    with pytest.raises(ValueError, match="seven-source"):
        policy.assess({source_id: {date(2026, 1, 30)} for source_id in policy.SLEEVES})


def test_repository_result_validates_and_private_dates_rerun():
    result = policy.load_and_validate()
    assert result == {
        "valid": True,
        "exact_eligible_return_months": 148,
        "strategic_outer_folds": 3,
        "pit_outer_folds": 0,
    }

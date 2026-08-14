import copy
import hashlib
import json
from datetime import date

import pytest

from app.fund_policy import exact_date_eligibility as policy


def _write_csv(path, rows):
    path.write_bytes(b"date,value\n" + b"\n".join(rows) + b"\n")
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_repository_preflight_is_fail_closed_and_valid():
    result = policy.load_and_validate_preflight()
    assert result["issuer_date_scan_completed"] is True
    assert result["joint_exact_preflight_completed"] is False
    assert result["exact_eligible_return_months"] is None
    assert result["metadata_ceiling_return_months"] == 182
    assert result["outcome_access_authorized"] is False


def test_scanner_projects_only_dates_and_value_mutations_do_not_change_output(tmp_path):
    first = tmp_path / "first.csv"
    second = tmp_path / "second.csv"
    first_hash = _write_csv(first, [b"2026-01-30,1.0", b"2026-02-27,2.0"])
    second_hash = _write_csv(second, [b"2026-01-30,SECRET", b"2026-02-27,not-a-number"])
    assert policy.scan_date_column(first, expected_sha256=first_hash) == policy.scan_date_column(
        second, expected_sha256=second_hash
    )


@pytest.mark.parametrize("field", ["value", "nav", "price", "return", "adjusted_close"])
def test_value_projection_attempts_fail(tmp_path, field):
    path = tmp_path / "source.csv"
    digest = _write_csv(path, [b"2026-01-30,123"])
    with pytest.raises(PermissionError, match="value-field access forbidden"):
        policy.scan_date_column(path, expected_sha256=digest, projected_field=field)


def test_hash_must_match_before_scan(tmp_path):
    path = tmp_path / "source.csv"
    _write_csv(path, [b"not-a-date,123"])
    with pytest.raises(ValueError, match="byte hash differs"):
        policy.scan_date_column(path, expected_sha256="0" * 64)


def test_exact_source_set_is_required():
    dates = {sleeve: {date(2026, 1, 30)} for sleeve in policy.SLEEVES}
    with pytest.raises(ValueError, match="exact required date-source set"):
        policy.assess_exact_eligibility(dates)


def test_execution_without_sealed_fx_fails_closed_after_issuer_scan(tmp_path):
    issuer_root = tmp_path / "issuer"
    issuer_root.mkdir()
    series = []
    for sleeve in policy.SLEEVES:
        filename = f"{sleeve}.csv"
        digest = _write_csv(issuer_root / filename, [b"2026-01-30,do-not-read"])
        series.append({"sleeve": sleeve, "normalized": {"path": filename, "sha256": digest}})
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"series": series}))
    digest = hashlib.sha256(manifest.read_bytes()).hexdigest()
    result = policy.execute_date_only_preflight(
        outcome_manifest_path=manifest,
        outcome_manifest_sha256=digest,
        issuer_root=issuer_root,
    )
    assert result["joint_exact_preflight_completed"] is False
    assert result["exact_assessment"] is None
    assert "DEXUSEU" in result["blocker"]


def test_monthly_anchor_requires_exact_shared_date_and_seven_day_freshness():
    ids = (*policy.SLEEVES, "DEXUSEU")
    shared = {date(2026, 1, 30), date(2026, 2, 20), date(2026, 3, 31)}
    sources = {source_id: set(shared) for source_id in ids}
    sources["gold"].remove(date(2026, 3, 31))
    assert policy.monthly_common_anchors(sources, required_source_ids=ids) == (date(2026, 1, 30),)


def test_exact_assessment_uses_longest_contiguous_run():
    ids = (*policy.SLEEVES, "DEXUSEU")
    anchors = {date(2010 + index // 12, index % 12 + 1, 28) for index in range(180)}
    sources = {source_id: anchors for source_id in ids}
    result = policy.assess_exact_eligibility(sources)
    assert result["longest_contiguous_anchor_count"] == 180
    assert result["exact_contiguous_return_months"] == 179
    assert result["strategic_v3_complete_outer_folds"] == 5
    assert result["pit_v4_complete_outer_folds"] == 0


def test_canonical_mutation_fails():
    payload = json.loads(policy.DEFAULT_PATH.read_text())
    payload["metadata_ceiling"]["potential_full_common_return_months"] = 183
    with pytest.raises(ValueError, match="content differs"):
        policy.validate_preflight(payload)


def test_semantic_rebind_cannot_fabricate_exact_count(monkeypatch):
    payload = copy.deepcopy(json.loads(policy.DEFAULT_PATH.read_text()))
    payload["execution"]["exact_eligible_return_months"] = 182
    monkeypatch.setattr(policy, "CANONICAL_SHA256", policy.canonical_hash(payload))
    with pytest.raises(ValueError, match="fabricate counts"):
        policy.validate_preflight(payload)

from __future__ import annotations

import csv
import hashlib
import json

import pytest

from app.fund_policy.canonical_publication import build_publication_rows, publication_summary


def _fixture(tmp_path):
    candidate = tmp_path / "candidate.csv"
    with candidate.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=("date", "value"))
        writer.writeheader()
        writer.writerows([{"date": "2026-01-01", "value": "100"}])
    lineage = tmp_path / "lineage.json"
    lineage.write_text(json.dumps({
        "normalized_sha256": hashlib.sha256(candidate.read_bytes()).hexdigest(),
        "row_count": 1,
        "generated_at": "2026-08-04T00:00:00+00:00",
        "policy_currency": "EUR",
        "methodology_version": "v1",
        "instrument_id": "i",
        "sleeve": "sleeve",
        "first_date": "2026-01-01",
        "last_date": "2026-01-01",
        "controls": {"candidate_admitted": False, "capital_deployment_authorized": False},
    }))
    return candidate, lineage


def test_publication_package_preserves_fail_closed_candidate_semantics(tmp_path):
    candidate, lineage = _fixture(tmp_path)
    rows, _ = build_publication_rows(
        candidate, lineage, measurement_profile_id="m", series_id="s", source_provider="p",
        instrument_id="i", sleeve="sleeve", policy_currency="EUR",
    )
    assert rows[0]["value_type"] == "research_total_return_index_candidate"
    assert len(rows[0]["content_hash"]) == 64


def test_publication_package_rejects_tampering(tmp_path):
    candidate, lineage = _fixture(tmp_path)
    candidate.write_text("date,value\n2026-01-01,101\n")
    with pytest.raises(ValueError, match="hash"):
        build_publication_rows(
            candidate, lineage, measurement_profile_id="m", series_id="s", source_provider="p",
            instrument_id="i", sleeve="sleeve", policy_currency="EUR",
        )


def test_publication_package_rejects_cross_instrument_mapping(tmp_path):
    candidate, lineage = _fixture(tmp_path)
    with pytest.raises(ValueError, match="identity"):
        build_publication_rows(
            candidate, lineage, measurement_profile_id="m", series_id="s", source_provider="p",
            instrument_id="other", sleeve="sleeve", policy_currency="EUR",
        )


@pytest.mark.parametrize("bad_value", ["nan", "inf", "-1"])
def test_publication_package_rejects_invalid_values(tmp_path, bad_value):
    candidate, lineage = _fixture(tmp_path)
    candidate.write_text(f"date,value\n2026-01-01,{bad_value}\n")
    payload = json.loads(lineage.read_text())
    payload["normalized_sha256"] = hashlib.sha256(candidate.read_bytes()).hexdigest()
    lineage.write_text(json.dumps(payload))
    with pytest.raises(ValueError, match="finite and positive"):
        build_publication_rows(
            candidate, lineage, measurement_profile_id="m", series_id="s", source_provider="p",
            instrument_id="i", sleeve="sleeve", policy_currency="EUR",
        )


def test_publication_package_rejects_malformed_date(tmp_path):
    candidate, lineage = _fixture(tmp_path)
    candidate.write_text("date,value\n2026-02-30,100\n")
    payload = json.loads(lineage.read_text())
    payload["normalized_sha256"] = hashlib.sha256(candidate.read_bytes()).hexdigest()
    payload["first_date"] = payload["last_date"] = "2026-02-30"
    lineage.write_text(json.dumps(payload))
    with pytest.raises(ValueError):
        build_publication_rows(
            candidate, lineage, measurement_profile_id="m", series_id="s", source_provider="p",
            instrument_id="i", sleeve="sleeve", policy_currency="EUR",
        )


def test_publication_package_rejects_duplicate_dates(tmp_path):
    candidate, lineage = _fixture(tmp_path)
    candidate.write_text("date,value\n2026-01-01,100\n2026-01-01,101\n")
    payload = json.loads(lineage.read_text())
    payload["normalized_sha256"] = hashlib.sha256(candidate.read_bytes()).hexdigest()
    payload["row_count"] = 2
    lineage.write_text(json.dumps(payload))
    with pytest.raises(ValueError, match="dates"):
        build_publication_rows(
            candidate, lineage, measurement_profile_id="m", series_id="s", source_provider="p",
            instrument_id="i", sleeve="sleeve", policy_currency="EUR",
        )


def test_publication_summary_excludes_paper_only_managed_futures_from_blockers():
    summary = publication_summary(
        owner_profile_id="owner",
        measurement_profile_id="measurement",
        series=[],
        row_count=0,
    )

    assert "managed_futures_series_unresolved" not in summary["remaining_blockers"]
    assert summary["deferred_or_excluded_scope"]["managed_futures"] == (
        "owner_accepted_paper_only_zero_deployable_weight"
    )

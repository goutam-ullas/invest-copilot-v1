from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pytest

from app.fund_policy import local_regime_history_inventory_v2 as inventory


def _rows(series_id="INDPRO", months=130, skipped_month=None, lag_days=20):
    rows = []
    year, month = 2010, 1
    for index in range(months):
        observed = date(year, month, 1)
        if index != skipped_month:
            rows.append(
                {
                    "source_id": "fred_alfred",
                    "series_id": series_id,
                    "observation_date": observed.isoformat(),
                    "available_at": datetime.combine(observed + timedelta(days=lag_days), datetime.min.time(), tzinfo=timezone.utc),
                    "retrieved_at": datetime(2026, 8, 8, tzinfo=timezone.utc),
                    "release_id": "release",
                    "revision_id": "revision",
                    "source_registry_hash": "b" * 64,
                    "source_payload_hash": "a" * 64,
                }
            )
        month += 1
        if month == 13:
            month = 1
            year += 1
    return rows


def test_timestamp_coverage_never_becomes_verified_pit_without_authority():
    output = inventory.build_inventory(_rows())
    row = output["series"][0]
    assert row["metadata_timestamp_window_candidate"] is True
    assert row["source_authority_disposition"] == "unverified_release_semantics_or_raw_archive"
    assert row["verified_historical_pit_candidate"] is False
    assert row["timing_calibration_eligible"] is False
    assert output["summary"]["verified_historical_pit_candidate_count"] == 0


def test_fiscal_series_is_explicitly_downgraded():
    output = inventory.build_inventory(_rows(series_id="MTSDS133FMS"))
    row = output["series"][0]
    assert row["metadata_timestamp_window_candidate"] is True
    assert row["source_authority_disposition"] == "explicit_historical_pit_denial"
    assert row["timing_calibration_eligible"] is False


def test_as_of_cutoff_and_registry_groups_are_bound():
    rows = _rows()
    output = inventory.build_inventory(rows)
    assert output["snapshot"]["metadata_row_count"] == 130
    assert output["snapshot"]["source_registry_groups"] == [
        {"source_registry_hash": "b" * 64, "row_count": 130}
    ]
    rows[0]["retrieved_at"] = inventory.AS_OF_CUTOFF
    with pytest.raises(inventory.LocalRegimeHistoryInventoryV2Error, match="as-of cutoff"):
        inventory.build_inventory(rows)


def test_candidate_requires_120_consecutive_months():
    output = inventory.build_inventory(_rows(months=130, skipped_month=65))
    row = output["series"][0]
    assert row["timestamp_window_month_count"] == 129
    assert row["longest_consecutive_timestamp_window_months"] < 120
    assert row["metadata_timestamp_window_candidate"] is False


def test_real_yield_requires_joint_consecutive_component_history():
    rows = _rows(series_id="DGS10", lag_days=5) + _rows(series_id="T10YIE", lag_days=5)
    output = inventory.build_inventory(rows)
    derived = output["derived_concepts"][0]
    assert derived["joint_timestamp_window_month_count"] == 130
    assert derived["longest_consecutive_joint_timestamp_window_months"] == 130
    assert derived["metadata_feasibility"] is True
    assert derived["timing_calibration_eligible"] is False

    gapped = _rows(series_id="DGS10", lag_days=5) + _rows(
        series_id="T10YIE", skipped_month=65, lag_days=5
    )
    output = inventory.build_inventory(gapped)
    assert output["derived_concepts"][0]["metadata_feasibility"] is False

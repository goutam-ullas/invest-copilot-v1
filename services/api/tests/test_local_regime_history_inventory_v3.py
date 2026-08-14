from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from app.fund_policy import local_regime_history_inventory_v3 as inventory


def _rows(series_id: str, registry_hash: str, months: int = 130):
    rows = []
    year, month = 2010, 1
    for _ in range(months):
        observed = date(year, month, 1)
        rows.append(
            {
                "source_id": "fred_alfred",
                "series_id": series_id,
                "observation_date": observed,
                "available_at": datetime.combine(observed + timedelta(days=20), datetime.min.time(), tzinfo=timezone.utc),
                "retrieved_at": datetime(2026, 8, 8, tzinfo=timezone.utc),
                "release_id": "release",
                "revision_id": "revision",
                "source_registry_hash": registry_hash,
                "source_payload_hash": "a" * 64,
            }
        )
        month = month % 12 + 1
        if month == 1:
            year += 1
    return rows


def test_denial_is_assigned_by_registry_to_all_fiscal_package_series():
    rows = []
    for series_id in sorted(inventory.FISCAL_DENIED_SERIES):
        rows.extend(_rows(series_id, inventory.FISCAL_DENIED_REGISTRY_HASH))
    output = inventory.build_inventory(rows)
    assert {
        row["series_id"] for row in output["series"]
        if row["source_authority_disposition"] == "explicit_historical_pit_denial_by_registry_package"
    } == inventory.FISCAL_DENIED_SERIES
    assert all(row["timing_calibration_eligible"] is False for row in output["series"])


def test_descriptive_permission_is_explicitly_metadata_only():
    output = inventory.build_inventory(_rows("INDPRO", "b" * 64))
    row = output["series"][0]
    assert "descriptive_regime_context_eligible" not in row
    assert row["metadata_descriptive_coverage_candidate"] is True
    assert row["economic_values_may_be_used_for_descriptive_context"] is False
    assert output["use_disposition"]["metadata_coverage_description"] == "permitted_by_series_flag"
    assert output["use_disposition"]["economic_value_descriptive_context"].startswith("blocked")

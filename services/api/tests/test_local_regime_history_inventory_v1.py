from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pytest

from app.fund_policy import local_regime_history_inventory_v1 as inventory


def _rows(source_id="fred_alfred", series_id="INDPRO", months=130, lag_days=20):
    rows = []
    year, month = 2010, 1
    for index in range(months):
        observed = date(year, month, 1)
        rows.append(
            {
                "source_id": source_id,
                "series_id": series_id,
                "observation_date": observed.isoformat(),
                "available_at": datetime.combine(
                    observed + timedelta(days=lag_days), datetime.min.time(), tzinfo=timezone.utc
                ),
                "source_payload_hash": "a" * 64,
            }
        )
        month += 1
        if month == 13:
            month = 1
            year += 1
    return rows


def test_classifies_true_contemporaneous_coverage_without_values():
    output = inventory.build_inventory(_rows())
    row = output["series"][0]
    assert row["vintage_authority"] == "strict_point_in_time_candidate"
    assert row["timing_calibration_eligible"] is True
    assert row["economic_values_accessed"] is False
    assert output["authority"]["regime_timing_rule_authorized"] is False


def test_long_backfill_is_descriptive_not_point_in_time():
    rows = _rows(lag_days=400)
    output = inventory.build_inventory(rows)
    row = output["series"][0]
    assert row["vintage_authority"] == "current_or_backfilled_history_descriptive_only"
    assert row["descriptive_regime_context_eligible"] is True
    assert row["timing_calibration_eligible"] is False


def test_bad_lineage_or_unmapped_series_fails_closed():
    rows = _rows()
    rows[0]["source_payload_hash"] = "bad"
    output = inventory.build_inventory(rows)
    assert output["series"][0]["lineage_hashes_complete"] is False
    assert output["series"][0]["timing_calibration_eligible"] is False
    with pytest.raises(inventory.LocalRegimeHistoryInventoryError, match="unmapped series"):
        inventory.build_inventory(_rows(series_id="UNKNOWN"))


def test_real_yield_requires_both_point_in_time_components():
    rows = _rows(series_id="DGS10", lag_days=5) + _rows(series_id="T10YIE", lag_days=5)
    output = inventory.build_inventory(rows)
    assert output["derived_concepts"] == [
        {
            "geography": "US",
            "concept": "real_yield",
            "formula": "DGS10_minus_T10YIE",
            "component_series": ["DGS10", "T10YIE"],
            "timing_calibration_eligible": True,
        }
    ]

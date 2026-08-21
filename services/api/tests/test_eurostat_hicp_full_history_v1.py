from __future__ import annotations

import json

import pytest

from app.fund_policy.eurostat_hicp_full_history_v1 import (
    CURRENT_EXPECTED,
    FPD_EXPECTED,
    conservative_available_at,
    content_sanity,
    normalize_full_history,
    parse_monthly_singleton_cube,
)


def payload(*, current: bool, count: int = 301) -> bytes:
    expected = CURRENT_EXPECTED if current else FPD_EXPECTED
    months = []
    year, month = 2000, 1
    for _ in range(count):
        months.append(f"{year:04d}-{month:02d}")
        month += 1
        if month == 13:
            year, month = year + 1, 1
    dimensions = {
        name: {"category": {"index": {category: 0}}}
        for name, category in expected["categories"].items()
    }
    dimensions["time"] = {"category": {"index": dict(zip(months, range(count)))}}
    return json.dumps({
        "class": "dataset", "source": "ESTAT", "id": expected["ids"],
        "size": [1] * (len(expected["ids"]) - 1) + [count],
        "dimension": dimensions,
        "value": {str(index): 80 + index * .1 for index in range(count)},
        "label": "test", "updated": "2026-08-21",
    }).encode()


def test_full_history_normalization_uses_conservative_availability_and_current_snapshot():
    rows, summary = normalize_full_history(
        payload(current=False), payload(current=True),
        retrieved_at="2026-08-21T00:00:00+00:00",
    )
    assert len(rows) == 301
    assert rows[0]["first_release_available_at"] == "2000-03-01T00:00:00+00:00"
    assert rows[0]["revised_value_semantics"] == "current_prc_hicp_midx_snapshot"
    assert summary["common_nonzero_revision_months"] == 0
    assert content_sanity(rows)["missingness"] == 0


def test_current_series_may_end_before_first_release_series():
    rows, summary = normalize_full_history(
        payload(current=False, count=303), payload(current=True, count=301),
        retrieved_at="2026-08-21T00:00:00+00:00",
    )
    assert summary["fallback_months_after_current_series_end"] == 2
    assert rows[-1]["revised_value_semantics"].startswith("fpd_latest_value_fallback")


def test_parser_rejects_short_or_non_contiguous_history():
    with pytest.raises(ValueError, match="unexpectedly short"):
        parse_monthly_singleton_cube(
            payload(current=False, count=12),
            expected_ids=FPD_EXPECTED["ids"],
            expected_categories=FPD_EXPECTED["categories"],
        )
    broken = json.loads(payload(current=False))
    broken["dimension"]["time"]["category"]["index"].pop("2000-02")
    broken["size"][-1] -= 1
    with pytest.raises(ValueError, match="contiguous"):
        parse_monthly_singleton_cube(
            json.dumps(broken).encode(),
            expected_ids=FPD_EXPECTED["ids"],
            expected_categories=FPD_EXPECTED["categories"],
        )


def test_conservative_availability_handles_year_end():
    assert conservative_available_at("2025-12") == "2026-02-01T00:00:00+00:00"

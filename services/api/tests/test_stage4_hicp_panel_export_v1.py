from __future__ import annotations

from datetime import date

import pytest

from app.fund_policy import stage4_hicp_panel_export_v1 as export


def _month_range():
    year, month = 2015, 11
    for _ in range(export.EXPECTED_MONTHS):
        yield f"{year:04d}-{month:02d}"
        month += 1
        if month == 13:
            year += 1
            month = 1


def _rows():
    rows = []
    for index, month in enumerate(_month_range()):
        date.fromisoformat(month + "-01")
        for release in export.RELEASE_TYPES:
            rows.append(
                {
                    "observation_month": month,
                    "value": 100.0 + index,
                    "release_type": release,
                    "published_at": month + "-28T23:59:59+00:00",
                    "source_vintage": "fixture:" + release,
                    "content_hash": ("a" if release == "first_release" else "b") * 64,
                }
            )
    return rows


def test_builds_complete_deterministic_panel():
    panel = export.build_panel(_rows())
    assert panel["observation_count_per_release"] == 129
    assert panel["first_month"] == "2015-11"
    assert panel["last_month"] == "2026-07"
    assert len(panel["observations"]) == 129
    assert export.canonical_bytes(panel) == export.canonical_bytes(panel)


def test_missing_duplicate_or_invalid_lineage_fails():
    rows = _rows()
    with pytest.raises(export.HICPPanelExportError, match="row count differs"):
        export.build_panel(rows[:-1])
    rows = _rows()
    rows[1]["release_type"] = "first_release"
    with pytest.raises(export.HICPPanelExportError, match="release identity differs"):
        export.build_panel(rows)
    rows = _rows()
    rows[0]["content_hash"] = "not-a-hash"
    with pytest.raises(export.HICPPanelExportError, match="lineage hash is invalid"):
        export.build_panel(rows)


def test_authority_remains_closed():
    authority = export.build_panel(_rows())["authority"]
    assert authority["real_return_research_input"] is True
    assert all(value is False for key, value in authority.items() if key != "real_return_research_input")


def test_invalid_month_timestamp_or_release_chronology_fails():
    rows = _rows()
    rows[0]["observation_month"] = "2015-11-30"
    with pytest.raises(export.HICPPanelExportError, match="month is invalid"):
        export.build_panel(rows)
    rows = _rows()
    rows[0]["published_at"] = "not-a-timestamp"
    with pytest.raises(export.HICPPanelExportError, match="timestamp is invalid"):
        export.build_panel(rows)
    rows = _rows()
    rows[1]["published_at"] = "2015-11-01T00:00:00+00:00"
    rows[0]["published_at"] = "2015-12-01T00:00:00+00:00"
    with pytest.raises(export.HICPPanelExportError, match="release chronology is invalid"):
        export.build_panel(rows)

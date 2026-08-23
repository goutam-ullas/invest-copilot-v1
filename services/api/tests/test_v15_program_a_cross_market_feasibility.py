from __future__ import annotations

import hashlib
import json
from pathlib import Path

from app.fund_policy.v15_program_a_cross_market_feasibility import (
    MarketCoverage,
    cross_market_geometry,
    market_geometry,
)


ROOT = Path(__file__).resolve().parents[3]


def _coverage(market: str, start: str) -> MarketCoverage:
    return MarketCoverage(
        market=market,
        first_feature_origin=start,
        last_outcome_month="2026-07",
        feature_source="test",
        source_authority="test_only",
        unresolved_contracts=(),
    )


def test_uk_populated_ten_year_geometry_supplies_35_nonoverlapping_origins():
    result = market_geometry(_coverage("UK", "1985-01"))
    assert result["first_evaluation_origin"] == "1991-01"
    assert result["last_evaluation_origin"] == "2025-01"
    assert result["annual_origin_count"] == 35


def test_cross_market_cells_do_not_masquerade_as_independent_years():
    result = cross_market_geometry(
        (
            _coverage("UK", "1985-01"),
            _coverage("US", "2003-01"),
            _coverage("EUR", "2011-02"),
        )
    )
    assert result["raw_market_year_cells"] == 61
    assert result["unique_calendar_year_blocks"] == 35
    assert result["conservative_power_block_count"] == 35


def test_empty_market_set_fails_closed():
    try:
        cross_market_geometry(())
    except ValueError as exc:
        assert "at least one market" in str(exc)
    else:
        raise AssertionError("empty market set did not fail")


def test_source_receipt_enforces_populated_cell_boundary_without_values():
    receipt = json.loads(
        (ROOT / "docs/fund/v15-program-a-cross-market-source-coverage-receipt-v1-2026-08-22.json").read_text()
    )
    assert receipt["status"] == "METADATA_COVERAGE_VERIFIED_VALUES_UNREAD"
    assert receipt["authority"]["economic_value_access"] is False
    assert receipt["content_sanity"]["real_ten_year"]["first_non_null_month_end"] == "1985-01-31"
    assert receipt["content_sanity"]["real_ten_year"]["pre_1985_date_rows_have_blank_ten_year_cells"] is True


def test_generated_result_binds_full_computation_and_closes_authority():
    result = json.loads(
        (ROOT / "docs/fund/v15-program-a-cross-market-feasibility-result-v1-2026-08-21.json").read_text()
    )
    paths = {
        "module_sha256": ROOT / "services/api/app/fund_policy/v15_program_a_cross_market_feasibility.py",
        "power_module_sha256": ROOT / "services/api/app/fund_policy/v15_rates_score_power.py",
        "runner_sha256": ROOT / "services/api/scripts/run_v15_program_a_cross_market_feasibility.py",
        "test_sha256": Path(__file__),
        "source_coverage_receipt_sha256": ROOT / "docs/fund/v15-program-a-cross-market-source-coverage-receipt-v1-2026-08-22.json",
    }
    for key, path in paths.items():
        assert result["bindings"][key] == hashlib.sha256(path.read_bytes()).hexdigest()
    assert result["status"] == "CROSS_MARKET_HISTORY_FEASIBLE_SOURCE_ADMISSION_PENDING"
    assert result["power"]["worst_sensitivity_power"]["0.50"] < 0.80
    assert result["power"]["worst_sensitivity_power"]["0.75"] >= 0.80
    assert not any(result["authority"].values())
    assert not any(result["results_blind"].values())

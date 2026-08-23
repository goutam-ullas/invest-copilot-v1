from datetime import date

import pytest

from app.fund_policy.v15_uk_raw_source import (
    nonoverlapping_quarter_origins,
    numeric_sanity,
    parse_ons_month,
    reconstruct_total_return_index,
    return_sanity,
    splice_published_index,
    validate_header_cells,
)
from scripts.acquire_v15_program_a_uk_rpi import overlap_check, parse_cdko, parse_chaw


def test_parse_ons_month_accepts_monthly_rows_only():
    assert parse_ons_month("1987 JAN") == date(1987, 1, 1)
    assert parse_ons_month("2026 jul") == date(2026, 7, 1)
    with pytest.raises(ValueError, match="not an ONS monthly period"):
        parse_ons_month("1987")


def test_parse_chaw_requires_identity_and_monthly_history():
    rows = [
        '"Title","RPI"',
        '"CDID","CHAW"',
        '"Source dataset ID","MM23"',
        '"PreUnit",""',
        '"Unit","Index"',
        '"Release date","01-01-2026"',
        '"Next release","01-02-2026"',
        '"Important notes",""',
    ]
    year, month = 1970, 1
    for index in range(501):
        label = f"{year:04d} {date(2000, month, 1).strftime('%b').upper()}"
        rows.append(f'"{label}","{100 + index / 10}"')
        month += 1
        if month == 13:
            month = 1
            year += 1
    metadata, observations = parse_chaw(("\n".join(rows) + "\n").encode())
    assert metadata["CDID"] == "CHAW"
    assert len(observations) == 501


def test_overlap_check_compares_returns_across_different_index_bases():
    dates = [date(2000, month, 1) for month in range(1, 13)]
    dates += [date(2001, month, 1) for month in range(1, 13)]
    dates *= 20
    dates = [date(1980 + index // 12, index % 12 + 1, 1) for index in range(480)]
    left = [(when, 100.0 + index) for index, when in enumerate(dates)]
    right = [(when, 400.0 + 4 * index) for index, when in enumerate(dates)]
    result = overlap_check(left, right)
    assert result["months"] == 480
    assert result["maximum_absolute_monthly_return_difference_bp"] == pytest.approx(0.0)


def test_nonoverlapping_quarters_require_both_endpoints_and_apply_warmup():
    dates = [date(2000, month, 28) for month in range(1, 13)] + [date(2001, 1, 31)]
    assert nonoverlapping_quarter_origins(dates) == [
        date(2000, 1, 28),
        date(2000, 4, 28),
        date(2000, 7, 28),
        date(2000, 10, 28),
    ]
    assert nonoverlapping_quarter_origins(dates, warmup_quarters=2) == [
        date(2000, 7, 28),
        date(2000, 10, 28),
    ]


def test_missing_endpoint_removes_affected_block():
    dates = [date(2000, month, 28) for month in range(1, 10) if month != 4]
    assert nonoverlapping_quarter_origins(dates) == []


def test_numeric_sanity_reports_values_and_rejects_nonfinite():
    sanity = numeric_sanity(
        [(date(2000, 2, 1), 0.0), (date(2000, 1, 1), -1.0)], unit="index"
    )
    assert sanity["first"] == [["2000-01-01", -1.0], ["2000-02-01", 0.0]]
    assert sanity["negative"] == 1
    assert sanity["zero"] == 1
    with pytest.raises(ValueError, match="non-finite"):
        numeric_sanity([(date(2000, 1, 1), float("nan"))], unit="index")


def test_return_sanity_reports_extreme_dates_and_rejects_total_loss_breach():
    sanity = return_sanity(
        [(date(2000, 1, 1), -0.1), (date(2000, 4, 1), 0.2)], unit="quarterly_return"
    )
    assert sanity["minimum"] == ["2000-01-01", -0.1]
    assert sanity["maximum"] == ["2000-04-01", 0.2]
    with pytest.raises(ValueError, match="invalid returns"):
        return_sanity([(date(2000, 1, 1), -1.0)], unit="quarterly_return")


def test_validate_header_cells_checks_group_and_leaf_labels():
    cells = {(0, 15): "Index", (1, 21): "All stocks"}
    validate_header_cells(cells, cells)
    with pytest.raises(ValueError, match="unexpected source header"):
        validate_header_cells(cells, {(0, 15): "TRI"})


def test_return_index_reconstruction_handles_ytd_reset():
    result = reconstruct_total_return_index(
        [
            (date(1999, 11, 30), 100.0, 4.0),
            (date(1999, 12, 31), 101.0, 4.5),
            (date(2000, 1, 31), 100.0, 0.4),
        ]
    )
    assert result[1][1] == pytest.approx(100.0 * 101.0 / 99.5)
    assert result[2][1] == pytest.approx(result[1][1] * 100.0 / 100.6)


def test_return_index_reconstruction_rejects_nonpositive_ex_dividend_price():
    with pytest.raises(ValueError, match="invalid ex-dividend price"):
        reconstruct_total_return_index(
            [(date(2000, 1, 31), 1.0, 0.0), (date(2000, 2, 29), 1.0, 1.0)]
        )


def test_return_index_reconstruction_rejects_month_gaps():
    with pytest.raises(ValueError, match="consecutive"):
        reconstruct_total_return_index(
            [(date(2000, 1, 31), 100.0, 0.0), (date(2000, 3, 31), 101.0, 0.5)]
        )


def test_splice_published_index_preserves_level_at_handoff():
    result = splice_published_index(
        {1: 100.0, 2: 102.0, 3: 103.0}, {2: 1_000.0, 3: 1_020.0}
    )
    assert result[1] == 100.0
    assert result[2] == 102.0
    assert result[3] == pytest.approx(104.04)

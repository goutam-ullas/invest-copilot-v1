from __future__ import annotations

from datetime import date
from io import BytesIO

from openpyxl import Workbook
import pytest

from app.fund_policy.v15_official_linker_reconstruction import (
    BondQuote,
    deduplicate_quotes,
    month_end_rows,
    parse_bundesbank_workbook,
    reconstruct_daily_benchmark,
)


def _workbook_bytes() -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "31.01.2011"
    sheet.append(["ISIN", "Coupon", "Description", "Maturity", "Residual", "Volume", "Price", "Yield", "Dirty"])
    sheet.append(["DE0000000001", 2.0, "Bund", "31.01.2019", "8/0", 20, 100, 2.0, 101])
    sheet.append(["DE0000000002", 2.5, "Bund", date(2023, 1, 31), "12/0", 20, 100, 3.0, 101])
    sheet.append(["DE0000000003", 1.0, "DBRI I/L", date(2021, 1, 31), "10/0", 10, 100, 0.5, 110])
    workbook.create_sheet("Active8_Reference_Sheet")
    output = BytesIO()
    workbook.save(output)
    return output.getvalue()


def _workbook_with_dated_reference_cell() -> bytes:
    workbook = Workbook()
    reference = workbook.active
    reference.title = "Active8_Reference_Sheet"
    reference.append(["15.05.2025"])
    reference.append(["DE0000000001", 2.0, "Bund", "31.01.2030", "8/0", 20, 100, 2.0, 101])
    output = BytesIO()
    workbook.save(output)
    return output.getvalue()


def _legacy_workbook_bytes() -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Renditetabelle"
    sheet.append([None, None, None, "Prices and yields as of 31.01.11"])
    sheet.append([])
    sheet.append([])
    sheet.append(["DE000", 113725, "5", 1.25, "Bund", date(2019, 1, 31), "8 / 0", 15, 100.05, 2.0, None, 101.0])
    output = BytesIO()
    workbook.save(output)
    return output.getvalue()


def test_parse_new_workbook_and_reconstruct_breakeven():
    quotes = parse_bundesbank_workbook(_workbook_bytes())
    assert len(quotes) == 3
    assert sum(quote.inflation_linked for quote in quotes) == 1
    result = reconstruct_daily_benchmark(quotes)
    assert len(result) == 1
    assert result[0]["linker_isin"] == "DE0000000003"
    assert result[0]["matched_nominal_yield_percent"] == pytest.approx(2.50034, abs=1e-5)
    assert result[0]["derived_breakeven_percent"] == pytest.approx(2.00034, abs=1e-5)


def test_reference_sheet_with_dated_cell_is_never_parsed_as_quotes():
    assert parse_bundesbank_workbook(_workbook_with_dated_reference_cell()) == []


def test_sheet_outside_archive_month_is_ignored():
    assert parse_bundesbank_workbook(
        _workbook_bytes(), expected_year_month="2011-02"
    ) == []


def test_legacy_renditetabelle_uses_bounded_header_date():
    quotes = parse_bundesbank_workbook(
        _legacy_workbook_bytes(), expected_year_month="2011-01"
    )
    assert len(quotes) == 1
    assert quotes[0].observation_date == date(2011, 1, 31)


def test_frozen_selection_prefers_target_then_larger_issue():
    common = dict(
        observation_date=date(2020, 1, 31), coupon_percent=1.0,
        issue_volume_eur_bn=10.0, clean_price=100.0, dirty_price=100.0,
    )
    quotes = [
        BondQuote(isin="N1", description="Bund", maturity_date=date(2028, 1, 31), yield_percent=1.0, inflation_linked=False, **common),
        BondQuote(isin="N2", description="Bund", maturity_date=date(2032, 1, 31), yield_percent=3.0, inflation_linked=False, **common),
        BondQuote(isin="L1", description="DBRI I/L", maturity_date=date(2030, 1, 31), yield_percent=0.5, inflation_linked=True, **common),
        BondQuote(isin="L2", description="DBRI I/L", maturity_date=date(2030, 2, 1), yield_percent=0.4, inflation_linked=True, issue_volume_eur_bn=5.0, observation_date=common["observation_date"], coupon_percent=1.0, clean_price=100.0, dirty_price=100.0),
    ]
    result = reconstruct_daily_benchmark(quotes)
    assert result[0]["linker_isin"] == "L1"


def test_month_end_rows_keep_latest_observation():
    rows = [
        {"observation_date": "2020-01-02", "value": 1},
        {"observation_date": "2020-01-31", "value": 2},
        {"observation_date": "2020-02-28", "value": 3},
    ]
    assert [row["value"] for row in month_end_rows(rows)] == [2, 3]


def test_parser_rejects_malformed_economic_values():
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "31.01.2011"
    sheet.append(["ISIN", "Coupon", "Description", "Maturity", "Residual", "Volume", "Price", "Yield", "Dirty"])
    sheet.append(["DE0000000001", 2.0, "Bund", "31.01.2019", "8/0", 20, 11000, 70, 11001])
    output = BytesIO()
    workbook.save(output)
    assert parse_bundesbank_workbook(output.getvalue()) == []


def test_deduplicate_quotes_removes_exact_and_rejects_conflict():
    quote = BondQuote(
        observation_date=date(2020, 1, 31), isin="DE0000000001",
        coupon_percent=1.0, description="Bund", maturity_date=date(2030, 1, 31),
        issue_volume_eur_bn=10.0, clean_price=100.0, yield_percent=1.0,
        dirty_price=100.0, inflation_linked=False,
    )
    unique, removed = deduplicate_quotes([quote, quote])
    assert unique == [quote]
    assert removed == 1
    conflicting = BondQuote(**{**quote.__dict__, "yield_percent": 2.0})
    with pytest.raises(ValueError, match="conflicting Bundesbank quote"):
        deduplicate_quotes([quote, conflicting])


def test_reconstruction_requires_nominal_brackets():
    common = dict(
        observation_date=date(2020, 1, 31), coupon_percent=1.0,
        issue_volume_eur_bn=10.0, clean_price=100.0, dirty_price=100.0,
    )
    quotes = [
        BondQuote(isin="N1", description="Bund", maturity_date=date(2025, 1, 31), yield_percent=1.0, inflation_linked=False, **common),
        BondQuote(isin="L1", description="DBRI I/L", maturity_date=date(2030, 1, 31), yield_percent=0.5, inflation_linked=True, **common),
    ]
    assert reconstruct_daily_benchmark(quotes) == []

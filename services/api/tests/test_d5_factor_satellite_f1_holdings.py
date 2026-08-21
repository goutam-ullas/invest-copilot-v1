from __future__ import annotations

import copy
import io
import json
import zipfile

import pytest

from app.fund_policy import d5_factor_satellite_f1_holdings as holdings


pytestmark = pytest.mark.unit


def _rows(prefix: str, weights=(60.0, 40.0), *, categories=True):
    return [
        {
            "isin": f"US000000000{index}",
            "name": f"{prefix} {index}",
            "weight_percent": weight,
            "country": "US" if categories else None,
            "sector": "Technology" if categories else None,
        }
        for index, weight in enumerate(weights)
    ]


def _snapshot(source_id: str, as_of="2026-08-13", rows=None):
    value = holdings._validated_snapshot(source_id, as_of, rows or _rows(source_id))
    value.update(byte_count=100, sha256="a" * 64)
    return value


def _is3r_body(*, as_of=20260813, weight=(60.0, 40.0)):
    points = {
        "asOfDate": {"value": as_of},
        "isin": {"value": ["US0000000000", "US0000000001"]},
        "issueName": {"value": ["A", "B"]},
        "holdingPercent": {"value": list(weight)},
        "countryOfRisk": {"value": ["US", "US"]},
        "sectorName": {"value": ["Technology", "Technology"]},
        "assetClass": {"value": ["Equity", "Equity"]},
    }
    return json.dumps({
        "productId": 270051,
        "fundName": "iShares Edge MSCI World Momentum Factor UCITS ETF",
        "componentsByNameMap": {"holdings": {"containersByNameMap": {"all": {"dataPointsByNameMap": points}}}},
    }).encode()


def _avwc_body(weight=(60.0, 40.0)):
    entries = []
    for index, value in enumerate(weight):
        entries.append(
            '{name:"NAME",ticker:"T",securityType:"COMMON STOCK",cusip:"CUSIP",'
            f'isin:"US000000000{index}",sedol:"SEDOL",shareQuantity:"1",contractCount:"0",'
            f'baseMarketValue:"1",weight:"{value:.2f}%",coupon:"0"}}'
        )
    return (
        "<html>Avantis Global Equity UCITS ETF Total Holdings AS OF 2026/08/14<script>"
        + ",".join(entries)
        + "</script></html>"
    ).encode()


def _spyi_xlsx():
    shared = [
        "Fund Name:", "State Street Fund", "ISIN:", "IE00B3YLTY66", "Ticker Symbol:", "SPYI GY",
        "Holdings As Of:", "13-Aug-2026", "ISIN", "SEDOL", "Security Name", "Currency",
        "Number of Shares", "Percent of Fund", "Trade Country Name", "Local Price",
        "Sector Classification", "Industry Classification", "Base Market Value",
        "US0000000000", "S0", "A", "USD", "US", "Technology", "Industry",
        "US0000000001", "S1", "B",
    ]
    lookup = {value: index for index, value in enumerate(shared)}

    def row(values):
        cells = []
        for value in values:
            if isinstance(value, str):
                cells.append(f'<c t="s"><v>{lookup[value]}</v></c>')
            else:
                cells.append(f"<c><v>{value}</v></c>")
        return "<row>" + "".join(cells) + "</row>"

    sheet_rows = [
        row(["Fund Name:", "State Street Fund"]),
        row(["ISIN:", "IE00B3YLTY66"]),
        row(["Ticker Symbol:", "SPYI GY"]),
        row(["Holdings As Of:", "13-Aug-2026"]),
        row([]),
        row(shared[8:19]),
        row(["US0000000000", "S0", "A", "USD", 1, 60, "US", 1, "Technology", "Industry", 60]),
        row(["US0000000001", "S1", "B", "USD", 1, 40, "US", 1, "Technology", "Industry", 40]),
    ]
    strings = "".join(f"<si><t>{value}</t></si>" for value in shared)
    ns = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        archive.writestr("xl/sharedStrings.xml", f'<sst xmlns="{ns}">{strings}</sst>')
        archive.writestr("xl/worksheets/sheet1.xml", f'<worksheet xmlns="{ns}"><sheetData>{"".join(sheet_rows)}</sheetData></worksheet>')
    return output.getvalue()


def test_all_three_exact_source_formats_parse_and_preserve_coverage():
    parsed = [
        holdings.parse_source(holdings.SOURCE_REGISTRY[0], _spyi_xlsx(), "application/octet-stream"),
        holdings.parse_source(holdings.SOURCE_REGISTRY[1], _avwc_body(), "text/html; charset=utf-8"),
        holdings.parse_source(holdings.SOURCE_REGISTRY[2], _is3r_body(), "application/json"),
    ]
    assert [item["security_count"] for item in parsed] == [2, 2, 2]
    assert [item["as_of"] for item in parsed] == ["2026-08-13", "2026-08-14", "2026-08-13"]
    assert all(item["raw_identified_equity_weight_percent"] == 100 for item in parsed)


@pytest.mark.parametrize(
    "source,body,media,match",
    [
        (holdings.SOURCE_REGISTRY[0], b"not zip", "application/octet-stream", "OOXML"),
        (holdings.SOURCE_REGISTRY[1], b"wrong", "text/html", "identity"),
        (holdings.SOURCE_REGISTRY[2], b"{}", "application/json", "structure"),
        (holdings.SOURCE_REGISTRY[2], _is3r_body(), "text/html", "media type"),
    ],
)
def test_source_substitution_and_media_mismatch_fail_closed(source, body, media, match):
    with pytest.raises(ValueError, match=match):
        holdings.parse_source(source, body, media)


def test_coverage_and_date_gap_are_hard_failures():
    with pytest.raises(ValueError, match="coverage"):
        holdings._validated_snapshot("bad", "2026-08-13", _rows("bad", (50.0, 40.0)))
    core = _snapshot("spyi")
    old = _snapshot("satellite", as_of="2026-08-11")
    with pytest.raises(ValueError, match="date gap"):
        holdings.compare_with_core(core, old)


def test_exact_overlap_active_share_and_missing_avwc_categories_are_explicit():
    core = _snapshot("spyi")
    satellite_rows = _rows("satellite", (20.0, 80.0), categories=False)
    satellite = _snapshot("avwc", as_of="2026-08-14", rows=satellite_rows)
    result = holdings.compare_with_core(core, satellite)
    assert result["measured_normalized_overlap_estimate_percent"] == 60.0
    assert result["measured_normalized_active_share_estimate_percent"] == 40.0
    assert result["full_fund_active_share_bound_percent"] == {"lower": 40.0, "upper": 40.0}
    assert result["largest_country_active_gap"] is None
    assert result["largest_sector_active_gap"] is None


def test_duplicate_isin_is_aggregated_once_before_normalization():
    rows = _rows("x", (50.0, 40.0))
    rows.append({**rows[0], "weight_percent": 10.0})
    value = holdings._validated_snapshot("x", "2026-08-13", rows)
    assert value["security_count"] == 2
    assert value["raw_identified_equity_weight_percent"] == 100.0
    assert value["holdings"][0]["normalized_weight_percent"] == 60.0


def test_zero_weight_display_rows_are_not_counted_as_measured_holdings():
    rows = _rows("x")
    rows.append({**rows[0], "isin": "US0000000002", "weight_percent": 0.0})
    value = holdings._validated_snapshot("x", "2026-08-13", rows)
    assert value["security_count"] == 2


def test_incomplete_weight_coverage_produces_bounds_not_false_precision():
    core = _snapshot("spyi")
    rows = _rows("satellite", (58.0, 40.0))
    satellite = _snapshot("satellite", as_of="2026-08-14", rows=rows)
    result = holdings.compare_with_core(core, satellite)
    assert result["unmeasured_weight_bound_percent"] == 2.0
    assert result["full_fund_overlap_bound_percent"] == {"lower": 98.0, "upper": 100.0}
    assert result["full_fund_active_share_bound_percent"] == {"lower": 0.0, "upper": 2.0}


def test_public_receipt_is_deterministic_and_contains_no_holdings_or_authority():
    values = {
        "spyi_official_full_holdings": _snapshot("spyi_official_full_holdings"),
        "avwc_official_total_holdings": _snapshot(
            "avwc_official_total_holdings", as_of="2026-08-14", rows=_rows("avwc", categories=False)
        ),
        "is3r_official_holdings": _snapshot("is3r_official_holdings"),
    }
    first = holdings.build_public_receipt(values)
    second = holdings.build_public_receipt(copy.deepcopy(values))
    assert first == second
    assert not any(first["authority"].values())
    encoded = json.dumps(first, sort_keys=True)
    assert "US0000000000" not in encoded and '"holdings": [' not in encoded
    assert first["normalization"] == "POSITIVE_IDENTIFIED_EQUITY_NORMALIZED_TO_100_PERCENT"

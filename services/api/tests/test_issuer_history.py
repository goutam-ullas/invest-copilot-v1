from __future__ import annotations

import io
import hashlib
from dataclasses import replace
from datetime import datetime, timedelta

import pytest
from openpyxl import Workbook

from app.fund_policy.issuer_history import (
    FetchedIssuerSource,
    ShareSplit,
    SOURCES,
    adjust_share_splits,
    archive_share_split_evidence,
    fetch_official_source,
    parse_official_history,
    write_private_issuer_history,
    _validate_coverage,
)


def _ssga_workbook(isin: str = "IE00B3YLTY66") -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "navhist"
    sheet.append(["Fund Name:", SOURCES["global-equity-spdr-acwi-imi-acc"].expected_name])
    sheet.append(["ISIN:", isin])
    sheet.append(["Report Date:", "04-Aug-2026"])
    sheet.append(["NAV Currency:", "USD"])
    sheet.append([])
    sheet.append(["Date", "NAV"])
    sheet.append(["03-Aug-2026", 13.1])
    sheet.append(["02-Aug-2026", 13.0])
    output = io.BytesIO()
    workbook.save(output)
    return output.getvalue()


def _blackrock_xml(isin: str = "IE00B0M62X26", currency_label: str = "Base Currency") -> bytes:
    name = SOURCES["inflation-bonds-ishares-eur-linked"].expected_name
    return f'''<?xml version="1.0"?>
    <Workbook xmlns="urn:schemas-microsoft-com:office:spreadsheet"
      xmlns:ss="urn:schemas-microsoft-com:office:spreadsheet">
      <Worksheet ss:Name="Fund Header"><Table>
        <Row><Cell><Data ss:Type="String">{name}</Data></Cell></Row>
        <Row><Cell><Data ss:Type="String">NAV as of 03/Aug/2026</Data></Cell></Row>
        <Row><Cell><Data ss:Type="String">NAV Total Return as of 03/Aug/2026</Data></Cell></Row>
      </Table></Worksheet>
      <Worksheet ss:Name="Growth of Hypothetical 10,000"><Table>
        <Row><Cell><Data ss:Type="String">Date</Data></Cell><Cell><Data ss:Type="String">{name}</Data></Cell></Row>
        <Row><Cell><Data ss:Type="String">Mon, 03 Aug 2026</Data></Cell><Cell><Data ss:Type="String">10,100.00</Data></Cell></Row>
        <Row><Cell><Data ss:Type="String">Fri, 31 Jul 2026</Data></Cell><Cell><Data ss:Type="String">10,000.00</Data></Cell></Row>
      </Table></Worksheet>
      <Worksheet ss:Name="Key Facts"><Table>
        <Row><Cell><Data ss:Type="String">{currency_label}</Data></Cell><Cell><Data ss:Type="String">EUR</Data></Cell></Row>
        <Row><Cell><Data ss:Type="String">ISIN</Data></Cell><Cell><Data ss:Type="String">{isin}</Data></Cell></Row>
        <Row><Cell><Data ss:Type="String">Use of Income</Data></Cell><Cell><Data ss:Type="String">Accumulating</Data></Cell></Row>
      </Table></Worksheet>
    </Workbook>'''.encode()


def _dws_workbook(isin: str = "LU0290358497") -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = isin
    sheet.append(["Name", SOURCES["cash-xtrackers-eur-overnight-1c"].expected_name])
    sheet.append(["ISIN", isin])
    sheet.append(["Currency", "EUR"])
    sheet.append(["As of", "04.08.2026"])
    sheet.append(["Date", "Asset Under Management", "NAV", "Index Level****"])
    sheet.append(["03.08.2026", 1000, 101, 1001])
    sheet.append(["31.07.2026", 1000, 100, 1000])
    output = io.BytesIO()
    workbook.save(output)
    return output.getvalue()


def test_ssga_parser_verifies_identity_and_sorts_history():
    source = replace(
        SOURCES["global-equity-spdr-acwi-imi-acc"],
        inception_date="2026-08-02",
        minimum_observations=2,
    )
    rows = parse_official_history(source, _ssga_workbook())
    assert [row["date"] for row in rows] == ["2026-08-02", "2026-08-03"]
    with pytest.raises(ValueError, match="ISIN mismatch"):
        parse_official_history(source, _ssga_workbook("IE00B0M62X26"))


def test_share_split_adjustment_preserves_economic_continuity():
    rows = adjust_share_splits([
        {"date": "2026-02-20", "value": "300"},
        {"date": "2026-02-23", "value": "12.1"},
    ], (ShareSplit(
        effective_date="2026-02-23", ratio_new_per_old=25,
        evidence_url="https://www.ssga.com/official-split.pdf",
        evidence_sha256="a" * 64, evidence_retrieved_at="2026-08-04",
    ),))

    assert float(rows[0]["value"]) == 12.0
    assert float(rows[1]["value"]) == 12.1


def test_blackrock_parser_verifies_identity_and_total_return_series():
    source = replace(
        SOURCES["inflation-bonds-ishares-eur-linked"],
        inception_date="2026-07-31",
        minimum_observations=2,
    )
    rows = parse_official_history(source, _blackrock_xml())
    assert rows[0] == {"date": "2026-07-31", "value": "10000"}
    with pytest.raises(ValueError, match="ISIN mismatch"):
        parse_official_history(source, _blackrock_xml("IE00B4ND3602"))


def test_exact_eur_long_duration_source_is_bound_to_official_total_return():
    source = SOURCES["long-nominal-government-bonds-ishares-eur-15-30"]
    assert source.isin == "IE00B1FZS913"
    assert source.currency == "EUR"
    assert source.series_semantics == "official_growth_of_hypothetical_10000_total_return"
    assert "portfolioId=251735" in source.source_url


def test_blackrock_parser_accepts_unambiguous_fund_base_currency_label():
    source = replace(
        SOURCES["inflation-bonds-ishares-eur-linked"],
        inception_date="2026-07-31",
        minimum_observations=2,
    )
    assert len(parse_official_history(source, _blackrock_xml(currency_label="Fund Base Currency"))) == 2


def test_blackrock_parser_accepts_localized_growth_value():
    source = replace(
        SOURCES["inflation-bonds-ishares-eur-linked"],
        inception_date="2026-07-31",
        minimum_observations=2,
    )
    raw = _blackrock_xml().replace(b"10,100.00", "10\u00a0100,00".encode(), 1)
    rows = parse_official_history(source, raw)
    assert rows[-1]["value"] == "10100"


def test_coverage_allows_official_prelaunch_seed_within_one_week():
    source = replace(
        SOURCES["inflation-bonds-ishares-eur-linked"],
        inception_date="2026-08-03",
        minimum_observations=2,
    )
    observations = [
        {"date": "2026-07-31", "value": "10000"},
        {"date": "2026-08-03", "value": "10001"},
    ]
    _validate_coverage(source, observations, datetime.fromisoformat("2026-08-03").date())


def test_dws_parser_verifies_identity_and_uses_nav_column():
    source = replace(
        SOURCES["cash-xtrackers-eur-overnight-1c"],
        inception_date="2026-07-31",
        minimum_observations=2,
    )
    rows = parse_official_history(source, _dws_workbook())
    assert rows == [
        {"date": "2026-07-31", "value": "100"},
        {"date": "2026-08-03", "value": "101"},
    ]
    with pytest.raises(ValueError, match="sheet identity mismatch"):
        parse_official_history(source, _dws_workbook("IE00B4ND3602"))


def test_blackrock_parser_rejects_wrong_growth_series():
    source = replace(
        SOURCES["inflation-bonds-ishares-eur-linked"],
        inception_date="2026-07-31",
        minimum_observations=2,
    )
    raw = _blackrock_xml().replace(
        source.expected_name.encode(), b"WRONG BENCHMARK SERIES", 2
    )
    with pytest.raises(ValueError, match="fund-name mismatch|series identity mismatch"):
        parse_official_history(source, raw)


def test_blackrock_parser_rejects_nonfinite_value():
    source = replace(
        SOURCES["inflation-bonds-ishares-eur-linked"],
        inception_date="2026-07-31",
        minimum_observations=2,
    )
    raw = _blackrock_xml().replace(b"10,100.00", b"NaN", 1)

    with pytest.raises(ValueError, match="positive"):
        parse_official_history(source, raw)


def test_source_host_is_bound_to_provider():
    source = replace(
        SOURCES["global-equity-spdr-acwi-imi-acc"], source_url="https://example.com/file.xlsx"
    )
    with pytest.raises(ValueError, match="allowlisted"):
        parse_official_history(source, _ssga_workbook())


def test_private_writer_exposes_metadata_not_observations(tmp_path):
    source = replace(
        SOURCES["global-equity-spdr-acwi-imi-acc"],
        inception_date="2026-08-02",
        minimum_observations=2,
    )
    split_raw = b"reviewed split notice"
    source = replace(source, share_splits=(replace(
        source.share_splits[0], evidence_sha256=hashlib.sha256(split_raw).hexdigest()
    ),))
    raw = _ssga_workbook()
    rows = parse_official_history(source, raw)
    fetched = FetchedIssuerSource(
        raw=raw,
        requested_url=source.source_url,
        final_url=source.source_url,
        redirect_urls=(),
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        retrieved_at="2026-08-04T00:00:00+00:00",
    )
    archive_share_split_evidence(
        tmp_path / "issuer", source, {source.share_splits[0].effective_date: split_raw}
    )
    lineage = write_private_issuer_history(tmp_path / "issuer", source, fetched, rows)

    assert lineage["row_count"] == 2
    assert "observations" not in lineage
    assert lineage["controls"]["database_mutation_performed"] is False
    assert lineage["acquisition"]["final_url"] == source.source_url
    assert lineage["acquisition"]["mode"] == "direct_https"
    assert all(path.stat().st_mode & 0o777 == 0o600 for path in (tmp_path / "issuer").iterdir())


class _FakeResponse:
    def __init__(self, url, chunks, *, status_code=200, location=None):
        self.url = url
        self._chunks = chunks
        self.status_code = status_code
        self.headers = {"Content-Type": "application/vnd.ms-excel"}
        if location:
            self.headers["Location"] = location

    def raise_for_status(self):
        return None

    def iter_content(self, _size):
        return iter(self._chunks)


def test_fetcher_rejects_redirect_outside_provider_allowlist(monkeypatch):
    source = SOURCES["inflation-bonds-ishares-eur-linked"]
    response = _FakeResponse(
        source.source_url, [], status_code=302, location="https://example.com/file.xml"
    )
    calls = []
    monkeypatch.setattr(
        "app.fund_policy.issuer_history.requests.get",
        lambda url, **kwargs: calls.append(url) or response,
    )

    with pytest.raises(ValueError, match="allowlisted"):
        fetch_official_source(source)
    assert calls == [source.source_url]


def test_fetcher_rejects_empty_response(monkeypatch):
    source = SOURCES["inflation-bonds-ishares-eur-linked"]
    response = _FakeResponse(source.source_url, [])
    monkeypatch.setattr("app.fund_policy.issuer_history.requests.get", lambda *a, **k: response)

    with pytest.raises(ValueError, match="empty"):
        fetch_official_source(source)


def test_coverage_rejects_evenly_distributed_but_sparse_history():
    source = replace(
        SOURCES["inflation-bonds-ishares-eur-linked"],
        inception_date="2016-08-04",
        minimum_observations=2,
    )
    start = datetime.fromisoformat("2016-08-04").date()
    end = datetime.fromisoformat("2026-08-03").date()
    observations = [
        {"date": (start + timedelta(days=offset)).isoformat(), "value": "100"}
        for offset in range(0, (end - start).days + 1, 3)
    ]

    with pytest.raises(ValueError, match="trading-day density"):
        _validate_coverage(source, observations, end)


def test_weekend_rows_cannot_mask_missing_weekdays():
    source = replace(
        SOURCES["inflation-bonds-ishares-eur-linked"],
        inception_date="2026-01-01",
        minimum_observations=2,
    )
    start = datetime.fromisoformat("2026-01-01").date()
    end = datetime.fromisoformat("2026-06-30").date()
    observations = []
    weekday_index = 0
    for offset in range((end - start).days + 1):
        observed = start + timedelta(days=offset)
        include = observed.weekday() >= 5 or weekday_index % 2 == 0
        if observed.weekday() < 5:
            weekday_index += 1
        if include:
            observations.append({"date": observed.isoformat(), "value": "100"})

    with pytest.raises(ValueError, match="trading-day density"):
        _validate_coverage(source, observations, end)

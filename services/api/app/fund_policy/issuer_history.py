"""Acquire and normalize official issuer history without broker or database access."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import os
import re
from dataclasses import asdict, dataclass, replace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Mapping
from urllib.parse import urljoin, urlparse

import requests
from lxml import etree
from openpyxl import load_workbook


MAX_SOURCE_BYTES = 25_000_000
PARSER_VERSION = "1.3"
_ISIN = re.compile(r"[A-Z]{2}[A-Z0-9]{9}[0-9]")


@dataclass(frozen=True)
class ShareSplit:
    effective_date: str
    ratio_new_per_old: float
    evidence_url: str
    evidence_sha256: str
    evidence_retrieved_at: str


@dataclass(frozen=True)
class IssuerSource:
    instrument_id: str
    sleeve: str
    isin: str
    provider: str
    source_url: str
    source_format: str
    currency: str
    series_semantics: str
    expected_name: str
    inception_date: str
    minimum_observations: int
    expected_use_of_income: str | None = None
    share_splits: tuple[ShareSplit, ...] = ()


@dataclass(frozen=True)
class FetchedIssuerSource:
    raw: bytes
    requested_url: str
    final_url: str
    redirect_urls: tuple[str, ...]
    content_type: str
    retrieved_at: str
    local_export_name: str | None = None
    retrieval_time_basis: str = "http_response_time"


SOURCES = {
    "global-equity-spdr-acwi-imi-acc": IssuerSource(
        instrument_id="global-equity-spdr-acwi-imi-acc",
        sleeve="global_equity",
        isin="IE00B3YLTY66",
        provider="State Street Global Advisors",
        source_url=(
            "https://www.ssga.com/library-content/products/fund-data/etfs/emea/"
            "navhist-emea-en-spyi-gy.xlsx"
        ),
        source_format="ssga_nav_xlsx",
        currency="USD",
        series_semantics="official_accumulating_share_class_nav",
        expected_name="State Street® SPDR® MSCI All Country World Investable Market UCITS ETF (Acc)",
        inception_date="2011-05-13",
        minimum_observations=2500,
        share_splits=(ShareSplit(
            effective_date="2026-02-23",
            ratio_new_per_old=25.0,
            evidence_url=(
                "https://www.ssga.com/library-content/announcement/etfs/emea/2025/"
                "en/en-spdr-i-shareholder-notice-stock-split.pdf"
            ),
            evidence_sha256="b5415d2efad6eb1c334bc546c8ef4d315fab5a06b952fd9086b0f21fe8cfd577",
            evidence_retrieved_at="2026-08-04",
        ),),
    ),
    "cash-xtrackers-eur-overnight-1c": IssuerSource(
        instrument_id="cash-xtrackers-eur-overnight-1c",
        sleeve="cash",
        isin="LU0290358497",
        provider="DWS Xtrackers",
        source_url=(
            "https://etf.dws.com/en-gb/"
            "LU0290358497-eur-overnight-rate-swap-ucits-etf-1c/"
        ),
        source_format="dws_nav_xlsx",
        currency="EUR",
        series_semantics="official_capitalizing_share_class_nav_net_of_fund_fees",
        expected_name="EUR Overnight Rate Swap UCITS ETF 1C",
        inception_date="2007-05-25",
        minimum_observations=2500,
    ),
    "inflation-bonds-ishares-eur-linked": IssuerSource(
        instrument_id="inflation-bonds-ishares-eur-linked",
        sleeve="inflation_linked_bonds",
        isin="IE00B0M62X26",
        provider="BlackRock iShares",
        source_url=(
            "https://www.blackrock.com/varnish-api/uk-retail01-product-data/"
            "product-data/api/v1/get-fund-document?appType=PRODUCT_PAGE&"
            "appSubType=ISHARES&targetSite=ishares-uk&locale=en_GB&portfolioId=251739&"
            "component=fundDownloadV2&userType=institutional"
        ),
        source_format="blackrock_spreadsheetml_growth",
        currency="EUR",
        series_semantics="official_growth_of_hypothetical_10000_total_return",
        expected_name="iShares € Inflation Linked Govt Bond UCITS ETF",
        inception_date="2005-11-18",
        minimum_observations=2500,
        expected_use_of_income="Accumulating",
    ),
    "nominal-government-bonds-ishares-core-eur": IssuerSource(
        instrument_id="nominal-government-bonds-ishares-core-eur",
        sleeve="nominal_government_bonds",
        isin="IE00B4WXJJ64",
        provider="BlackRock iShares",
        source_url=(
            "https://www.blackrock.com/varnish-api/uk-retail01-product-data/"
            "product-data/api/v1/get-fund-document?appType=PRODUCT_PAGE&"
            "appSubType=ISHARES&targetSite=ishares-uk&locale=en_GB&portfolioId=251740&"
            "component=fundDownloadV2&userType=institutional"
        ),
        source_format="blackrock_spreadsheetml_growth",
        currency="EUR",
        series_semantics="official_growth_of_hypothetical_10000_total_return",
        expected_name="iShares Core € Govt Bond UCITS ETF",
        inception_date="2009-04-17",
        minimum_observations=2500,
        expected_use_of_income="Distributing",
    ),
    "long-nominal-government-bonds-ishares-eur-15-30": IssuerSource(
        instrument_id="long-nominal-government-bonds-ishares-eur-15-30",
        sleeve="nominal_government_bonds_candidate",
        isin="IE00B1FZS913",
        provider="BlackRock iShares",
        source_url=(
            "https://www.blackrock.com/varnish-api/uk-retail01-product-data/"
            "product-data/api/v1/get-fund-document?appType=PRODUCT_PAGE&"
            "appSubType=ISHARES&targetSite=ishares-uk&locale=en_GB&portfolioId=251735&"
            "component=fundDownloadV2&userType=institutional"
        ),
        source_format="blackrock_spreadsheetml_growth",
        currency="EUR",
        series_semantics="official_growth_of_hypothetical_10000_total_return",
        expected_name="iShares € Govt Bond 15-30yr UCITS ETF",
        inception_date="2006-12-08",
        minimum_observations=2500,
        expected_use_of_income="Distributing",
    ),
    "gold-ishares-physical-gold-etc": IssuerSource(
        instrument_id="gold-ishares-physical-gold-etc",
        sleeve="gold",
        isin="IE00B4ND3602",
        provider="BlackRock iShares",
        source_url=(
            "https://www.blackrock.com/varnish-api/uk-retail01-product-data/"
            "product-data/api/v1/get-fund-document?appType=PRODUCT_PAGE&"
            "appSubType=ISHARES&targetSite=ishares-uk&locale=en_GB&portfolioId=258441&"
            "component=fundDownloadV2&userType=institutional"
        ),
        source_format="blackrock_spreadsheetml_growth",
        currency="USD",
        series_semantics="official_growth_of_hypothetical_10000_no_income_return",
        expected_name="iShares Physical Gold ETC",
        inception_date="2011-04-08",
        minimum_observations=2500,
        expected_use_of_income="No Income",
    ),
    "commodities-ishares-diversified-swap-de": IssuerSource(
        instrument_id="commodities-ishares-diversified-swap-de",
        sleeve="broad_commodities",
        isin="DE000A0H0728",
        provider="BlackRock iShares",
        source_url=(
            "https://www.blackrock.com/varnish-api/uk-retail01-product-data/"
            "product-data/api/v1/get-fund-document?appType=PRODUCT_PAGE&"
            "appSubType=ISHARES&targetSite=ishares-uk&locale=en_GB&portfolioId=251772&"
            "component=fundDownloadV2&userType=institutional"
        ),
        source_format="blackrock_spreadsheetml_growth",
        currency="EUR",
        series_semantics="official_growth_of_hypothetical_10000_total_return",
        expected_name="iShares Diversified Commodity Swap UCITS ETF (DE)",
        inception_date="2007-08-07",
        minimum_observations=2500,
        expected_use_of_income="No Income",
    ),
    "equity-factor-ishares-usa-quality": IssuerSource(
        instrument_id="equity-factor-ishares-usa-quality",
        sleeve="global_equity_candidate",
        isin="IE00BD1F4L37",
        provider="BlackRock iShares",
        source_url=(
            "https://www.blackrock.com/varnish-api/uk-retail01-product-data/"
            "product-data/api/v1/get-fund-document?appType=PRODUCT_PAGE&"
            "appSubType=ISHARES&targetSite=ishares-uk&locale=en_GB&portfolioId=285209&"
            "component=fundDownloadV2&userType=institutional"
        ),
        source_format="blackrock_spreadsheetml_growth",
        currency="USD",
        series_semantics="official_growth_of_hypothetical_10000_total_return",
        expected_name="iShares Edge MSCI USA Quality Factor UCITS ETF",
        inception_date="2016-10-13",
        minimum_observations=2000,
        expected_use_of_income="Accumulating",
    ),
    "equity-factor-ishares-usa-value": IssuerSource(
        instrument_id="equity-factor-ishares-usa-value",
        sleeve="global_equity_candidate",
        isin="IE00BD1F4M44",
        provider="BlackRock iShares",
        source_url=(
            "https://www.blackrock.com/varnish-api/uk-retail01-product-data/"
            "product-data/api/v1/get-fund-document?appType=PRODUCT_PAGE&"
            "appSubType=ISHARES&targetSite=ishares-uk&locale=en_GB&portfolioId=285207&"
            "component=fundDownloadV2&userType=institutional"
        ),
        source_format="blackrock_spreadsheetml_growth",
        currency="USD",
        series_semantics="official_growth_of_hypothetical_10000_total_return",
        expected_name="iShares Edge MSCI USA Value Factor UCITS ETF",
        inception_date="2016-10-13",
        minimum_observations=2000,
        expected_use_of_income="Accumulating",
    ),
    "equity-factor-ishares-world-quality": IssuerSource(
        instrument_id="equity-factor-ishares-world-quality",
        sleeve="global_equity_candidate",
        isin="IE00BP3QZ601",
        provider="BlackRock iShares",
        source_url=(
            "https://www.blackrock.com/varnish-api/uk-retail01-product-data/"
            "product-data/api/v1/get-fund-document?appType=PRODUCT_PAGE&"
            "appSubType=ISHARES&targetSite=ishares-uk&locale=en_GB&portfolioId=270054&"
            "component=fundDownloadV2&userType=institutional"
        ),
        source_format="blackrock_spreadsheetml_growth",
        currency="USD",
        series_semantics="official_growth_of_hypothetical_10000_total_return",
        expected_name="iShares Edge MSCI World Quality Factor UCITS ETF",
        inception_date="2014-10-03",
        minimum_observations=2000,
        expected_use_of_income="Accumulating",
    ),
    "equity-factor-ishares-world-value": IssuerSource(
        instrument_id="equity-factor-ishares-world-value",
        sleeve="global_equity_candidate",
        isin="IE00BP3QZB59",
        provider="BlackRock iShares",
        source_url=(
            "https://www.blackrock.com/varnish-api/uk-retail01-product-data/"
            "product-data/api/v1/get-fund-document?appType=PRODUCT_PAGE&"
            "appSubType=ISHARES&targetSite=ishares-uk&locale=en_GB&portfolioId=270048&"
            "component=fundDownloadV2&userType=institutional"
        ),
        source_format="blackrock_spreadsheetml_growth",
        currency="USD",
        series_semantics="official_growth_of_hypothetical_10000_total_return",
        expected_name="iShares Edge MSCI World Value Factor UCITS ETF",
        inception_date="2014-10-03",
        minimum_observations=2000,
        expected_use_of_income="Accumulating",
    ),
}


def _validate_source(source: IssuerSource) -> None:
    parsed = urlparse(source.source_url)
    if parsed.scheme != "https":
        raise ValueError("issuer source must use HTTPS")
    allowed_hosts = {
        "State Street Global Advisors": {"www.ssga.com"},
        "BlackRock iShares": {"www.blackrock.com"},
        "DWS Xtrackers": {"etf.dws.com"},
    }
    if parsed.hostname not in allowed_hosts.get(source.provider, set()):
        raise ValueError("issuer source host is not allowlisted for provider")
    if not _ISIN.fullmatch(source.isin):
        raise ValueError("valid source ISIN required")


def fetch_official_source(source: IssuerSource, timeout: int = 30) -> FetchedIssuerSource:
    """Fetch one registry-defined official source with a bounded response size."""
    _validate_source(source)
    if source.source_format == "dws_nav_xlsx":
        raise ValueError("DWS history requires an explicit interactive issuer export")
    current_url = source.source_url
    redirect_urls: list[str] = []
    for _ in range(6):
        _validate_source(replace(source, source_url=current_url))
        response = requests.get(
            current_url, timeout=timeout, stream=True, allow_redirects=False
        )
        if response.status_code not in {301, 302, 303, 307, 308}:
            break
        location = str(response.headers.get("Location") or "").strip()
        if not location:
            raise ValueError("issuer redirect location missing")
        next_url = urljoin(current_url, location)
        _validate_source(replace(source, source_url=next_url))
        redirect_urls.append(next_url)
        current_url = next_url
    else:
        raise ValueError("issuer source redirect limit exceeded")
    response.raise_for_status()
    _validate_source(replace(source, source_url=response.url))
    chunks: list[bytes] = []
    size = 0
    for chunk in response.iter_content(64 * 1024):
        size += len(chunk)
        if size > MAX_SOURCE_BYTES:
            raise ValueError("issuer source exceeds size limit")
        chunks.append(chunk)
    if not chunks:
        raise ValueError("issuer source is empty")
    return FetchedIssuerSource(
        raw=b"".join(chunks),
        requested_url=source.source_url,
        final_url=response.url,
        redirect_urls=tuple(redirect_urls),
        content_type=str(response.headers.get("Content-Type") or "").split(";", 1)[0].strip(),
        retrieved_at=datetime.now(timezone.utc).isoformat(),
    )


def _parse_ssga(source: IssuerSource, raw: bytes) -> list[dict[str, str]]:
    workbook = load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
    if "navhist" not in workbook.sheetnames:
        raise ValueError("SSGA navhist worksheet missing")
    rows = list(workbook["navhist"].iter_rows(values_only=True))
    metadata = {str(row[0]).strip(): str(row[1]).strip() for row in rows[:6] if row[0]}
    if metadata.get("ISIN:") != source.isin:
        raise ValueError("SSGA workbook ISIN mismatch")
    if metadata.get("Fund Name:") != source.expected_name:
        raise ValueError("SSGA workbook fund-name mismatch")
    if metadata.get("NAV Currency:") != source.currency:
        raise ValueError("SSGA workbook currency mismatch")
    observations = []
    for row in rows[6:]:
        if not row[0]:
            break
        try:
            observed = datetime.strptime(str(row[0]), "%d-%b-%Y").date()
            value = float(row[1])
        except (TypeError, ValueError):
            raise ValueError("SSGA history contains malformed observation") from None
        observations.append({"date": observed.isoformat(), "value": f"{value:.10g}"})
    report_date = datetime.strptime(metadata["Report Date:"], "%d-%b-%Y").date()
    _validate_coverage(source, observations, report_date)
    return observations


def _cell_values(row: etree._Element) -> list[str | None]:
    namespace = {"ss": "urn:schemas-microsoft-com:office:spreadsheet"}
    return [item.text for item in row.xpath("./ss:Cell/ss:Data", namespaces=namespace)]


def _blackrock_worksheet(raw: bytes, name: str) -> etree._Element:
    encoded_name = name.encode()
    markers = (
        (b'<ss:Worksheet ss:Name="' + encoded_name + b'">', b"</ss:Worksheet>"),
        (b'<Worksheet ss:Name="' + encoded_name + b'">', b"</Worksheet>"),
    )
    marker, closing, start = next(
        ((marker, closing, raw.find(marker)) for marker, closing in markers if raw.find(marker) >= 0),
        (b"", b"", -1),
    )
    if start < 0:
        raise ValueError(f"BlackRock worksheet missing: {name}")
    end = raw.find(closing, start)
    if end < 0:
        raise ValueError(f"BlackRock worksheet incomplete: {name}")
    fragment = raw[start : end + len(closing)]
    wrapped = (
        b'<Workbook xmlns="urn:schemas-microsoft-com:office:spreadsheet" '
        b'xmlns:ss="urn:schemas-microsoft-com:office:spreadsheet">'
        + fragment
        + b"</Workbook>"
    )
    return etree.fromstring(wrapped, parser=etree.XMLParser(recover=False, no_network=True))


def _parse_blackrock(source: IssuerSource, raw: bytes) -> list[dict[str, str]]:
    namespace = {"ss": "urn:schemas-microsoft-com:office:spreadsheet"}
    header = _blackrock_worksheet(raw, "Fund Header")
    facts = _blackrock_worksheet(raw, "Key Facts")
    growth = _blackrock_worksheet(raw, "Growth of Hypothetical 10,000")
    header_rows = [_cell_values(row) for row in header.xpath(".//ss:Row", namespaces=namespace)]
    if not header_rows or header_rows[0] != [source.expected_name]:
        raise ValueError("BlackRock workbook fund-name mismatch")
    fact_rows = [_cell_values(row) for row in facts.xpath(".//ss:Row", namespaces=namespace)]
    fact_map = {str(row[0]).strip(): str(row[1]).strip() for row in fact_rows if len(row) > 1}
    if fact_map.get("ISIN") != source.isin:
        raise ValueError("BlackRock workbook ISIN mismatch")
    currency_labels = {
        value for key, value in fact_map.items()
        if key in {"Base Currency", "Fund Base Currency"}
    }
    if currency_labels != {source.currency}:
        raise ValueError("BlackRock workbook currency mismatch")
    if fact_map.get("Use of Income") != source.expected_use_of_income:
        raise ValueError("BlackRock workbook income treatment mismatch")
    growth_rows = growth.xpath(".//ss:Row", namespaces=namespace)
    series_header = _cell_values(growth_rows[0]) if growth_rows else []
    if len(series_header) < 2 or series_header[1] != source.expected_name:
        raise ValueError("BlackRock growth-series identity mismatch")
    observations = []
    for row in growth_rows[1:]:
        values = _cell_values(row)
        if len(values) < 2 or values[0] is None or values[1] is None:
            raise ValueError("BlackRock history contains malformed observation")
        try:
            observed = datetime.strptime(values[0].replace(" Sept ", " Sep "), "%a, %d %b %Y").date()
            number = values[1].strip().replace("\u00a0", "").replace(" ", "")
            if "," in number and "." not in number and len(number.rsplit(",", 1)[1]) == 2:
                number = number.replace(",", ".")
            else:
                number = number.replace(",", "")
            value = float(number)
        except ValueError:
            raise ValueError("BlackRock history contains malformed observation") from None
        observations.append({"date": observed.isoformat(), "value": f"{value:.10g}"})
    nav_dates = [
        datetime.strptime(row[0].removeprefix("NAV as of "), "%d/%b/%Y").date()
        for row in header_rows
        if row and str(row[0]).startswith("NAV as of ")
    ]
    if len(nav_dates) != 1:
        raise ValueError("BlackRock workbook NAV date missing or ambiguous")
    total_return_dates = [
        datetime.strptime(
            row[0].removeprefix("NAV Total Return as of "), "%d/%b/%Y"
        ).date()
        for row in header_rows
        if row and str(row[0]).startswith("NAV Total Return as of ")
    ]
    if total_return_dates != nav_dates:
        raise ValueError("BlackRock NAV total-return designation missing or stale")
    _validate_coverage(source, observations, nav_dates[0])
    return observations


def _parse_dws(source: IssuerSource, raw: bytes) -> list[dict[str, str]]:
    workbook = load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
    if workbook.sheetnames != [source.isin]:
        raise ValueError("DWS workbook sheet identity mismatch")
    rows = list(workbook[source.isin].iter_rows(values_only=True))
    metadata = {
        str(row[0]).strip(): str(row[1]).strip()
        for row in rows
        if len(row) > 1 and row[0] in {"Name", "ISIN", "Currency", "As of"}
    }
    if metadata.get("Name") != source.expected_name:
        raise ValueError("DWS workbook fund-name mismatch")
    if metadata.get("ISIN") != source.isin:
        raise ValueError("DWS workbook ISIN mismatch")
    if metadata.get("Currency") != source.currency:
        raise ValueError("DWS workbook currency mismatch")
    try:
        report_date = datetime.strptime(metadata["As of"], "%d.%m.%Y").date()
    except (KeyError, ValueError):
        raise ValueError("DWS workbook report date missing or malformed") from None
    header_indexes = [index for index, row in enumerate(rows) if row and row[0] == "Date"]
    if len(header_indexes) != 1:
        raise ValueError("DWS workbook history header missing or ambiguous")
    header_index = header_indexes[0]
    header = rows[header_index]
    if "NAV" not in header:
        raise ValueError("DWS workbook NAV column missing")
    nav_index = header.index("NAV")
    observations = []
    for row in rows[header_index + 1 :]:
        if not row or row[0] is None:
            continue
        try:
            observed = datetime.strptime(str(row[0]), "%d.%m.%Y").date()
            value = float(row[nav_index])
        except (TypeError, ValueError):
            raise ValueError("DWS history contains malformed NAV observation") from None
        observations.append({"date": observed.isoformat(), "value": f"{value:.10g}"})
    _validate_coverage(source, observations, report_date)
    return observations


def _validate_coverage(
    source: IssuerSource, observations: list[dict[str, str]], report_date: date
) -> None:
    if len(observations) < source.minimum_observations:
        raise ValueError("issuer history has insufficient observations")
    dates = sorted(datetime.fromisoformat(row["date"]).date() for row in observations)
    inception = datetime.fromisoformat(source.inception_date).date()
    if dates[0] < inception - timedelta(days=7) or dates[0] > inception + timedelta(days=7):
        raise ValueError("issuer history does not begin at inception")
    if dates[-1] > report_date or dates[-1] < report_date - timedelta(days=7):
        raise ValueError("issuer history does not reach report date")
    if any((later - earlier).days > 10 for earlier, later in zip(dates, dates[1:])):
        raise ValueError("issuer history contains an unexplained long gap")
    expected_weekdays = sum(
        1
        for offset in range((dates[-1] - dates[0]).days + 1)
        if (dates[0] + timedelta(days=offset)).weekday() < 5
    )
    observed_weekdays = sum(observed.weekday() < 5 for observed in dates)
    if observed_weekdays / expected_weekdays < 0.90:
        raise ValueError("issuer history has insufficient trading-day density")


def parse_official_history(source: IssuerSource, raw: bytes) -> list[dict[str, str]]:
    _validate_source(source)
    if source.source_format == "ssga_nav_xlsx":
        observations = _parse_ssga(source, raw)
    elif source.source_format == "dws_nav_xlsx":
        observations = _parse_dws(source, raw)
    elif source.source_format == "blackrock_spreadsheetml_growth":
        observations = _parse_blackrock(source, raw)
    else:
        raise ValueError("unsupported issuer source format")
    observations = adjust_share_splits(observations, source.share_splits)
    observations.sort(key=lambda row: row["date"])
    if not observations or len({row["date"] for row in observations}) != len(observations):
        raise ValueError("issuer history must contain unique observations")
    if any(
        not math.isfinite(float(row["value"])) or float(row["value"]) <= 0
        for row in observations
    ):
        raise ValueError("issuer history values must be positive")
    return observations


def adjust_share_splits(
    observations: list[dict[str, str]], splits: tuple[ShareSplit, ...]
) -> list[dict[str, str]]:
    adjusted = [dict(row) for row in observations]
    for split in sorted(splits, key=lambda item: item.effective_date):
        effective = date.fromisoformat(split.effective_date)
        if (
            not math.isfinite(split.ratio_new_per_old)
            or split.ratio_new_per_old <= 1.0
            or urlparse(split.evidence_url).scheme != "https"
            or len(split.evidence_sha256) != 64
            or any(char not in "0123456789abcdef" for char in split.evidence_sha256)
            or not split.evidence_retrieved_at
        ):
            raise ValueError("share-split evidence is invalid")
        adjusted = [
            {
                **row,
                "value": f"{float(row['value']) / split.ratio_new_per_old:.10g}"
                if date.fromisoformat(row["date"]) < effective else row["value"],
            }
            for row in adjusted
        ]
    levels = sorted((date.fromisoformat(row["date"]), float(row["value"])) for row in adjusted)
    if any(abs(current / previous - 1.0) > 0.50 for (_, previous), (_, current) in zip(levels, levels[1:])):
        raise ValueError("issuer history contains an unexplained discontinuity")
    return adjusted


def archive_share_split_evidence(
    private_root: Path, source: IssuerSource, evidence_by_date: Mapping[str, bytes]
) -> list[dict[str, str]]:
    private_root.mkdir(parents=True, exist_ok=True, mode=0o700)
    archived = []
    for split in source.share_splits:
        raw = evidence_by_date.get(split.effective_date)
        if raw is None or hashlib.sha256(raw).hexdigest() != split.evidence_sha256:
            raise ValueError("share-split evidence bytes do not match reviewed digest")
        path = private_root / f"{source.instrument_id}-split-{split.effective_date}.pdf"
        path.write_bytes(raw)
        os.chmod(path, 0o600)
        archived.append({
            "effective_date": split.effective_date,
            "path": path.name,
            "url": split.evidence_url,
            "sha256": split.evidence_sha256,
            "retrieved_at": split.evidence_retrieved_at,
        })
    return archived


def fetch_and_archive_share_split_evidence(
    private_root: Path, source: IssuerSource, *, timeout: int = 30
) -> list[dict[str, str]]:
    evidence = {}
    for split in source.share_splits:
        response = requests.get(split.evidence_url, timeout=timeout)
        response.raise_for_status()
        if not response.content or len(response.content) > 5_000_000:
            raise ValueError("share-split evidence is empty or oversized")
        evidence[split.effective_date] = response.content
    return archive_share_split_evidence(private_root, source, evidence)


def write_private_issuer_history(
    private_root: Path,
    source: IssuerSource,
    fetched: FetchedIssuerSource,
    observations: list[dict[str, str]],
) -> dict[str, object]:
    """Persist evidence privately and return observation-free public lineage."""
    reparsed = parse_official_history(source, fetched.raw)
    if observations != reparsed:
        raise ValueError("normalized observations do not match issuer source")
    private_root.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(private_root, 0o700)
    raw_suffix = ".xlsx" if source.source_format in {"ssga_nav_xlsx", "dws_nav_xlsx"} else ".xml"
    raw_path = private_root / f"{source.instrument_id}-raw{raw_suffix}"
    normalized_path = private_root / f"{source.instrument_id}-history.csv"
    raw_path.write_bytes(fetched.raw)
    with normalized_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=("date", "value"))
        writer.writeheader()
        writer.writerows(observations)
    os.chmod(raw_path, 0o600)
    os.chmod(normalized_path, 0o600)
    corporate_action_evidence = []
    for split in source.share_splits:
        evidence_path = private_root / f"{source.instrument_id}-split-{split.effective_date}.pdf"
        if not evidence_path.is_file() or hashlib.sha256(evidence_path.read_bytes()).hexdigest() != split.evidence_sha256:
            raise ValueError("archived share-split evidence missing or hash mismatch")
        corporate_action_evidence.append({
            "effective_date": split.effective_date,
            "path": evidence_path.name,
            "url": split.evidence_url,
            "sha256": split.evidence_sha256,
            "retrieved_at": split.evidence_retrieved_at,
        })
    lineage: dict[str, object] = {
        "schema_version": "1.0",
        "artifact": "official_issuer_history_lineage",
        "retrieved_at": fetched.retrieved_at,
        "parser_version": PARSER_VERSION,
        "instrument": asdict(source),
        "acquisition": {
            "mode": (
                "local_issuer_export_reparse"
                if fetched.local_export_name and source.source_format != "dws_nav_xlsx"
                else "interactive_issuer_export"
                if source.source_format == "dws_nav_xlsx" else "direct_https"
            ),
            "requested_url": fetched.requested_url,
            "final_url": fetched.final_url,
            "redirect_urls": list(fetched.redirect_urls),
            "content_type": fetched.content_type,
            "local_export_name": fetched.local_export_name,
            "retrieval_time_basis": fetched.retrieval_time_basis,
        },
        "raw_sha256": hashlib.sha256(fetched.raw).hexdigest(),
        "normalized_sha256": hashlib.sha256(normalized_path.read_bytes()).hexdigest(),
        "corporate_action_evidence": corporate_action_evidence,
        "row_count": len(observations),
        "first_date": observations[0]["date"],
        "last_date": observations[-1]["date"],
        "contains_observations": False,
        "controls": {
            "official_source_identity_verified": True,
            "private_raw_and_normalized_data": True,
            "database_mutation_performed": False,
            "orders_created": False,
            "trades_authorized": False,
            "capital_deployment_authorized": False,
        },
    }
    manifest_path = private_root / f"{source.instrument_id}-lineage.json"
    manifest_path.write_text(json.dumps(lineage, indent=2, sort_keys=True) + "\n")
    os.chmod(manifest_path, 0o600)
    return lineage

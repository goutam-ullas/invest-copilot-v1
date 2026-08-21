"""Outcome-blind holdings acquisition and structural comparison for F1 products."""

from __future__ import annotations

from datetime import date, datetime
import hashlib
from html import unescape
import io
import json
import re
from typing import Any, Mapping
import xml.etree.ElementTree as ET
import zipfile


MAX_SOURCE_BYTES = 10_000_000
MAX_ASOF_GAP_DAYS = 1
MIN_IDENTIFIED_EQUITY_WEIGHT_PERCENT = 95.0
ISIN_RE = re.compile(r"[A-Z]{2}[A-Z0-9]{9}[0-9]")

SOURCE_REGISTRY = (
    {
        "source_id": "spyi_official_full_holdings",
        "role": "global_equity_core",
        "isin": "IE00B3YLTY66",
        "format": "xlsx",
        "filename": "spyi-holdings.xlsx",
        "url": "https://www.ssga.com/library-content/products/fund-data/etfs/emea/holdings-daily-emea-en-spyi-gy.xlsx",
    },
    {
        "source_id": "avwc_official_total_holdings",
        "role": "qv_long_only",
        "isin": "IE000RJECXS5",
        "format": "html",
        "filename": "avwc-holdings.html",
        "url": "https://www.avantisinvestors.com/ucitsetf/total-holdings/840303451307042/?type=ucitsetf",
    },
    {
        "source_id": "is3r_official_holdings",
        "role": "global_momentum",
        "isin": "IE00BP3QZ825",
        "format": "json",
        "filename": "is3r-holdings.json",
        "url": "https://www.blackrock.com/varnish-api/uk-retail01-product-data/product-data/api/v2/get-product-data?appType=PRODUCT_PAGE&appSubType=ISHARES&targetSite=ishares-uk&locale=en_GB&portfolioId=270051&component=holdings&userType=individual&asOfDate=20260813",
    },
)

AUTHORITY = {
    "historical_outcome_access": False,
    "candidate_admission": False,
    "dose_selection": False,
    "risk_point_selection": False,
    "allocation": False,
    "automatic_portfolio_use": False,
    "deployment": False,
    "orders": False,
    "trades": False,
}


def _cell_text(cell: ET.Element, shared: list[str], ns: Mapping[str, str]) -> Any:
    value = cell.find("s:v", ns)
    if value is None or value.text is None:
        inline = cell.find("s:is/s:t", ns)
        return None if inline is None else inline.text
    if cell.attrib.get("t") == "s":
        return shared[int(value.text)]
    try:
        return float(value.text)
    except ValueError:
        return value.text


def parse_spyi_xlsx(body: bytes) -> dict[str, Any]:
    if not body.startswith(b"PK"):
        raise ValueError("SPYI source is not an OOXML archive")
    try:
        with zipfile.ZipFile(io.BytesIO(body)) as archive:
            shared_root = ET.fromstring(archive.read("xl/sharedStrings.xml"))
            ns = {"s": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
            shared = ["".join(node.itertext()) for node in shared_root.findall("s:si", ns)]
            sheet = ET.fromstring(archive.read("xl/worksheets/sheet1.xml"))
    except (KeyError, zipfile.BadZipFile, ET.ParseError) as exc:
        raise ValueError("SPYI workbook structure differs") from exc
    rows = []
    for row in sheet.findall(".//s:sheetData/s:row", ns):
        rows.append([_cell_text(cell, shared, ns) for cell in row.findall("s:c", ns)])
    if len(rows) < 7 or rows[1][:2] != ["ISIN:", "IE00B3YLTY66"] or rows[5][:3] != ["ISIN", "SEDOL", "Security Name"]:
        raise ValueError("SPYI workbook identity or columns differ")
    as_of = datetime.strptime(str(rows[3][1]), "%d-%b-%Y").date().isoformat()
    holdings = []
    for row in rows[6:]:
        if len(row) < 11:
            continue
        isin, name, weight, country, sector = row[0], row[2], row[5], row[6], row[8]
        if isinstance(isin, str) and ISIN_RE.fullmatch(isin) and isinstance(weight, (int, float)) and weight > 0:
            holdings.append({
                "isin": isin,
                "name": str(name),
                "weight_percent": float(weight),
                "country": str(country),
                "sector": str(sector),
            })
    return _validated_snapshot("spyi_official_full_holdings", as_of, holdings)


_AVWC_ROW_RE = re.compile(
    r'\{name:"(?P<name>(?:\\.|[^"\\])*)",ticker:"(?P<ticker>(?:\\.|[^"\\])*)",'
    r'securityType:"(?P<security_type>(?:\\.|[^"\\])*)",cusip:"(?P<cusip>(?:\\.|[^"\\])*)",'
    r'isin:"(?P<isin>[A-Z]{2}[A-Z0-9]{9}[0-9])",sedol:"(?P<sedol>(?:\\.|[^"\\])*)",'
    r'shareQuantity:"(?P<quantity>(?:\\.|[^"\\])*)",contractCount:"(?P<contracts>(?:\\.|[^"\\])*)",'
    r'baseMarketValue:"(?P<market_value>(?:\\.|[^"\\])*)",weight:"(?P<weight>[0-9.]+)%"'
)


def parse_avwc_html(body: bytes) -> dict[str, Any]:
    try:
        text = body.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError("AVWC source is not UTF-8 HTML") from exc
    if "Avantis Global Equity UCITS ETF" not in text or "Total Holdings" not in text:
        raise ValueError("AVWC page identity differs")
    dates = re.findall(r"AS OF ([0-9]{4}/[0-9]{2}/[0-9]{2})", text)
    if not dates:
        raise ValueError("AVWC holdings date is absent")
    holdings = []
    for match in _AVWC_ROW_RE.finditer(text):
        holdings.append({
            "isin": match.group("isin"),
            "name": unescape(match.group("name").replace(r'\"', '"')),
            "weight_percent": float(match.group("weight")),
            "country": None,
            "sector": None,
        })
    as_of = datetime.strptime(dates[0], "%Y/%m/%d").date().isoformat()
    return _validated_snapshot("avwc_official_total_holdings", as_of, holdings)


def parse_is3r_json(body: bytes) -> dict[str, Any]:
    try:
        payload = json.loads(body)
        root = payload["componentsByNameMap"]["holdings"]["containersByNameMap"]["all"]
        points = root["dataPointsByNameMap"]
    except (UnicodeDecodeError, json.JSONDecodeError, KeyError, TypeError) as exc:
        raise ValueError("IS3R holdings JSON structure differs") from exc
    if payload.get("productId") != 270051 or payload.get("fundName") != "iShares Edge MSCI World Momentum Factor UCITS ETF":
        raise ValueError("IS3R product identity differs")
    as_of_raw = points["asOfDate"]["value"]
    as_of = datetime.strptime(str(as_of_raw), "%Y%m%d").date().isoformat()
    fields = {
        "isin": points["isin"]["value"],
        "name": points["issueName"]["value"],
        "weight": points["holdingPercent"]["value"],
        "country": points["countryOfRisk"]["value"],
        "sector": points["sectorName"]["value"],
        "asset_class": points["assetClass"]["value"],
    }
    lengths = {len(value) for value in fields.values()}
    if len(lengths) != 1:
        raise ValueError("IS3R holdings arrays are not aligned")
    holdings = []
    for index in range(next(iter(lengths))):
        isin = fields["isin"][index]
        weight = fields["weight"][index]
        if (
            fields["asset_class"][index] == "Equity"
            and isinstance(isin, str)
            and ISIN_RE.fullmatch(isin)
            and isinstance(weight, (int, float))
            and weight > 0
        ):
            holdings.append({
                "isin": isin,
                "name": str(fields["name"][index]),
                "weight_percent": float(weight),
                "country": str(fields["country"][index]),
                "sector": str(fields["sector"][index]),
            })
    return _validated_snapshot("is3r_official_holdings", as_of, holdings)


def _validated_snapshot(source_id: str, as_of: str, holdings: list[dict[str, Any]]) -> dict[str, Any]:
    if not holdings:
        raise ValueError("identified positive equity holdings are absent")
    parsed_date = date.fromisoformat(as_of)
    if parsed_date > date.today():
        raise ValueError("holdings snapshot is future-dated")
    aggregated: dict[str, dict[str, Any]] = {}
    for row in holdings:
        if (
            not isinstance(row.get("isin"), str)
            or ISIN_RE.fullmatch(row["isin"]) is None
            or isinstance(row.get("weight_percent"), bool)
            or not isinstance(row.get("weight_percent"), (int, float))
            or row["weight_percent"] <= 0
        ):
            continue
        existing = aggregated.get(row["isin"])
        if existing is None:
            aggregated[row["isin"]] = dict(row)
        else:
            existing["weight_percent"] += row["weight_percent"]
    rows = sorted(aggregated.values(), key=lambda item: item["isin"])
    raw_weight = sum(item["weight_percent"] for item in rows)
    if not MIN_IDENTIFIED_EQUITY_WEIGHT_PERCENT <= raw_weight <= 105.0:
        raise ValueError("identified equity weight coverage is outside bounds")
    for item in rows:
        item["normalized_weight_percent"] = item["weight_percent"] * 100.0 / raw_weight
    return {
        "source_id": source_id,
        "as_of": as_of,
        "security_count": len(rows),
        "raw_identified_equity_weight_percent": raw_weight,
        "holdings": rows,
    }


def parse_source(source: Mapping[str, Any], body: bytes, content_type: str) -> dict[str, Any]:
    if source not in SOURCE_REGISTRY:
        raise ValueError("holdings source is outside the exact registry")
    if not isinstance(body, bytes) or not body or len(body) > MAX_SOURCE_BYTES:
        raise ValueError("holdings response size is outside bounds")
    media = content_type.lower().split(";", 1)[0].strip()
    expected = source["format"]
    if expected == "xlsx" and media not in {
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "application/octet-stream",
    }:
        raise ValueError("SPYI media type differs")
    if expected == "html" and media != "text/html":
        raise ValueError("AVWC media type differs")
    if expected == "json" and media != "application/json":
        raise ValueError("IS3R media type differs")
    parser = {"xlsx": parse_spyi_xlsx, "html": parse_avwc_html, "json": parse_is3r_json}[expected]
    snapshot = parser(body)
    snapshot["byte_count"] = len(body)
    snapshot["sha256"] = hashlib.sha256(body).hexdigest()
    return snapshot


def _concentration(snapshot: Mapping[str, Any]) -> dict[str, Any]:
    weights = sorted((row["normalized_weight_percent"] for row in snapshot["holdings"]), reverse=True)
    return {
        "security_count": snapshot["security_count"],
        "raw_identified_equity_weight_percent": round(snapshot["raw_identified_equity_weight_percent"], 6),
        "top_10_normalized_weight_percent": round(sum(weights[:10]), 6),
        "normalized_hhi": round(sum((weight / 100.0) ** 2 for weight in weights), 8),
    }


def _category_weights(snapshot: Mapping[str, Any], field: str) -> dict[str, float] | None:
    if any(not row.get(field) for row in snapshot["holdings"]):
        return None
    result: dict[str, float] = {}
    for row in snapshot["holdings"]:
        result[row[field]] = result.get(row[field], 0.0) + row["normalized_weight_percent"]
    return result


def _max_category_gap(core: Mapping[str, Any], satellite: Mapping[str, Any], field: str) -> dict[str, Any] | None:
    left = _category_weights(core, field)
    right = _category_weights(satellite, field)
    if left is None or right is None:
        return None
    keys = set(left) | set(right)
    key = max(keys, key=lambda item: abs(right.get(item, 0.0) - left.get(item, 0.0)))
    return {
        "category": key,
        "satellite_minus_core_percentage_points": round(right.get(key, 0.0) - left.get(key, 0.0), 6),
    }


def compare_with_core(core: Mapping[str, Any], satellite: Mapping[str, Any]) -> dict[str, Any]:
    gap = abs((date.fromisoformat(core["as_of"]) - date.fromisoformat(satellite["as_of"])).days)
    if gap > MAX_ASOF_GAP_DAYS:
        raise ValueError("holdings snapshots exceed the frozen date gap")
    left = {row["isin"]: row["normalized_weight_percent"] for row in core["holdings"]}
    right = {row["isin"]: row["normalized_weight_percent"] for row in satellite["holdings"]}
    normalized_overlap = sum(min(left.get(key, 0.0), right.get(key, 0.0)) for key in set(left) | set(right))
    raw_left = {row["isin"]: row["weight_percent"] for row in core["holdings"]}
    raw_right = {row["isin"]: row["weight_percent"] for row in satellite["holdings"]}
    known_overlap = sum(min(raw_left.get(key, 0.0), raw_right.get(key, 0.0)) for key in set(raw_left) | set(raw_right))
    unmeasured = max(0.0, 100.0 - core["raw_identified_equity_weight_percent"]) + max(
        0.0, 100.0 - satellite["raw_identified_equity_weight_percent"]
    )
    overlap_upper = min(100.0, known_overlap + unmeasured)
    return {
        "as_of_gap_days": gap,
        "measured_normalized_overlap_estimate_percent": round(normalized_overlap, 6),
        "measured_normalized_active_share_estimate_percent": round(100.0 - normalized_overlap, 6),
        "full_fund_overlap_bound_percent": {
            "lower": round(known_overlap, 6),
            "upper": round(overlap_upper, 6),
        },
        "full_fund_active_share_bound_percent": {
            "lower": round(100.0 - overlap_upper, 6),
            "upper": round(100.0 - known_overlap, 6),
        },
        "unmeasured_weight_bound_percent": round(unmeasured, 6),
        "largest_country_active_gap": _max_category_gap(core, satellite, "country"),
        "largest_sector_active_gap": _max_category_gap(core, satellite, "sector"),
    }


def build_public_receipt(snapshots: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
    expected = [item["source_id"] for item in SOURCE_REGISTRY]
    if set(snapshots) != set(expected):
        raise ValueError("holdings snapshot identity or order differs")
    core = snapshots[expected[0]]
    payload = {
        "schema_version": "1.0",
        "artifact": "d5_factor_satellite_f1_structural_holdings_receipt",
        "program_id": "d5_factor_satellite_dose:f1:holdings:v1",
        "normalization": "POSITIVE_IDENTIFIED_EQUITY_NORMALIZED_TO_100_PERCENT",
        "max_asof_gap_days": MAX_ASOF_GAP_DAYS,
        "sources": [
            {
                "source_id": source["source_id"],
                "role": source["role"],
                "isin": source["isin"],
                "as_of": snapshots[source["source_id"]]["as_of"],
                "byte_count": snapshots[source["source_id"]]["byte_count"],
                "sha256": snapshots[source["source_id"]]["sha256"],
                "concentration": _concentration(snapshots[source["source_id"]]),
            }
            for source in SOURCE_REGISTRY
        ],
        "satellite_comparisons": {
            source["role"]: compare_with_core(core, snapshots[source["source_id"]])
            for source in SOURCE_REGISTRY[1:]
        },
        "known_measurement_limit": (
            "AVWC official total-holdings rows do not populate country or sector; its exact-ISIN overlap and security "
            "concentration are measured, while aggregate country and sector differences remain unresolved."
        ),
        "consumer_boundary": "STRUCTURE_ONLY_NO_RETURN_OR_PERFORMANCE_INPUT",
        "authority": dict(AUTHORITY),
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("ascii")
    payload["content_sha256"] = hashlib.sha256(encoded).hexdigest()
    return payload

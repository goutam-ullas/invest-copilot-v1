"""Acquire the first V22 Layer 1 World Bank WDI country-year panel."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping
from urllib.parse import urlencode, urlparse

import requests


REPO_ROOT = Path(__file__).resolve().parents[3]
SERVICE_ROOT = REPO_ROOT / "services/api"
sys.path.insert(0, str(SERVICE_ROOT))

from app.fund_policy import v22_layer1_wdi_panel as wdi_panel  # noqa: E402

OUTPUT_ROOT = (
    REPO_ROOT
    / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/v22-layer1-wdi-panel-v1"
)
RAW_ROOT = OUTPUT_ROOT / "raw"
NORMALIZED_ROOT = OUTPUT_ROOT / "normalized"
PUBLIC_RECEIPT = REPO_ROOT / "docs/fund/v22-layer1-wdi-panel-public-receipt-2026-08-19.json"
PRIVATE_RECEIPT = OUTPUT_ROOT / "private-receipt.json"
NORMALIZED_PANEL = NORMALIZED_ROOT / "wdi-country-year-long-panel-v1.csv"
COUNTRY_METADATA_FILE = RAW_ROOT / "world-bank-countries.json"
MAX_RESPONSE_BYTES = 50_000_000
PER_PAGE = 20_000
USER_AGENT = "invest-copilot-v22-layer1-research/1.0"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _safe_relative(path: Path) -> str:
    return str(path.resolve().relative_to(REPO_ROOT))


def _write_once(path: Path, body: bytes, mode: int = 0o600) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if path.exists():
        raise RuntimeError(f"refusing to overwrite existing artifact: {path}")
    descriptor, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        os.fchmod(descriptor, mode)
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(body)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
        os.chmod(path, mode)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def _validate_api_url(url: str) -> None:
    parsed = urlparse(url)
    if parsed.scheme != "https" or parsed.hostname != "api.worldbank.org":
        raise ValueError(f"URL outside World Bank API allowlist: {url}")
    if parsed.username or parsed.password:
        raise ValueError("World Bank API URL contains credentials")


def _fetch_json(url: str) -> tuple[list[Any], bytes, Mapping[str, Any]]:
    _validate_api_url(url)
    response = requests.get(
        url,
        timeout=90,
        headers={"User-Agent": USER_AGENT},
    )
    _validate_api_url(response.url)
    if response.status_code != 200:
        raise RuntimeError(f"World Bank API returned HTTP {response.status_code}: {url}")
    content_length = response.headers.get("Content-Length")
    if content_length and int(content_length) > MAX_RESPONSE_BYTES:
        raise ValueError("World Bank API response exceeds byte limit")
    body = response.content
    if len(body) > MAX_RESPONSE_BYTES:
        raise ValueError("World Bank API response exceeds byte limit")
    payload = json.loads(body.decode("utf-8"))
    if not isinstance(payload, list) or len(payload) != 2:
        raise ValueError("World Bank API payload shape differs")
    if isinstance(payload[0], Mapping) and "message" in payload[0]:
        raise ValueError(f"World Bank API returned message: {payload[0]}")
    return payload, body, {
        "final_url": response.url,
        "http_status": response.status_code,
        "content_type": response.headers.get("Content-Type", ""),
    }


def _record_raw_source(
    *,
    source_part: str,
    requested_url: str,
    final_url: str,
    http_status: int,
    content_type: str,
    body: bytes,
    path: Path,
) -> dict[str, Any]:
    _write_once(path, body)
    return {
        "source_part": source_part,
        "requested_url": requested_url,
        "final_url": final_url,
        "http_status": http_status,
        "retrieved_at": _now(),
        "content_type": content_type,
        "bytes": len(body),
        "sha256": sha256_bytes(body),
        "path": _safe_relative(path),
    }


def _query_url(resource: str, params: Mapping[str, Any]) -> str:
    return f"{wdi_panel.SOURCE_REFERENCE}{resource}?{urlencode(params)}"


def _load_country_metadata() -> tuple[list[dict[str, Any]], list[str], dict[str, Any]]:
    requested_url = _query_url("country", {"format": "json", "per_page": 400})
    payload, body, response_meta = _fetch_json(requested_url)
    raw_record = _record_raw_source(
        source_part="country_metadata",
        requested_url=requested_url,
        final_url=str(response_meta["final_url"]),
        http_status=int(response_meta["http_status"]),
        content_type=str(response_meta["content_type"]),
        body=body,
        path=COUNTRY_METADATA_FILE,
    )
    metadata, rows = payload
    if not isinstance(metadata, Mapping) or not isinstance(rows, list):
        raise ValueError("World Bank country payload metadata shape differs")

    countries: list[dict[str, Any]] = []
    aggregate_codes: list[str] = []
    for country in rows:
        if not isinstance(country, Mapping):
            raise ValueError("World Bank country row shape differs")
        code = str(country.get("id", ""))
        region = country.get("region", {})
        region_name = str(region.get("value", "")) if isinstance(region, Mapping) else ""
        if region_name == "Aggregates":
            aggregate_codes.append(code)
            continue
        if not code or len(code) != 3 or not code.isupper():
            raise ValueError(f"World Bank country code is not ISO3-like: {code}")
        countries.append(
            {
                "country_iso3": code,
                "country_name": str(country.get("name", "")),
                "region_id": str(region.get("id", "")) if isinstance(region, Mapping) else "",
                "region_name": region_name,
                "income_level_id": str(country.get("incomeLevel", {}).get("id", ""))
                if isinstance(country.get("incomeLevel"), Mapping)
                else "",
                "income_level": str(country.get("incomeLevel", {}).get("value", ""))
                if isinstance(country.get("incomeLevel"), Mapping)
                else "",
            }
        )
    if len(countries) < 150 or len(aggregate_codes) < 20:
        raise ValueError("World Bank country metadata coverage is unexpectedly thin")
    return sorted(countries, key=lambda item: item["country_iso3"]), sorted(aggregate_codes), raw_record


def _indicator_filename(indicator_id: str, page: int) -> Path:
    safe_id = indicator_id.replace(".", "-")
    return RAW_ROOT / f"indicator-{safe_id}-page-{page}.json"


def _fetch_indicator(
    indicator: Mapping[str, Any],
    *,
    start_year: int,
    end_year: int,
) -> tuple[dict[tuple[str, int], Any], list[dict[str, Any]], dict[str, Any]]:
    indicator_id = str(indicator["indicator_id"])
    expected_name = str(indicator["expected_name"])
    raw_sources: list[dict[str, Any]] = []
    values: dict[tuple[str, int], Any] = {}
    lastupdated: str | None = None
    api_total: int | None = None
    observed_name: str | None = None
    page = 1
    pages = 1

    while page <= pages:
        requested_url = _query_url(
            f"country/all/indicator/{indicator_id}",
            {
                "format": "json",
                "per_page": PER_PAGE,
                "date": f"{start_year}:{end_year}",
                "page": page,
            },
        )
        payload, body, response_meta = _fetch_json(requested_url)
        metadata, records = payload
        if not isinstance(metadata, Mapping) or not isinstance(records, list):
            raise ValueError(f"World Bank indicator payload shape differs: {indicator_id}")
        pages = int(metadata.get("pages", 1))
        api_total = int(metadata.get("total", 0))
        lastupdated = str(metadata.get("lastupdated", ""))
        raw_sources.append(
            _record_raw_source(
                source_part=f"indicator:{indicator_id}:page:{page}",
                requested_url=requested_url,
                final_url=str(response_meta["final_url"]),
                http_status=int(response_meta["http_status"]),
                content_type=str(response_meta["content_type"]),
                body=body,
                path=_indicator_filename(indicator_id, page),
            )
        )
        for record in records:
            if not isinstance(record, Mapping):
                raise ValueError(f"World Bank indicator record shape differs: {indicator_id}")
            record_indicator = record.get("indicator")
            if not isinstance(record_indicator, Mapping):
                raise ValueError(f"World Bank indicator identity missing: {indicator_id}")
            observed_name = str(record_indicator.get("value", ""))
            if str(record_indicator.get("id", "")) != indicator_id:
                raise ValueError(f"World Bank indicator ID changed: {indicator_id}")
            country_iso3 = str(record.get("countryiso3code", ""))
            year = int(record["date"])
            if start_year <= year <= end_year:
                values[(country_iso3, year)] = record.get("value")
        page += 1

    if observed_name != expected_name:
        raise ValueError(
            f"World Bank indicator name differs for {indicator_id}: {observed_name}"
        )
    if lastupdated is None or api_total is None:
        raise ValueError(f"World Bank indicator metadata absent: {indicator_id}")
    summary = {
        "indicator_id": indicator_id,
        "indicator_name": expected_name,
        "data_family": str(indicator["data_family"]),
        "api_lastupdated": lastupdated,
        "api_total": api_total,
    }
    return values, raw_sources, summary


def _format_value(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, float):
        return format(value, ".12g")
    if isinstance(value, int) and not isinstance(value, bool):
        return str(value)
    raise ValueError(f"unexpected World Bank value type: {type(value).__name__}")


def _build_panel_csv(
    *,
    spec: Mapping[str, Any],
    countries: list[dict[str, Any]],
    values_by_indicator: Mapping[str, Mapping[tuple[str, int], Any]],
) -> tuple[bytes, list[dict[str, Any]], dict[str, Any]]:
    years = range(wdi_panel.START_YEAR, wdi_panel.END_YEAR + 1)
    indicators = list(spec["indicators"])
    fieldnames = [
        "country_iso3",
        "country_name",
        "region_id",
        "region_name",
        "income_level_id",
        "income_level",
        "year",
        "indicator_id",
        "indicator_name",
        "data_family",
        "value",
        "value_status",
        "source_id",
        "data_vintage_classification",
    ]
    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=fieldnames, lineterminator="\n")
    writer.writeheader()
    non_null_total = 0
    summary_counts = {
        str(indicator["indicator_id"]): {
            "rows": 0,
            "non_null_values": 0,
            "countries_with_any_value": set(),
            "first_year_with_value": None,
            "last_year_with_value": None,
        }
        for indicator in indicators
    }

    for country in countries:
        country_iso3 = country["country_iso3"]
        for year in years:
            for indicator in indicators:
                indicator_id = str(indicator["indicator_id"])
                value = values_by_indicator[indicator_id].get((country_iso3, year))
                value_is_present = value is not None
                if value_is_present:
                    non_null_total += 1
                    counts = summary_counts[indicator_id]
                    counts["non_null_values"] = int(counts["non_null_values"]) + 1
                    counts["countries_with_any_value"].add(country_iso3)
                    first_year = counts["first_year_with_value"]
                    last_year = counts["last_year_with_value"]
                    counts["first_year_with_value"] = (
                        year if first_year is None else min(int(first_year), year)
                    )
                    counts["last_year_with_value"] = (
                        year if last_year is None else max(int(last_year), year)
                    )
                summary_counts[indicator_id]["rows"] = (
                    int(summary_counts[indicator_id]["rows"]) + 1
                )
                writer.writerow(
                    {
                        **country,
                        "year": year,
                        "indicator_id": indicator_id,
                        "indicator_name": str(indicator["expected_name"]),
                        "data_family": str(indicator["data_family"]),
                        "value": _format_value(value),
                        "value_status": "observed" if value_is_present else "missing",
                        "source_id": wdi_panel.SOURCE_ID,
                        "data_vintage_classification": wdi_panel.VINTAGE_CLASS,
                    }
                )

    indicator_counts: list[dict[str, Any]] = []
    for indicator in indicators:
        indicator_id = str(indicator["indicator_id"])
        counts = summary_counts[indicator_id]
        indicator_counts.append(
            {
                "indicator_id": indicator_id,
                "rows": int(counts["rows"]),
                "non_null_values": int(counts["non_null_values"]),
                "countries_with_any_value": len(counts["countries_with_any_value"]),
                "first_year_with_value": counts["first_year_with_value"],
                "last_year_with_value": counts["last_year_with_value"],
            }
        )

    body = output.getvalue().encode("utf-8")
    panel = {
        "path": _safe_relative(NORMALIZED_PANEL),
        "bytes": len(body),
        "sha256": sha256_bytes(body),
        "row_count": len(countries) * len(indicators) * len(list(years)),
        "non_null_value_count": non_null_total,
        "country_count": len(countries),
        "indicator_count": len(indicators),
        "year_count": wdi_panel.END_YEAR - wdi_panel.START_YEAR + 1,
        "minimum_year": wdi_panel.START_YEAR,
        "maximum_year": wdi_panel.END_YEAR,
    }
    return body, indicator_counts, panel


def _merge_indicator_summaries(
    base_summaries: Iterable[dict[str, Any]],
    count_summaries: Iterable[dict[str, Any]],
) -> list[dict[str, Any]]:
    counts_by_id = {summary["indicator_id"]: summary for summary in count_summaries}
    merged = []
    for summary in base_summaries:
        indicator_id = summary["indicator_id"]
        merged.append({**summary, **counts_by_id[indicator_id]})
    return merged


def _receipt_payload(
    *,
    spec: Mapping[str, Any],
    spec_sha256: str,
    started_at: str,
    completed_at: str,
    countries: list[dict[str, Any]],
    aggregate_codes: list[str],
    raw_sources: list[dict[str, Any]],
    normalized_panel: dict[str, Any],
    indicator_summaries: list[dict[str, Any]],
) -> dict[str, Any]:
    return {
        "schema_version": "1.0",
        "artifact": wdi_panel.RECEIPT_ARTIFACT,
        "as_of_date": "2026-08-19",
        "owner_profile_id": wdi_panel.OWNER_PROFILE_ID,
        "status": wdi_panel.RECEIPT_STATUS,
        "source_id": wdi_panel.SOURCE_ID,
        "source_reference": wdi_panel.SOURCE_REFERENCE,
        "indicator_spec_reference": _safe_relative(wdi_panel.DEFAULT_SPEC_PATH),
        "indicator_spec_sha256": spec_sha256,
        "data_vintage_classification": wdi_panel.VINTAGE_CLASS,
        "years_requested": {
            "start": wdi_panel.START_YEAR,
            "end": wdi_panel.END_YEAR,
        },
        "country_filter": {
            "rule": str(spec["country_filter"]),
            "country_count": len(countries),
            "aggregate_country_codes_excluded": aggregate_codes,
        },
        "data_families": sorted(
            {str(indicator["data_family"]) for indicator in spec["indicators"]}
        ),
        "retrieval": {
            "started_at": started_at,
            "completed_at": completed_at,
            "user_agent": USER_AGENT,
            "api_documentation": str(spec["source_api_documentation"]),
        },
        "raw_sources": raw_sources,
        "normalized_panel": normalized_panel,
        "indicator_summaries": indicator_summaries,
        "quality_controls": {
            "country_codes_are_iso3": True,
            "aggregates_excluded": True,
            "full_country_year_indicator_grid_materialized": True,
            "missing_values_visible": True,
            "provider_lastupdated_recorded": True,
            "source_hashes_recorded": True,
            "current_vintage_not_point_in_time": True,
            "no_candidate_backtest_or_allocation_computed": True,
        },
        "authority": dict(wdi_panel.AUTHORITY),
    }


def main() -> int:
    if PUBLIC_RECEIPT.exists():
        wdi_panel.load_wdi_panel_receipt(PUBLIC_RECEIPT, require_local_files=True)
        return 0

    spec = wdi_panel.load_wdi_indicator_spec()
    spec_sha256 = wdi_panel.file_sha256(wdi_panel.DEFAULT_SPEC_PATH)
    started_at = _now()

    countries, aggregate_codes, country_raw_source = _load_country_metadata()
    raw_sources = [country_raw_source]
    values_by_indicator: dict[str, dict[tuple[str, int], Any]] = {}
    base_summaries: list[dict[str, Any]] = []
    for indicator in spec["indicators"]:
        values, indicator_raw_sources, summary = _fetch_indicator(
            indicator,
            start_year=wdi_panel.START_YEAR,
            end_year=wdi_panel.END_YEAR,
        )
        raw_sources.extend(indicator_raw_sources)
        values_by_indicator[str(indicator["indicator_id"])] = values
        base_summaries.append(summary)

    panel_body, count_summaries, normalized_panel = _build_panel_csv(
        spec=spec,
        countries=countries,
        values_by_indicator=values_by_indicator,
    )
    _write_once(NORMALIZED_PANEL, panel_body)
    completed_at = _now()

    public_receipt = _receipt_payload(
        spec=spec,
        spec_sha256=spec_sha256,
        started_at=started_at,
        completed_at=completed_at,
        countries=countries,
        aggregate_codes=aggregate_codes,
        raw_sources=raw_sources,
        normalized_panel=normalized_panel,
        indicator_summaries=_merge_indicator_summaries(base_summaries, count_summaries),
    )
    private_receipt = {
        **public_receipt,
        "artifact": "v22_layer1_wdi_panel_private_receipt",
        "public_receipt_path": _safe_relative(PUBLIC_RECEIPT),
    }
    _write_once(
        PRIVATE_RECEIPT,
        json.dumps(private_receipt, indent=2, sort_keys=True).encode("utf-8") + b"\n",
    )
    _write_once(
        PUBLIC_RECEIPT,
        json.dumps(public_receipt, indent=2, sort_keys=True).encode("utf-8") + b"\n",
        mode=0o644,
    )
    wdi_panel.load_wdi_panel_receipt(PUBLIC_RECEIPT, require_local_files=True)
    print(
        json.dumps(
            {
                "status": public_receipt["status"],
                "country_count": normalized_panel["country_count"],
                "indicator_count": normalized_panel["indicator_count"],
                "row_count": normalized_panel["row_count"],
                "non_null_value_count": normalized_panel["non_null_value_count"],
                "receipt_sha256": wdi_panel.file_sha256(PUBLIC_RECEIPT),
            },
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

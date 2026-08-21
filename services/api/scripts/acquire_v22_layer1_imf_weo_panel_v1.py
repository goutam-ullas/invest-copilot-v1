"""Acquire the first V22 Layer 1 IMF WEO SDMX country-year panel."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import re
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping
from urllib.parse import urlencode, urlparse

import requests


REPO_ROOT = Path(__file__).resolve().parents[3]
SERVICE_ROOT = REPO_ROOT / "services/api"
sys.path.insert(0, str(SERVICE_ROOT))

from app.fund_policy import v22_layer1_imf_weo_panel as imf_weo  # noqa: E402


OUTPUT_ROOT = (
    REPO_ROOT
    / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/v22-layer1-imf-weo-panel-v1"
)
RAW_ROOT = OUTPUT_ROOT / "raw"
NORMALIZED_ROOT = OUTPUT_ROOT / "normalized"
PUBLIC_RECEIPT = REPO_ROOT / "docs/fund/v22-layer1-imf-weo-panel-public-receipt-2026-08-19.json"
PRIVATE_RECEIPT = OUTPUT_ROOT / "private-receipt.json"
NORMALIZED_PANEL = NORMALIZED_ROOT / "imf-weo-country-year-long-panel-v1.csv"
MAX_RESPONSE_BYTES = 50_000_000
USER_AGENT = "invest-copilot-v22-layer1-imf-weo-research/1.0"
ACCEPT_HEADER = (
    "application/vnd.sdmx.data+json;version=1.0.0, "
    "application/vnd.sdmx.structure+json;version=1.0.0, application/json, */*"
)
ISO3_RE = re.compile(r"^[A-Z]{3}$")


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
    if parsed.scheme != "https" or parsed.hostname != "api.imf.org":
        raise ValueError(f"URL outside IMF API allowlist: {url}")
    if parsed.username or parsed.password:
        raise ValueError("IMF API URL contains credentials")


def _fetch_json(url: str) -> tuple[Mapping[str, Any], bytes, Mapping[str, Any]]:
    _validate_api_url(url)
    response = requests.get(
        url,
        timeout=120,
        headers={"User-Agent": USER_AGENT, "Accept": ACCEPT_HEADER},
    )
    _validate_api_url(response.url)
    if response.status_code != 200:
        raise RuntimeError(f"IMF API returned HTTP {response.status_code}: {url}")
    content_length = response.headers.get("Content-Length")
    if content_length and int(content_length) > MAX_RESPONSE_BYTES:
        raise ValueError("IMF API response exceeds byte limit")
    body = response.content
    if len(body) > MAX_RESPONSE_BYTES:
        raise ValueError("IMF API response exceeds byte limit")
    payload = json.loads(body.decode("utf-8"))
    if not isinstance(payload, Mapping):
        raise ValueError("IMF SDMX payload object required")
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
        "content_type": content_type,
        "retrieved_at": _now(),
        "bytes": len(body),
        "sha256": sha256_bytes(body),
        "path": _safe_relative(path),
    }


def _query_url(path: str, params: Mapping[str, Any]) -> str:
    return f"{imf_weo.SOURCE_REFERENCE}{path}?{urlencode(params)}"


def _catalog_url() -> str:
    return _query_url(
        f"dataflow/{imf_weo.DATAFLOW_AGENCY}/{imf_weo.DATAFLOW_ID}/{imf_weo.DATAFLOW_VERSION}",
        {"detail": "allstubs"},
    )


def _indicator_url(indicator_id: str) -> str:
    key = f".{indicator_id}.{imf_weo.FREQUENCY}"
    return _query_url(
        f"data/{imf_weo.DATAFLOW_AGENCY},{imf_weo.DATAFLOW_ID}/{key}",
        {"startPeriod": imf_weo.START_YEAR, "endPeriod": imf_weo.END_YEAR},
    )


def _raw_indicator_path(indicator_id: str) -> Path:
    safe_id = indicator_id.replace("_", "-")
    return RAW_ROOT / f"indicator-{safe_id}.json"


def _extract_dimension_values(
    payload: Mapping[str, Any],
    *,
    scope: str,
    dimension_id: str,
) -> list[Mapping[str, Any]]:
    structure = payload.get("structure")
    if not isinstance(structure, Mapping):
        raise ValueError("IMF SDMX structure absent")
    dimensions = structure.get("dimensions")
    if not isinstance(dimensions, Mapping):
        raise ValueError("IMF SDMX dimensions absent")
    scoped = dimensions.get(scope)
    if not isinstance(scoped, list):
        raise ValueError(f"IMF SDMX {scope} dimensions absent")
    for dimension in scoped:
        if isinstance(dimension, Mapping) and dimension.get("id") == dimension_id:
            values = dimension.get("values")
            if not isinstance(values, list):
                raise ValueError(f"IMF SDMX {dimension_id} values absent")
            return [item for item in values if isinstance(item, Mapping)]
    raise ValueError(f"IMF SDMX dimension missing: {dimension_id}")


def _country_universe(payload: Mapping[str, Any]) -> tuple[list[dict[str, str]], list[str]]:
    country_values = _extract_dimension_values(
        payload, scope="series", dimension_id="COUNTRY"
    )
    countries: list[dict[str, str]] = []
    excluded_groups: list[str] = []
    for country in country_values:
        code = str(country.get("id", ""))
        name = str(country.get("name", ""))
        if ISO3_RE.fullmatch(code):
            countries.append({"country_iso3": code, "country_name": name})
        elif code.startswith("G"):
            excluded_groups.append(code)
        else:
            raise ValueError(f"unexpected IMF WEO country/group code: {code}")
    if len(countries) < 150:
        raise ValueError("IMF WEO country coverage is unexpectedly thin")
    return sorted(countries, key=lambda item: item["country_iso3"]), sorted(excluded_groups)


def _parse_indicator_payload(
    *,
    indicator: Mapping[str, Any],
    payload: Mapping[str, Any],
) -> tuple[dict[tuple[str, int], float], dict[str, Any]]:
    indicator_id = str(indicator["indicator_id"])
    expected_name = str(indicator["expected_name"])
    countries = _extract_dimension_values(payload, scope="series", dimension_id="COUNTRY")
    indicators = _extract_dimension_values(
        payload, scope="series", dimension_id="INDICATOR"
    )
    frequencies = _extract_dimension_values(
        payload, scope="series", dimension_id="FREQUENCY"
    )
    years = _extract_dimension_values(payload, scope="observation", dimension_id="TIME_PERIOD")
    if len(indicators) != 1 or indicators[0].get("id") != indicator_id:
        raise ValueError(f"IMF WEO indicator dimension differs: {indicator_id}")
    if str(indicators[0].get("name", "")) != expected_name:
        raise ValueError(f"IMF WEO indicator name differs: {indicator_id}")
    if len(frequencies) != 1 or frequencies[0].get("id") != imf_weo.FREQUENCY:
        raise ValueError(f"IMF WEO frequency differs: {indicator_id}")

    country_by_index = {
        str(index): str(country["id"]) for index, country in enumerate(countries)
    }
    year_by_index = {str(index): int(year["id"]) for index, year in enumerate(years)}
    data_sets = payload.get("dataSets")
    if not isinstance(data_sets, list) or not data_sets:
        raise ValueError("IMF WEO dataSets absent")
    series = data_sets[0].get("series")
    if not isinstance(series, Mapping):
        raise ValueError("IMF WEO series absent")

    values: dict[tuple[str, int], float] = {}
    for key, series_payload in series.items():
        if not isinstance(key, str) or not isinstance(series_payload, Mapping):
            raise ValueError("IMF WEO series shape differs")
        key_parts = key.split(":")
        if len(key_parts) != 3:
            raise ValueError(f"IMF WEO series key has unexpected shape: {key}")
        country_iso3 = country_by_index[key_parts[0]]
        if not ISO3_RE.fullmatch(country_iso3):
            continue
        observations = series_payload.get("observations")
        if not isinstance(observations, Mapping):
            continue
        for observation_index, observation in observations.items():
            if (
                not isinstance(observation_index, str)
                or not isinstance(observation, list)
                or not observation
            ):
                raise ValueError("IMF WEO observation shape differs")
            year = year_by_index[observation_index]
            if imf_weo.START_YEAR <= year <= imf_weo.END_YEAR:
                values[(country_iso3, year)] = float(observation[0])

    summary = {
        "indicator_id": indicator_id,
        "indicator_name": expected_name,
        "data_family": str(indicator["data_family"]),
        "series_count_in_response": len(series),
    }
    return values, summary


def _format_value(value: float | None) -> str:
    if value is None:
        return ""
    return format(value, ".12g")


def _build_panel_csv(
    *,
    spec: Mapping[str, Any],
    countries: list[dict[str, str]],
    values_by_indicator: Mapping[str, Mapping[tuple[str, int], float]],
) -> tuple[bytes, list[dict[str, Any]], dict[str, Any]]:
    years = range(imf_weo.START_YEAR, imf_weo.END_YEAR + 1)
    indicators = list(spec["indicators"])
    fieldnames = [
        "country_iso3",
        "country_name",
        "year",
        "indicator_id",
        "indicator_name",
        "data_family",
        "value",
        "value_status",
        "source_id",
        "dataflow_id",
        "frequency",
        "data_vintage_classification",
    ]
    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=fieldnames, lineterminator="\n")
    writer.writeheader()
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
    non_null_total = 0

    for country in countries:
        country_iso3 = country["country_iso3"]
        for year in years:
            for indicator in indicators:
                indicator_id = str(indicator["indicator_id"])
                value = values_by_indicator[indicator_id].get((country_iso3, year))
                value_is_present = value is not None
                counts = summary_counts[indicator_id]
                counts["rows"] = int(counts["rows"]) + 1
                if value_is_present:
                    non_null_total += 1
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
                writer.writerow(
                    {
                        **country,
                        "year": year,
                        "indicator_id": indicator_id,
                        "indicator_name": str(indicator["expected_name"]),
                        "data_family": str(indicator["data_family"]),
                        "value": _format_value(value),
                        "value_status": "observed" if value_is_present else "missing",
                        "source_id": imf_weo.SOURCE_ID,
                        "dataflow_id": imf_weo.DATAFLOW_ID,
                        "frequency": imf_weo.FREQUENCY,
                        "data_vintage_classification": imf_weo.VINTAGE_CLASS,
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
        "row_count": len(countries) * len(indicators) * (imf_weo.END_YEAR - imf_weo.START_YEAR + 1),
        "non_null_value_count": non_null_total,
        "country_count": len(countries),
        "indicator_count": len(indicators),
        "year_count": imf_weo.END_YEAR - imf_weo.START_YEAR + 1,
        "minimum_year": imf_weo.START_YEAR,
        "maximum_year": imf_weo.END_YEAR,
    }
    return body, indicator_counts, panel


def _merge_indicator_summaries(
    base_summaries: list[dict[str, Any]],
    count_summaries: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    counts_by_id = {summary["indicator_id"]: summary for summary in count_summaries}
    return [
        {**summary, **counts_by_id[summary["indicator_id"]]}
        for summary in base_summaries
    ]


def _receipt_payload(
    *,
    spec: Mapping[str, Any],
    spec_sha256: str,
    started_at: str,
    completed_at: str,
    countries: list[dict[str, str]],
    excluded_groups: list[str],
    raw_sources: list[dict[str, Any]],
    normalized_panel: dict[str, Any],
    indicator_summaries: list[dict[str, Any]],
) -> dict[str, Any]:
    return {
        "schema_version": "1.0",
        "artifact": imf_weo.RECEIPT_ARTIFACT,
        "as_of_date": "2026-08-19",
        "owner_profile_id": imf_weo.OWNER_PROFILE_ID,
        "status": imf_weo.RECEIPT_STATUS,
        "source_id": imf_weo.SOURCE_ID,
        "source_reference": imf_weo.SOURCE_REFERENCE,
        "api_documentation": imf_weo.API_DOCUMENTATION,
        "indicator_spec_reference": _safe_relative(imf_weo.DEFAULT_SPEC_PATH),
        "indicator_spec_sha256": spec_sha256,
        "dataflow": {
            "agency": imf_weo.DATAFLOW_AGENCY,
            "id": imf_weo.DATAFLOW_ID,
            "version": imf_weo.DATAFLOW_VERSION,
            "frequency": imf_weo.FREQUENCY,
        },
        "data_vintage_classification": imf_weo.VINTAGE_CLASS,
        "years_requested": {"start": imf_weo.START_YEAR, "end": imf_weo.END_YEAR},
        "country_filter": {
            "rule": str(spec["country_filter"]),
            "country_count": len(countries),
            "aggregate_group_codes_excluded": excluded_groups,
        },
        "data_families": sorted(
            {str(indicator["data_family"]) for indicator in spec["indicators"]}
        ),
        "retrieval": {
            "started_at": started_at,
            "completed_at": completed_at,
            "user_agent": USER_AGENT,
            "accept_header": ACCEPT_HEADER,
        },
        "raw_sources": raw_sources,
        "normalized_panel": normalized_panel,
        "indicator_summaries": indicator_summaries,
        "quality_controls": {
            "sdmx_dataflow_recorded": True,
            "country_codes_are_iso3_like": True,
            "aggregate_group_codes_excluded": True,
            "full_country_year_indicator_grid_materialized": True,
            "missing_values_visible": True,
            "source_hashes_recorded": True,
            "current_vintage_not_point_in_time": True,
            "future_forecast_years_excluded": True,
            "no_candidate_backtest_or_allocation_computed": True,
        },
        "authority": dict(imf_weo.AUTHORITY),
    }


def main() -> int:
    if PUBLIC_RECEIPT.exists():
        imf_weo.load_imf_weo_panel_receipt(PUBLIC_RECEIPT, require_local_files=True)
        return 0

    spec = imf_weo.load_imf_weo_indicator_spec()
    spec_sha256 = imf_weo.file_sha256(imf_weo.DEFAULT_SPEC_PATH)
    started_at = _now()

    raw_sources: list[dict[str, Any]] = []
    catalog_url = _catalog_url()
    catalog_payload, catalog_body, catalog_meta = _fetch_json(catalog_url)
    raw_sources.append(
        _record_raw_source(
            source_part="dataflow_catalog",
            requested_url=catalog_url,
            final_url=str(catalog_meta["final_url"]),
            http_status=int(catalog_meta["http_status"]),
            content_type=str(catalog_meta["content_type"]),
            body=catalog_body,
            path=RAW_ROOT / "dataflow-weo.json",
        )
    )
    flows = catalog_payload.get("data", {}).get("dataflows", [])
    if not isinstance(flows, list) or not flows or flows[0].get("id") != imf_weo.DATAFLOW_ID:
        raise ValueError("IMF WEO dataflow catalog identity differs")

    countries: list[dict[str, str]] | None = None
    excluded_groups: list[str] | None = None
    values_by_indicator: dict[str, dict[tuple[str, int], float]] = {}
    base_summaries: list[dict[str, Any]] = []
    for indicator in spec["indicators"]:
        indicator_id = str(indicator["indicator_id"])
        requested_url = _indicator_url(indicator_id)
        payload, body, response_meta = _fetch_json(requested_url)
        raw_sources.append(
            _record_raw_source(
                source_part=f"indicator:{indicator_id}",
                requested_url=requested_url,
                final_url=str(response_meta["final_url"]),
                http_status=int(response_meta["http_status"]),
                content_type=str(response_meta["content_type"]),
                body=body,
                path=_raw_indicator_path(indicator_id),
            )
        )
        if countries is None or excluded_groups is None:
            countries, excluded_groups = _country_universe(payload)
        values, summary = _parse_indicator_payload(indicator=indicator, payload=payload)
        values_by_indicator[indicator_id] = values
        base_summaries.append(summary)

    if countries is None or excluded_groups is None:
        raise ValueError("IMF WEO country universe was not loaded")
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
        excluded_groups=excluded_groups,
        raw_sources=raw_sources,
        normalized_panel=normalized_panel,
        indicator_summaries=_merge_indicator_summaries(base_summaries, count_summaries),
    )
    private_receipt = {
        **public_receipt,
        "artifact": "v22_layer1_imf_weo_panel_private_receipt",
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
    imf_weo.load_imf_weo_panel_receipt(PUBLIC_RECEIPT, require_local_files=True)
    print(
        json.dumps(
            {
                "status": public_receipt["status"],
                "country_count": normalized_panel["country_count"],
                "indicator_count": normalized_panel["indicator_count"],
                "row_count": normalized_panel["row_count"],
                "non_null_value_count": normalized_panel["non_null_value_count"],
                "receipt_sha256": imf_weo.file_sha256(PUBLIC_RECEIPT),
            },
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

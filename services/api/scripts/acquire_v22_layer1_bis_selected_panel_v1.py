"""Acquire the first V22 Layer 1 BIS selected-series panel."""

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

from app.fund_policy import v22_layer1_bis_panel as bis_panel  # noqa: E402


OUTPUT_ROOT = (
    REPO_ROOT
    / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/v22-layer1-bis-selected-panel-v1"
)
RAW_ROOT = OUTPUT_ROOT / "raw"
NORMALIZED_ROOT = OUTPUT_ROOT / "normalized"
PUBLIC_RECEIPT = REPO_ROOT / "docs/fund/v22-layer1-bis-selected-panel-public-receipt-2026-08-19.json"
PRIVATE_RECEIPT = OUTPUT_ROOT / "private-receipt.json"
NORMALIZED_PANEL = NORMALIZED_ROOT / "bis-selected-long-panel-v1.csv"
MAX_RESPONSE_BYTES = 75_000_000
USER_AGENT = "invest-copilot-v22-layer1-bis-research/1.0"
ACCEPT_HEADER = (
    "application/vnd.sdmx.data+json;version=1.0.0, "
    "application/vnd.sdmx.structure+json;version=1.0.0, application/json, */*"
)
STRUCTURE_ACCEPT_HEADER = (
    "application/vnd.sdmx.structure+json;version=1.0.0, application/json, */*"
)
AREA_CODE_RE = re.compile(r"^[A-Z0-9]{2,5}$")
AGGREGATE_LABEL_FRAGMENTS = (
    "aggregate",
    "advanced economies",
    "emerging market",
    "euro area",
)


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
    if parsed.scheme != "https" or parsed.hostname != "stats.bis.org":
        raise ValueError(f"URL outside BIS API allowlist: {url}")
    if parsed.username or parsed.password:
        raise ValueError("BIS API URL contains credentials")


def _fetch_json(
    url: str,
    *,
    accept_header: str = ACCEPT_HEADER,
) -> tuple[Mapping[str, Any], bytes, Mapping[str, Any]]:
    _validate_api_url(url)
    response = requests.get(
        url,
        timeout=120,
        headers={"User-Agent": USER_AGENT, "Accept": accept_header},
    )
    _validate_api_url(response.url)
    if response.status_code != 200:
        raise RuntimeError(f"BIS API returned HTTP {response.status_code}: {url}")
    content_length = response.headers.get("Content-Length")
    if content_length and int(content_length) > MAX_RESPONSE_BYTES:
        raise ValueError("BIS API response exceeds byte limit")
    body = response.content
    if len(body) > MAX_RESPONSE_BYTES:
        raise ValueError("BIS API response exceeds byte limit")
    payload = json.loads(body.decode("utf-8"))
    if not isinstance(payload, Mapping):
        raise ValueError("BIS SDMX payload object required")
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
    return f"{bis_panel.SOURCE_REFERENCE}{path}?{urlencode(params)}"


def _catalog_url() -> str:
    return _query_url("dataflow/all/all/latest", {"detail": "allstubs"})


def _series_url(series: Mapping[str, Any]) -> str:
    return _query_url(
        f"data/{series['dataflow_id']}/{series['key']}/all",
        {
            "startPeriod": series["start_period"],
            "endPeriod": series["end_period"],
            "detail": "full",
        },
    )


def _raw_series_path(selected_series_id: str) -> Path:
    return RAW_ROOT / f"{selected_series_id}.json"


def _data_payload(payload: Mapping[str, Any]) -> Mapping[str, Any]:
    data = payload.get("data")
    if not isinstance(data, Mapping):
        raise ValueError("BIS SDMX data envelope absent")
    return data


def _extract_dimension_values(
    payload: Mapping[str, Any],
    *,
    scope: str,
    dimension_id: str,
) -> list[Mapping[str, Any]]:
    data = _data_payload(payload)
    structure = data.get("structure")
    if not isinstance(structure, Mapping):
        raise ValueError("BIS SDMX structure absent")
    dimensions = structure.get("dimensions")
    if not isinstance(dimensions, Mapping):
        raise ValueError("BIS SDMX dimensions absent")
    scoped = dimensions.get(scope)
    if not isinstance(scoped, list):
        raise ValueError(f"BIS SDMX {scope} dimensions absent")
    for dimension in scoped:
        if isinstance(dimension, Mapping) and dimension.get("id") == dimension_id:
            values = dimension.get("values")
            if not isinstance(values, list):
                raise ValueError(f"BIS SDMX {dimension_id} values absent")
            return [item for item in values if isinstance(item, Mapping)]
    raise ValueError(f"BIS SDMX dimension missing: {dimension_id}")


def _is_aggregate_area(code: str, name: str) -> bool:
    lower_name = name.lower()
    return (not AREA_CODE_RE.fullmatch(code)) or any(
        fragment in lower_name for fragment in AGGREGATE_LABEL_FRAGMENTS
    )


def _period_sort_key(period: str) -> tuple[int, int]:
    if "-Q" in period:
        year, quarter = period.split("-Q", 1)
        return int(year), int(quarter)
    if "-" in period:
        year, month = period.split("-", 1)
        return int(year), int(month)
    return int(period), 0


def _parse_selected_series_payload(
    *,
    series_spec: Mapping[str, Any],
    payload: Mapping[str, Any],
) -> tuple[
    list[dict[str, str]],
    list[str],
    list[str],
    dict[tuple[str, str], float],
    int,
]:
    ref_dimension = str(series_spec["reference_area_dimension"])
    ref_areas_raw = _extract_dimension_values(
        payload, scope="series", dimension_id=ref_dimension
    )
    time_values = _extract_dimension_values(payload, scope="observation", dimension_id="TIME_PERIOD")
    periods = sorted({str(item["id"]) for item in time_values}, key=_period_sort_key)

    area_by_index = {
        str(index): {"code": str(area["id"]), "name": str(area.get("name", ""))}
        for index, area in enumerate(ref_areas_raw)
    }
    series_dims = _data_payload(payload)["structure"]["dimensions"]["series"]
    ref_dimension_position = next(
        index for index, dimension in enumerate(series_dims) if dimension.get("id") == ref_dimension
    )
    period_by_index = {str(index): str(period["id"]) for index, period in enumerate(time_values)}

    data_sets = _data_payload(payload).get("dataSets")
    if not isinstance(data_sets, list) or not data_sets:
        raise ValueError("BIS SDMX dataSets absent")
    series = data_sets[0].get("series")
    if not isinstance(series, Mapping):
        raise ValueError("BIS SDMX series absent")

    values: dict[tuple[str, str], float] = {}
    selected_areas: dict[str, str] = {}
    excluded: set[str] = set()
    for key, series_payload in series.items():
        if not isinstance(key, str) or not isinstance(series_payload, Mapping):
            raise ValueError("BIS SDMX series shape differs")
        key_parts = key.split(":")
        area = area_by_index[key_parts[ref_dimension_position]]
        area_code = area["code"]
        area_name = area["name"]
        if _is_aggregate_area(area_code, area_name):
            excluded.add(area_code)
            continue
        selected_areas[area_code] = area_name
        observations = series_payload.get("observations")
        if not isinstance(observations, Mapping):
            continue
        for observation_index, observation in observations.items():
            if (
                not isinstance(observation_index, str)
                or not isinstance(observation, list)
                or not observation
            ):
                raise ValueError("BIS SDMX observation shape differs")
            values[(area_code, period_by_index[observation_index])] = float(observation[0])

    areas = [
        {"reference_area_code": code, "reference_area_name": name}
        for code, name in sorted(selected_areas.items())
    ]
    if not areas:
        raise ValueError(f"BIS selected series has no non-aggregate areas: {series_spec['selected_series_id']}")
    return areas, sorted(excluded), periods, values, len(series)


def _format_value(value: float | None) -> str:
    if value is None:
        return ""
    return format(value, ".12g")


def _build_panel_csv(
    *,
    spec: Mapping[str, Any],
    parsed: Mapping[str, Mapping[str, Any]],
) -> tuple[bytes, list[dict[str, Any]], dict[str, Any]]:
    fieldnames = [
        "selected_series_id",
        "dataflow_id",
        "frequency",
        "period",
        "reference_area_code",
        "reference_area_name",
        "data_family",
        "series_label",
        "unit",
        "value",
        "value_status",
        "source_id",
        "data_vintage_classification",
    ]
    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=fieldnames, lineterminator="\n")
    writer.writeheader()
    total_rows = 0
    total_non_null = 0
    summaries: list[dict[str, Any]] = []
    distinct_areas: set[str] = set()
    frequency_counts: dict[str, int] = {}

    for series_spec in spec["selected_series"]:
        selected_series_id = str(series_spec["selected_series_id"])
        parsed_item = parsed[selected_series_id]
        areas = parsed_item["areas"]
        periods = parsed_item["periods"]
        values = parsed_item["values"]
        non_null = 0
        first_period: str | None = None
        last_period: str | None = None
        for area in areas:
            area_code = area["reference_area_code"]
            distinct_areas.add(area_code)
            for period in periods:
                value = values.get((area_code, period))
                is_present = value is not None
                if is_present:
                    non_null += 1
                    first_period = period if first_period is None else min(first_period, period, key=_period_sort_key)
                    last_period = period if last_period is None else max(last_period, period, key=_period_sort_key)
                total_rows += 1
                writer.writerow(
                    {
                        "selected_series_id": selected_series_id,
                        "dataflow_id": str(series_spec["dataflow_id"]),
                        "frequency": str(series_spec["frequency"]),
                        "period": period,
                        "reference_area_code": area_code,
                        "reference_area_name": area["reference_area_name"],
                        "data_family": str(series_spec["data_family"]),
                        "series_label": str(series_spec["series_label"]),
                        "unit": str(series_spec["unit"]),
                        "value": _format_value(value),
                        "value_status": "observed" if is_present else "missing",
                        "source_id": bis_panel.SOURCE_ID,
                        "data_vintage_classification": bis_panel.VINTAGE_CLASS,
                    }
                )
        total_non_null += non_null
        frequency = str(series_spec["frequency"])
        frequency_counts[frequency] = frequency_counts.get(frequency, 0) + len(areas) * len(periods)
        summaries.append(
            {
                "selected_series_id": selected_series_id,
                "dataflow_id": str(series_spec["dataflow_id"]),
                "frequency": frequency,
                "data_family": str(series_spec["data_family"]),
                "series_label": str(series_spec["series_label"]),
                "unit": str(series_spec["unit"]),
                "series_count_in_response": int(parsed_item["series_count_in_response"]),
                "reference_area_count": len(areas),
                "excluded_reference_area_count": len(parsed_item["excluded_areas"]),
                "period_count": len(periods),
                "rows": len(areas) * len(periods),
                "non_null_values": non_null,
                "first_period_with_value": first_period,
                "last_period_with_value": last_period,
            }
        )

    body = output.getvalue().encode("utf-8")
    panel = {
        "path": _safe_relative(NORMALIZED_PANEL),
        "bytes": len(body),
        "sha256": sha256_bytes(body),
        "row_count": total_rows,
        "non_null_value_count": total_non_null,
        "selected_series_count": len(spec["selected_series"]),
        "distinct_reference_area_count": len(distinct_areas),
        "frequency_counts": dict(sorted(frequency_counts.items())),
    }
    return body, summaries, panel


def _receipt_payload(
    *,
    spec: Mapping[str, Any],
    spec_sha256: str,
    started_at: str,
    completed_at: str,
    raw_sources: list[dict[str, Any]],
    normalized_panel: dict[str, Any],
    summaries: list[dict[str, Any]],
) -> dict[str, Any]:
    return {
        "schema_version": "1.0",
        "artifact": bis_panel.RECEIPT_ARTIFACT,
        "as_of_date": "2026-08-19",
        "owner_profile_id": bis_panel.OWNER_PROFILE_ID,
        "status": bis_panel.RECEIPT_STATUS,
        "source_id": bis_panel.SOURCE_ID,
        "source_reference": bis_panel.SOURCE_REFERENCE,
        "api_documentation": bis_panel.API_DOCUMENTATION,
        "selected_series_spec_reference": _safe_relative(bis_panel.DEFAULT_SPEC_PATH),
        "selected_series_spec_sha256": spec_sha256,
        "data_vintage_classification": bis_panel.VINTAGE_CLASS,
        "reference_area_filter": str(spec["reference_area_filter"]),
        "data_families": sorted(
            {str(series["data_family"]) for series in spec["selected_series"]}
        ),
        "retrieval": {
            "started_at": started_at,
            "completed_at": completed_at,
            "user_agent": USER_AGENT,
            "accept_header": ACCEPT_HEADER,
        },
        "raw_sources": raw_sources,
        "normalized_panel": normalized_panel,
        "selected_series_summaries": summaries,
        "quality_controls": {
            "sdmx_dataflows_recorded": True,
            "reference_area_codes_preserved": True,
            "aggregate_groups_excluded_where_identified": True,
            "full_reference_area_period_grid_materialized_per_selected_series": True,
            "missing_values_visible": True,
            "source_hashes_recorded": True,
            "current_vintage_not_point_in_time": True,
            "mixed_frequencies_not_force_converted": True,
            "no_candidate_backtest_or_allocation_computed": True,
        },
        "authority": dict(bis_panel.AUTHORITY),
    }


def main() -> int:
    if PUBLIC_RECEIPT.exists():
        bis_panel.load_bis_selected_panel_receipt(PUBLIC_RECEIPT, require_local_files=True)
        return 0

    spec = bis_panel.load_bis_selected_series_spec()
    spec_sha256 = bis_panel.file_sha256(bis_panel.DEFAULT_SPEC_PATH)
    started_at = _now()
    raw_sources: list[dict[str, Any]] = []

    catalog_url = _catalog_url()
    catalog_payload, catalog_body, catalog_meta = _fetch_json(
        catalog_url,
        accept_header=STRUCTURE_ACCEPT_HEADER,
    )
    raw_sources.append(
        _record_raw_source(
            source_part="dataflow_catalog",
            requested_url=catalog_url,
            final_url=str(catalog_meta["final_url"]),
            http_status=int(catalog_meta["http_status"]),
            content_type=str(catalog_meta["content_type"]),
            body=catalog_body,
            path=RAW_ROOT / "dataflow-catalog.json",
        )
    )
    dataflows = catalog_payload.get("data", {}).get("dataflows", [])
    catalog_ids = {
        str(flow["id"])
        for flow in dataflows
        if isinstance(flow, Mapping) and isinstance(flow.get("id"), str)
    }
    missing_dataflows = bis_panel.SOURCE_DATAFLOW_IDS - catalog_ids
    if missing_dataflows:
        raise ValueError(f"BIS selected dataflows absent: {sorted(missing_dataflows)}")

    parsed: dict[str, Mapping[str, Any]] = {}
    for series_spec in spec["selected_series"]:
        selected_series_id = str(series_spec["selected_series_id"])
        requested_url = _series_url(series_spec)
        payload, body, response_meta = _fetch_json(requested_url)
        raw_sources.append(
            _record_raw_source(
                source_part=f"selected_series:{selected_series_id}",
                requested_url=requested_url,
                final_url=str(response_meta["final_url"]),
                http_status=int(response_meta["http_status"]),
                content_type=str(response_meta["content_type"]),
                body=body,
                path=_raw_series_path(selected_series_id),
            )
        )
        areas, excluded, periods, values, series_count = _parse_selected_series_payload(
            series_spec=series_spec,
            payload=payload,
        )
        parsed[selected_series_id] = {
            "areas": areas,
            "excluded_areas": excluded,
            "periods": periods,
            "values": values,
            "series_count_in_response": series_count,
        }

    panel_body, summaries, normalized_panel = _build_panel_csv(spec=spec, parsed=parsed)
    _write_once(NORMALIZED_PANEL, panel_body)
    completed_at = _now()
    public_receipt = _receipt_payload(
        spec=spec,
        spec_sha256=spec_sha256,
        started_at=started_at,
        completed_at=completed_at,
        raw_sources=raw_sources,
        normalized_panel=normalized_panel,
        summaries=summaries,
    )
    private_receipt = {
        **public_receipt,
        "artifact": "v22_layer1_bis_selected_panel_private_receipt",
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
    bis_panel.load_bis_selected_panel_receipt(PUBLIC_RECEIPT, require_local_files=True)
    print(
        json.dumps(
            {
                "status": public_receipt["status"],
                "selected_series_count": normalized_panel["selected_series_count"],
                "distinct_reference_area_count": normalized_panel["distinct_reference_area_count"],
                "row_count": normalized_panel["row_count"],
                "non_null_value_count": normalized_panel["non_null_value_count"],
                "receipt_sha256": bis_panel.file_sha256(PUBLIC_RECEIPT),
            },
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

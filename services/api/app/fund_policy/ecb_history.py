"""ECB Data Portal historical-version retrieval and canonical persistence."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Iterable, Mapping

import requests
from sqlalchemy import text


ECB_BASE_URL = "https://data-api.ecb.europa.eu/service/data"


@dataclass(frozen=True)
class EcbVintageObservation:
    series_id: str
    observation_date: str
    available_at: str
    value: float
    action: str


def _hash(payload: Mapping[str, Any]) -> str:
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _observation_date(period: str) -> str | None:
    if len(period) == 7:
        return f"{period}-01"
    if len(period) == 10:
        return period
    if len(period) == 4:
        return f"{period}-01-01"
    return None


def parse_ecb_history_rows(
    series_id: str, rows: Iterable[Mapping[str, Any]]
) -> tuple[list[EcbVintageObservation], int]:
    parsed: dict[tuple[str, str], EcbVintageObservation] = {}
    skipped_without_availability = 0
    for row in rows:
        observation_date = _observation_date(str(row.get("TIME_PERIOD") or ""))
        available_at = str(row.get("VALID_FROM") or "").strip()
        raw_value = row.get("OBS_VALUE")
        if not observation_date or raw_value in {None, "", "."}:
            continue
        if not available_at:
            skipped_without_availability += 1
            continue
        try:
            value = float(raw_value)
        except (TypeError, ValueError):
            continue
        if not math.isfinite(value):
            continue
        item = EcbVintageObservation(
            series_id=series_id,
            observation_date=observation_date,
            available_at=available_at,
            value=value,
            action=str(row.get("ACTION") or "Replace"),
        )
        parsed[(observation_date, available_at)] = item
    return [parsed[key] for key in sorted(parsed)], skipped_without_availability


class EcbHistoryClient:
    def __init__(
        self, *, session: requests.Session | None = None, timeout: float = 60.0,
        max_attempts: int = 4,
    ) -> None:
        if max_attempts < 1:
            raise ValueError("max_attempts must be at least 1")
        self.session = session or requests.Session()
        self.timeout = timeout
        self.max_attempts = max_attempts

    def history(self, flow: str, key: str) -> tuple[list[EcbVintageObservation], int]:
        response = None
        for attempt in range(self.max_attempts):
            try:
                response = self.session.get(
                    f"{ECB_BASE_URL}/{flow}/{key}",
                    params={"format": "csvdata", "includeHistory": "true"},
                    timeout=self.timeout,
                )
                break
            except requests.RequestException as exc:
                if attempt + 1 >= self.max_attempts:
                    raise RuntimeError(
                        f"ECB request failed after {self.max_attempts} attempts"
                    ) from exc
                time.sleep(2 ** attempt)
        if response is None or response.status_code != 200:
            status = None if response is None else response.status_code
            raise RuntimeError(f"ECB request failed with HTTP {status}")
        rows = csv.DictReader(io.StringIO(response.text))
        return parse_ecb_history_rows(f"{flow}.{key}", rows)


def _upsert_rows(conn, rows: list[dict[str, Any]]) -> None:
    prefix = """
        INSERT INTO fund_macro_source_vintages (
          research_profile_id, source_registry_hash, source_id, series_id,
          observation_date, available_at, retrieved_at, release_id, revision_id,
          value, source_payload_hash
        ) VALUES
    """
    suffix = """
        ON CONFLICT (research_profile_id, source_id, series_id, observation_date, revision_id)
        DO UPDATE SET
          source_registry_hash=excluded.source_registry_hash,
          available_at=excluded.available_at,
          retrieved_at=excluded.retrieved_at,
          release_id=excluded.release_id,
          value=excluded.value,
          source_payload_hash=excluded.source_payload_hash
    """
    columns = (
        "research_profile_id", "source_registry_hash", "series_id",
        "observation_date", "available_at", "retrieved_at", "release_id",
        "revision_id", "value", "source_payload_hash",
    )
    for start in range(0, len(rows), 500):
        batch = rows[start:start + 500]
        params: dict[str, Any] = {}
        groups: list[str] = []
        for index, row in enumerate(batch):
            placeholders = []
            for column in columns:
                name = f"{column}_{index}"
                params[name] = row[column]
                placeholders.append(f":{name}")
            groups.append(
                "(" + ",".join(placeholders[:2]) + ",'ecb_data_portal'," +
                ",".join(placeholders[2:]) + ")"
            )
        conn.execute(text(prefix + ",".join(groups) + suffix), params)


def ingest_ecb_histories(
    conn, *, client: EcbHistoryClient, research_profile_id: str,
    source_registry_hash: str, series_specs: Iterable[Mapping[str, str]],
    retrieved_at: datetime | None = None,
) -> dict[str, Any]:
    retrieved = (retrieved_at or datetime.now(timezone.utc)).isoformat()
    result: dict[str, Any] = {"series": {}, "vintage_rows": 0, "series_count": 0}
    for spec in series_specs:
        flow, key = str(spec["flow"]), str(spec["key"])
        series_id = f"{flow}.{key}"
        observations, skipped = client.history(flow, key)
        rows = []
        for item in observations:
            revision_id = f"{series_id}:{item.observation_date}:{item.available_at}"
            payload = {
                "provider": "ECB Data Portal", "series_id": series_id,
                "observation_date": item.observation_date,
                "available_at": item.available_at, "value": item.value,
                "action": item.action,
            }
            rows.append({
                "research_profile_id": research_profile_id,
                "source_registry_hash": source_registry_hash,
                "series_id": series_id,
                "observation_date": item.observation_date,
                "available_at": item.available_at,
                "retrieved_at": retrieved,
                "release_id": f"ecb_dataflow:{flow}",
                "revision_id": revision_id,
                "value": item.value,
                "source_payload_hash": _hash(payload),
            })
        _upsert_rows(conn, rows)
        result["series"][series_id] = {
            "role": spec.get("role"), "vintage_rows": len(rows),
            "skipped_without_availability": skipped,
            "first_available_at": min(
                (row["available_at"] for row in rows), default=None
            ),
            "last_available_at": max(
                (row["available_at"] for row in rows), default=None
            ),
        }
        result["vintage_rows"] += len(rows)
        result["series_count"] += 1
    result["research_profile_id"] = research_profile_id
    result["source_id"] = "ecb_data_portal"
    result["content_hash"] = _hash(result)
    return result


def summarize_ecb_histories(conn, *, research_profile_id: str) -> dict[str, Any]:
    rows = conn.execute(text("""
        SELECT series_id, observation_date, available_at, release_id
        FROM fund_macro_source_vintages
        WHERE research_profile_id=:profile AND source_id='ecb_data_portal'
        ORDER BY series_id, observation_date, available_at
    """), {"profile": research_profile_id}).mappings().all()
    grouped: dict[str, list[Mapping[str, Any]]] = {}
    for row in rows:
        grouped.setdefault(str(row["series_id"]), []).append(row)
    series = {}
    for series_id, values in grouped.items():
        observations = {str(row["observation_date"]) for row in values}
        series[series_id] = {
            "vintage_rows": len(values), "observation_count": len(observations),
            "revision_rows": len(values) - len(observations),
            "first_available_at": min(str(row["available_at"]) for row in values),
            "last_available_at": max(str(row["available_at"]) for row in values),
        }
    result = {
        "research_profile_id": research_profile_id,
        "source_id": "ecb_data_portal", "series_count": len(series),
        "vintage_rows": len(rows), "series": series,
    }
    result["content_hash"] = _hash(result)
    return result

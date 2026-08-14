"""FRED/ALFRED point-in-time vintage retrieval and canonical persistence."""

from __future__ import annotations

import hashlib
import json
import math
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Iterable, Mapping, Sequence

import requests
from sqlalchemy import text

from .macro_vintage_manifest import immutable_vintage_content


FRED_BASE_URL = "https://api.stlouisfed.org/fred"


@dataclass(frozen=True)
class FredVintageObservation:
    series_id: str
    observation_date: str
    available_at: str
    value: float


def _content_hash(payload: Mapping[str, Any]) -> str:
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def parse_revision_observations(
    series_id: str, observations: Sequence[Mapping[str, Any]]
) -> list[FredVintageObservation]:
    """Parse ALFRED output_type=3 rows into a normalized revision stream."""
    prefix = f"{series_id}_"
    parsed: dict[tuple[str, str], FredVintageObservation] = {}
    for observation in observations:
        observation_date = str(observation.get("date") or "")
        if len(observation_date) != 10:
            continue
        for key, raw_value in observation.items():
            if not str(key).startswith(prefix) or raw_value in {None, "", "."}:
                continue
            compact_date = str(key)[len(prefix):]
            if len(compact_date) != 8 or not compact_date.isdigit():
                continue
            available_at = (
                f"{compact_date[:4]}-{compact_date[4:6]}-{compact_date[6:]}T00:00:00+00:00"
            )
            try:
                value = float(raw_value)
            except (TypeError, ValueError):
                continue
            if not math.isfinite(value):
                continue
            item = FredVintageObservation(series_id, observation_date, available_at, value)
            parsed[(observation_date, available_at)] = item
    return [parsed[key] for key in sorted(parsed)]


def parse_initial_release_observations(
    series_id: str, observations: Sequence[Mapping[str, Any]]
) -> list[FredVintageObservation]:
    parsed: list[FredVintageObservation] = []
    for observation in observations:
        observation_date = str(observation.get("date") or "")
        available_date = str(observation.get("realtime_start") or "")
        raw_value = observation.get("value")
        if len(observation_date) != 10 or len(available_date) != 10:
            continue
        if raw_value in {None, "", "."}:
            continue
        try:
            value = float(raw_value)
        except (TypeError, ValueError):
            continue
        if not math.isfinite(value):
            continue
        parsed.append(FredVintageObservation(
            series_id,
            observation_date,
            f"{available_date}T00:00:00+00:00",
            value,
        ))
    return sorted(parsed, key=lambda item: (item.observation_date, item.available_at))


class FredVintageClient:
    def __init__(
        self,
        api_key: str,
        *,
        session: requests.Session | None = None,
        timeout: float = 60.0,
        vintage_chunk_size: int = 50,
        max_attempts: int = 4,
    ) -> None:
        if not api_key:
            raise ValueError("FRED_API_KEY is required")
        if vintage_chunk_size < 1 or vintage_chunk_size > 1000:
            raise ValueError("vintage_chunk_size must be between 1 and 1000")
        if max_attempts < 1:
            raise ValueError("max_attempts must be positive")
        self.api_key = api_key
        self.session = session or requests.Session()
        self.timeout = timeout
        self.vintage_chunk_size = vintage_chunk_size
        self.max_attempts = max_attempts

    def _get(self, path: str, params: Mapping[str, Any]) -> dict[str, Any]:
        response = None
        for attempt in range(self.max_attempts):
            try:
                response = self.session.get(
                    f"{FRED_BASE_URL}/{path}",
                    params={**params, "api_key": self.api_key, "file_type": "json"},
                    timeout=self.timeout,
                )
                break
            except requests.RequestException as exc:
                if attempt + 1 >= self.max_attempts:
                    raise RuntimeError(
                        f"FRED request failed after {self.max_attempts} attempts"
                    ) from exc
                time.sleep(2 ** attempt)
        if response is None:
            raise RuntimeError("FRED request did not return a response")
        if response.status_code != 200:
            raise RuntimeError(f"FRED request failed with HTTP {response.status_code}")
        try:
            payload = response.json()
        except ValueError as exc:
            raise RuntimeError("FRED returned invalid JSON") from exc
        if payload.get("error_code"):
            raise RuntimeError(f"FRED error {payload['error_code']}: {payload.get('error_message', '')}")
        return payload

    def release_id(self, series_id: str) -> str:
        payload = self._get("series/release", {"series_id": series_id})
        releases = payload.get("releases") or []
        if not releases or releases[0].get("id") is None:
            return f"fred_series:{series_id}"
        return f"fred_release:{releases[0]['id']}"

    def vintage_dates(self, series_id: str) -> list[str]:
        dates: list[str] = []
        offset = 0
        while True:
            payload = self._get(
                "series/vintagedates",
                {"series_id": series_id, "limit": 10_000, "offset": offset},
            )
            page = [str(value) for value in payload.get("vintage_dates") or []]
            dates.extend(page)
            count = int(payload.get("count") or len(dates))
            offset += len(page)
            if not page or offset >= count:
                break
        return sorted(set(dates))

    def initial_releases(self, series_id: str) -> list[FredVintageObservation]:
        dates = self.vintage_dates(series_id)
        output: dict[tuple[str, str], FredVintageObservation] = {}
        for start in range(0, len(dates), 500):
            chunk = dates[start:start + 500]
            payload = self._get(
                "series/observations",
                {
                    "series_id": series_id,
                    "output_type": 4,
                    "vintage_dates": ",".join(chunk),
                    "limit": 100_000,
                },
            )
            for item in parse_initial_release_observations(
                series_id, payload.get("observations") or []
            ):
                output[(item.observation_date, item.available_at)] = item
        return [output[key] for key in sorted(output)]

    def revisions(self, series_id: str) -> list[FredVintageObservation]:
        dates = self.vintage_dates(series_id)
        output: dict[tuple[str, str], FredVintageObservation] = {}
        for start in range(0, len(dates), self.vintage_chunk_size):
            chunk = dates[start:start + self.vintage_chunk_size]
            payload = self._get(
                "series/observations",
                {
                    "series_id": series_id,
                    "output_type": 3,
                    "vintage_dates": ",".join(chunk),
                    "limit": 100_000,
                },
            )
            for item in parse_revision_observations(series_id, payload.get("observations") or []):
                output[(item.observation_date, item.available_at)] = item
        return [output[key] for key in sorted(output)]


def ingest_fred_vintages(
    conn,
    *,
    client: FredVintageClient,
    research_profile_id: str,
    source_registry_hash: str,
    series_ids: Iterable[str],
    retrieved_at: datetime | None = None,
    include_revisions: bool = False,
) -> dict[str, Any]:
    """Append and verify FRED rows atomically, rejecting conflicting duplicates."""
    retrieved = (retrieved_at or datetime.now(timezone.utc)).isoformat()
    insert_prefix = """
        INSERT INTO fund_macro_source_vintages (
          research_profile_id, source_registry_hash, source_id, series_id,
          observation_date, available_at, retrieved_at, release_id, revision_id,
          value, source_payload_hash
        ) VALUES
    """
    conflict_suffix = """
        ON CONFLICT (research_profile_id, source_id, series_id, observation_date, revision_id)
        DO NOTHING
        RETURNING observation_date, revision_id
    """
    columns = (
        "research_profile_id", "source_registry_hash", "series_id",
        "observation_date", "available_at", "retrieved_at", "release_id",
        "revision_id", "value", "source_payload_hash",
    )
    prepared_series: list[dict[str, Any]] = []
    for series_id in sorted(set(series_ids)):
        release_id = client.release_id(series_id)
        revisions = (
            client.revisions(series_id)
            if include_revisions
            else client.initial_releases(series_id)
        )
        rows = []
        for item in revisions:
            revision_id = f"{item.series_id}:{item.observation_date}:{item.available_at[:10]}"
            hash_payload = {
                "provider": "FRED/ALFRED",
                "release_id": release_id,
                "series_id": item.series_id,
                "observation_date": item.observation_date,
                "available_at": item.available_at,
                "value": item.value,
            }
            rows.append({
                "research_profile_id": research_profile_id,
                "source_registry_hash": source_registry_hash,
                "series_id": item.series_id,
                "observation_date": item.observation_date,
                "available_at": item.available_at,
                "retrieved_at": retrieved,
                "release_id": release_id,
                "revision_id": revision_id,
                "value": item.value,
                "source_payload_hash": _content_hash(hash_payload),
            })
        prepared_series.append({
            "series_id": series_id,
            "release_id": release_id,
            "rows": rows,
        })

    series_results: dict[str, Any] = {}
    total_attempted = 0
    total_inserted = 0
    with conn.begin_nested():
        for prepared in prepared_series:
            series_id = prepared["series_id"]
            rows = prepared["rows"]
            inserted_rows = 0
            for batch_start in range(0, len(rows), 500):
                batch = rows[batch_start:batch_start + 500]
                params: dict[str, Any] = {}
                value_groups: list[str] = []
                for index, row in enumerate(batch):
                    placeholders = []
                    for column in columns:
                        parameter = f"{column}_{index}"
                        params[parameter] = row[column]
                        placeholders.append(f":{parameter}")
                    value_groups.append(
                        "(" + ",".join(placeholders[:2]) + ",'fred_alfred'," +
                        ",".join(placeholders[2:]) + ")"
                    )
                inserted_rows += len(conn.execute(
                    text(insert_prefix + ",".join(value_groups) + conflict_suffix), params
                ).all())

            stored_rows = conn.execute(text("""
                SELECT research_profile_id, source_registry_hash, source_id, series_id,
                       observation_date, available_at, retrieved_at, release_id,
                       revision_id, value, source_payload_hash
                FROM fund_macro_source_vintages
                WHERE research_profile_id=:profile AND source_id='fred_alfred'
                  AND series_id=:series
            """), {
                "profile": research_profile_id,
                "series": series_id,
            }).mappings().all()
            stored_by_key = {
                (str(row["observation_date"]), str(row["revision_id"])): row
                for row in stored_rows
            }
            for row in rows:
                key = (row["observation_date"], row["revision_id"])
                stored = stored_by_key.get(key)
                expected = immutable_vintage_content({**row, "source_id": "fred_alfred"})
                if stored is None or immutable_vintage_content(stored) != expected:
                    raise ValueError(
                        "conflicting duplicate macro vintage content: "
                        f"fred_alfred/{series_id}/{row['observation_date']}/{row['revision_id']}"
                    )

            attempted_rows = len(rows)
            total_attempted += attempted_rows
            total_inserted += inserted_rows
            series_results[series_id] = {
                "release_id": prepared["release_id"],
                "attempted_rows": attempted_rows,
                "inserted_rows": inserted_rows,
                "vintage_rows": inserted_rows,
                "observation_mode": (
                    "all_revisions" if include_revisions else "initial_release_only"
                ),
                "first_available_at": rows[0]["available_at"] if rows else None,
                "last_available_at": rows[-1]["available_at"] if rows else None,
            }
    return {
        "research_profile_id": research_profile_id,
        "source_id": "fred_alfred",
        "series_count": len(series_results),
        "attempted_rows": total_attempted,
        "inserted_rows": total_inserted,
        "vintage_rows": total_inserted,
        "observation_mode": "all_revisions" if include_revisions else "initial_release_only",
        "series": series_results,
    }


def summarize_fred_vintages(conn, *, research_profile_id: str) -> dict[str, Any]:
    rows = conn.execute(text("""
        SELECT series_id, observation_date, available_at, release_id
        FROM fund_macro_source_vintages
        WHERE research_profile_id=:research_profile_id AND source_id='fred_alfred'
        ORDER BY series_id, observation_date, available_at
    """), {"research_profile_id": research_profile_id}).mappings().all()
    grouped: dict[str, list[Mapping[str, Any]]] = {}
    for row in rows:
        grouped.setdefault(str(row["series_id"]), []).append(row)
    series = {}
    for series_id, values in grouped.items():
        observation_count = len({str(row["observation_date"]) for row in values})
        available_dates = [str(row["available_at"]) for row in values]
        release_ids = sorted({str(row["release_id"]) for row in values})
        series[series_id] = {
            "vintage_rows": len(values),
            "observation_count": observation_count,
            "revision_rows": len(values) - observation_count,
            "first_available_at": min(available_dates),
            "last_available_at": max(available_dates),
            "release_ids": release_ids,
        }
    summary = {
        "research_profile_id": research_profile_id,
        "source_id": "fred_alfred",
        "series_count": len(series),
        "vintage_rows": len(rows),
        "series": series,
    }
    summary["content_hash"] = _content_hash(summary)
    return summary

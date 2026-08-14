"""Sealed ALFRED research acquisition with no feature or calibration authority."""

from __future__ import annotations

import hashlib
import json
import math
import re
import time
from dataclasses import dataclass
from datetime import date, datetime, time as datetime_time, timedelta, timezone
from typing import Any, Callable, Mapping, Sequence
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

import requests

from app.fund_policy.raw_source_archive import (
    build_raw_source_manifest,
    build_raw_source_package,
    canonical_archive_entry,
    canonical_bytes,
)


FRED_BASE_URL = "https://api.stlouisfed.org/fred"
RESEARCH_PROFILE_ID = "pilot_project_owner_personal_fund"
APPROVED_SERIES = (
    "BAA10Y",
    "BAMLH0A0HYM2",
    "CPIAUCSL",
    "DEXUSEU",
    "DGS10",
    "FEDFUNDS",
    "INDPRO",
    "T10Y2Y",
    "T10YIE",
    "VIXCLS",
)
EXCLUDED_SERIES = ("STLFSI4",)
REALTIME_START = "1776-07-04"
REALTIME_END = "2026-08-08"
OBSERVATION_START = "1776-07-04"
OBSERVATION_END = "2026-08-08"
ACQUISITION_CUTOFF_DATE = "2026-08-08"
VINTAGE_CHUNK_SIZE = 50
VINTAGE_CHUNK_OVERLAP = 1
OBSERVATION_PAGE_LIMIT = 100_000
VINTAGE_PAGE_LIMIT = 10_000
DUPLICATE_RETRIEVAL_DELAY_SECONDS = 60
MINIMUM_REQUEST_INTERVAL_SECONDS = 0.6
CHICAGO = ZoneInfo("America/Chicago")
CALENDAR_SOURCE = "Federal_Reserve_Board_K8_observed_holiday_rules"
CALENDAR_VERSION = "alfred_research_federal_reserve_board_calendar:v2:1971-2035"


class AlfredAcquisitionError(ValueError):
    pass


@dataclass(frozen=True)
class CapturedPayload:
    logical_name: str
    canonical_url: str
    retrieved_at: str
    content_type: str
    response_bytes: bytes
    payload: Mapping[str, Any]
    response_metadata: Mapping[str, Any]


def _sha256(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _observed(value: date) -> date:
    if value.weekday() == 5:
        return value - timedelta(days=1)
    if value.weekday() == 6:
        return value + timedelta(days=1)
    return value


def _nth_weekday(year: int, month: int, weekday: int, occurrence: int) -> date:
    first = date(year, month, 1)
    return first + timedelta(days=(weekday - first.weekday()) % 7 + 7 * (occurrence - 1))


def _last_weekday(year: int, month: int, weekday: int) -> date:
    following = date(year + (month == 12), month % 12 + 1, 1)
    last = following - timedelta(days=1)
    return last - timedelta(days=(last.weekday() - weekday) % 7)


def federal_reserve_holidays(year: int) -> frozenset[date]:
    """Frozen K.8-style observed holiday calendar for the approved research window."""
    if year < 1971 or year > 2035:
        raise AlfredAcquisitionError("Federal Reserve calendar supports 1971 through 2035")
    holidays = {
        _observed(date(year, 1, 1)),
        _nth_weekday(year, 2, 0, 3),
        _last_weekday(year, 5, 0),
        _observed(date(year, 7, 4)),
        _nth_weekday(year, 9, 0, 1),
        _nth_weekday(year, 10, 0, 2),
        _nth_weekday(year, 11, 3, 4),
        _observed(date(year, 12, 25)),
    }
    if year >= 1986:
        holidays.add(_nth_weekday(year, 1, 0, 3))
    if 1971 <= year <= 1977:
        holidays.add(_nth_weekday(year, 10, 0, 4))
    else:
        holidays.add(_observed(date(year, 11, 11)))
    if year == 2021:
        holidays.add(date(2021, 6, 18))
    elif year >= 2022:
        holidays.add(_observed(date(year, 6, 19)))
    return frozenset(holidays)


def is_federal_reserve_business_day(value: date) -> bool:
    surrounding = set()
    for year in (value.year - 1, value.year, value.year + 1):
        if 1971 <= year <= 2035:
            surrounding.update(federal_reserve_holidays(year))
    return value.weekday() < 5 and value not in surrounding


def alfred_eligibility_timestamp(vintage_date: str) -> str:
    parsed = date.fromisoformat(vintage_date)
    if parsed.year < 1971:
        raise AlfredAcquisitionError("vintage date precedes the frozen 1971 calendar start")
    candidate = parsed + timedelta(days=1)
    business_days = 0
    while business_days < 2:
        if is_federal_reserve_business_day(candidate):
            business_days += 1
            if business_days == 2:
                break
        candidate += timedelta(days=1)
    eligible = datetime.combine(candidate, datetime_time.min, tzinfo=CHICAGO)
    return eligible.isoformat()


def calendar_sha256() -> str:
    payload = {
        "source": CALENDAR_SOURCE,
        "version": CALENDAR_VERSION,
        "timezone": "America/Chicago",
        "dates": {
            str(year): [item.isoformat() for item in sorted(federal_reserve_holidays(year))]
            for year in range(1971, 2036)
        },
    }
    return _sha256(canonical_bytes(payload))


def monthly_research_decision_dates(first: str, last: str) -> list[str]:
    start = date.fromisoformat(first)
    end = date.fromisoformat(last)
    cursor = date(start.year, start.month, 1)
    output: list[str] = []
    while cursor <= end:
        next_month = date(cursor.year + (cursor.month == 12), cursor.month % 12 + 1, 1)
        month_end = next_month - timedelta(days=1)
        decision = min(month_end, end)
        if decision >= start:
            output.append(decision.isoformat())
        cursor = next_month
    return output


def endpoint_matrix() -> list[dict[str, Any]]:
    common = {
        "file_type": "json",
        "realtime_start": REALTIME_START,
        "realtime_end": REALTIME_END,
    }
    observations = {
        **common,
        "observation_start": OBSERVATION_START,
        "observation_end": OBSERVATION_END,
        "units": "lin",
        "frequency_parameter": None,
        "aggregation_method_parameter": None,
        "limit": OBSERVATION_PAGE_LIMIT,
        "sort_order": "asc",
    }
    return [
        {"name": "series_metadata", "route": "series", "parameters": common},
        {"name": "series_release", "route": "series/release", "parameters": common},
        {"name": "vintage_dates", "route": "series/vintagedates", "parameters": {**common, "limit": VINTAGE_PAGE_LIMIT, "sort_order": "asc"}},
        *[
            {"name": f"observations_output_type_{output_type}", "route": "series/observations", "parameters": {**observations, "output_type": output_type}}
            for output_type in (1, 2, 3, 4)
        ],
    ]


class AlfredCaptureClient:
    def __init__(
        self,
        api_key: str,
        *,
        session: requests.Session | None = None,
        timeout: float = 120.0,
        max_attempts: int = 4,
        minimum_request_interval_seconds: float = MINIMUM_REQUEST_INTERVAL_SECONDS,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        if not api_key:
            raise AlfredAcquisitionError("FRED_API_KEY is required")
        self.api_key = api_key
        self.session = session or requests.Session()
        self.timeout = timeout
        self.max_attempts = max_attempts
        self.minimum_request_interval_seconds = minimum_request_interval_seconds
        self._last_request_monotonic: float | None = None
        self.now = now or (lambda: datetime.now(timezone.utc))
        self.captures: list[CapturedPayload] = []

    def _capture_http_error(
        self,
        response: requests.Response,
        *,
        logical_name: str,
        canonical_url: str,
    ) -> None:
        raw_error = bytes(response.content)
        retrieved = self.now().astimezone(timezone.utc).isoformat()
        error_headers = {
            key.lower(): value
            for key, value in response.headers.items()
            if key.lower()
            in {"content-type", "content-encoding", "content-length", "date", "etag", "last-modified", "retry-after"}
        }
        self.captures.append(
            CapturedPayload(
                logical_name=logical_name,
                canonical_url=canonical_url,
                retrieved_at=retrieved,
                content_type=error_headers.get("content-type", "application/octet-stream"),
                response_bytes=raw_error,
                payload={},
                response_metadata={
                    "status_code": response.status_code,
                    "headers": error_headers,
                    "content_sha256": _sha256(raw_error),
                    "provider_error": True,
                },
            )
        )

    def _request(self, route: str, params: Mapping[str, Any], logical_name: str) -> Mapping[str, Any]:
        public_params = {key: value for key, value in params.items() if value is not None}
        public_params["file_type"] = "json"
        canonical_url = f"{FRED_BASE_URL}/{route}?{urlencode(sorted(public_params.items()))}"
        response = None
        for attempt in range(self.max_attempts):
            try:
                now_monotonic = time.monotonic()
                if self._last_request_monotonic is not None:
                    remaining = self.minimum_request_interval_seconds - (
                        now_monotonic - self._last_request_monotonic
                    )
                    if remaining > 0:
                        time.sleep(remaining)
                response = self.session.get(
                    f"{FRED_BASE_URL}/{route}",
                    params={**public_params, "api_key": self.api_key},
                    headers={"Accept-Encoding": "identity"},
                    timeout=self.timeout,
                )
                self._last_request_monotonic = time.monotonic()
                if response.status_code in {429, 500, 502, 503, 504} and attempt + 1 < self.max_attempts:
                    self._capture_http_error(
                        response,
                        logical_name=f"{logical_name}.attempt-{attempt + 1}.http-{response.status_code}.error",
                        canonical_url=canonical_url,
                    )
                    retry_after = response.headers.get("Retry-After")
                    try:
                        delay = float(retry_after) if retry_after is not None else float(2**attempt)
                    except ValueError:
                        delay = float(2**attempt)
                    time.sleep(min(max(delay, 0.0), 120.0) + 0.1 * (attempt + 1))
                    response = None
                    continue
                break
            except requests.RequestException as exc:
                if attempt + 1 == self.max_attempts:
                    raise AlfredAcquisitionError("ALFRED request failed after retries") from exc
                time.sleep(2**attempt)
        if response is None or response.status_code != 200:
            status = None if response is None else response.status_code
            provider_error = ""
            if response is not None:
                self._capture_http_error(
                    response,
                    logical_name=f"{logical_name}.attempt-{self.max_attempts}.http-{response.status_code}.error",
                    canonical_url=canonical_url,
                )
                try:
                    error_payload = response.json()
                    provider_error = str(error_payload.get("error_message") or "")[:300]
                except ValueError:
                    provider_error = ""
            raise AlfredAcquisitionError(
                f"ALFRED request failed for {logical_name} with HTTP {status}: {provider_error}"
            )
        raw = bytes(response.content)
        try:
            payload = json.loads(raw)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise AlfredAcquisitionError("ALFRED response is not valid JSON") from exc
        if payload.get("error_code"):
            raise AlfredAcquisitionError(f"ALFRED provider error {payload['error_code']}")
        retrieved = self.now().astimezone(timezone.utc).isoformat()
        headers = {
            key.lower(): value
            for key, value in response.headers.items()
            if key.lower() in {"content-type", "content-encoding", "content-length", "date", "etag", "last-modified"}
        }
        if headers.get("content-encoding", "identity").lower() not in {"", "identity"}:
            raise AlfredAcquisitionError("compressed transport response cannot be archived exactly")
        self.captures.append(
            CapturedPayload(
                logical_name=logical_name,
                canonical_url=canonical_url,
                retrieved_at=retrieved,
                content_type=headers.get("content-type", "application/json"),
                response_bytes=raw,
                payload=payload,
                response_metadata={"status_code": response.status_code, "headers": headers, "content_sha256": _sha256(raw)},
            )
        )
        return payload

    def _paged(
        self,
        route: str,
        params: Mapping[str, Any],
        *,
        list_key: str,
        logical_prefix: str,
        limit: int,
    ) -> list[Any]:
        output: list[Any] = []
        offset = 0
        expected_count: int | None = None
        while True:
            payload = self._request(
                route,
                {**params, "limit": limit, "offset": offset},
                f"{logical_prefix}.offset-{offset:08d}.json",
            )
            page = payload.get(list_key) or []
            if not isinstance(page, list):
                raise AlfredAcquisitionError(f"{list_key} is not a list")
            count = int(payload.get("count", len(page)))
            if expected_count is None:
                expected_count = count
            elif count != expected_count:
                raise AlfredAcquisitionError("provider count changed during pagination")
            output.extend(page)
            offset += len(page)
            if offset >= count:
                break
            if not page:
                raise AlfredAcquisitionError("provider pagination ended before declared count")
        if expected_count is not None and len(output) != expected_count:
            raise AlfredAcquisitionError("retrieved row count differs from provider count")
        return output

    def _sparse_observation_page(
        self,
        params: Mapping[str, Any],
        *,
        logical_prefix: str,
    ) -> list[Mapping[str, Any]]:
        payload = self._request(
            "series/observations",
            {**params, "limit": OBSERVATION_PAGE_LIMIT, "offset": 0},
            f"{logical_prefix}.offset-00000000.json",
        )
        rows = payload.get("observations") or []
        if not isinstance(rows, list):
            raise AlfredAcquisitionError("observations is not a list")
        declared_count = int(payload.get("count", len(rows)))
        if declared_count > OBSERVATION_PAGE_LIMIT:
            raise AlfredAcquisitionError("sparse output declares more observations than request limit")
        if len(rows) != declared_count:
            raise AlfredAcquisitionError("sparse output row count differs from provider count")
        return rows

    def acquire_series(self, series_id: str, pass_name: str) -> dict[str, Any]:
        if series_id not in APPROVED_SERIES:
            raise AlfredAcquisitionError(f"series is outside owner-approved scope: {series_id}")
        base = {
            "series_id": series_id,
            "realtime_start": REALTIME_START,
            "realtime_end": REALTIME_END,
        }
        metadata = self._request("series", base, f"{pass_name}.{series_id}.series.json")
        release = self._request("series/release", base, f"{pass_name}.{series_id}.release.json")
        series_metadata = (metadata.get("seriess") or [{}])[0]
        series_observation_start = str(series_metadata.get("observation_start") or OBSERVATION_START)
        series_observation_end = str(series_metadata.get("observation_end") or OBSERVATION_END)
        vintage_dates = self._paged(
            "series/vintagedates",
            {**base, "sort_order": "asc"},
            list_key="vintage_dates",
            logical_prefix=f"{pass_name}.{series_id}.vintage-dates",
            limit=VINTAGE_PAGE_LIMIT,
        )
        supplied_dates = [str(item) for item in vintage_dates]
        if len(supplied_dates) != len(set(supplied_dates)) or supplied_dates != sorted(supplied_dates):
            raise AlfredAcquisitionError("vintage dates are duplicated or out of order")
        dates = [item for item in supplied_dates if item <= ACQUISITION_CUTOFF_DATE]
        if not dates:
            raise AlfredAcquisitionError("series has no vintage dates inside the frozen cutoff")
        decision_dates = monthly_research_decision_dates(dates[0], dates[-1]) if dates else []

        observation_common = {
            "series_id": series_id,
            "observation_start": series_observation_start,
            "units": "lin",
            "sort_order": "asc",
        }
        outputs: dict[int, list[Mapping[str, Any]]] = {}
        output1_rows: list[Mapping[str, Any]] = []
        previous_output1_overlap: list[Mapping[str, Any]] | None = None
        output1_chunk_size = 1_900
        for chunk_index, start in enumerate(range(0, len(dates), output1_chunk_size)):
            chunk_start = max(0, start - (VINTAGE_CHUNK_OVERLAP if chunk_index else 0))
            chunk = dates[chunk_start : start + output1_chunk_size]
            page_rows = self._paged(
                "series/observations",
                {
                    **observation_common,
                    "observation_end": min(series_observation_end, chunk[-1]),
                    "output_type": 1,
                    "realtime_start": chunk[0],
                    "realtime_end": chunk[-1],
                },
                list_key="observations",
                logical_prefix=f"{pass_name}.{series_id}.output-1.chunk-{chunk_index:04d}",
                limit=OBSERVATION_PAGE_LIMIT,
            )
            overlap_projection = _project_vintage_rows(series_id, page_rows, 1, chunk[0])
            if chunk_index and overlap_projection != previous_output1_overlap:
                raise AlfredAcquisitionError("output-1 real-time range overlap reconciliation failed")
            previous_output1_overlap = _project_vintage_rows(series_id, page_rows, 1, chunk[-1])
            output1_rows.extend(page_rows)
        outputs[1] = _merge_observation_rows(output1_rows, 1)

        for output_type in (2, 3, 4):
            if output_type == 2:
                schedule = decision_dates
            else:
                schedule = dates
            rows: list[Mapping[str, Any]] = []
            previous_overlap: list[Mapping[str, Any]] | None = None
            chunk_size = {2: 250, 3: VINTAGE_CHUNK_SIZE, 4: 500}[output_type]
            for chunk_index, start in enumerate(range(0, len(schedule), chunk_size)):
                chunk_start = max(0, start - (VINTAGE_CHUNK_OVERLAP if chunk_index else 0))
                chunk = schedule[chunk_start : start + chunk_size]
                chunk_params = {
                    **observation_common,
                    "observation_end": min(series_observation_end, chunk[-1]),
                    "output_type": output_type,
                    "vintage_dates": ",".join(chunk),
                }
                if output_type in (3, 4):
                    page_rows = self._sparse_observation_page(
                        chunk_params,
                        logical_prefix=f"{pass_name}.{series_id}.output-{output_type}.chunk-{chunk_index:04d}",
                    )
                else:
                    page_rows = self._paged(
                        "series/observations",
                        chunk_params,
                        list_key="observations",
                        logical_prefix=f"{pass_name}.{series_id}.output-{output_type}.chunk-{chunk_index:04d}",
                        limit=OBSERVATION_PAGE_LIMIT,
                    )
                overlap_date = chunk[0] if chunk_index else None
                overlap_projection = _project_vintage_rows(series_id, page_rows, output_type, overlap_date)
                if chunk_index and overlap_projection != previous_overlap:
                    raise AlfredAcquisitionError("vintage chunk overlap reconciliation failed")
                previous_overlap = _project_vintage_rows(
                    series_id, page_rows, output_type, chunk[-1]
                )
                rows.extend(page_rows)
            outputs[output_type] = _merge_observation_rows(rows, output_type)

        reconciliation = reconcile_outputs(series_id, dates, outputs, decision_dates=decision_dates)
        if not reconciliation["passed"]:
            raise AlfredAcquisitionError(f"cross-output reconciliation failed: {reconciliation['failures'][:3]}")
        if any(len(outputs[key]) == 0 for key in (1, 2, 3, 4)):
            raise AlfredAcquisitionError("one or more required outputs have zero rows")
        if (
            reconciliation["output1_state_checks"] <= 0
            or reconciliation["output2_state_checks"] <= 0
            or reconciliation["output4_initial_checks"] <= 0
        ):
            raise AlfredAcquisitionError("reconciliation check counts must be positive")
        semantic = {
            "series_id": series_id,
            "metadata": metadata,
            "release": release,
            "vintage_dates": dates,
            "research_decision_dates": decision_dates,
            "outputs": {str(key): outputs[key] for key in sorted(outputs)},
        }
        return {
            "series_id": series_id,
            "status": "complete_pending_independent_dataset_review",
            "semantic_sha256": _sha256(canonical_bytes(semantic)),
            "vintage_date_count": len(dates),
            "research_decision_date_count": len(decision_dates),
            "output_row_counts": {str(key): len(outputs[key]) for key in sorted(outputs)},
            "first_vintage_date": dates[0] if dates else None,
            "last_vintage_date": dates[-1] if dates else None,
            "first_eligibility_timestamp": alfred_eligibility_timestamp(dates[0]) if dates and date.fromisoformat(dates[0]).year >= 1971 else None,
            "reconciliation": reconciliation,
        }


def _merge_observation_rows(
    rows: Sequence[Mapping[str, Any]], output_type: int
) -> list[Mapping[str, Any]]:
    if output_type in (2, 3):
        merged: dict[str, dict[str, Any]] = {}
        for supplied in rows:
            row = dict(supplied)
            observed = str(row.get("date") or "")
            if len(observed) != 10:
                raise AlfredAcquisitionError("dynamic observation row has invalid date")
            target = merged.setdefault(observed, {"date": observed})
            for key, value in row.items():
                if key == "date":
                    continue
                if key in target and target[key] != value:
                    raise AlfredAcquisitionError(
                        f"conflicting dynamic observation cell:{observed}:{key}"
                    )
                target[key] = value
        return [merged[key] for key in sorted(merged)]
    unique: dict[tuple[str, str, str], dict[str, Any]] = {}
    for supplied in rows:
        row = dict(supplied)
        key = (
            str(row.get("date") or ""),
            str(row.get("realtime_start") or ""),
            str(row.get("realtime_end") or ""),
        )
        if key in unique and unique[key] != row:
            raise AlfredAcquisitionError(f"conflicting observation interval:{key}")
        unique[key] = row
    return [unique[key] for key in sorted(unique)]


def _project_vintage_rows(
    series_id: str,
    rows: Sequence[Mapping[str, Any]],
    output_type: int,
    vintage_date: str | None,
) -> list[Mapping[str, Any]] | None:
    if vintage_date is None:
        return None
    if output_type in (2, 3):
        key = f"{series_id}_{vintage_date.replace('-', '')}"
        return [
            {"date": row.get("date"), key: row.get(key)}
            for row in rows
            if key in row
        ]
    if output_type == 1:
        return [
            {"date": row.get("date"), "value": row.get("value")}
            for row in rows
            if str(row.get("realtime_start") or "") <= vintage_date
            <= str(row.get("realtime_end") or "")
        ]
    return [
        {
            "date": row.get("date"),
            "realtime_start": row.get("realtime_start"),
            "value": row.get("value"),
        }
        for row in rows
        if str(row.get("realtime_start") or "") == vintage_date
    ]


def _numeric(value: Any) -> float | None:
    if value in {None, "", "."}:
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError) as exc:
        raise AlfredAcquisitionError("malformed numeric observation value") from exc
    if not math.isfinite(parsed):
        raise AlfredAcquisitionError("non-finite numeric observation value")
    return parsed


def reconcile_outputs(
    series_id: str,
    vintage_dates: Sequence[str],
    outputs: Mapping[int, Sequence[Mapping[str, Any]]],
    *,
    decision_dates: Sequence[str] | None = None,
) -> dict[str, Any]:
    failures: list[str] = []
    if not vintage_dates or any(key not in outputs or not outputs[key] for key in (1, 2, 3, 4)):
        return {
            "passed": False,
            "failure_count": 1,
            "failures": ["empty_or_missing_required_evidence"],
            "output2_state_checks": 0,
            "output4_initial_checks": 0,
            "output4_initial_disagreement_count": 0,
            "output4_initial_disagreement_observation_dates": [],
            "output1_state_checks": 0,
        }
    revision_changes: dict[str, dict[str, float | None]] = {}
    for row in outputs[3]:
        observed = str(row.get("date") or "")
        for vintage in vintage_dates:
            key = f"{series_id}_{vintage.replace('-', '')}"
            if key in row:
                revision_changes.setdefault(observed, {})[vintage] = _numeric(row.get(key))

    changes = {observed: dict(history) for observed, history in revision_changes.items()}
    state_dates = list(decision_dates or vintage_dates)
    baseline_date = state_dates[0] if state_dates else None
    if baseline_date:
        baseline_key = f"{series_id}_{baseline_date.replace('-', '')}"
        for row in outputs[2]:
            if baseline_key in row:
                observed = str(row.get("date") or "")
                changes.setdefault(observed, {}).setdefault(
                    baseline_date, _numeric(row.get(baseline_key))
                )

    state_checks = 0
    for row in outputs[2]:
        observed = str(row.get("date") or "")
        history = changes.get(observed, {})
        for vintage in state_dates:
            key = f"{series_id}_{vintage.replace('-', '')}"
            if key not in row:
                continue
            eligible = [item for item in history if item <= vintage]
            expected = history[max(eligible)] if eligible else None
            actual = _numeric(row.get(key))
            state_checks += 1
            if actual != expected:
                failures.append(f"output2_state_mismatch:{observed}:{vintage}")

    initial: dict[str, tuple[float | None, str]] = {}
    for row in outputs[4]:
        observed = str(row.get("date") or "")
        if len(observed) != 10:
            failures.append("output4_invalid_observation_date")
            continue
        item = (_numeric(row.get("value")), str(row.get("realtime_start") or ""))
        if observed in initial:
            failures.append(f"output4_duplicate_initial_release:{observed}")
            continue
        initial[observed] = item
    initial_checks = 0
    initial_release_disagreements: list[str] = []
    first_archive_vintage = min(vintage_dates) if vintage_dates else "9999-12-31"
    for observed, history in revision_changes.items():
        non_missing = [(vintage, value) for vintage, value in sorted(history.items()) if value is not None]
        if not non_missing:
            continue
        initial_checks += 1
        expected_vintage, expected_value = non_missing[0]
        supplied_initial = initial.get(observed)
        if supplied_initial and supplied_initial[1] < first_archive_vintage:
            initial_checks -= 1
            continue
        if (
            supplied_initial is None
            or supplied_initial[0] != expected_value
            or expected_vintage < supplied_initial[1]
        ):
            initial_release_disagreements.append(observed)
            failures.append(f"output4_initial_mismatch:{observed}")

    output1_state_checks = 0
    for row in outputs[1]:
        observed = str(row.get("date") or "")
        realtime_start = str(row.get("realtime_start") or "")
        realtime_end = str(row.get("realtime_end") or "")
        if baseline_date and realtime_end < baseline_date:
            continue
        comparison_date = max(realtime_start, baseline_date or realtime_start)
        history = changes.get(observed, {})
        eligible = [item for item in history if item <= comparison_date]
        expected = history[max(eligible)] if eligible else None
        output1_state_checks += 1
        if _numeric(row.get("value")) != expected:
            failures.append(f"output1_state_mismatch:{observed}:{comparison_date}")
    return {
        "passed": not failures,
        "failure_count": len(failures),
        "failures": failures,
        "output2_state_checks": state_checks,
        "output4_initial_checks": initial_checks,
        "output4_initial_disagreement_count": len(initial_release_disagreements),
        "output4_initial_disagreement_observation_dates": initial_release_disagreements,
        "output1_state_checks": output1_state_checks,
    }


def acquire_approved_series(
    api_key: str,
    *,
    retrieval_batch_id: str,
    duplicate_delay_seconds: int = DUPLICATE_RETRIEVAL_DELAY_SECONDS,
    sleep: Callable[[float], None] = time.sleep,
    client_factory: Callable[[str], AlfredCaptureClient] = AlfredCaptureClient,
) -> tuple[dict[str, Any], list[dict[str, Any]], dict[str, Any]]:
    if duplicate_delay_seconds < 0:
        raise AlfredAcquisitionError("duplicate retrieval delay cannot be negative")
    all_captures: list[CapturedPayload] = []
    passes: list[dict[str, Any]] = []
    for pass_index in range(2):
        client = client_factory(api_key)
        series_results = []
        for series_id in APPROVED_SERIES:
            try:
                series_results.append(client.acquire_series(series_id, f"pass-{pass_index + 1}"))
            except AlfredAcquisitionError as exc:
                series_results.append(
                    {
                        "series_id": series_id,
                        "status": "blocked_provider_or_reconciliation_failure",
                        "error": re.sub(r"pass-[12]\.", "pass-N.", str(exc)),
                    }
                )
        pass_digest = _sha256(canonical_bytes(series_results))
        raw_fingerprints = [
            {
                "request_identity": re.sub(r"^pass-[12]\.", "", capture.logical_name),
                "canonical_url": capture.canonical_url,
                "response_sha256": _sha256(capture.response_bytes),
                "status_code": capture.response_metadata.get("status_code"),
            }
            for capture in client.captures
        ]
        raw_fingerprints.sort(
            key=lambda item: (
                item["request_identity"],
                item["canonical_url"],
                str(item["status_code"]),
                item["response_sha256"],
            )
        )
        raw_digest = _sha256(canonical_bytes(raw_fingerprints))
        complete = all(
            row.get("status") == "complete_pending_independent_dataset_review"
            for row in series_results
        )
        passes.append(
            {
                "pass": pass_index + 1,
                "semantic_sha256": pass_digest,
                "raw_response_fingerprint_sha256": raw_digest,
                "raw_response_count": len(raw_fingerprints),
                "all_series_complete": complete,
                "series": series_results,
            }
        )
        all_captures.extend(client.captures)
        if pass_index == 0:
            sleep(duplicate_delay_seconds)
    duplicate_match = (
        passes[0]["all_series_complete"]
        and passes[1]["all_series_complete"]
        and passes[0]["semantic_sha256"] == passes[1]["semantic_sha256"]
        and passes[0]["raw_response_fingerprint_sha256"]
        == passes[1]["raw_response_fingerprint_sha256"]
    )

    acquisition_summary = {
        "schema_version": "1.0",
        "artifact": "stage4_alfred_research_acquisition_v1_private_summary",
        "retrieval_batch_id": retrieval_batch_id,
        "research_profile_id": RESEARCH_PROFILE_ID,
        "approved_series": list(APPROVED_SERIES),
        "excluded_series": list(EXCLUDED_SERIES),
        "calendar": {
            "source": CALENDAR_SOURCE,
            "version": CALENDAR_VERSION,
            "sha256": calendar_sha256(),
            "timezone": "America/Chicago",
        },
        "endpoint_matrix": endpoint_matrix(),
        "duplicate_retrieval_delay_seconds": duplicate_delay_seconds,
        "passes": passes,
        "duplicate_semantic_match": duplicate_match,
        "duplicate_exact_raw_response_match": duplicate_match,
        "authority": {
            "research_only_economic_value_acquisition": True,
            "historical_point_in_time_use": False,
            "feature_construction": False,
            "calibration": False,
            "selection": False,
            "allocation_deployment_orders_or_trades": False,
        },
    }
    summary_bytes = canonical_bytes(acquisition_summary)
    summary_capture = CapturedPayload(
        logical_name="acquisition-summary.json",
        canonical_url="https://api.stlouisfed.org/fred/",
        retrieved_at=datetime.now(timezone.utc).isoformat(),
        content_type="application/json",
        response_bytes=summary_bytes,
        payload=acquisition_summary,
        response_metadata={"generated": True, "content_sha256": _sha256(summary_bytes)},
    )
    all_captures.append(summary_capture)

    entries: list[dict[str, Any]] = []
    for capture in all_captures:
        entries.append(
            canonical_archive_entry(
                capture.response_bytes,
                source_id="fred_alfred",
                canonical_url=capture.canonical_url,
                retrieved_at=capture.retrieved_at,
                content_type=capture.content_type,
                logical_payload_name=capture.logical_name,
                retrieval_batch_id=retrieval_batch_id,
                research_profile_id=RESEARCH_PROFILE_ID,
            )
        )
        metadata_bytes = canonical_bytes(
            {
                "logical_payload_name": capture.logical_name,
                "canonical_url": capture.canonical_url,
                "retrieved_at": capture.retrieved_at,
                "response_metadata": capture.response_metadata,
            }
        )
        entries.append(
            canonical_archive_entry(
                metadata_bytes,
                source_id="fred_alfred",
                canonical_url=capture.canonical_url,
                retrieved_at=capture.retrieved_at,
                content_type="application/json",
                logical_payload_name=f"{capture.logical_name}.metadata.json",
                retrieval_batch_id=retrieval_batch_id,
                research_profile_id=RESEARCH_PROFILE_ID,
            )
        )
    manifest = build_raw_source_manifest(entries)
    package = build_raw_source_package(manifest, entries)
    return manifest, entries, {"summary": acquisition_summary, "package": package}

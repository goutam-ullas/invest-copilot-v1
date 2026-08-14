"""Fail-closed ALFRED successor reconstruction under the accepted v4 contract."""

from __future__ import annotations

import hashlib
import json
import math
import os
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Mapping, Sequence

from app.fund_policy.raw_source_archive import canonical_bytes


DESIGN_SHA256 = "5b09c6b8999db99c0c88c7599bc95e03f07800fdacd029ea5b640c81210082b3"
DESIGN_REVIEW_SHA256 = "847b4cda7cef41647f08aac1c778412fe0654eb32f528d66009c8ab9801a4dbf"
ACCEPTANCE_SHA256 = "1df610d67f13fdb53963e78d28610ee97595d52ea2981c8e5d3b676941a598ad"
V3_MANIFEST_HASH = "634d61831a4f2fb0fbd75c84cf6c1357ab6130dab2becc730a4655f64ab1c546"
V3_BATCH_ID = "alfred-research-v3-20260808"
V3_REPLAY_SHA256 = "853325f01ceda6c5061d5f0f6787f9f3f46d7a08dac00e7a951b6f089fe3cb22"
ACQUISITION_CUTOFF = "2026-08-08"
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
FORBIDDEN_AUTHORITY = (
    "historical_point_in_time_admission",
    "feature_construction",
    "calibration",
    "timing",
    "ranking",
    "selection",
    "allocation",
    "deployment",
    "orders",
    "trades",
)
RETRY_DELAYS_SECONDS = (2, 8, 32)
MAXIMUM_ATTEMPTS = 4
CONNECT_TIMEOUT_SECONDS = 15
READ_TIMEOUT_SECONDS = 120
RESPONSE_HARD_CAP_BYTES = 134_217_728
INITIAL_DGS10_VINTAGE_UNIT = 10
STAGING_DIRECTORY_MODE = 0o700
STAGING_FILE_MODE = 0o600


class SuccessorReconstructionError(ValueError):
    pass


def sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def require_accepted_governance(root: Path) -> dict[str, Any]:
    design = root / "docs/fund/stage4-alfred-successor-reconstruction-proposal-v4-2026-08-08.json"
    review = root / "docs/fund/stage4-alfred-successor-reconstruction-proposal-v4-independent-review-2026-08-08.json"
    acceptance_path = root / "docs/fund/stage4-alfred-successor-reconstruction-v4-owner-acceptance-2026-08-08.json"
    expected = ((design, DESIGN_SHA256), (review, DESIGN_REVIEW_SHA256), (acceptance_path, ACCEPTANCE_SHA256))
    for path, digest in expected:
        if sha256_file(path) != digest:
            raise SuccessorReconstructionError(f"governance hash mismatch:{path.name}")
    acceptance = json.loads(acceptance_path.read_text())
    authorization = acceptance.get("authorization") or {}
    if authorization.get("implementation") is not True:
        raise SuccessorReconstructionError("implementation is not owner authorized")
    if authorization.get("value_blind_replay_of_sealed_v3_evidence") is not True:
        raise SuccessorReconstructionError("sealed replay is not owner authorized")
    if authorization.get("bounded_research_only_reacquisition") is not True:
        raise SuccessorReconstructionError("bounded reacquisition is not owner authorized")
    if tuple(authorization.get("series") or ()) != APPROVED_SERIES:
        raise SuccessorReconstructionError("owner-authorized series scope mismatch")
    if any(authorization.get(key) is not False for key in FORBIDDEN_AUTHORITY):
        raise SuccessorReconstructionError("forbidden downstream authority is open")
    return acceptance


@dataclass(frozen=True)
class CellState:
    kind: str
    value: float | None = None

    def canonical(self) -> tuple[str, float | None]:
        return self.kind, self.value


UNAVAILABLE = CellState("U")
MISSING = CellState("M")


def cell_state(row: Mapping[str, Any], key: str) -> CellState:
    if key not in row:
        return UNAVAILABLE
    supplied = row.get(key)
    if supplied in (None, "", ".", "#NA"):
        return MISSING
    try:
        parsed = float(supplied)
    except (TypeError, ValueError) as exc:
        raise SuccessorReconstructionError("malformed numeric provider value") from exc
    if not math.isfinite(parsed):
        raise SuccessorReconstructionError("non-finite provider value")
    return CellState("N", parsed)


def value_state(value: Any) -> CellState:
    return cell_state({"value": value}, "value")


def validate_vintage_universe(vintage_dates: Sequence[str]) -> tuple[str, ...]:
    dates = tuple(str(item) for item in vintage_dates if str(item) <= ACQUISITION_CUTOFF)
    if not dates:
        raise SuccessorReconstructionError("vintage universe must be nonempty")
    try:
        parsed = [date.fromisoformat(item) for item in dates]
    except ValueError as exc:
        raise SuccessorReconstructionError("invalid vintage date") from exc
    if dates != tuple(sorted(set(dates))) or len(parsed) != len(set(parsed)):
        raise SuccessorReconstructionError("vintage universe must be unique and ordered")
    return dates


def vintage_key(series_id: str, vintage: str) -> str:
    return f"{series_id}_{vintage.replace('-', '')}"


def _observation_rows(rows: Sequence[Mapping[str, Any]]) -> dict[str, Mapping[str, Any]]:
    output: dict[str, Mapping[str, Any]] = {}
    for row in rows:
        observed = str(row.get("date") or "")
        try:
            date.fromisoformat(observed)
        except ValueError as exc:
            raise SuccessorReconstructionError("invalid observation date") from exc
        if observed in output:
            raise SuccessorReconstructionError(f"duplicate observation date:{observed}")
        output[observed] = row
    return output


def _interval_state(row: Mapping[str, Any]) -> CellState:
    return value_state(row.get("value"))


def build_output1_states(
    rows: Sequence[Mapping[str, Any]], vintage_dates: Sequence[str]
) -> tuple[dict[str, dict[str, CellState]], set[str], dict[str, str]]:
    states: dict[str, dict[str, CellState]] = {}
    event_dates: set[str] = set()
    first_starts: dict[str, str] = {}
    intervals: dict[str, list[tuple[str, str, CellState]]] = {}
    for row in rows:
        observed = str(row.get("date") or "")
        start = str(row.get("realtime_start") or "")
        end = str(row.get("realtime_end") or "9999-12-31")
        if end in ("", ".", "#NA"):
            end = "9999-12-31"
        try:
            date.fromisoformat(observed)
            date.fromisoformat(start)
            date.fromisoformat(end)
        except ValueError as exc:
            raise SuccessorReconstructionError("invalid output-type-1 interval date") from exc
        if end < start:
            raise SuccessorReconstructionError("output-type-1 interval ends before it starts")
        intervals.setdefault(observed, []).append((start, end, _interval_state(row)))
        first_starts[observed] = min(first_starts.get(observed, start), start)
    first_vintage = vintage_dates[0]
    last_vintage = vintage_dates[-1]
    for observed, supplied in intervals.items():
        ordered = sorted(supplied)
        for index, (start, end, _state) in enumerate(ordered):
            if index and start <= ordered[index - 1][1]:
                raise SuccessorReconstructionError(f"overlapping output-type-1 intervals:{observed}")
            if first_vintage <= start <= last_vintage:
                event_dates.add(start)
        by_vintage: dict[str, CellState] = {}
        for vintage in vintage_dates:
            applicable = [state for start, end, state in ordered if start <= vintage <= end]
            if len(applicable) > 1:
                raise SuccessorReconstructionError(f"ambiguous output-type-1 state:{observed}:{vintage}")
            by_vintage[vintage] = applicable[0] if applicable else UNAVAILABLE
        states[observed] = by_vintage
    return states, event_dates, first_starts


def _all_output2_states(
    series_id: str, rows: Sequence[Mapping[str, Any]], vintage_dates: Sequence[str]
) -> dict[str, dict[str, CellState]]:
    supplied = _observation_rows(rows)
    return {
        observed: {vintage: cell_state(row, vintage_key(series_id, vintage)) for vintage in vintage_dates}
        for observed, row in supplied.items()
    }


def _all_output3_cells(
    series_id: str, rows: Sequence[Mapping[str, Any]], vintage_dates: Sequence[str]
) -> dict[str, dict[str, CellState]]:
    supplied = _observation_rows(rows)
    return {
        observed: {vintage: cell_state(row, vintage_key(series_id, vintage)) for vintage in vintage_dates}
        for observed, row in supplied.items()
    }


def classify_transition(previous: CellState, current: CellState) -> str:
    if previous == current:
        return "no_event"
    if previous.kind == "U" and current.kind == "M":
        return "first_availability_missing"
    if previous.kind == "U" and current.kind == "N":
        return "first_availability_numeric"
    if previous.kind == "M" and current.kind == "N":
        return "availability_or_reappearance"
    if previous.kind == "N" and current.kind == "N":
        return "revision"
    if previous.kind == "N" and current.kind == "M":
        return "explicit_missing_or_deletion"
    if current.kind == "U" and previous.kind in {"M", "N"}:
        return "withdrawal"
    raise SuccessorReconstructionError(f"unclassified transition:{previous.kind}:{current.kind}")


def _output4_initials(rows: Sequence[Mapping[str, Any]]) -> dict[str, tuple[str, CellState]]:
    output: dict[str, tuple[str, CellState]] = {}
    for row in rows:
        observed = str(row.get("date") or "")
        start = str(row.get("realtime_start") or "")
        try:
            date.fromisoformat(observed)
            date.fromisoformat(start)
        except ValueError as exc:
            raise SuccessorReconstructionError("invalid output-type-4 date") from exc
        if observed in output:
            raise SuccessorReconstructionError(f"duplicate output-type-4 initial:{observed}")
        output[observed] = (start, value_state(row.get("value")))
    return output


def reconcile_series(
    series_id: str,
    vintage_dates: Sequence[str],
    outputs: Mapping[int, Sequence[Mapping[str, Any]]],
) -> dict[str, Any]:
    vintages = validate_vintage_universe(vintage_dates)
    if series_id not in APPROVED_SERIES:
        raise SuccessorReconstructionError("series is outside owner-approved scope")
    if any(key not in outputs or not outputs[key] for key in (1, 2, 3, 4)):
        raise SuccessorReconstructionError("required output is missing or empty")
    output1, event_dates, first_starts = build_output1_states(outputs[1], vintages)
    output2 = _all_output2_states(series_id, outputs[2], vintages)
    output3 = _all_output3_cells(series_id, outputs[3], vintages)
    output3_rows = _observation_rows(outputs[3])
    output4_observations = {str(row.get("date") or "") for row in outputs[4]}
    allowed_dynamic_keys = {
        vintage_key(series_id, vintage) for vintage in vintages
    }
    for observed, row in output3_rows.items():
        unexpected = set(row) - {"date"} - allowed_dynamic_keys
        if unexpected:
            raise SuccessorReconstructionError(
                f"output-type-3 contains unexpected columns:{observed}"
            )
    observations = sorted(
        set(output1) | set(output2) | set(output3_rows) | output4_observations
    )
    failures: list[str] = []
    state_checks = 0
    transition_counts: dict[str, int] = {}
    for observed in observations:
        previous = UNAVAILABLE
        for vintage in vintages:
            interval_state = output1.get(observed, {}).get(vintage, UNAVAILABLE)
            raw_snapshot_state = output2.get(observed, {}).get(vintage, UNAVAILABLE)
            # ALFRED serializes both an explicit missing value and a cell that
            # was not yet available as ".". Output type 1 disambiguates them.
            snapshot_state = (
                UNAVAILABLE
                if raw_snapshot_state.kind == "M" and interval_state.kind == "U"
                else raw_snapshot_state
            )
            state_checks += 1
            if interval_state != snapshot_state:
                failures.append(f"output1_output2_state_mismatch:{observed}:{vintage}")
            transition = classify_transition(previous, snapshot_state)
            transition_counts[transition] = transition_counts.get(transition, 0) + 1
            sparse = output3.get(observed, {}).get(vintage, UNAVAILABLE)
            if transition == "no_event":
                if sparse.kind == "N":
                    failures.append(f"unexpected_output3_event:{observed}:{vintage}")
            elif vintage_key(series_id, vintage) not in output3_rows.get(observed, {}):
                failures.append(f"missing_output3_transition_cell:{observed}:{vintage}")
            elif snapshot_state.kind == "N":
                if sparse != snapshot_state:
                    failures.append(f"missing_or_mismatched_output3_event:{observed}:{vintage}")
            elif sparse.kind == "N":
                failures.append(f"contradictory_output3_event:{observed}:{vintage}")
            previous = snapshot_state
    expected_event_dates = set(vintages)
    missing_events = sorted(expected_event_dates - event_dates)
    extra_events = sorted(event_dates - expected_event_dates)
    if missing_events:
        failures.append(f"output1_event_universe_missing:{len(missing_events)}")
    if extra_events:
        failures.append(f"output1_event_universe_extra:{len(extra_events)}")
    initials = _output4_initials(outputs[4])
    initial_checks = 0
    pre_archive_baselines = 0
    for observed, history in output1.items():
        non_unavailable = [(vintage, state) for vintage, state in history.items() if state.kind != "U"]
        if not non_unavailable:
            continue
        first_vintage, first_state = non_unavailable[0]
        supplied = initials.get(observed)
        if supplied is None:
            failures.append(f"missing_output4_initial:{observed}")
            continue
        initial_checks += 1
        supplied_start, supplied_state = supplied
        if supplied_start < vintages[0]:
            pre_archive_baselines += 1
            if supplied_state != first_state:
                failures.append(f"pre_archive_initial_state_mismatch:{observed}")
            continue
        if supplied_start != first_starts.get(observed) or supplied_state != first_state:
            failures.append(f"output4_initial_mismatch:{observed}")
        if first_vintage < supplied_start:
            failures.append(f"output4_initial_after_available_state:{observed}")
    for observed in sorted(set(initials) - set(output1)):
        failures.append(f"output4_initial_without_output1_history:{observed}")
    return {
        "passed": not failures,
        "failures": failures,
        "failure_count": len(failures),
        "vintage_count": len(vintages),
        "vintage_universe_sha256": sha256_bytes(canonical_bytes(list(vintages))),
        "event_universe_sha256": sha256_bytes(canonical_bytes(sorted(event_dates))),
        "state_checks": state_checks,
        "initial_checks": initial_checks,
        "pre_archive_baseline_count": pre_archive_baselines,
        "transition_counts": transition_counts,
        "authority": {
            "historical_point_in_time_admission": False,
            "feature_construction": False,
            "calibration": False,
            "selection": False,
            "allocation_deployment_orders_or_trades": False,
        },
    }


def canonical_output4_row(row: Mapping[str, Any]) -> bytes:
    return canonical_bytes(dict(row))


def deduplicate_output4_chunks(
    chunks: Sequence[Mapping[str, Any]],
) -> list[Mapping[str, Any]]:
    seen: dict[str, list[tuple[int, Mapping[str, Any], tuple[str, ...]]]] = {}
    for index, chunk in enumerate(chunks):
        vintages = tuple(chunk.get("vintage_dates") or ())
        if not vintages:
            raise SuccessorReconstructionError("output-type-4 chunk has no vintage dates")
        rows = chunk.get("rows") or []
        local_dates: set[str] = set()
        for supplied in rows:
            row = dict(supplied)
            observed = str(row.get("date") or "")
            if observed in local_dates:
                raise SuccessorReconstructionError("duplicate output-type-4 date inside response")
            local_dates.add(observed)
            seen.setdefault(observed, []).append((index, row, vintages))
    output: list[Mapping[str, Any]] = []
    for observed, occurrences in sorted(seen.items()):
        if len(occurrences) == 1:
            output.append(occurrences[0][1])
            continue
        if len(occurrences) != 2:
            raise SuccessorReconstructionError(f"unexpected output-type-4 multiplicity:{observed}")
        left, right = occurrences
        if right[0] != left[0] + 1:
            raise SuccessorReconstructionError("output-type-4 duplicate is not in adjacent chunks")
        intersection = set(left[2]) & set(right[2])
        if len(intersection) != 1:
            raise SuccessorReconstructionError("output-type-4 chunks lack one shared boundary")
        boundary = next(iter(intersection))
        if str(left[1].get("realtime_start") or "") != boundary:
            raise SuccessorReconstructionError("output-type-4 duplicate is not boundary-attributable")
        if canonical_output4_row(left[1]) != canonical_output4_row(right[1]):
            raise SuccessorReconstructionError("output-type-4 duplicate rows differ")
        output.append(left[1])
    return output


def split_vintage_dates(vintages: Sequence[str]) -> tuple[tuple[str, ...], tuple[str, ...]]:
    supplied = tuple(vintages)
    if len(supplied) < 2:
        raise SuccessorReconstructionError("cannot split one vintage date")
    midpoint = len(supplied) // 2
    children = supplied[:midpoint], supplied[midpoint:]
    if children[0] + children[1] != supplied or set(children[0]) & set(children[1]):
        raise SuccessorReconstructionError("vintage split partition proof failed")
    return children


def split_observation_interval(start: str, end: str) -> tuple[tuple[str, str], tuple[str, str]]:
    left = date.fromisoformat(start)
    right = date.fromisoformat(end)
    if left >= right:
        raise SuccessorReconstructionError("cannot split minimum observation interval")
    midpoint = left + timedelta(days=(right - left).days // 2)
    children = ((left.isoformat(), midpoint.isoformat()), ((midpoint + timedelta(days=1)).isoformat(), right.isoformat()))
    if date.fromisoformat(children[0][1]) + timedelta(days=1) != date.fromisoformat(children[1][0]):
        raise SuccessorReconstructionError("observation split has a gap")
    return children


def decade_partitions(start: str, end: str) -> list[tuple[str, str]]:
    cursor = date.fromisoformat(start)
    final = date.fromisoformat(end)
    if final < cursor:
        raise SuccessorReconstructionError("observation range is reversed")
    output: list[tuple[str, str]] = []
    while cursor <= final:
        decade_end = date(min(cursor.year + 9, final.year), 12, 31)
        interval_end = min(decade_end, final)
        output.append((cursor.isoformat(), interval_end.isoformat()))
        cursor = interval_end + timedelta(days=1)
    if output[0][0] != start or output[-1][1] != end:
        raise SuccessorReconstructionError("decade partition boundary mismatch")
    for previous, current in zip(output, output[1:]):
        if date.fromisoformat(previous[1]) + timedelta(days=1) != date.fromisoformat(current[0]):
            raise SuccessorReconstructionError("decade partition has a gap or overlap")
    return output


def duplicate_capture_gate(response_hashes: Sequence[str]) -> bool:
    hashes = tuple(response_hashes)
    if len(hashes) < 2:
        return False
    if hashes[0] == hashes[1] and len(hashes) == 2:
        return True
    latest_divergence = max(
        (index for index in range(1, len(hashes)) if hashes[index] != hashes[index - 1]),
        default=-1,
    )
    return (
        latest_divergence >= 1
        and len(hashes) >= latest_divergence + 3
        and hashes[-1] == hashes[-2]
        and len(hashes) - 2 > latest_divergence
    )


class PrivateStagingStore:
    def __init__(self, root: Path) -> None:
        self.root = root.expanduser().resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        os.chmod(self.root, STAGING_DIRECTORY_MODE)

    def _paths(self, unit_id: str) -> tuple[Path, Path]:
        if not unit_id or any(char not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._-" for char in unit_id):
            raise SuccessorReconstructionError("invalid staging unit id")
        return self.root / f"{unit_id}.response", self.root / f"{unit_id}.json"

    def write_once(self, unit_id: str, response: bytes, sidecar: Mapping[str, Any]) -> dict[str, str]:
        response_path, sidecar_path = self._paths(unit_id)
        response_hash = sha256_bytes(response)
        canonical_sidecar = canonical_bytes({**dict(sidecar), "response_sha256": response_hash}) + b"\n"
        sidecar_hash = sha256_bytes(canonical_sidecar)
        if response_path.exists() or sidecar_path.exists():
            if not response_path.exists() or not sidecar_path.exists():
                raise SuccessorReconstructionError("partial staged request unit")
            if response_path.read_bytes() != response or sidecar_path.read_bytes() != canonical_sidecar:
                raise SuccessorReconstructionError("staged request unit differs and cannot be overwritten")
        else:
            response_path.write_bytes(response)
            sidecar_path.write_bytes(canonical_sidecar)
            os.chmod(response_path, STAGING_FILE_MODE)
            os.chmod(sidecar_path, STAGING_FILE_MODE)
        if (response_path.stat().st_mode & 0o777) != STAGING_FILE_MODE:
            raise SuccessorReconstructionError("staged response permissions are invalid")
        if (sidecar_path.stat().st_mode & 0o777) != STAGING_FILE_MODE:
            raise SuccessorReconstructionError("staged sidecar permissions are invalid")
        return {"response_sha256": response_hash, "sidecar_sha256": sidecar_hash}

    def load(self, unit_id: str, *, canonical_url: str) -> tuple[bytes, dict[str, Any]] | None:
        response_path, sidecar_path = self._paths(unit_id)
        if not response_path.exists() and not sidecar_path.exists():
            return None
        if not response_path.exists() or not sidecar_path.exists():
            raise SuccessorReconstructionError("partial staged request unit")
        if (self.root.stat().st_mode & 0o777) != STAGING_DIRECTORY_MODE:
            raise SuccessorReconstructionError("staging directory permissions are invalid")
        if (response_path.stat().st_mode & 0o777) != STAGING_FILE_MODE:
            raise SuccessorReconstructionError("staged response permissions are invalid")
        if (sidecar_path.stat().st_mode & 0o777) != STAGING_FILE_MODE:
            raise SuccessorReconstructionError("staged sidecar permissions are invalid")
        raw_sidecar = sidecar_path.read_bytes()
        try:
            sidecar = json.loads(raw_sidecar)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise SuccessorReconstructionError("staged sidecar is not JSON") from exc
        if raw_sidecar != canonical_bytes(sidecar) + b"\n":
            raise SuccessorReconstructionError("staged sidecar is not canonical")
        response = response_path.read_bytes()
        if sidecar.get("response_sha256") != sha256_bytes(response):
            raise SuccessorReconstructionError("staged response hash mismatch")
        if sidecar.get("canonical_url") != canonical_url:
            raise SuccessorReconstructionError("staged canonical request identity mismatch")
        if sidecar.get("logical_name") != unit_id:
            raise SuccessorReconstructionError("staged logical request identity mismatch")
        return response, sidecar


ZERO_AUTHORITY = {
    "historical_point_in_time_admission": False,
    "feature_construction": False,
    "calibration": False,
    "timing_ranking_or_selection": False,
    "allocation_deployment_orders_or_trades": False,
}

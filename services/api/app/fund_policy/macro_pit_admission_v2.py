"""Successor ALFRED PIT admission parser for historical metadata envelopes."""

from __future__ import annotations

import re
from datetime import date
from typing import Any, Callable, Mapping, Sequence

from app.fund_policy import macro_pit_admission_v1 as _v1
from app.fund_policy.macro_pit_admission_v1 import *  # noqa: F401,F403


CONTRACT_CHAIN = (*_v1.CONTRACT_CHAIN, (
    "docs/fund/macro-pit-feature-admission-contract-v8-successor-closure-2026-08-11.json",
    "5fae6cfbd76f6b1bb87b2f82d8cf3fe78631fb4624291abcc6e863098577cb6a",
), (
    "docs/fund/macro-pit-feature-admission-contract-v9-pass-neutral-successor-2026-08-11.json",
    "d8c5e929e050c1937d54385c54ea39fbd14dd347559a07c035958165a5ccadf7",
))
CONTRACT_REVIEW = (
    "docs/fund/macro-pit-feature-admission-contract-v9-independent-review-2026-08-11.json",
    "47de62c456430e35fa034c4dac77d643d0a82c585406dc15d6deb57d39ea7352",
)

SOURCE_CONTRACT = {
    "BAMLH0A0HYM2": {
        "frequencies": {"Daily, Close"}, "units": {"Percent"},
        "seasonal_adjustments": {"Not Seasonally Adjusted"},
    },
    "CPIAUCSL": {
        "frequencies": {"Monthly"}, "units": {"Index 1967=100", "Index 1982-1984=100"},
        "seasonal_adjustments": {"Seasonally Adjusted"},
    },
    "DGS10": {
        "frequencies": {"Daily"}, "units": {"Percent"},
        "seasonal_adjustments": {"Not Seasonally Adjusted"},
    },
    "INDPRO": {
        "frequencies": {"Monthly"},
        "units": {
            "Index 1923-1925=100", "Index 1935-1939=100", "Index 1947-1949=100",
            "Index 1957=100", "Index 1957-1959=100", "Index 1967=100", "Index 1977=100",
            "Index 1987=100", "Index 1992=100", "Index 1997=100", "Index 2002=100",
            "Index 2007=100", "Index 2012=100", "Index 2017=100",
        },
        "seasonal_adjustments": {"Seasonally Adjusted"},
    },
    "T10YIE": {
        "frequencies": {"Daily"}, "units": {"Percent"},
        "seasonal_adjustments": {"Not Seasonally Adjusted"},
    },
}

_OUTPUT_FIELDS = {
    "count", "file_type", "limit", "observation_end", "observation_start", "observations",
    "offset", "order_by", "output_type", "realtime_end", "realtime_start", "sort_order", "units",
}
_OBSERVATION_FIELDS = {"realtime_start", "realtime_end", "date", "value"}
_METADATA_TOP_LEVEL_FIELDS = {"realtime_start", "realtime_end", "seriess"}
_METADATA_ROW_FIELDS = {
    "frequency", "frequency_short", "id", "last_updated", "observation_end", "observation_start",
    "popularity", "realtime_end", "realtime_start", "seasonal_adjustment",
    "seasonal_adjustment_short", "title", "units", "units_short",
}


def parse_metadata_payload(raw: bytes, series_id: str) -> None:
    payload = _v1._json_object(raw, "series metadata")
    rows = payload.get("seriess")
    contract = SOURCE_CONTRACT.get(series_id)
    if (
        set(payload) != _METADATA_TOP_LEVEL_FIELDS or contract is None
        or not isinstance(rows, list) or not rows or any(not isinstance(row, dict) for row in rows)
    ):
        raise SourceAdmissionError("series metadata cardinality differs")
    top_start = _v1._parse_date(payload["realtime_start"])
    top_end = _v1._parse_date(payload["realtime_end"])
    if top_start > top_end:
        raise SourceAdmissionError("series metadata top-level interval is inverted")
    intervals: list[tuple[date, date]] = []
    identities: set[bytes] = set()
    for row in rows:
        if (
            set(row) not in (_METADATA_ROW_FIELDS, _METADATA_ROW_FIELDS | {"notes"})
            or row.get("id") != series_id
            or row.get("frequency") not in contract["frequencies"]
            or row.get("units") not in contract["units"]
            or row.get("seasonal_adjustment") not in contract["seasonal_adjustments"]
        ):
            raise SourceAdmissionError("series metadata contract differs")
        start = _v1._parse_date(row.get("realtime_start"))
        end = _v1._parse_date(row.get("realtime_end"))
        if start > end:
            raise SourceAdmissionError("series metadata realtime interval is inverted")
        intervals.append((start, end))
        identity = canonical_bytes(row)
        if identity in identities:
            raise SourceAdmissionError("series metadata contains a duplicate row")
        identities.add(identity)
    if intervals != sorted(intervals) or any(right[0] <= left[1] for left, right in zip(intervals, intervals[1:])):
        raise SourceAdmissionError("series metadata realtime intervals overlap or are unordered")


def parse_output_type_1(raw: bytes) -> tuple[RawObservation, ...]:
    payload = _v1._json_object(raw, "output-type-1 payload")
    if set(payload) != _OUTPUT_FIELDS:
        raise SourceAdmissionError("output-type-1 schema differs")
    observations = payload["observations"]
    if (
        any(not isinstance(payload[key], int) or isinstance(payload[key], bool) for key in ("count", "limit", "offset", "output_type"))
        or payload["file_type"] != "json" or payload["limit"] != 100000 or payload["offset"] < 0
        or payload["order_by"] != "observation_date" or payload["output_type"] != 1
        or payload["sort_order"] != "asc" or payload["units"] != "lin"
        or not isinstance(observations, list) or payload["count"] != len(observations)
    ):
        raise SourceAdmissionError("output-type-1 response metadata differs")
    realtime_start = _v1._parse_date(payload["realtime_start"])
    realtime_end = _v1._parse_date(payload["realtime_end"])
    observation_start = _v1._parse_date(payload["observation_start"])
    observation_end = _v1._parse_date(payload["observation_end"])
    if realtime_start > realtime_end or observation_start > observation_end:
        raise SourceAdmissionError("output-type-1 response interval is inverted")
    result: list[RawObservation] = []
    for row in observations:
        if not isinstance(row, dict) or set(row) != _OBSERVATION_FIELDS or not isinstance(row["value"], str):
            raise SourceAdmissionError("output-type-1 observation schema differs")
        row_start = _v1._parse_date(row["realtime_start"])
        row_end = _v1._parse_date(row["realtime_end"], allow_open_end=True)
        observed = _v1._parse_date(row["date"])
        if row_start > row_end:
            raise SourceAdmissionError("realtime interval is inverted")
        if not observation_start <= observed <= observation_end:
            raise SourceAdmissionError("observation date falls outside response bounds")
        result.append(RawObservation(row_start, row_end, observed, row["value"]))
    return tuple(result)


def consume_lineage(plan: LineagePlan, loader: Callable[[str], bytes]) -> tuple[dict[str, str], dict[str, tuple[RawObservation, ...]]]:
    states = {series: "ADMITTED_PIT_SOURCE" for series in SOURCE_CONTRACT}
    rows: dict[str, list[RawObservation]] = {series: [] for series in SOURCE_CONTRACT}
    canonical_hashes: dict[tuple[str, str], str] = {}
    for binding in plan.bindings:
        body, sidecar = loader(binding.logical_name), loader(binding.sidecar_name)
        if len(body) != binding.content_length or sha256_bytes(body) != binding.body_sha256 or sha256_bytes(sidecar) != binding.sidecar_sha256:
            raise LineageValidationError("source body or sidecar hash differs")
        payload = _v1._json_object(body, "bound source payload")
        _v1._validate_sidecar(sidecar, binding, body, payload)
        neutral = (binding.class_id, _pass_neutral_name(binding.logical_name))
        if binding.pass_number == 1:
            canonical_hashes[neutral] = binding.body_sha256
        elif canonical_hashes.get(neutral) != binding.body_sha256:
            raise LineageValidationError("canonical and verification body hashes differ")
        if binding.pass_number != 1:
            continue
        try:
            if binding.class_id == "metadata":
                parse_metadata_payload(body, binding.series_id)
            elif binding.class_id == "output_type_1":
                rows[binding.series_id].extend(parse_output_type_1(body))
        except SourceAdmissionError:
            states[binding.series_id] = "REJECTED_SOURCE"
    output: dict[str, tuple[RawObservation, ...]] = {}
    for series, items in rows.items():
        deduplicated: dict[tuple[date, date, date], str] = {}
        for item in items:
            key = (item.observation_date, item.realtime_start, item.realtime_end)
            prior = deduplicated.get(key)
            if prior is not None and prior != item.raw_value:
                states[series] = "REJECTED_SOURCE"
            deduplicated[key] = item.raw_value
        output[series] = tuple(
            RawObservation(key[1], key[2], key[0], value)
            for key, value in sorted(deduplicated.items())
        )
    return states, output


def _pass_neutral_name(logical_name: str) -> str:
    return re.sub(r"pass-[12]\.", "pass-N.", logical_name, count=1)


def canonical_run_identity(*, implementation_sha256: str, tests_sha256: str, inputs: Sequence[tuple[str, str]]) -> str:
    if _v1._HASH_RE.fullmatch(implementation_sha256) is None or _v1._HASH_RE.fullmatch(tests_sha256) is None:
        raise MacroPITAdmissionError("implementation or tests hash differs")
    ordered = sorted(inputs, key=lambda item: item[0].encode("utf-8"))
    if list(inputs) != ordered or len(ordered) != len({path for path, _sha in ordered}):
        raise MacroPITAdmissionError("run input order or uniqueness differs")
    if any(not isinstance(path, str) or not path or path.startswith("/") or _v1._HASH_RE.fullmatch(sha) is None for path, sha in ordered):
        raise MacroPITAdmissionError("run input binding differs")
    preimage = {
        "contract_chain": [{"path": path, "sha256": sha} for path, sha in CONTRACT_CHAIN],
        "implementation_sha256": implementation_sha256,
        "inputs": [{"path": path, "sha256": sha} for path, sha in ordered],
        "tests_sha256": tests_sha256,
    }
    return sha256_bytes(canonical_bytes(preimage))


__all__ = (*_v1.__all__, "parse_metadata_payload")

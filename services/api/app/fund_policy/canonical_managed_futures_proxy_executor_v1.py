"""Pure canonical managed-futures mechanism-proxy ledger construction.

The executor accepts only an already authenticated in-memory strategic panel. It
has no reader, persistence, environment, database, network, or process surface.
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Mapping, Sequence

import numpy as np

from app.fund_policy import canonical_strategic_runtime_v5 as runtime


class CanonicalManagedFuturesProxyExecutorV1Error(ValueError):
    """A method, arithmetic, ordering, or ledger invariant differs."""


CONTRACT_SHA256 = "6261c58be58487ac3f60946fd7fffc9c5193f8a6084452e12a3f9cc90b8acbb3"
RESEARCH_SLEEVE_COUNT = 5
ORIGINS = runtime.CANONICAL_MONTHS[60:]
SIGNAL_FAMILIES = ("blended_3_6_12", "12_1")
COST_BPS = (10, 25, 50)
CANDIDATE_IDS = tuple(
    f"trend__{signal}__cost_{cost}"
    for signal in SIGNAL_FAMILIES
    for cost in COST_BPS
)
EXPECTED_PATH_RECORDS = len(CANDIDATE_IDS) * runtime.CANONICAL_VARIANT_COUNT
FAILURE_REASONS = (
    "insufficient_predecision_history",
    "nonpositive_trailing_volatility",
    "zero_total_signal_notional",
)

_MANIFEST_KEYS = {
    "artifact", "candidate_ids", "contract_sha256", "expected_path_records",
    "input_hashes", "origins", "schema_version", "sleeve_order", "variant_ids",
}
_PATH_KEYS = {
    "candidate_id", "completed_origin_count", "failure_origin", "failure_reason",
    "gross_returns", "kind", "net_returns", "notionals", "signal_signs",
    "status", "trading_costs", "turnovers", "variant_id",
}
_DECIMAL_12_RE = re.compile(r"-?(0|[1-9][0-9]*)\.[0-9]{12}")
_SERIALIZED_NOTIONAL_TOLERANCE = Decimal("0.000000000004")
_SERIALIZED_TURNOVER_RECURRENCE_TOLERANCE = Decimal("0.000000000006")
_SERIALIZED_COST_RECURRENCE_TOLERANCE = Decimal("0.000000000001")


@dataclass(frozen=True)
class ManagedFuturesProxyLedgerV1:
    manifest: dict[str, Any]
    path_records: tuple[dict[str, Any], ...]


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise CanonicalManagedFuturesProxyExecutorV1Error(message)


def _finite(value: float, message: str) -> float:
    output = float(value)
    _require(math.isfinite(output), message)
    return output


def _canonical_panel(panel: runtime.AdaptedPanel) -> None:
    _require(type(panel) is runtime.AdaptedPanel, "panel must be an authenticated AdaptedPanel")
    _require(panel.dataset_kind == "value_blind_canonical_panel", "only the authenticated canonical panel may execute")
    _require(panel.dataset_id == runtime.PRIVATE_PANEL_SHA256, "canonical panel identity differs")
    _require(panel.variant_ids == runtime.CANONICAL_VARIANT_IDS, "canonical variant identities or order differ")
    _require(panel.months == runtime.CANONICAL_MONTHS, "canonical month identities or order differ")
    _require(panel.sleeve_order == runtime.POLICY_SLEEVES, "canonical policy sleeve order differs")
    _require(
        isinstance(panel.returns, np.ndarray)
        and panel.returns.dtype == np.float64
        and panel.returns.shape == runtime.CANONICAL_SHAPE
        and not panel.returns.flags.writeable
        and bool(np.isfinite(panel.returns).all())
        and bool((panel.returns > -1.0).all()),
        "canonical return cube differs",
    )


def build_manifest(panel: runtime.AdaptedPanel) -> dict[str, Any]:
    _canonical_panel(panel)
    return {
        "artifact": "canonical_strategic_managed_futures_proxy_v1_ledger_manifest",
        "candidate_ids": list(CANDIDATE_IDS),
        "contract_sha256": CONTRACT_SHA256,
        "expected_path_records": EXPECTED_PATH_RECORDS,
        "input_hashes": {
            "lineage_sha256": runtime.PRIVATE_LINEAGE_SHA256,
            "panel_sha256": runtime.PRIVATE_PANEL_SHA256,
        },
        "origins": list(ORIGINS),
        "schema_version": "1.0",
        "sleeve_order": list(runtime.POLICY_SLEEVES),
        "variant_ids": list(runtime.CANONICAL_VARIANT_IDS),
    }


def _compound(values: Sequence[float]) -> float:
    accumulator = 1.0
    for value in values:
        accumulator = _finite(accumulator * (1.0 + float(value)), "compound return is nonfinite")
    return _finite(accumulator - 1.0, "compound return is nonfinite")


def _sample_volatility(values: Sequence[float]) -> float:
    _require(len(values) == 12, "volatility window differs")
    total = 0.0
    for value in values:
        total = _finite(total + float(value), "volatility mean is nonfinite")
    mean = _finite(total / 12.0, "volatility mean is nonfinite")
    squared = 0.0
    for value in values:
        deviation = _finite(float(value) - mean, "volatility deviation is nonfinite")
        squared = _finite(squared + deviation * deviation, "volatility sum is nonfinite")
    variance = _finite(squared / 11.0, "volatility variance is nonfinite")
    _require(variance >= 0.0, "volatility variance is negative")
    return _finite(math.sqrt(variance), "volatility is nonfinite")


def _signal(values: Sequence[float], family: str) -> int:
    _require(len(values) == 12, "signal window differs")
    if family == "blended_3_6_12":
        c3 = _compound(values[-3:])
        c6 = _compound(values[-6:])
        c12 = _compound(values)
        score = _finite(((c3 + c6) + c12) / 3.0, "blended signal is nonfinite")
    elif family == "12_1":
        score = _compound(values[:-1])
    else:
        raise CanonicalManagedFuturesProxyExecutorV1Error("signal family differs")
    return 1 if score > 0.0 else (-1 if score < 0.0 else 0)


def _empty_path(candidate_id: str, variant_id: str) -> dict[str, Any]:
    return {
        "candidate_id": candidate_id,
        "completed_origin_count": 0,
        "failure_origin": None,
        "failure_reason": None,
        "gross_returns": [],
        "kind": "fully_collateralized_cross_asset_trend_mechanism_proxy",
        "net_returns": [],
        "notionals": [],
        "signal_signs": [],
        "status": "ineligible",
        "trading_costs": [],
        "turnovers": [],
        "variant_id": variant_id,
    }


def _family_path(
    panel: runtime.AdaptedPanel, variant_index: int, family: str, cost_bps: int,
) -> dict[str, Any]:
    candidate_id = f"trend__{family}__cost_{cost_bps}"
    record = _empty_path(candidate_id, panel.variant_ids[variant_index])
    previous = (0.0,) * RESEARCH_SLEEVE_COUNT
    month_index = {month: index for index, month in enumerate(panel.months)}
    for origin in ORIGINS:
        current_index = month_index.get(origin)
        if current_index is None or current_index < 12:
            record["failure_origin"] = origin
            record["failure_reason"] = "insufficient_predecision_history"
            break
        expected_window = runtime.CANONICAL_MONTHS[current_index - 12:current_index]
        if panel.months[current_index - 12:current_index] != expected_window:
            record["failure_origin"] = origin
            record["failure_reason"] = "insufficient_predecision_history"
            break

        signs: list[int] = []
        volatilities: list[float] = []
        for sleeve_index in range(RESEARCH_SLEEVE_COUNT):
            window = panel.returns[variant_index, current_index - 12:current_index, sleeve_index]
            _require(len(window) == 12, "authenticated history dimensions differ")
            signs.append(_signal(window, family))
            volatilities.append(_sample_volatility(window))
        if any(volatility <= 0.0 for volatility in volatilities):
            record["failure_origin"] = origin
            record["failure_reason"] = "nonpositive_trailing_volatility"
            break

        raw = [
            _finite(sign / volatility, "raw notional is nonfinite")
            for sign, volatility in zip(signs, volatilities)
        ]
        gross_notional = 0.0
        for value in raw:
            gross_notional = _finite(gross_notional + abs(value), "gross notional is nonfinite")
        if gross_notional == 0.0:
            record["failure_origin"] = origin
            record["failure_reason"] = "zero_total_signal_notional"
            break
        notionals = tuple(_finite(value / gross_notional, "notional is nonfinite") for value in raw)
        _require(abs(sum(abs(value) for value in notionals) - 1.0) <= 1e-12, "binary64 notional sum differs")

        turnover = 0.0
        for value, prior in zip(notionals, previous):
            turnover = _finite(turnover + abs(value - prior), "turnover is nonfinite")
        cash_return = float(panel.returns[variant_index, current_index, 5])
        contribution_sum = 0.0
        for sleeve_index, weight in enumerate(notionals):
            excess = _finite(float(panel.returns[variant_index, current_index, sleeve_index]) - cash_return, "excess return is nonfinite")
            contribution_sum = _finite(contribution_sum + weight * excess, "contribution sum is nonfinite")
        gross_return = _finite(cash_return + contribution_sum, "gross return is nonfinite")
        rate = _finite(cost_bps / 10000.0, "cost rate is nonfinite")
        trading_cost = _finite(turnover * rate, "trading cost is nonfinite")
        net_return = _finite(gross_return - trading_cost, "net return is nonfinite")
        _require(gross_return > -1.0 and net_return > -1.0, "proxy return is not greater than minus one")

        record["signal_signs"].append(signs)
        record["notionals"].append([runtime.canonical_decimal_12(value) for value in notionals])
        record["gross_returns"].append(runtime.canonical_decimal_12(gross_return))
        record["turnovers"].append(runtime.canonical_decimal_12(turnover))
        record["trading_costs"].append(runtime.canonical_decimal_12(trading_cost))
        record["net_returns"].append(runtime.canonical_decimal_12(net_return))
        record["completed_origin_count"] += 1
        previous = notionals

    if record["completed_origin_count"] == len(ORIGINS):
        record["status"] = "complete"
    return record


def _canonical_decimal(value: Any, *, name: str, minimum: Decimal | None = None) -> Decimal:
    _require(type(value) is str and _DECIMAL_12_RE.fullmatch(value) is not None, f"{name} is not canonical decimal text")
    parsed = Decimal(value)
    _require(parsed.is_finite() and runtime.canonical_decimal_12(parsed) == value, f"{name} differs from canonical decimal text")
    if minimum is not None:
        _require(parsed >= minimum, f"{name} is below its minimum")
    return parsed


def _validate_path(record: Mapping[str, Any], candidate_id: str, variant_id: str) -> None:
    _require(type(record) is dict and set(record) == _PATH_KEYS, "path record schema differs")
    _require(
        record["candidate_id"] == candidate_id
        and record["variant_id"] == variant_id
        and record["kind"] == "fully_collateralized_cross_asset_trend_mechanism_proxy",
        "path identity or order differs",
    )
    completed = record["completed_origin_count"]
    _require(type(completed) is int and not isinstance(completed, bool) and 0 <= completed <= len(ORIGINS), "completed-origin count differs")
    arrays = ("gross_returns", "net_returns", "notionals", "signal_signs", "trading_costs", "turnovers")
    _require(all(type(record[key]) is list and len(record[key]) == completed for key in arrays), "path array dimensions differ")
    if completed == len(ORIGINS):
        _require(record["status"] == "complete" and record["failure_origin"] is None and record["failure_reason"] is None, "complete path status differs")
    else:
        _require(
            record["status"] == "ineligible"
            and record["failure_origin"] == ORIGINS[completed]
            and record["failure_reason"] in FAILURE_REASONS,
            "ineligible path status differs",
        )
    parsed_signs: list[list[int]] = []
    for signs in record["signal_signs"]:
        _require(type(signs) is list and len(signs) == 5 and all(type(value) is int and value in (-1, 0, 1) for value in signs), "signal signs differ")
        parsed_signs.append(signs)
    parsed_notionals: list[list[Decimal]] = []
    for notionals in record["notionals"]:
        _require(type(notionals) is list and len(notionals) == 5, "notional vector differs")
        parsed = [_canonical_decimal(value, name="notional") for value in notionals]
        _require(abs(sum(abs(value) for value in parsed) - Decimal(1)) <= _SERIALIZED_NOTIONAL_TOLERANCE, "serialized notional sum differs")
        parsed_notionals.append(parsed)
    for value in record["gross_returns"]:
        _require(_canonical_decimal(value, name="gross return") > Decimal(-1), "gross return bound differs")
    for value in record["net_returns"]:
        _require(_canonical_decimal(value, name="net return") > Decimal(-1), "net return bound differs")
    for key in ("trading_costs", "turnovers"):
        for value in record[key]:
            _canonical_decimal(value, name=key, minimum=Decimal(0))
    try:
        cost_bps = Decimal(candidate_id.rsplit("_", 1)[1])
    except (IndexError, ArithmeticError) as exc:
        raise CanonicalManagedFuturesProxyExecutorV1Error("candidate cost identity differs") from exc
    _require(cost_bps in {Decimal(10), Decimal(25), Decimal(50)}, "candidate cost identity differs")
    previous = [Decimal(0)] * RESEARCH_SLEEVE_COUNT
    for signs, notionals, turnover_text, cost_text in zip(
        parsed_signs,
        parsed_notionals,
        record["turnovers"],
        record["trading_costs"],
    ):
        for sign, notional in zip(signs, notionals):
            _require(
                (sign == 0 and notional == 0)
                or (sign == 1 and notional > 0)
                or (sign == -1 and notional < 0),
                "signal and notional signs differ",
            )
        expected_turnover = sum(abs(value - prior) for value, prior in zip(notionals, previous))
        turnover = _canonical_decimal(turnover_text, name="turnover", minimum=Decimal(0))
        _require(
            abs(turnover - expected_turnover) <= _SERIALIZED_TURNOVER_RECURRENCE_TOLERANCE,
            "serialized turnover recurrence differs",
        )
        cost = _canonical_decimal(cost_text, name="cost", minimum=Decimal(0))
        expected_cost = turnover * cost_bps / Decimal(10000)
        _require(
            abs(cost - expected_cost) <= _SERIALIZED_COST_RECURRENCE_TOLERANCE,
            "serialized cost recurrence differs",
        )
        previous = notionals
    for gross, net, cost in zip(record["gross_returns"], record["net_returns"], record["trading_costs"]):
        _require(abs((_canonical_decimal(gross, name="gross") - _canonical_decimal(cost, name="cost")) - _canonical_decimal(net, name="net")) <= Decimal("0.000000000002"), "serialized net recurrence differs")


def _validate_cost_family(paths: Sequence[Mapping[str, Any]]) -> None:
    _require(len(paths) == 3, "cost family dimensions differ")
    invariant_keys = (
        "completed_origin_count", "failure_origin", "failure_reason", "gross_returns",
        "notionals", "signal_signs", "status", "turnovers", "variant_id",
    )
    for other in paths[1:]:
        _require(all(other[key] == paths[0][key] for key in invariant_keys), "cost candidates changed the mechanism path")


def validate_ledger(ledger: ManagedFuturesProxyLedgerV1) -> None:
    _require(type(ledger) is ManagedFuturesProxyLedgerV1, "ledger type differs")
    expected_manifest = {
        "artifact": "canonical_strategic_managed_futures_proxy_v1_ledger_manifest",
        "candidate_ids": list(CANDIDATE_IDS),
        "contract_sha256": CONTRACT_SHA256,
        "expected_path_records": EXPECTED_PATH_RECORDS,
        "input_hashes": {"lineage_sha256": runtime.PRIVATE_LINEAGE_SHA256, "panel_sha256": runtime.PRIVATE_PANEL_SHA256},
        "origins": list(ORIGINS),
        "schema_version": "1.0",
        "sleeve_order": list(runtime.POLICY_SLEEVES),
        "variant_ids": list(runtime.CANONICAL_VARIANT_IDS),
    }
    _require(type(ledger.manifest) is dict and set(ledger.manifest) == _MANIFEST_KEYS and ledger.manifest == expected_manifest, "ledger manifest differs")
    _require(type(ledger.path_records) is tuple and len(ledger.path_records) == EXPECTED_PATH_RECORDS, "ledger path count differs")
    index = 0
    for candidate_id in CANDIDATE_IDS:
        for variant_id in runtime.CANONICAL_VARIANT_IDS:
            _validate_path(ledger.path_records[index], candidate_id, variant_id)
            index += 1
    for family_index in range(len(SIGNAL_FAMILIES)):
        starts = [(family_index * 3 + cost_index) * runtime.CANONICAL_VARIANT_COUNT for cost_index in range(3)]
        for variant_index in range(runtime.CANONICAL_VARIANT_COUNT):
            _validate_cost_family([ledger.path_records[start + variant_index] for start in starts])


def execute_managed_futures_proxy(panel: runtime.AdaptedPanel) -> ManagedFuturesProxyLedgerV1:
    """Execute all six candidates and 135 variants in exact outer/inner order."""

    manifest = build_manifest(panel)
    records = tuple(
        _family_path(panel, variant_index, family, cost_bps)
        for family in SIGNAL_FAMILIES
        for cost_bps in COST_BPS
        for variant_index in range(runtime.CANONICAL_VARIANT_COUNT)
    )
    ledger = ManagedFuturesProxyLedgerV1(manifest, records)
    validate_ledger(ledger)
    return ledger


def _canonical_line(value: Any) -> bytes:
    try:
        return json.dumps(value, allow_nan=False, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("ascii") + b"\n"
    except (TypeError, ValueError, UnicodeEncodeError) as exc:
        raise CanonicalManagedFuturesProxyExecutorV1Error("ledger serialization failed") from exc


def canonical_ledger_bytes(ledger: ManagedFuturesProxyLedgerV1) -> bytes:
    validate_ledger(ledger)
    return b"".join(_canonical_line(value) for value in (ledger.manifest, *ledger.path_records))


def parse_canonical_ledger_bytes(raw: bytes) -> ManagedFuturesProxyLedgerV1:
    _require(type(raw) is bytes and raw.endswith(b"\n") and b"\r" not in raw, "ledger framing differs")
    lines = raw.splitlines(keepends=True)
    _require(len(lines) == EXPECTED_PATH_RECORDS + 1, "ledger line count differs")
    values: list[Any] = []
    for line in lines:
        def unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
            result: dict[str, Any] = {}
            for key, value in pairs:
                _require(key not in result, "ledger contains duplicate keys")
                result[key] = value
            return result

        try:
            value = json.loads(
                line,
                object_pairs_hook=unique_object,
                parse_constant=lambda _value: (_ for _ in ()).throw(ValueError("nonfinite JSON")),
            )
        except CanonicalManagedFuturesProxyExecutorV1Error:
            raise
        except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
            raise CanonicalManagedFuturesProxyExecutorV1Error("ledger JSON differs") from exc
        _require(line == _canonical_line(value), "ledger line serialization differs")
        values.append(value)
    ledger = ManagedFuturesProxyLedgerV1(values[0], tuple(values[1:]))
    validate_ledger(ledger)
    return ledger


def completion_summary(
    ledger: ManagedFuturesProxyLedgerV1,
) -> tuple[dict[str, dict[str, int]], dict[str, str | None]]:
    validate_ledger(ledger)
    summary: dict[str, dict[str, int]] = {}
    failures: dict[str, str | None] = {}
    for candidate_index, candidate_id in enumerate(CANDIDATE_IDS):
        start = candidate_index * runtime.CANONICAL_VARIANT_COUNT
        paths = ledger.path_records[start:start + runtime.CANONICAL_VARIANT_COUNT]
        complete = sum(path["status"] == "complete" for path in paths)
        failure_origins = [path["failure_origin"] for path in paths if path["failure_origin"] is not None]
        summary[candidate_id] = {"complete": complete, "ineligible": runtime.CANONICAL_VARIANT_COUNT - complete}
        failures[candidate_id] = min(failure_origins) if failure_origins else None
    return summary, failures


__all__ = (
    "CANDIDATE_IDS", "CONTRACT_SHA256", "CanonicalManagedFuturesProxyExecutorV1Error",
    "EXPECTED_PATH_RECORDS", "FAILURE_REASONS", "ManagedFuturesProxyLedgerV1", "ORIGINS",
    "build_manifest", "canonical_ledger_bytes", "completion_summary",
    "execute_managed_futures_proxy", "parse_canonical_ledger_bytes", "validate_ledger",
)

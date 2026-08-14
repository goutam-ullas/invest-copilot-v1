"""PMO1 feature-only construction and mask-only Stage 0 assessment.

The constructor accepts supplied normalized vintage rows. It has no database,
network, forecast-label, portfolio-outcome, allocation, order, or trade access.
"""

from __future__ import annotations

import hashlib
import json
import re
from calendar import monthrange
from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import (
    Context, Decimal, DecimalException, DivisionByZero, InvalidOperation,
    Overflow, ROUND_HALF_EVEN, localcontext,
)
from typing import Iterable, Mapping, Sequence


SERIES = ("BAMLH0A0HYM2", "CPIAUCSL", "DGS10", "INDPRO", "T10YIE")
MODULES = ("M_growth_INDPRO", "M_inflation_CPI", "M_credit_HYOAS", "M_real_yield")
MIN_EFFECTIVE_ORIGINS = 20
MIN_OUTER_FOLDS = 3
ORIGIN_START = date(2007, 9, 30)
ORIGIN_END = date(2026, 7, 31)
DECIMAL_PRECISION = 50
MAX_ABS_SOURCE_VALUE = Decimal("1000000")
MAX_ABS_FEATURE_VALUE = Decimal("1000000000000000000000")
MAX_SOURCE_DIGITS = 32
MIN_SOURCE_EXPONENT = -12
MAX_SOURCE_EXPONENT = 12
MIN_RENDER_EXPONENT = -64
MAX_RENDER_EXPONENT = 32
MAX_RENDERED_CHARACTERS = 128
_SOURCE_VALUE_RE = re.compile(r"-?(0|[1-9][0-9]{0,31})(\.[0-9]{1,12})?")


class PMO1FeatureError(ValueError):
    pass


@dataclass(frozen=True)
class VintageRow:
    series_id: str
    observation_date: date
    realtime_start: datetime
    realtime_end: datetime
    revision_id: str
    value: Decimal

    @property
    def available_at(self) -> datetime:
        return self.realtime_start


_DATE_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


def canonical_bytes(value: object) -> bytes:
    return json.dumps(
        value, allow_nan=False, ensure_ascii=True, sort_keys=True,
        separators=(",", ":"),
    ).encode("ascii") + b"\n"


def sha256(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _decimal_text(value: Decimal) -> str:
    """Render a finite Decimal exactly, without consulting its ambient context."""
    if not isinstance(value, Decimal) or not value.is_finite():
        raise PMO1FeatureError("decimal value differs")
    if value == 0:
        return "0"
    sign, digits, exponent = value.as_tuple()
    if (
        len(digits) > DECIMAL_PRECISION or exponent < MIN_RENDER_EXPONENT
        or exponent > MAX_RENDER_EXPONENT
    ):
        raise PMO1FeatureError("decimal representation differs")
    coefficient = "".join(str(item) for item in digits)
    if exponent >= 0:
        rendered = coefficient + "0" * exponent
    else:
        point = len(coefficient) + exponent
        rendered = (
            coefficient[:point] + "." + coefficient[point:]
            if point > 0
            else "0." + "0" * (-point) + coefficient
        )
        rendered = rendered.rstrip("0").rstrip(".")
    rendered = ("-" if sign else "") + rendered
    if len(rendered) > MAX_RENDERED_CHARACTERS:
        raise PMO1FeatureError("decimal representation differs")
    return rendered


def _fixed_context() -> Context:
    context = Context(
        prec=DECIMAL_PRECISION, rounding=ROUND_HALF_EVEN,
        Emin=-999, Emax=999, capitals=1, clamp=0,
    )
    for signal in context.traps:
        context.traps[signal] = False
    for signal in (InvalidOperation, DivisionByZero, Overflow):
        context.traps[signal] = True
    context.clear_flags()
    return context


def _feature_text(value: Decimal) -> str:
    if not isinstance(value, Decimal) or not value.is_finite():
        raise PMO1FeatureError("derived feature value differs")
    if value.copy_abs() > MAX_ABS_FEATURE_VALUE:
        raise PMO1FeatureError("derived feature value differs")
    return _decimal_text(value)


def _month_end(year: int, month: int) -> date:
    return date(year, month, monthrange(year, month)[1])


def _shift_month(value: date, offset: int) -> tuple[int, int]:
    ordinal = value.year * 12 + value.month - 1 + offset
    return ordinal // 12, ordinal % 12 + 1


def forecast_origins() -> tuple[date, ...]:
    origins = []
    year, month = ORIGIN_START.year, ORIGIN_START.month
    while (year, month) <= (ORIGIN_END.year, ORIGIN_END.month):
        origins.append(_month_end(year, month))
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    if len(origins) != 227:
        raise PMO1FeatureError("origin count differs")
    return tuple(origins)


def normalize_rows(rows: Iterable[Mapping[str, object]]) -> tuple[VintageRow, ...]:
    parsed_rows = []
    keys = {
        "series_id", "observation_date", "realtime_start", "realtime_end",
        "revision_id", "value",
    }
    for raw in rows:
        if not isinstance(raw, Mapping) or set(raw) != keys or raw["series_id"] not in SERIES:
            raise PMO1FeatureError("row schema or series differs")
        try:
            observed_raw = str(raw["observation_date"])
            if _DATE_RE.fullmatch(observed_raw) is None:
                raise ValueError("observation date grammar differs")
            observed = date.fromisoformat(observed_raw)
            realtime_start = datetime.fromisoformat(
                str(raw["realtime_start"]).replace("Z", "+00:00")
            )
            realtime_end = datetime.fromisoformat(
                str(raw["realtime_end"]).replace("Z", "+00:00")
            )
            raw_value = raw["value"]
            if (
                isinstance(raw_value, bool) or not isinstance(raw_value, (str, int, Decimal))
            ):
                raise ValueError("source value type differs")
            value_text = str(raw_value)
            if len(value_text) > 64 or not value_text.isascii() or _SOURCE_VALUE_RE.fullmatch(value_text) is None:
                raise ValueError("source value grammar differs")
            value = Decimal(value_text)
            start = realtime_start.astimezone(timezone.utc)
            end = realtime_end.astimezone(timezone.utc)
        except (TypeError, ValueError, InvalidOperation, OverflowError) as exc:
            raise PMO1FeatureError("row value or date differs") from exc
        revision = raw["revision_id"]
        if (
            not isinstance(revision, str) or not revision
            or realtime_start.tzinfo is None or realtime_end.tzinfo is None
            or not value.is_finite() or value.copy_abs() > MAX_ABS_SOURCE_VALUE
            or len(value.as_tuple().digits) > MAX_SOURCE_DIGITS
            or value.as_tuple().exponent < MIN_SOURCE_EXPONENT
            or value.as_tuple().exponent > MAX_SOURCE_EXPONENT
        ):
            raise PMO1FeatureError("row identity or value differs")
        if start > end:
            raise PMO1FeatureError("revision interval is inverted")
        parsed_rows.append((str(raw["series_id"]), observed, start, end, revision, value))
    ordered = sorted(
        parsed_rows,
        key=lambda item: (
            item[0], item[1], item[2], item[3], item[4],
        ),
    )
    identities = {
        (item[0], item[1], item[2], item[3], item[4])
        for item in ordered
    }
    if len(identities) != len(ordered):
        raise PMO1FeatureError("duplicate row identity")
    grouped: dict[tuple[str, date], list[tuple[str, date, datetime, datetime, str, Decimal]]] = {}
    for item in ordered:
        grouped.setdefault((item[0], item[1]), []).append(item)
    output = []
    for revisions in grouped.values():
        revision_ids = [item[4] for item in revisions]
        if len(revision_ids) != len(set(revision_ids)):
            raise PMO1FeatureError("revision identity is reused")
        for index, item in enumerate(revisions):
            if index and revisions[index - 1][3] >= item[2]:
                raise PMO1FeatureError("revision intervals overlap or touch")
            output.append(VintageRow(item[0], item[1], item[2], item[3], item[4], item[5]))
    return tuple(sorted(
        output,
        key=lambda item: (
            item.series_id, item.observation_date, item.realtime_start,
            item.realtime_end, item.revision_id,
        ),
    ))


def _known_values(rows: Sequence[VintageRow], series_id: str, origin: date) -> dict[date, VintageRow]:
    cutoff = datetime.combine(origin, datetime.max.time(), tzinfo=timezone.utc)
    candidates: dict[date, list[VintageRow]] = {}
    for row in rows:
        if (
            row.series_id == series_id
            and row.realtime_start <= cutoff <= row.realtime_end
        ):
            candidates.setdefault(row.observation_date, []).append(row)
    selected = {}
    for observed, revisions in candidates.items():
        if len(revisions) != 1:
            raise PMO1FeatureError("active revision is not unique")
        selected[observed] = revisions[0]
    return selected


def _monthly_acceleration(
    rows: Sequence[VintageRow], series_id: str, origin: date,
) -> tuple[Decimal, str, tuple[VintageRow, ...]] | None:
    selected = _known_values(rows, series_id, origin)
    by_month = {}
    for key, item in selected.items():
        month = (key.year, key.month)
        if month in by_month:
            raise PMO1FeatureError("multiple observations share a monthly period")
        by_month[month] = item
    for year, month in sorted(by_month, reverse=True):
        if _month_end(year, month) > origin:
            continue
        keys = [_shift_month(date(year, month, 1), offset) for offset in (0, -1, -12, -13)]
        if not all(key in by_month for key in keys):
            continue
        components = tuple(by_month[key] for key in keys)
        values = tuple(item.value for item in components)
        if any(item <= 0 for item in values):
            return None
        try:
            with localcontext(_fixed_context()):
                result = Decimal(100) * (
                    (values[0] / values[2] - 1) - (values[1] / values[3] - 1)
                )
        except DecimalException as exc:
            raise PMO1FeatureError("monthly feature arithmetic differs") from exc
        return result, f"{year:04d}-{month:02d}", components
    return None


def _latest_daily(
    rows: Sequence[VintageRow], series_id: str, origin: date,
) -> tuple[Decimal, str, tuple[VintageRow, ...]] | None:
    selected = _known_values(rows, series_id, origin)
    eligible = [item for observed, item in selected.items() if observed <= origin]
    if not eligible:
        return None
    item = max(eligible, key=lambda value: value.observation_date)
    return item.value, item.observation_date.strftime("%Y-%m"), (item,)


def _real_yield(
    rows: Sequence[VintageRow], origin: date,
) -> tuple[Decimal, str, tuple[VintageRow, ...]] | None:
    nominal = _known_values(rows, "DGS10", origin)
    breakeven = _known_values(rows, "T10YIE", origin)
    common = [item for item in set(nominal).intersection(breakeven) if item <= origin]
    if not common:
        return None
    observed = max(common)
    components = (nominal[observed], breakeven[observed])
    try:
        with localcontext(_fixed_context()) as context:
            result = context.subtract(components[0].value, components[1].value)
    except DecimalException as exc:
        raise PMO1FeatureError("real-yield arithmetic differs") from exc
    return result, observed.strftime("%Y-%m"), components


def construct_private_features(rows: Sequence[VintageRow]) -> list[dict[str, object]]:
    output = []
    for origin in forecast_origins():
        candidates = {
            "M_growth_INDPRO": _monthly_acceleration(rows, "INDPRO", origin),
            "M_inflation_CPI": _monthly_acceleration(rows, "CPIAUCSL", origin),
            "M_credit_HYOAS": _latest_daily(rows, "BAMLH0A0HYM2", origin),
            "M_real_yield": _real_yield(rows, origin),
        }
        for module_id in MODULES:
            candidate = candidates[module_id]
            if candidate is None:
                output.append({
                    "origin": origin.isoformat(), "module_id": module_id,
                    "status": "ABSTAIN", "reference_period": None,
                    "value": None, "component_identity_hash": None,
                })
                continue
            value, reference_period, components = candidate
            canonical_value = _feature_text(value)
            identities = [{
                "series_id": item.series_id,
                "observation_date": item.observation_date.isoformat(),
                "available_at": item.available_at.isoformat(),
                "realtime_end": item.realtime_end.isoformat(),
                "revision_id": item.revision_id,
            } for item in components]
            output.append({
                "origin": origin.isoformat(), "module_id": module_id,
                "status": "AVAILABLE", "reference_period": reference_period,
                "value": canonical_value,
                "component_identity_hash": sha256(canonical_bytes(identities)),
            })
    if len(output) != 227 * len(MODULES):
        raise PMO1FeatureError("feature panel cardinality differs")
    return output


def public_stage0_receipt(private_rows: Sequence[Mapping[str, object]]) -> dict[str, object]:
    if len(private_rows) != 227 * len(MODULES):
        raise PMO1FeatureError("feature panel cardinality differs")
    exact_keys = {
        "origin", "module_id", "status", "reference_period", "value",
        "component_identity_hash",
    }
    expected_pairs = {
        (origin.isoformat(), module_id)
        for origin in forecast_origins()
        for module_id in MODULES
    }
    normalized = []
    seen = set()
    for raw in private_rows:
        if not isinstance(raw, Mapping) or set(raw) != exact_keys:
            raise PMO1FeatureError("private row schema differs")
        if any(not isinstance(raw[key], str) for key in ("origin", "module_id", "status")):
            raise PMO1FeatureError("private row identity type differs")
        pair = (raw["origin"], raw["module_id"])
        if pair not in expected_pairs or pair in seen:
            raise PMO1FeatureError("private row origin-module identity differs")
        seen.add(pair)
        status = raw["status"]
        if status not in {"AVAILABLE", "ABSTAIN"}:
            raise PMO1FeatureError("private row status differs")
        item = dict(raw)
        if status == "ABSTAIN":
            if any(item[key] is not None for key in ("reference_period", "value", "component_identity_hash")):
                raise PMO1FeatureError("abstain row payload differs")
        else:
            if (
                not isinstance(item["reference_period"], str)
                or not isinstance(item["component_identity_hash"], str)
                or re.fullmatch(r"[0-9a-f]{64}", item["component_identity_hash"]) is None
            ):
                raise PMO1FeatureError("available row identity differs")
            try:
                raw_value = item["value"]
                if isinstance(raw_value, bool) or not isinstance(raw_value, (str, int, Decimal)):
                    raise ValueError("available row value type differs")
                value_text = str(raw_value)
                if len(value_text) > MAX_RENDERED_CHARACTERS or not value_text.isascii():
                    raise ValueError("available row value length differs")
                decimal = Decimal(value_text)
            except (TypeError, ValueError, InvalidOperation) as exc:
                raise PMO1FeatureError("available row value differs") from exc
            if (
                not decimal.is_finite() or decimal.copy_abs() > MAX_ABS_FEATURE_VALUE
                or len(decimal.as_tuple().digits) > DECIMAL_PRECISION
                or decimal.as_tuple().exponent < MIN_RENDER_EXPONENT
                or decimal.as_tuple().exponent > MAX_RENDER_EXPONENT
            ):
                raise PMO1FeatureError("available row value differs")
            item["value"] = _feature_text(decimal)
        normalized.append(item)
    if seen != expected_pairs:
        raise PMO1FeatureError("private row origin-module coverage differs")
    module_order = {item: index for index, item in enumerate(MODULES)}
    normalized.sort(key=lambda item: (item["origin"], module_order[item["module_id"]]))
    modules = {}
    for module_id in MODULES:
        rows = [item for item in normalized if item["module_id"] == module_id]
        if len(rows) != 227:
            raise PMO1FeatureError("module row count differs")
        available = [item for item in rows if item["status"] == "AVAILABLE"]
        mask = [{"origin": item["origin"], "available": item["status"] == "AVAILABLE"} for item in rows]
        count = len(available)
        modules[module_id] = {
            "available_origins": count,
            "abstain_origins": 227 - count,
            "first_available_origin": available[0]["origin"] if available else None,
            "last_available_origin": available[-1]["origin"] if available else None,
            "availability_mask_sha256": sha256(canonical_bytes(mask)),
            "stage_0_total_origin_floor": count >= MIN_EFFECTIVE_ORIGINS,
            "outer_fold_floor_pending_exact_fold_assignment": True,
            "stage_0_pass": False,
        }
    return {
        "schema_version": "1.0",
        "artifact": "PMO1_feature_stage0_v1_public_receipt",
        "modules": modules,
        "private_feature_panel_sha256": sha256(canonical_bytes(normalized)),
        "forecast_labels_accessed": False,
        "portfolio_outcomes_accessed": False,
        "module_admission": False,
        "active_weight": 0,
    }


__all__ = [
    "MODULES", "PMO1FeatureError", "VintageRow", "construct_private_features",
    "forecast_origins", "normalize_rows", "public_stage0_receipt",
]

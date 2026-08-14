"""Pure authenticated-byte adapter for the canonical strategic return cube."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any, Sequence

from app.fund_policy import canonical_strategic_runtime_v5 as runtime


class CanonicalStrategicPrivateAdapterError(ValueError):
    """The authenticated private panel does not satisfy its exact contract."""


CONTRACT = (
    "docs/fund/canonical-strategic-private-panel-adapter-contract-v3-scientific-decimal-remediation-2026-08-11.json",
    "7662cbe95b97360a390c4ac244f12fd29345d9ca7e197de9d3e65447870c9401",
)
CONTRACT_REVIEW = (
    "docs/fund/canonical-strategic-private-panel-adapter-contract-v3-independent-review-2026-08-11.json",
    "9c86d5b18909179066aac2c8ba694d2fd814a34ca6dca50ce5b1ae8aeeaf90d0",
)
PANEL_SHA256 = runtime.PRIVATE_PANEL_SHA256
LINEAGE_SHA256 = runtime.PRIVATE_LINEAGE_SHA256
OWNER = "pilot_project_owner_personal_fund"
CONSTRUCTION_CONTRACT_SHA256 = "7a1ac9b915807f4af49f48cbd6e725709ad29caf6d32ac3537fbef828e871cee"

PHYSICAL_SLEEVES = (
    "broad_commodities", "cash", "global_equity", "gold",
    "inflation_linked_bonds", "nominal_government_bonds",
)
HEADER = (
    "variant_id", "month",
    *(field for sleeve in PHYSICAL_SLEEVES for field in (f"return_{sleeve}", f"source_date_{sleeve}")),
    "source_kind", "source_date_min", "source_date_max", "source_date_spread_days",
)
SOURCE_KIND_BY_MONTH = {
    month: ("pre_inception_proxy_splice" if month < "2011-06" else "accepted_exact_panel_v2")
    for month in runtime.CANONICAL_MONTHS
}
_DATE_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_DECIMAL_RE = re.compile(r"-?(0|[1-9][0-9]*)(\.[0-9]+)?")
_SCIENTIFIC_RE = re.compile(r"-?(0|[1-9][0-9]*)\.[0-9]+e-0[5-7]")
_INTEGER_RE = re.compile(r"0|[1-9][0-9]*")
_LINEAGE_KEYS = {
    "schema_version", "artifact", "owner_profile_id", "contract_sha256", "panel_sha256",
    "row_count", "variant_count", "months_per_variant", "first_month", "last_month",
    "exact_panel_unchanged_from", "variant_definitions", "bindings", "controls",
}
_CONTROLS = {
    "contains_private_economic_values": True, "variant_selection_performed": False,
    "candidate_admission": False, "allocation": False, "deployment": False,
    "orders": False, "trades": False,
}
EXPECTED_BINDINGS = {
    "FX_sha256": "f83d6a687db723d45588d50a2b2cdf103e8e108660a40dc9808a43e83cd82ca1",
    "exact_panel_v2_sha256": "31d6261b5e949fa2fe198773a7cef4dda5f28ab23be4a4fb1914433e0fecf770",
    "macro_extract_sha256": "bbc9e14e24edc03a9b686b8415ee52ea10776ef5f277c101daf3706e0ee52e1b",
    "market_extract_sha256": "d83d8648400d12b98bbc75eedc69ff35db28e71c12caf68eb070d8e68bf6ae91",
    "issuer_histories": {
        "broad_commodities": {"path": "services/api/.fund-account-truth/pilot_project_owner_personal_fund/issuer-market-data/commodities-ishares-diversified-swap-de-history.csv", "sha256": "46d9bc27e30b3669a20b3b8143a3e6a4c5800a05350eb312659567c7df4b245d", "source_currency": "EUR"},
        "cash": {"path": "services/api/.fund-account-truth/pilot_project_owner_personal_fund/issuer-market-data/cash-xtrackers-eur-overnight-1c-history.csv", "sha256": "ad43e63a9fca1876026c0f589c9f248b96eb8cfbbe0f8f021899c4c905bbad2e", "source_currency": "EUR"},
        "global_equity": {"path": "services/api/.fund-account-truth/pilot_project_owner_personal_fund/issuer-market-data/global-equity-spdr-acwi-imi-acc-history.csv", "sha256": "d2613992ae84ba58f586c1aa7182697cc4f290dc1136556b7c514e8439fe0f5b", "source_currency": "USD"},
        "gold": {"path": "services/api/.fund-account-truth/pilot_project_owner_personal_fund/issuer-market-data/gold-ishares-physical-gold-etc-history.csv", "sha256": "af8d7ec8a2cac3e8cf19d00cddede5dde59cb8c7b7d6b67362d659d95622c7d5", "source_currency": "USD"},
        "inflation_linked_bonds": {"path": "services/api/.fund-account-truth/pilot_project_owner_personal_fund/issuer-market-data/inflation-bonds-ishares-eur-linked-history.csv", "sha256": "57826ad350eab0e7bf3c73e5c8a77586665e279881667935aa23eed52f1f20b3", "source_currency": "EUR"},
        "nominal_government_bonds": {"path": "services/api/.fund-account-truth/pilot_project_owner_personal_fund/issuer-market-data/nominal-government-bonds-ishares-core-eur-history.csv", "sha256": "df48adfd392e8036565220766b62a8336ee97454afb815a1c8120dfe5a825eed", "source_currency": "EUR"},
    },
}
_EQUITY_WEIGHTS = {
    "eq_55_35_10": {"EEM": 0.1, "EFA": 0.35, "SPY": 0.55},
    "eq_65_25_10": {"EEM": 0.1, "EFA": 0.25, "SPY": 0.65},
    "eq_45_45_10": {"EEM": 0.1, "EFA": 0.45, "SPY": 0.45},
    "eq_50_30_20": {"EEM": 0.2, "EFA": 0.3, "SPY": 0.5},
    "eq_60_40_00": {"EEM": 0.0, "EFA": 0.4, "SPY": 0.6},
}
_GOLD_ADJUSTMENTS = {"gold_base": 0.0, "gold_minus_50bp": -0.0004166666666666667, "gold_plus_50bp": 0.0004166666666666667}
_COUNTRY_WEIGHTS = {
    "DE_NL_IT_equal": {"DE": 0.3333333333333333, "IT": 0.3333333333333333, "NL": 0.3333333333333333},
    "DE_NL_core": {"DE": 0.5, "IT": 0.0, "NL": 0.5},
    "DE_NL_IT_stress": {"DE": 0.25, "IT": 0.5, "NL": 0.25},
}


def expected_variant_definitions() -> list[dict[str, Any]]:
    output = []
    for variant_id in runtime.CANONICAL_VARIANT_IDS:
        equity, gold, bond = variant_id.split("__", 2)
        match = re.fullmatch(r"bond_D([579])_(.+)", bond)
        _require(match is not None and match.group(2) in _COUNTRY_WEIGHTS, "runtime variant identity differs")
        output.append({
            "bond_country_weights": _COUNTRY_WEIGHTS[match.group(2)],
            "bond_duration": int(match.group(1)),
            "equity_weights": _EQUITY_WEIGHTS[equity],
            "gold_monthly_adjustment": _GOLD_ADJUSTMENTS[gold],
            "variant_id": variant_id,
        })
    return output


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise CanonicalStrategicPrivateAdapterError(message)


def _sha256(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _date(raw: str) -> date:
    _require(isinstance(raw, str) and _DATE_RE.fullmatch(raw) is not None, "source date grammar differs")
    try:
        parsed = date.fromisoformat(raw)
    except ValueError as exc:
        raise CanonicalStrategicPrivateAdapterError("source date is invalid") from exc
    _require(parsed.isoformat() == raw, "source date is noncanonical")
    return parsed


def _return(raw: str) -> str:
    _require(isinstance(raw, str) and (_DECIMAL_RE.fullmatch(raw) is not None or _SCIENTIFIC_RE.fullmatch(raw) is not None), "return decimal grammar differs")
    try:
        value = Decimal(raw)
    except InvalidOperation as exc:
        raise CanonicalStrategicPrivateAdapterError("return decimal differs") from exc
    _require(value.is_finite() and value > Decimal("-1"), "return must be finite and greater than minus one")
    return raw


def _parse_csv_cube(
    panel_bytes: bytes,
    expected_variants: Sequence[str],
    expected_months: Sequence[str],
) -> list[list[list[str]]]:
    try:
        text = panel_bytes.decode("ascii")
    except UnicodeDecodeError as exc:
        raise CanonicalStrategicPrivateAdapterError("panel is not ASCII CSV") from exc
    _require("\x00" not in text and "\r" not in text and text.endswith("\n") and not text.endswith("\n\n"), "panel encoding or terminal newline differs")
    reader = csv.reader(io.StringIO(text, newline=""), strict=True)
    try:
        header = tuple(next(reader))
    except (StopIteration, csv.Error) as exc:
        raise CanonicalStrategicPrivateAdapterError("panel header is unavailable") from exc
    _require(header == HEADER, "panel header or column order differs")
    sleeve_index = {sleeve: PHYSICAL_SLEEVES.index(sleeve) for sleeve in runtime.SOURCE_SLEEVES}
    output: list[list[list[str]]] = []
    row_number = 0
    try:
        for variant_index, expected_variant in enumerate(expected_variants):
            variant_rows: list[list[str]] = []
            for expected_month in expected_months:
                try:
                    row = next(reader)
                except StopIteration as exc:
                    raise CanonicalStrategicPrivateAdapterError("panel has missing rows") from exc
                row_number += 1
                _require(len(row) == len(HEADER), "panel row width differs")
                _require(all(value != "" and len(value) <= 64 and value.isascii() for value in row), "panel field length or encoding differs")
                _require(row[0] == expected_variant and row[1] == expected_month, "panel identity, order, duplicate, or month universe differs")
                physical_returns: list[str] = []
                source_dates: list[date] = []
                for physical_index, _sleeve in enumerate(PHYSICAL_SLEEVES):
                    physical_returns.append(_return(row[2 + physical_index * 2]))
                    source_dates.append(_date(row[3 + physical_index * 2]))
                _require(row[14] == SOURCE_KIND_BY_MONTH.get(expected_month), "source kind transition differs")
                minimum, maximum = min(source_dates), max(source_dates)
                _require(_date(row[15]) == minimum and _date(row[16]) == maximum, "source date bounds differ")
                _require(_INTEGER_RE.fullmatch(row[17]) is not None, "source date spread grammar differs")
                _require(int(row[17]) == (maximum - minimum).days, "source date spread differs")
                variant_rows.append([physical_returns[sleeve_index[sleeve]] for sleeve in runtime.SOURCE_SLEEVES])
            output.append(variant_rows)
        try:
            extra = next(reader)
        except StopIteration:
            extra = None
        _require(extra is None, "panel has extra rows")
    except csv.Error as exc:
        raise CanonicalStrategicPrivateAdapterError("panel CSV grammar differs") from exc
    _require(row_number == len(expected_variants) * len(expected_months), "panel row count differs")
    return output


def _validate_lineage(lineage_bytes: bytes) -> dict[str, Any]:
    _require(_sha256(lineage_bytes) == LINEAGE_SHA256, "private lineage hash differs")
    try:
        def unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
            result: dict[str, Any] = {}
            for key, value in pairs:
                _require(key not in result, "private lineage has duplicate keys")
                result[key] = value
            return result

        lineage = json.loads(lineage_bytes, object_pairs_hook=unique_object)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise CanonicalStrategicPrivateAdapterError("private lineage is not JSON") from exc
    _require(type(lineage) is dict and set(lineage) == _LINEAGE_KEYS, "private lineage schema differs")
    _require(
        lineage["schema_version"] == "1.0"
        and lineage["artifact"] == "private_extended_EUR_outcome_panels_v1"
        and lineage["owner_profile_id"] == OWNER
        and lineage["contract_sha256"] == CONSTRUCTION_CONTRACT_SHA256
        and lineage["panel_sha256"] == PANEL_SHA256
        and lineage["row_count"] == 30645
        and lineage["variant_count"] == 135
        and lineage["months_per_variant"] == 227
        and lineage["first_month"] == "2007-09"
        and lineage["last_month"] == "2026-07"
        and lineage["exact_panel_unchanged_from"] == "2011-06"
        and lineage["controls"] == _CONTROLS
        and lineage["bindings"] == EXPECTED_BINDINGS,
        "private lineage identity or controls differ",
    )
    _require(lineage["variant_definitions"] == expected_variant_definitions(), "private lineage variant definitions differ")
    canonical = json.dumps(lineage, allow_nan=False, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("ascii") + b"\n"
    _require(lineage_bytes == canonical, "private lineage serialization differs")
    return lineage


def adapt_authenticated_private_panel(panel_bytes: bytes, lineage_bytes: bytes) -> runtime.AdaptedPanel:
    """Authenticate exact private bytes and construct only the runtime input cube."""

    _require(type(panel_bytes) is bytes and type(lineage_bytes) is bytes, "private inputs must be exact bytes")
    _require(_sha256(panel_bytes) == PANEL_SHA256, "private panel hash differs")
    _validate_lineage(lineage_bytes)
    returns = _parse_csv_cube(panel_bytes, runtime.CANONICAL_VARIANT_IDS, runtime.CANONICAL_MONTHS)
    payload = {
        "schema_version": "5.0",
        "artifact": "canonical_strategic_runtime_v5_value_blind_input",
        "dataset_kind": "value_blind_canonical_panel",
        "protocol_hashes": runtime.PROTOCOL_HASHES,
        "panel_sha256": PANEL_SHA256,
        "lineage_sha256": LINEAGE_SHA256,
        "variant_ids": list(runtime.CANONICAL_VARIANT_IDS),
        "months": list(runtime.CANONICAL_MONTHS),
        "source_sleeve_order": list(runtime.SOURCE_SLEEVES),
        "returns": returns,
    }
    return runtime.adapt_value_blind_panel(payload)


__all__ = (
    "CONTRACT", "CONTRACT_REVIEW", "CanonicalStrategicPrivateAdapterError",
    "adapt_authenticated_private_panel",
)

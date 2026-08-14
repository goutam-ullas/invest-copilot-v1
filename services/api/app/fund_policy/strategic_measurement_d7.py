"""Unavailable-aware D7 scoreboard schemas and pure assembly kernels."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import math
from pathlib import Path
import re
from typing import Any, Mapping, Sequence


DESIGN_SHA256 = "befa1b8fe0cb88361a5eac6ff1152b82d69d4f47a5ef07b077cb363a1110dbc1"
IDENTITY_RESOLUTION_SHA256 = "23c1d1a1a1e32ce5e98a765cbf7615521f08a9d4f83833673bc5ce8f4c636972"
LAYER_ORDER = ("L0", "L1", "L2", "L3", "L4", "decision")
OWNER_SENSITIVITY_ORDER = (
    "provisional_box3_owner_cost_eur",
    "retained_reserve_opportunity_cost",
)
POWER_CAVEATS = (
    "multiple_comparisons",
    "serial_dependence",
    "changing_regimes",
    "benchmark_estimation_error",
    "survivorship_risk",
    "slow_horizon_claims_not_inferable",
)
UNAVAILABLE_REASONS = (
    "private_values_not_authorized",
    "measurement_value_not_supplied",
    "instrument_not_admitted",
    "total_return_series_not_admitted",
    "context_index_identifier_unresolved",
    "eur_fx_source_not_admitted",
    "d3_cost_evidence_incomplete",
    "corporate_action_unresolved",
    "policy_not_selected",
    "decision_not_taken",
    "decision_interval_incomplete",
    "admissible_alternative_set_unfrozen",
    "insufficient_common_months",
    "data_lineage_not_admitted",
)


class StrategicMeasurementD7Error(ValueError):
    pass


@dataclass(frozen=True)
class MetricSpec:
    metric_id: str
    unit: str
    basis: str
    return_convention: str
    cost_treatment: str
    minimum_observations: int = 1
    maximum_observations: int | None = None
    minimum_value: float | None = None


LAYER_SPECS = {
    "L0": MetricSpec(
        "starting_account_net_eur_total_return", "decimal_return", "net_implementation_costs_pre_owner_tax",
        "monthly_total_return_eur", "actual_account_costs_once_owner_tax_excluded",
    ),
    "L1": MetricSpec(
        "world_equity_net_eur_total_return", "decimal_return", "net_implementation_costs_pre_owner_tax",
        "monthly_total_return_eur", "instrument_costs_once_owner_tax_excluded",
    ),
    "L2": MetricSpec(
        "balanced_60_40_net_eur_total_return", "decimal_return", "net_implementation_costs_pre_owner_tax",
        "monthly_total_return_eur", "instrument_costs_once_owner_tax_excluded",
    ),
    "L3": MetricSpec(
        "incremental_implementation_cost_bps", "basis_points", "implementation_cost_only",
        "period_incremental_cost_bps", "implementation_cost_only_no_return", minimum_value=0.0,
    ),
    "L4": MetricSpec(
        "realized_minus_policy_return", "decimal_return", "net_implementation_costs_pre_owner_tax",
        "period_return_difference_eur", "implementation_costs_once_owner_tax_excluded",
    ),
    "decision": MetricSpec(
        "allocation_regret_percentage_points", "percentage_points",
        "net_implementation_costs_pre_owner_tax", "period_cumulative_regret_percentage_points",
        "implementation_costs_once_owner_tax_excluded", maximum_observations=12,
        minimum_value=0.0,
    ),
}
CONTEXT_SPEC = MetricSpec(
    "volatility_matched_sp500_net_eur_return",
    "decimal_return",
    "context_only_net_implementation_costs_pre_owner_tax",
    "monthly_total_return_eur_volatility_matched",
    "instrument_costs_once_owner_tax_excluded",
    minimum_observations=24,
)
OWNER_SENSITIVITY_SPECS = {
    "provisional_box3_owner_cost_eur": MetricSpec(
        "provisional_box3_owner_cost_eur", "EUR", "external_owner_cost_not_deducted_from_returns",
        "point_in_time_owner_cost_eur", "external_owner_tax_not_in_fund_return",
        minimum_value=0.0,
    ),
    "retained_reserve_opportunity_cost": MetricSpec(
        "retained_reserve_opportunity_cost", "decimal_return", "in_mandate_opportunity_cost_not_tax",
        "period_return_difference_eur", "reserve_opportunity_cost_not_tax",
    ),
}


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise StrategicMeasurementD7Error(message)


def _exact_keys(record: Mapping[str, Any], expected: set[str], message: str) -> None:
    _require(set(record) == expected, message)


def _reason_list(reasons: Sequence[str]) -> list[str]:
    _require(not isinstance(reasons, (str, bytes)) and bool(reasons), "unavailable reasons differ")
    _require(all(isinstance(reason, str) and reason in UNAVAILABLE_REASONS for reason in reasons), "unavailable reason is unknown")
    _require(len(set(reasons)) == len(reasons), "unavailable reason is duplicated")
    order = {reason: index for index, reason in enumerate(UNAVAILABLE_REASONS)}
    return sorted(reasons, key=order.__getitem__)


def unavailable_metric(metric_id: str, reasons: Sequence[str]) -> dict[str, Any]:
    _require(isinstance(metric_id, str) and bool(metric_id), "metric identity differs")
    return {
        "metric_id": metric_id,
        "status": "unavailable",
        "unavailable_reasons": _reason_list(reasons),
    }


def available_metric(
    metric_id: str,
    value: float,
    observation_count: int,
    lineage_ids: Sequence[str],
    admission_path: str,
    admission_artifact_sha256: str,
) -> dict[str, Any]:
    _require(isinstance(metric_id, str) and bool(metric_id), "metric identity differs")
    _require(not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(float(value)), "metric value differs")
    _require(type(observation_count) is int and observation_count > 0, "observation count differs")
    _require(not isinstance(lineage_ids, (str, bytes)) and bool(lineage_ids), "metric lineage differs")
    _require(all(isinstance(item, str) and bool(item) for item in lineage_ids), "metric lineage differs")
    _require(len(set(lineage_ids)) == len(lineage_ids), "metric lineage is duplicated")
    _require(isinstance(admission_path, str) and bool(admission_path), "input admission path differs")
    _require(isinstance(admission_artifact_sha256, str) and re.fullmatch(r"[0-9a-f]{64}", admission_artifact_sha256) is not None, "input admission hash differs")
    return {
        "metric_id": metric_id,
        "status": "available",
        "value": float(value),
        "observation_count": observation_count,
        "lineage_ids": list(lineage_ids),
        "admission_path": admission_path,
        "admission_artifact_sha256": admission_artifact_sha256,
    }


def metric_payload_sha256(
    metric_id: str,
    value: float,
    observation_count: int,
    lineage_ids: Sequence[str],
) -> str:
    payload = {
        "lineage_ids": list(lineage_ids),
        "metric_id": metric_id,
        "observation_count": observation_count,
        "value": float(value),
    }
    try:
        encoded = json.dumps(
            payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False,
        ).encode("ascii") + b"\n"
    except (TypeError, ValueError, UnicodeEncodeError) as exc:
        raise StrategicMeasurementD7Error("metric payload differs") from exc
    return hashlib.sha256(encoded).hexdigest()


def _load_json_object(path: Path, maximum_bytes: int = 65_536) -> tuple[dict[str, Any], bytes]:
    _require(path.is_file() and not path.is_symlink(), "input admission artifact is missing")
    raw = path.read_bytes()
    _require(0 < len(raw) <= maximum_bytes, "input admission artifact size differs")

    def no_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                raise StrategicMeasurementD7Error("input admission artifact has duplicate keys")
            result[key] = value
        return result

    try:
        parsed = json.loads(raw.decode("utf-8"), object_pairs_hook=no_duplicates)
    except StrategicMeasurementD7Error:
        raise
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise StrategicMeasurementD7Error("input admission artifact is invalid") from exc
    _require(isinstance(parsed, dict), "input admission artifact is invalid")
    return parsed, raw


def _month_ordinal(value: Any) -> int:
    _require(isinstance(value, str) and re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", value) is not None, "input admission period differs")
    year, month = (int(part) for part in value.split("-"))
    return year * 12 + month - 1


def _verify_input_admission(
    record: Mapping[str, Any],
    spec: MetricSpec,
    subject_id: str,
    as_of_month: str,
    trusted_admissions: Mapping[str, str] | None,
) -> dict[str, Any]:
    expected_hash = record["admission_artifact_sha256"]
    _require(isinstance(trusted_admissions, Mapping), "input admission trust root is missing")
    _require(
        trusted_admissions.get(record["admission_path"]) == expected_hash,
        "input admission is not present in the trusted exact-hash set",
    )
    admission, raw = _load_json_object(Path(record["admission_path"]))
    _require(hashlib.sha256(raw).hexdigest() == expected_hash, "input admission artifact hash mismatch")
    _exact_keys(
        admission,
        {
            "schema_version", "artifact", "status", "admitted", "metric_payload_sha256",
            "identity", "eur_basis", "period", "return_convention", "cost_treatment",
            "source_artifact", "authority",
        },
        "input admission artifact schema differs",
    )
    _require(admission["schema_version"] == "1.0" and admission["artifact"] == "d7_input_admission", "input admission artifact identity differs")
    _require(admission["status"] == "accepted" and admission["admitted"] is True, "input admission is not accepted")
    _require(isinstance(admission["identity"], Mapping), "input admission identity schema differs")
    _exact_keys(admission["identity"], {"metric_id", "subject_id", "source_identity"}, "input admission identity schema differs")
    _require(
        admission["identity"]["metric_id"] == spec.metric_id
        and admission["identity"]["subject_id"] == subject_id
        and isinstance(admission["identity"]["source_identity"], str)
        and bool(admission["identity"]["source_identity"]),
        "input admission metric identity differs",
    )
    payload_hash = metric_payload_sha256(
        record["metric_id"], record["value"], record["observation_count"], record["lineage_ids"],
    )
    _require(admission["metric_payload_sha256"] == payload_hash, "input admission metric payload hash mismatch")
    _require(admission["eur_basis"] == "EUR", "input admission EUR basis differs")
    _require(isinstance(admission["period"], Mapping), "input admission period schema differs")
    _exact_keys(admission["period"], {"start_month", "end_month", "observation_count"}, "input admission period schema differs")
    start = _month_ordinal(admission["period"]["start_month"])
    end = _month_ordinal(admission["period"]["end_month"])
    _require(
        end >= start
        and type(admission["period"]["observation_count"]) is int
        and end - start + 1 == record["observation_count"]
        and admission["period"]["observation_count"] == record["observation_count"]
        and admission["period"]["end_month"] == as_of_month,
        "input admission period differs",
    )
    _require(admission["return_convention"] == spec.return_convention, "input admission return convention differs")
    _require(admission["cost_treatment"] == spec.cost_treatment, "input admission cost treatment differs")
    _require(isinstance(admission["source_artifact"], Mapping), "input admission source artifact schema differs")
    _exact_keys(admission["source_artifact"], {"artifact_id", "sha256"}, "input admission source artifact schema differs")
    _require(
        isinstance(admission["source_artifact"]["artifact_id"], str)
        and bool(admission["source_artifact"]["artifact_id"])
        and isinstance(admission["source_artifact"]["sha256"], str)
        and re.fullmatch(r"[0-9a-f]{64}", admission["source_artifact"]["sha256"]) is not None,
        "input admission source artifact hash differs",
    )
    _require(isinstance(admission["authority"], Mapping), "input admission authority schema differs")
    _exact_keys(admission["authority"], {"ranking", "allocation", "deployment", "orders", "trades"}, "input admission authority schema differs")
    _require(all(admission["authority"][key] is False for key in admission["authority"]), "input admission authority differs")
    return {
        "path": record["admission_path"],
        "sha256": expected_hash,
        "source_artifact_id": admission["source_artifact"]["artifact_id"],
        "source_artifact_sha256": admission["source_artifact"]["sha256"],
        "metric_payload_sha256": payload_hash,
        "period": dict(admission["period"]),
        "return_convention": spec.return_convention,
        "cost_treatment": spec.cost_treatment,
        "eur_basis": "EUR",
    }


def validate_metric(
    record: Mapping[str, Any],
    spec: MetricSpec,
    *,
    subject_id: str | None = None,
    as_of_month: str | None = None,
    trusted_admissions: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    _require(isinstance(record, Mapping), "metric record differs")
    status = record.get("status")
    _require(record.get("metric_id") == spec.metric_id, "metric identity differs")
    if status == "unavailable":
        _exact_keys(record, {"metric_id", "status", "unavailable_reasons"}, "unavailable metric schema differs")
        return {
            "metric_id": spec.metric_id,
            "status": "unavailable",
            "unit": spec.unit,
            "basis": spec.basis,
            "unavailable_reasons": _reason_list(record["unavailable_reasons"]),
            "power": {
                "status": "unavailable",
                "observation_count": 0,
                "caveats": ["metric_unavailable_not_zero", *POWER_CAVEATS],
            },
        }
    _require(status == "available", "metric status differs")
    _exact_keys(
        record,
        {
            "metric_id", "status", "value", "observation_count", "lineage_ids",
            "admission_path", "admission_artifact_sha256",
        },
        "available metric schema differs",
    )
    _require(isinstance(subject_id, str) and bool(subject_id), "available metric subject admission is missing")
    _require(isinstance(as_of_month, str), "available metric period admission is missing")
    canonical = available_metric(
        spec.metric_id,
        record["value"],
        record["observation_count"],
        record["lineage_ids"],
        record["admission_path"],
        record["admission_artifact_sha256"],
    )
    count = canonical["observation_count"]
    _require(
        spec.minimum_value is None or canonical["value"] >= spec.minimum_value,
        "metric value is below its permitted floor",
    )
    _require(count >= spec.minimum_observations, "metric has insufficient observations")
    _require(spec.maximum_observations is None or count <= spec.maximum_observations, "metric observation interval differs")
    input_admission = _verify_input_admission(
        canonical, spec, subject_id, as_of_month, trusted_admissions
    )
    result = {
        **canonical,
        "unit": spec.unit,
        "basis": spec.basis,
        "input_admission": input_admission,
        "power": {
            "status": "low_power" if count < 36 else "standard",
            "observation_count": count,
            "caveats": list(POWER_CAVEATS),
        },
    }
    if spec.metric_id == "allocation_regret_percentage_points":
        result["eur_per_eur_100k_starting_wealth"] = canonical["value"] * 1_000.0
    return result


def build_scoreboard(
    subject_id: str,
    as_of_month: str,
    layers: Mapping[str, Mapping[str, Any]],
    context: Mapping[str, Any],
    owner_sensitivities: Mapping[str, Mapping[str, Any]],
    *,
    trusted_admissions: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    _require(isinstance(subject_id, str) and bool(subject_id) and "," not in subject_id, "scoreboard subject differs")
    _require(isinstance(as_of_month, str) and re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", as_of_month) is not None, "scoreboard month differs")
    _require(isinstance(layers, Mapping) and set(layers) == set(LAYER_ORDER), "scoreboard layer set differs")
    _require(isinstance(owner_sensitivities, Mapping) and set(owner_sensitivities) == set(OWNER_SENSITIVITY_ORDER), "owner sensitivity set differs")
    canonical_layers = [
        {
            "layer_id": layer_id,
            "metric": validate_metric(
                layers[layer_id], LAYER_SPECS[layer_id], subject_id=subject_id, as_of_month=as_of_month,
                trusted_admissions=trusted_admissions,
            ),
        }
        for layer_id in LAYER_ORDER
    ]
    canonical_sensitivities = [
        validate_metric(
            owner_sensitivities[metric_id], OWNER_SENSITIVITY_SPECS[metric_id],
            subject_id=subject_id, as_of_month=as_of_month,
            trusted_admissions=trusted_admissions,
        )
        for metric_id in OWNER_SENSITIVITY_ORDER
    ]
    canonical_context = validate_metric(
        context, CONTEXT_SPEC, subject_id=subject_id, as_of_month=as_of_month,
        trusted_admissions=trusted_admissions,
    )
    all_metrics = [row["metric"] for row in canonical_layers] + [canonical_context, *canonical_sensitivities]
    available_count = sum(metric["status"] == "available" for metric in all_metrics)
    _require(all("input_admission" in metric for metric in all_metrics if metric["status"] == "available"), "available metric admission is unverified")
    return {
        "schema_version": "1.0",
        "status": "d7_unavailable_aware_scoreboard_foundation",
        "subject_id": subject_id,
        "as_of_month": as_of_month,
        "reporting_currency": "EUR",
        "layers": canonical_layers,
        "context": canonical_context,
        "owner_sensitivities": canonical_sensitivities,
        "separation_controls": {
            "enforcement": "closed_metric_registry_and_verified_input_admissions",
            "verified_available_metric_count": available_count,
            "fund_metrics_pre_owner_tax": True,
            "implementation_costs_counted_once": True,
            "provisional_box3_external_to_mandate": True,
            "retained_reserve_opportunity_cost_is_not_tax": True,
            "after_tax_return_present": False,
        },
        "ranking": {"authorized": False, "performed": False, "missing_values_imputed": False},
        "portfolio_authority": "none",
    }


def current_unavailable_foundation(as_of_month: str = "2026-08") -> dict[str, Any]:
    layers = {
        "L0": unavailable_metric(LAYER_SPECS["L0"].metric_id, ["private_values_not_authorized"]),
        "L1": unavailable_metric(LAYER_SPECS["L1"].metric_id, ["instrument_not_admitted", "total_return_series_not_admitted"]),
        "L2": unavailable_metric(LAYER_SPECS["L2"].metric_id, ["instrument_not_admitted", "total_return_series_not_admitted"]),
        "L3": unavailable_metric(LAYER_SPECS["L3"].metric_id, ["d3_cost_evidence_incomplete"]),
        "L4": unavailable_metric(LAYER_SPECS["L4"].metric_id, ["policy_not_selected"]),
        "decision": unavailable_metric(
            LAYER_SPECS["decision"].metric_id,
            ["decision_not_taken", "decision_interval_incomplete", "admissible_alternative_set_unfrozen"],
        ),
    }
    context = unavailable_metric(
        CONTEXT_SPEC.metric_id,
        [
            "context_index_identifier_unresolved",
            "total_return_series_not_admitted",
            "eur_fx_source_not_admitted",
            "insufficient_common_months",
        ],
    )
    sensitivities = {
        metric_id: unavailable_metric(metric_id, ["measurement_value_not_supplied"])
        for metric_id in OWNER_SENSITIVITY_ORDER
    }
    return build_scoreboard("D7_FOUNDATION_NO_CANDIDATE", as_of_month, layers, context, sensitivities)


__all__ = (
    "CONTEXT_SPEC",
    "DESIGN_SHA256",
    "IDENTITY_RESOLUTION_SHA256",
    "LAYER_ORDER",
    "LAYER_SPECS",
    "MetricSpec",
    "OWNER_SENSITIVITY_ORDER",
    "OWNER_SENSITIVITY_SPECS",
    "POWER_CAVEATS",
    "StrategicMeasurementD7Error",
    "UNAVAILABLE_REASONS",
    "available_metric",
    "build_scoreboard",
    "current_unavailable_foundation",
    "metric_payload_sha256",
    "unavailable_metric",
    "validate_metric",
)

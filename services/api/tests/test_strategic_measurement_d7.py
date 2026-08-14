from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path

import pytest

from app.fund_policy import strategic_measurement_d7 as d7


SUBJECT = "single_subject"
AS_OF = "2026-08"
ZERO_HASH = "0" * 64


def unavailable_layers():
    return {
        layer_id: d7.unavailable_metric(spec.metric_id, ["measurement_value_not_supplied"])
        for layer_id, spec in d7.LAYER_SPECS.items()
    }


def unavailable_sensitivities():
    return {
        metric_id: d7.unavailable_metric(metric_id, ["measurement_value_not_supplied"])
        for metric_id in d7.OWNER_SENSITIVITY_ORDER
    }


def shift_month(value: str, offset: int) -> str:
    year, month = (int(part) for part in value.split("-"))
    ordinal = year * 12 + month - 1 + offset
    return f"{ordinal // 12:04d}-{ordinal % 12 + 1:02d}"


def write_admitted_metric(
    tmp_path: Path,
    spec: d7.MetricSpec,
    value: float,
    count: int,
    *,
    subject: str = SUBJECT,
    as_of: str = AS_OF,
    name: str | None = None,
    mutate=None,
):
    lineage = [f"lineage:{spec.metric_id}"]
    admission = {
        "schema_version": "1.0",
        "artifact": "d7_input_admission",
        "status": "accepted",
        "admitted": True,
        "metric_payload_sha256": d7.metric_payload_sha256(spec.metric_id, value, count, lineage),
        "identity": {
            "metric_id": spec.metric_id,
            "subject_id": subject,
            "source_identity": f"synthetic:{spec.metric_id}",
        },
        "eur_basis": "EUR",
        "period": {
            "start_month": shift_month(as_of, 1 - count),
            "end_month": as_of,
            "observation_count": count,
        },
        "return_convention": spec.return_convention,
        "cost_treatment": spec.cost_treatment,
        "source_artifact": {"artifact_id": "synthetic_source", "sha256": "a" * 64},
        "authority": {"ranking": False, "allocation": False, "deployment": False, "orders": False, "trades": False},
    }
    if mutate is not None:
        mutate(admission)
    raw = json.dumps(admission, sort_keys=True, separators=(",", ":")).encode("ascii") + b"\n"
    path = tmp_path / (name or f"{spec.metric_id}.json")
    path.write_bytes(raw)
    return d7.available_metric(
        spec.metric_id,
        value,
        count,
        lineage,
        str(path),
        hashlib.sha256(raw).hexdigest(),
    )


def trusted(*records):
    return {
        record["admission_path"]: record["admission_artifact_sha256"]
        for record in records
    }


def test_current_foundation_needs_no_admission_and_keeps_unavailable_not_zero():
    result = d7.current_unavailable_foundation()
    assert [row["layer_id"] for row in result["layers"]] == list(d7.LAYER_ORDER)
    assert all(row["metric"]["status"] == "unavailable" for row in result["layers"])
    assert all("value" not in row["metric"] and "input_admission" not in row["metric"] for row in result["layers"])
    assert result["separation_controls"]["verified_available_metric_count"] == 0
    assert result["ranking"] == {"authorized": False, "performed": False, "missing_values_imputed": False}
    assert result["portfolio_authority"] == "none"


def test_admitted_available_metric_derives_power_and_preserves_verified_semantics(tmp_path):
    layers = unavailable_layers()
    layers["L1"] = write_admitted_metric(tmp_path, d7.LAYER_SPECS["L1"], 0.031, 24)
    result = d7.build_scoreboard(
        SUBJECT,
        AS_OF,
        layers,
        d7.unavailable_metric(d7.CONTEXT_SPEC.metric_id, ["insufficient_common_months"]),
        unavailable_sensitivities(),
        trusted_admissions=trusted(layers["L1"]),
    )
    metric = result["layers"][1]["metric"]
    assert metric["value"] == 0.031
    assert metric["basis"] == "net_implementation_costs_pre_owner_tax"
    assert metric["input_admission"]["eur_basis"] == "EUR"
    assert metric["input_admission"]["return_convention"] == d7.LAYER_SPECS["L1"].return_convention
    assert metric["input_admission"]["cost_treatment"] == d7.LAYER_SPECS["L1"].cost_treatment
    assert metric["power"]["status"] == "low_power"
    assert result["separation_controls"]["verified_available_metric_count"] == 1


def test_retained_reserve_opportunity_cost_accepts_both_signs_with_admission(tmp_path):
    spec = d7.OWNER_SENSITIVITY_SPECS["retained_reserve_opportunity_cost"]
    negative = write_admitted_metric(tmp_path, spec, -0.0025, 24, name="negative.json")
    positive = write_admitted_metric(tmp_path, spec, 0.003, 24, name="positive.json")
    negative_result = d7.validate_metric(
        negative, spec, subject_id=SUBJECT, as_of_month=AS_OF,
        trusted_admissions=trusted(negative),
    )
    positive_result = d7.validate_metric(
        positive, spec, subject_id=SUBJECT, as_of_month=AS_OF,
        trusted_admissions=trusted(positive),
    )
    assert negative_result["value"] == -0.0025
    assert positive_result["value"] == 0.003
    assert spec.minimum_value is None


def test_cost_regret_and_owner_tax_retain_valid_nonnegative_floors(tmp_path):
    for index, spec in enumerate((
        d7.LAYER_SPECS["L3"],
        d7.LAYER_SPECS["decision"],
        d7.OWNER_SENSITIVITY_SPECS["provisional_box3_owner_cost_eur"],
    )):
        record = write_admitted_metric(tmp_path, spec, -0.01, 1, name=f"floor-{index}.json")
        with pytest.raises(d7.StrategicMeasurementD7Error, match="floor"):
            d7.validate_metric(
                record, spec, subject_id=SUBJECT, as_of_month=AS_OF,
                trusted_admissions=trusted(record),
            )


def test_missing_admission_artifact_is_rejected(tmp_path):
    record = write_admitted_metric(tmp_path, d7.LAYER_SPECS["L0"], 0.02, 12)
    Path(record["admission_path"]).unlink()
    with pytest.raises(d7.StrategicMeasurementD7Error, match="missing"):
        d7.validate_metric(
            record, d7.LAYER_SPECS["L0"], subject_id=SUBJECT, as_of_month=AS_OF,
            trusted_admissions=trusted(record),
        )


def test_false_admission_is_rejected(tmp_path):
    record = write_admitted_metric(
        tmp_path, d7.LAYER_SPECS["L0"], 0.02, 12,
        mutate=lambda artifact: artifact.update(admitted=False),
    )
    with pytest.raises(d7.StrategicMeasurementD7Error, match="not accepted"):
        d7.validate_metric(
            record, d7.LAYER_SPECS["L0"], subject_id=SUBJECT, as_of_month=AS_OF,
            trusted_admissions=trusted(record),
        )


def test_admission_artifact_hash_mismatch_is_rejected(tmp_path):
    record = write_admitted_metric(tmp_path, d7.LAYER_SPECS["L0"], 0.02, 12)
    record["admission_artifact_sha256"] = ZERO_HASH
    with pytest.raises(d7.StrategicMeasurementD7Error, match="artifact hash mismatch"):
        d7.validate_metric(
            record, d7.LAYER_SPECS["L0"], subject_id=SUBJECT, as_of_month=AS_OF,
            trusted_admissions=trusted(record),
        )


def test_metric_payload_hash_mismatch_is_rejected(tmp_path):
    record = write_admitted_metric(
        tmp_path, d7.LAYER_SPECS["L0"], 0.02, 12,
        mutate=lambda artifact: artifact.update(metric_payload_sha256=ZERO_HASH),
    )
    with pytest.raises(d7.StrategicMeasurementD7Error, match="payload hash mismatch"):
        d7.validate_metric(
            record, d7.LAYER_SPECS["L0"], subject_id=SUBJECT, as_of_month=AS_OF,
            trusted_admissions=trusted(record),
        )


def test_wrong_metric_admission_is_rejected(tmp_path):
    def wrong_metric(artifact):
        artifact["identity"]["metric_id"] = d7.LAYER_SPECS["L2"].metric_id

    record = write_admitted_metric(tmp_path, d7.LAYER_SPECS["L1"], 0.02, 12, mutate=wrong_metric)
    with pytest.raises(d7.StrategicMeasurementD7Error, match="metric identity"):
        d7.validate_metric(
            record, d7.LAYER_SPECS["L1"], subject_id=SUBJECT, as_of_month=AS_OF,
            trusted_admissions=trusted(record),
        )


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda artifact: artifact.update(eur_basis="USD"), "EUR basis"),
        (lambda artifact: artifact["period"].update(end_month="2026-07"), "period"),
        (lambda artifact: artifact.update(return_convention="gross_price_return"), "return convention"),
        (lambda artifact: artifact.update(cost_treatment="costs_ignored"), "cost treatment"),
        (lambda artifact: artifact["source_artifact"].update(sha256="bad"), "source artifact hash"),
        (lambda artifact: artifact["identity"].update(subject_id="wrong_subject"), "metric identity"),
        (lambda artifact: artifact["authority"].update(ranking=True), "authority"),
    ],
)
def test_admission_must_bind_eur_period_return_cost_and_source_hash(tmp_path, mutate, message):
    record = write_admitted_metric(tmp_path, d7.LAYER_SPECS["L0"], 0.02, 12, mutate=mutate)
    with pytest.raises(d7.StrategicMeasurementD7Error, match=message):
        d7.validate_metric(
            record, d7.LAYER_SPECS["L0"], subject_id=SUBJECT, as_of_month=AS_OF,
            trusted_admissions=trusted(record),
        )


def test_hard_coded_separation_controls_cannot_certify_unadmitted_data(tmp_path):
    layers = unavailable_layers()
    layers["L1"] = {
        "metric_id": d7.LAYER_SPECS["L1"].metric_id,
        "status": "available",
        "value": 0.04,
        "observation_count": 24,
        "lineage_ids": ["caller_claims_cost_and_tax_separation"],
        "admission_path": str(tmp_path / "absent.json"),
        "admission_artifact_sha256": ZERO_HASH,
    }
    with pytest.raises(d7.StrategicMeasurementD7Error, match="missing"):
        d7.build_scoreboard(
            SUBJECT,
            AS_OF,
            layers,
            d7.unavailable_metric(d7.CONTEXT_SPEC.metric_id, ["insufficient_common_months"]),
            unavailable_sensitivities(),
        )


def test_available_metrics_reject_missing_boolean_and_nonfinite_values():
    for bad in (None, True, math.nan, math.inf, -math.inf):
        with pytest.raises(d7.StrategicMeasurementD7Error, match="value"):
            d7.available_metric(d7.LAYER_SPECS["L0"].metric_id, bad, 12, ["x"], "missing", ZERO_HASH)


def test_unavailable_metrics_reject_zero_smuggling_and_need_no_admission():
    record = d7.unavailable_metric(d7.LAYER_SPECS["L0"].metric_id, ["measurement_value_not_supplied"])
    assert d7.validate_metric(record, d7.LAYER_SPECS["L0"])["status"] == "unavailable"
    record["value"] = 0.0
    with pytest.raises(d7.StrategicMeasurementD7Error, match="schema"):
        d7.validate_metric(record, d7.LAYER_SPECS["L0"])


def test_context_power_gate_applies_after_valid_admission(tmp_path):
    record = write_admitted_metric(tmp_path, d7.CONTEXT_SPEC, 0.01, 23)
    with pytest.raises(d7.StrategicMeasurementD7Error, match="insufficient"):
        d7.validate_metric(
            record, d7.CONTEXT_SPEC, subject_id=SUBJECT, as_of_month=AS_OF,
            trusted_admissions=trusted(record),
        )


def test_self_declared_admission_without_trust_root_is_rejected(tmp_path):
    record = write_admitted_metric(tmp_path, d7.LAYER_SPECS["L0"], 0.02, 12)
    with pytest.raises(d7.StrategicMeasurementD7Error, match="trust root"):
        d7.validate_metric(
            record, d7.LAYER_SPECS["L0"], subject_id=SUBJECT, as_of_month=AS_OF,
        )

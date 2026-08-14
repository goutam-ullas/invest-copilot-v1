from __future__ import annotations

import copy
from dataclasses import replace

import numpy as np
import pytest

from app.fund_policy import canonical_strategic_runtime_v5 as runtime
from app.fund_policy import canonical_strategic_static_optimizer_executor_v1 as v1
from app.fund_policy import canonical_strategic_static_optimizer_executor_v2 as v2


def _panel() -> runtime.AdaptedPanel:
    returns = np.zeros(runtime.CANONICAL_SHAPE, dtype=np.float64)
    returns.setflags(write=False)
    return runtime.AdaptedPanel(
        "value_blind_canonical_panel",
        runtime.PRIVATE_PANEL_SHA256,
        runtime.CANONICAL_VARIANT_IDS,
        runtime.CANONICAL_MONTHS,
        runtime.POLICY_SLEEVES,
        returns,
    )


def _static_record(weights: list[str]) -> dict:
    record = v1._empty_path_record(
        "static__F1_defensive",
        "static_anchor",
        "F1_defensive",
        runtime.CANONICAL_VARIANT_IDS[0],
    )
    record["completed_origin_count"] = 1
    record["target_weights"] = [weights]
    record["fund_returns"] = ["0.000000000000"]
    record["turnovers"] = ["0.000000000000"]
    record["trading_costs"] = ["0.000000000000"]
    record["failure_origin"] = v2.ORIGINS[1]
    record["failure_reason"] = "static_per_rebalance_turnover_breach"
    return record


def _valid_weights() -> list[str]:
    return [
        "0.250000000000", "0.300000000000", "0.150000000000",
        "0.100000000000", "0.050000000000", "0.150000000000",
    ]


def test_v2_manifest_changes_only_artifact_and_schema() -> None:
    panel = _panel()
    manifest = v2.build_manifest(panel)
    predecessor = v1.build_manifest(panel)
    assert manifest["artifact"] == "canonical_strategic_static_optimizer_primary_ledger_v2_manifest"
    assert manifest["schema_version"] == "2.0"
    assert {
        key: value for key, value in manifest.items() if key not in ("artifact", "schema_version")
    } == {
        key: value for key, value in predecessor.items() if key not in ("artifact", "schema_version")
    }


@pytest.mark.parametrize("delta", [2, 3, 4])
def test_v2_accepts_serialized_sum_above_v1_tolerance_through_four_e_minus_12(
    delta: int,
) -> None:
    weights = _valid_weights()
    weights[0] = f"0.{250000000000 + delta:012d}"
    record = _static_record(weights)
    v2._validate_path_record(record, record["candidate_id"], record["variant_id"])
    with pytest.raises(v1.CanonicalStrategicStaticOptimizerExecutorV1Error):
        v1._validate_path_record(record, record["candidate_id"], record["variant_id"])


@pytest.mark.parametrize("delta", [5, 6, 10])
def test_v2_rejects_serialized_sum_above_four_e_minus_12(delta: int) -> None:
    weights = _valid_weights()
    weights[0] = f"0.{250000000000 + delta:012d}"
    record = _static_record(weights)
    with pytest.raises(v2.CanonicalStrategicStaticOptimizerExecutorV2Error):
        v2._validate_path_record(record, record["candidate_id"], record["variant_id"])


def test_v2_tolerance_is_inclusive_on_both_sides() -> None:
    for delta in (-4, 4):
        weights = _valid_weights()
        weights[0] = f"0.{250000000000 + delta:012d}"
        record = _static_record(weights)
        v2._validate_path_record(record, record["candidate_id"], record["variant_id"])


@pytest.mark.parametrize(
    "mutation",
    [
        lambda record: record.pop("kind"),
        lambda record: record.__setitem__("candidate_id", "static__F2_balanced"),
        lambda record: record.__setitem__("completed_origin_count", True),
        lambda record: record["fund_returns"].clear(),
        lambda record: record["target_weights"][0].pop(),
        lambda record: record["target_weights"][0].__setitem__(0, "0.25"),
        lambda record: record["fund_returns"].__setitem__(0, "-1.000000000000"),
        lambda record: record["turnovers"].__setitem__(0, "-0.000000000001"),
        lambda record: record.__setitem__("failure_origin", v2.ORIGINS[2]),
        lambda record: record.__setitem__("objectives", []),
    ],
)
def test_every_other_v1_path_invariant_is_unchanged(mutation) -> None:
    record = _static_record(_valid_weights())
    mutation(record)
    with pytest.raises(v1.CanonicalStrategicStaticOptimizerExecutorV1Error):
        v1._validate_path_record(record, "static__F1_defensive", runtime.CANONICAL_VARIANT_IDS[0])
    with pytest.raises(v2.CanonicalStrategicStaticOptimizerExecutorV2Error):
        v2._validate_path_record(record, "static__F1_defensive", runtime.CANONICAL_VARIANT_IDS[0])


def test_all_v1_valid_static_boundary_cases_remain_v2_valid() -> None:
    for delta in (-1, 0, 1):
        weights = _valid_weights()
        weights[0] = f"0.{250000000000 + delta:012d}"
        record = _static_record(weights)
        v1._validate_path_record(record, record["candidate_id"], record["variant_id"])
        v2._validate_path_record(record, record["candidate_id"], record["variant_id"])


def test_every_candidate_variant_v1_valid_failure_shape_remains_v2_valid() -> None:
    for candidate in v2.CANDIDATE_IDS:
        prefix, tier = candidate.split("__", 1)
        kind = "static_anchor" if prefix == "static" else "robust_optimizer"
        reason = (
            "static_per_rebalance_turnover_breach"
            if kind == "static_anchor"
            else "optimizer_origin_infeasible"
        )
        for variant in runtime.CANONICAL_VARIANT_IDS:
            record = v1._empty_path_record(candidate, kind, tier, variant)
            record["failure_origin"] = v2.ORIGINS[0]
            record["failure_reason"] = reason
            v1._validate_path_record(record, candidate, variant)
            v2._validate_path_record(record, candidate, variant)


def test_v1_valid_optimizer_completed_origin_remains_v2_valid() -> None:
    candidate = "optimizer__F1_defensive"
    variant = runtime.CANONICAL_VARIANT_IDS[0]
    record = v1._empty_path_record(
        candidate, "robust_optimizer", "F1_defensive", variant
    )
    units = runtime.grid_weight_units()[0]
    v1._append_completed_origin(
        record,
        tuple(unit * 0.05 for unit in units),
        0.0,
        0.25,
        0.0001,
        weight_units=units,
        objective="0.000000000000",
        feasible_candidates=1,
    )
    record["failure_origin"] = v2.ORIGINS[1]
    record["failure_reason"] = "optimizer_origin_infeasible"
    v1._validate_path_record(record, candidate, variant)
    v2._validate_path_record(record, candidate, variant)


def test_v2_execute_reuses_v1_components_but_emits_candidate_outer_order(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    panel = _panel()
    calls: list[tuple[str, int, str | None]] = []

    def static_path(panel_value, variant_index, tier):
        calls.append(("static", variant_index, tier))
        record = v1._empty_path_record(
            f"static__{tier}", "static_anchor", tier, panel_value.variant_ids[variant_index]
        )
        record["failure_origin"] = v2.ORIGINS[0]
        record["failure_reason"] = "static_per_rebalance_turnover_breach"
        return record

    def optimizer_paths(panel_value, variant_index):
        calls.append(("optimizer", variant_index, None))
        result = {}
        for tier in v2.DESIGN_TIERS:
            record = v1._empty_path_record(
                f"optimizer__{tier}", "robust_optimizer", tier, panel_value.variant_ids[variant_index]
            )
            record["failure_origin"] = v2.ORIGINS[0]
            record["failure_reason"] = "optimizer_origin_infeasible"
            result[tier] = record
        return result

    monkeypatch.setattr(v1, "_execute_static_path", static_path)
    monkeypatch.setattr(v1, "_execute_optimizer_variant_paths", optimizer_paths)
    ledger = v2.execute_static_optimizer(panel)
    assert calls[:135] == [("static", index, "F1_defensive") for index in range(135)]
    assert calls[-135:] == [("optimizer", index, None) for index in range(135)]
    assert [
        (record["candidate_id"], record["variant_id"])
        for record in ledger.path_records
    ] == [
        (candidate, variant)
        for candidate in v2.CANDIDATE_IDS
        for variant in runtime.CANONICAL_VARIANT_IDS
    ]


def test_v2_parser_serializer_and_summary_do_not_call_v1_persistence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    panel = _panel()
    records = []
    for candidate in v2.CANDIDATE_IDS:
        prefix, tier = candidate.split("__", 1)
        kind = "static_anchor" if prefix == "static" else "robust_optimizer"
        for variant in runtime.CANONICAL_VARIANT_IDS:
            record = v1._empty_path_record(candidate, kind, tier, variant)
            record["failure_origin"] = v2.ORIGINS[0]
            record["failure_reason"] = (
                "static_per_rebalance_turnover_breach"
                if kind == "static_anchor"
                else "optimizer_origin_infeasible"
            )
            records.append(record)
    ledger = v2.StaticOptimizerLedgerV2(v2.build_manifest(panel), tuple(records))
    monkeypatch.setattr(v1, "validate_ledger", lambda *_args: pytest.fail("V1 validation called"))
    monkeypatch.setattr(v1, "canonical_ledger_bytes", lambda *_args: pytest.fail("V1 serializer called"))
    monkeypatch.setattr(v1, "parse_canonical_ledger_bytes", lambda *_args: pytest.fail("V1 parser called"))
    monkeypatch.setattr(v1, "completion_summary", lambda *_args: pytest.fail("V1 summary called"))
    raw = v2.canonical_ledger_bytes(ledger)
    parsed = v2.parse_canonical_ledger_bytes(raw)
    summary, failures = v2.completion_summary(parsed)
    assert raw.startswith(b'{"artifact":"canonical_strategic_static_optimizer_primary_ledger_v2_manifest"')
    assert all(value == {"complete": 0, "ineligible": 135} for value in summary.values())
    assert all(value == v2.ORIGINS[0] for value in failures.values())


def test_v1_and_v2_ledger_types_and_manifest_namespaces_are_isolated() -> None:
    panel = _panel()
    v2_ledger = v2.StaticOptimizerLedgerV2(v2.build_manifest(panel), tuple())
    with pytest.raises(v2.CanonicalStrategicStaticOptimizerExecutorV2Error):
        v2.validate_ledger(v2_ledger)
    with pytest.raises(v1.CanonicalStrategicStaticOptimizerExecutorV1Error):
        v1.validate_ledger(v2_ledger)
    assert v2.StaticOptimizerLedgerV2 is not v1.StaticOptimizerLedger

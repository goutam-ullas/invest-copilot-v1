from __future__ import annotations

import copy
from functools import lru_cache
import json
import inspect
import os
from datetime import date

import numpy as np
import pytest

from app.fund_policy import canonical_strategic_runtime_v5 as strategic
from app.fund_policy import pmo1_phase_a_kernel_v1 as phase_a
from app.fund_policy import pmo1_phase_b_kernel_v1 as kernel
from app.fund_policy import pmo1_phase_b_runner_v1 as runner


def forecast_bytes() -> bytes:
    rows = []
    for claim in phase_a.CLAIMS:
        for fold, origin in phase_a.OUTER_ORIGINS:
            rows.append({"claim": claim, "fold_id": fold, "label": 0, "origin": origin,
                         "probability": "0.5", "status": "PROBABILITY"})
    return runner.canonical_bytes({"artifact": "PMO1_phase_A_v4_selected_forecast_panel",
        "attempt_id": "a" * 64, "rows": rows, "schema_version": "1.0",
        "selected_global_candidate": "C2_fixed_linear_pool", "snapshot_sha256": "b" * 64})


def synthetic_panel() -> strategic.AdaptedPanel:
    months = strategic._calendar_months("2012-10", "2023-09")
    values = np.full((135, len(months), 6), 0.002, dtype=np.float64)
    values.setflags(write=False)
    return strategic.AdaptedPanel("synthetic_fixture", "synthetic", strategic.CANONICAL_VARIANT_IDS,
                                  months, kernel.SLEEVES, values)


def private_path(name: str, *, valid: bool = True) -> dict:
    returns = (-0.01,) * 72
    return dict(candidate_id=name, valid=valid, returns=returns if valid else (), turnovers=(0.0,) * 72 if valid else (),
        costs=(0.0,) * 72 if valid else (), active_l1=(0.0,) * 72 if valid else (),
        targets=((0.45, 0.20, 0.10, 0.10, 0.05, 0.10),) * 72 if valid else (),
        failure=None if valid else "synthetic invalid", zero_cost_returns=returns if valid else (),
        cost_1_5x_returns=returns if valid else (), cost_2x_returns=returns if valid else (),
        fx_sensitivity_returns=returns if valid else (), tax_sensitivity_returns=returns if valid else (),
        cost_drag={"cumulative_cost_fraction": 0.0, "terminal_wealth_cost_drag": 0.0,
                   "annualized_geometric_cost_drag": 0.0} if valid else None,
        reporting_metrics={"primary": {"annualized_arithmetic_return": -0.12,
            "annualized_geometric_return": -0.113615, "annualized_volatility": 0.0,
            "maximum_drawdown": -0.517, "expected_shortfall_5": 0.01, "annualized_turnover": 0.0},
            **{key: {"annualized_arithmetic_return": -0.12, "annualized_geometric_return": -0.113615}
               for key in ("zero_cost", "cost_1_5x", "cost_2x", "fx_plus_3bps", "provisional_dutch_tax")}} if valid else None)


def synthetic_output_hash() -> str:
    return runner.sha256(runner.canonical_bytes({
        "comparator_targets": [[0.45, .2, .1, .1, .05, .1]] * 72,
        "generator_returns": [-.01] * 72,
        "paths": {name: private_path(name) for name in ("N0", "N1", "N2", *kernel.CANDIDATES)},
    }))


@lru_cache(maxsize=None)
def fixture_input_preimage_raw(frontier: str, variant: str) -> bytes:
    anchor, midpoint = runner.FRONTIERS[frontier]
    forecasts = [{"origin": origin, "probabilities": {claim: 0.5 for claim in kernel.CLAIMS},
                  "statuses": {claim: "PROBABILITY" for claim in kernel.CLAIMS}}
                 for _fold, origin in phase_a.OUTER_ORIGINS]
    prehistory = [{"month_end": runner._month_end(month).isoformat(), "sleeve_returns": [0.0] * 6}
                  for month in strategic._calendar_months("2012-10", "2017-09")]
    return runner.canonical_bytes({"anchor": list(anchor), "forecast_rows": forecasts, "frontier_id": frontier,
            "lineage_sha256": runner.LINEAGE_SHA256, "midpoint": midpoint,
            "prehistory_returns": prehistory, "sleeve_returns": [[0.0] * 6 for _ in range(72)],
            "variant_id": variant})


def fixture_input_preimage(frontier: str, variant: str) -> dict:
    return json.loads(fixture_input_preimage_raw(frontier, variant))


def fixture_input_table() -> list[dict]:
    output = []
    for frontier in runner.FRONTIERS:
        for variant in strategic.CANONICAL_VARIANT_IDS:
            preimage = fixture_input_preimage(frontier, variant)
            output.append({"frontier_id": frontier, "input_path_preimage": preimage,
                           "input_path_sha256": runner.sha256(runner.canonical_bytes(preimage)),
                           "variant_id": variant})
    return output


def fixture_input_hash(frontier: str, variant: str) -> str:
    return runner.sha256(fixture_input_preimage_raw(frontier, variant))


def evaluation_inputs(candidate: str) -> dict:
    output_hash = synthetic_output_hash()
    frontiers = []
    for frontier in runner.FRONTIERS:
        variants = [{"input_path_sha256": fixture_input_hash(frontier, variant),
                     "output_path_sha256": output_hash, "validation_log_growth_difference": 0.0,
                     "variant_id": variant} for variant in strategic.CANONICAL_VARIANT_IDS]
        frontiers.append({"active_l1": [0.0] * 24, "drawdown_worsening": 0.0, "es_relative_worsening": 0.0,
            "frontier_id": frontier, "lineage_sha256": runner.LINEAGE_SHA256, "monthly_feasibility_passed": True,
            "validation_log_growth_difference": 0.0, "validation_turnover": 0.0, "variants": variants,
            "volatility_mismatch": 0.0})
    return {"frontiers": frontiers, "paths": {name: private_path(name)
            for name in ("N0", "N1", "N2", *kernel.CANDIDATES)}}


def ledger(attempt: str = "a" * 64) -> dict:
    per_candidate = {candidate: evaluation_inputs(candidate) for candidate in kernel.CANDIDATES}
    output_hash = synthetic_output_hash()
    records = []
    for candidate in kernel.CANDIDATES:
        for frontier in runner.FRONTIERS:
            for variant in strategic.CANONICAL_VARIANT_IDS:
                records.append({"candidate_id": candidate, "evaluation_inputs": per_candidate[candidate],
                    "failure": None, "frontier_id": frontier, "input_path_sha256": "1" * 64,
                    "output_path_sha256": output_hash, "reporting_metrics": private_path(candidate)["reporting_metrics"],
                    "simulation_path": {"comparator_targets": [[0.45, .2, .1, .1, .05, .1]] * 72,
                        "generator_returns": [-.01] * 72, "paths": {name: private_path(name)
                        for name in (candidate, "N0", "N1", "N2")}}, "valid": True, "variant_id": variant})
                records[-1]["input_path_sha256"] = fixture_input_hash(frontier, variant)
    return {"artifact": "PMO1_phase_B_v1_private_ledger", "attempt_id": attempt,
        "candidate_order": list(kernel.CANDIDATES), "claims": list(kernel.CLAIMS), "forecast_rows": 288,
        "frontier_order": list(runner.FRONTIERS), "input_path_preimages": fixture_input_table(),
        "records": records, "schema_version": "1.0",
        "selected_candidate": "N0", "sleeve_order": list(kernel.SLEEVES),
        "variant_order": list(strategic.CANONICAL_VARIANT_IDS)}


def implementation_hashes() -> dict[str, str]:
    return {path: f"{index + 1:x}" * 64 for index, path in enumerate(sorted(runner.IMPLEMENTATION_PATHS))}


def authenticated_fixture_input_preimages() -> list[dict]:
    return fixture_input_table()


def prefix_package() -> tuple[bytes, bytes]:
    lines = ["variant_id,month," + ",".join(strategic.SOURCE_SLEEVES) + "\n"]
    for variant in strategic.CANONICAL_VARIANT_IDS:
        for month in strategic._calendar_months("2007-09", "2023-09"):
            lines.append(f"{variant},{month},0,0,0,0,0,0\n")
    panel = "".join(lines).encode("ascii")
    attempt = runner.sha256(f"PMO1B_PREFIX_V1|{runner.SOURCE_PANEL_SHA256}|{runner.LINEAGE_SHA256}|{runner.V4_REQUEST_SHA256}".encode("ascii"))
    manifest = runner.canonical_bytes({"artifact": "PMO1_phase_B_prefix_v1_private_manifest",
        "attempt_id": attempt, "lineage_sha256": runner.LINEAGE_SHA256, "owner_profile_id": runner.OWNER,
        "prefix_first_month": "2007-09", "prefix_last_month": "2023-09", "prefix_panel_bytes": len(panel),
        "prefix_panel_sha256": runner.sha256(panel), "row_count": 26055, "schema_version": "1.0",
        "source_panel_sha256": runner.SOURCE_PANEL_SHA256, "variant_count": 135})
    return panel, manifest


def test_forecast_adapter_projects_exact_rows_and_rejects_hash_candidate_duplicate_and_date():
    raw = forecast_bytes()
    rows = runner.adapt_forecast_panel(raw, expected_sha256=runner.sha256(raw))
    assert len(rows) == 72 and rows[0]["origin"] == "2017-09-30"
    with pytest.raises(runner.PMO1PhaseBRunnerError): runner.adapt_forecast_panel(raw, expected_sha256="0" * 64)
    value = json.loads(raw); value["selected_global_candidate"] = "C3_fixed_log_opinion_pool"
    changed = runner.canonical_bytes(value)
    with pytest.raises(runner.PMO1PhaseBRunnerError): runner.adapt_forecast_panel(changed, expected_sha256=runner.sha256(changed))
    with pytest.raises(runner.PMO1PhaseBRunnerError): runner.parse_canonical(b'{"a":1,"a":2}\n')
    with pytest.raises(runner.PMO1PhaseBRunnerError): runner.parse_canonical(b'{"b":1,"a":2}\n')


def test_prefix_panel_and_manifest_are_jointly_authenticated_and_tamper_fails():
    panel, manifest = prefix_package()
    adapted, parsed = runner.authenticate_prefix(panel, manifest,
        expected_panel_sha256=runner.sha256(panel), expected_manifest_sha256=runner.sha256(manifest))
    assert adapted.returns.shape == (135, 193, 6) and parsed["row_count"] == 26055
    with pytest.raises(runner.PMO1PhaseBRunnerError):
        runner.authenticate_prefix(panel.replace(b",0,0,0,0,0,0\n", b",1,0,0,0,0,0\n", 1), manifest)


def test_kernel_chronology_and_path_hashes_are_exact():
    raw = forecast_bytes(); forecasts = runner.adapt_forecast_panel(raw, expected_sha256=runner.sha256(raw))
    prehistory, months = runner.kernel_inputs(synthetic_panel(), runner.BASE_VARIANT, forecasts)
    assert len(prehistory) == 60 and prehistory[-1].month_end == date(2017, 9, 30)
    assert len(months) == 72 and months[-1].origin == date(2023, 8, 31)
    anchor, midpoint = runner.FRONTIERS["F2_balanced_45_equity"]
    assert len(runner.input_path_sha256(anchor, forecasts, "F2_balanced_45_equity", "a" * 64,
        midpoint, prehistory, months, runner.BASE_VARIANT)) == 64


def test_finite_fail_closed_es_evidence():
    path = kernel.PathResult(**private_path("T1_core_stagger_25"))
    null_value = private_path("N0"); null_value["returns"] = (0.01,) * 72
    null = kernel.PathResult(**null_value)
    variants = tuple(kernel.VariantEvidence(v, 0.0, "1" * 64, "2" * 64) for v in strategic.CANONICAL_VARIANT_IDS)
    item = runner._frontier_evidence("F2_balanced_45_equity", path, null, variants, b"x")
    assert item.es_relative_worsening == 1.0 and math_is_finite(item.es_relative_worsening)


def math_is_finite(value: float) -> bool:
    return not (value != value or value in (float("inf"), float("-inf")))


def test_private_ledger_exact_candidate_frontier_variant_order_and_tamper_rejection():
    value = ledger(); runner.validate_private_ledger(value, authenticated_input_preimages=authenticated_fixture_input_preimages())
    assert [(r["candidate_id"], r["frontier_id"], r["variant_id"]) for r in value["records"][:2]] == [
        (kernel.CANDIDATES[0], tuple(runner.FRONTIERS)[0], strategic.CANONICAL_VARIANT_IDS[0]),
        (kernel.CANDIDATES[0], tuple(runner.FRONTIERS)[0], strategic.CANONICAL_VARIANT_IDS[1])]
    value["records"][0]["variant_id"] = "tampered"
    with pytest.raises(runner.PMO1PhaseBRunnerError): runner.validate_private_ledger(
        value, authenticated_input_preimages=authenticated_fixture_input_preimages())


def test_v9_v13_acceptance_is_bound_without_expanding_public_schema(monkeypatch):
    assert runner.V9_V13_CONSTRUCTION_ACCEPTANCE_SHA256 == (
        "58be4c74104c5c5b0c85043598229ba3c0bca777c7a38b99b07d37df3481f549")
    original = runner.runner_attempt_id("1" * 64, "2" * 64, "3" * 64)
    monkeypatch.setattr(runner, "V9_V13_CONSTRUCTION_ACCEPTANCE_SHA256", "4" * 64)
    assert runner.runner_attempt_id("1" * 64, "2" * 64, "3" * 64) != original
    assert "input_path_preimages" not in runner._SUCCESS_KEYS
    assert "input_path_preimages_sha256" not in runner._SUCCESS_KEYS


def test_pre_v9_private_ledger_and_preimage_rejection_matrix():
    value = ledger()
    authority = authenticated_fixture_input_preimages()

    missing = copy.deepcopy(value)
    missing.pop("input_path_preimages")
    with pytest.raises(runner.PMO1PhaseBRunnerError, match="private ledger schema differs"):
        runner.validate_private_ledger(missing, authenticated_input_preimages=authority)

    extra = copy.deepcopy(value)
    extra["pre_v9_extra"] = []
    with pytest.raises(runner.PMO1PhaseBRunnerError, match="private ledger schema differs"):
        runner.validate_private_ledger(extra, authenticated_input_preimages=authority)

    wrong_type = copy.deepcopy(value)
    wrong_type["input_path_preimages"] = tuple(wrong_type["input_path_preimages"])
    with pytest.raises(runner.PMO1PhaseBRunnerError, match="table cardinality differs"):
        runner.validate_private_ledger(wrong_type, authenticated_input_preimages=authority)

    wrong_order = copy.deepcopy(value)
    wrong_order["input_path_preimages"][0], wrong_order["input_path_preimages"][1] = (
        wrong_order["input_path_preimages"][1], wrong_order["input_path_preimages"][0])
    with pytest.raises(runner.PMO1PhaseBRunnerError, match="schema or order differs"):
        runner.validate_private_ledger(wrong_order, authenticated_input_preimages=authority)

    nonfinite = copy.deepcopy(value)
    nonfinite["input_path_preimages"][0]["input_path_preimage"]["sleeve_returns"][0][0] = float("inf")
    with pytest.raises(runner.PMO1PhaseBRunnerError, match="numeric differs"):
        runner.validate_private_ledger(nonfinite, authenticated_input_preimages=authority)

    bad_hash = copy.deepcopy(value)
    bad_hash["input_path_preimages"][0]["input_path_sha256"] = "0" * 64
    with pytest.raises(runner.PMO1PhaseBRunnerError, match="table hash differs"):
        runner.validate_private_ledger(bad_hash, authenticated_input_preimages=authority)


def test_pre_v9_manifest_rejection_and_public_leakage_matrix():
    value = ledger()
    ledger_raw = runner.canonical_bytes(value)
    input_hashes = {"forecast_panel_sha256": runner.FORECAST_SHA256,
        "lineage_sha256": runner.LINEAGE_SHA256, "prefix_manifest_sha256": "2" * 64,
        "prefix_panel_sha256": "1" * 64}
    manifest = runner._private_manifest(value["attempt_id"], input_hashes, implementation_hashes(),
                                        runner.RUNTIME_IDENTITY, ledger_raw)
    runner.validate_private_manifest(manifest, ledger_raw)

    for mutation in ("missing", "extra", "type", "hash"):
        changed = copy.deepcopy(manifest)
        if mutation == "missing":
            changed.pop("input_path_preimages_sha256")
        elif mutation == "extra":
            changed["pre_v9_extra"] = "0" * 64
        elif mutation == "type":
            changed["input_path_preimages_sha256"] = 1
        else:
            changed["input_path_preimages_sha256"] = "0" * 64
        with pytest.raises(runner.PMO1PhaseBRunnerError):
            runner.validate_private_manifest(changed, ledger_raw)

    legacy_ledger = copy.deepcopy(value)
    legacy_ledger.pop("input_path_preimages")
    legacy_raw = runner.canonical_bytes(legacy_ledger)
    legacy_manifest = copy.deepcopy(manifest)
    legacy_manifest["private_ledger_bytes"] = len(legacy_raw)
    legacy_manifest["private_ledger_sha256"] = runner.sha256(legacy_raw)
    legacy_manifest["input_path_preimages_sha256"] = runner.sha256(runner.canonical_bytes(None))
    with pytest.raises(runner.PMO1PhaseBRunnerError, match="private manifest ledger binding differs"):
        runner.validate_private_manifest(legacy_manifest, legacy_raw)

    public = success_receipt()
    public["input_path_preimages"] = value["input_path_preimages"]
    with pytest.raises(runner.PMO1PhaseBRunnerError, match="public artifact allowlist differs"):
        runner.validate_public_artifact(public, failure=False)
    public = success_receipt()
    public["input_path_preimages_sha256"] = manifest["input_path_preimages_sha256"]
    with pytest.raises(runner.PMO1PhaseBRunnerError, match="public artifact allowlist differs"):
        runner.validate_public_artifact(public, failure=False)


def test_mutually_forged_record_and_evidence_hashes_are_recomputed_and_rejected():
    value = ledger(); candidate, frontier, variant = kernel.CANDIDATES[0], tuple(runner.FRONTIERS)[0], strategic.CANONICAL_VARIANT_IDS[0]
    for record in value["records"]:
        if record["frontier_id"] == frontier and record["variant_id"] == variant:
            record["input_path_sha256"] = "9" * 64
    for candidate_index in range(len(kernel.CANDIDATES)):
        value["records"][candidate_index * 675]["evaluation_inputs"]["frontiers"][0]["variants"][0]["input_path_sha256"] = "9" * 64
    with pytest.raises(runner.PMO1PhaseBRunnerError, match="authenticated canonical preimage"):
            runner.validate_private_ledger(value, authenticated_input_preimages=authenticated_fixture_input_preimages())

    value = ledger(); forged = "8" * 64
    for record in value["records"]:
        record["output_path_sha256"] = forged
    for candidate_index in range(len(kernel.CANDIDATES)):
        for frontier_evidence in value["records"][candidate_index * 675]["evaluation_inputs"]["frontiers"]:
            for variant_evidence in frontier_evidence["variants"]:
                variant_evidence["output_path_sha256"] = forged
    with pytest.raises(runner.PMO1PhaseBRunnerError, match="assembled canonical path"):
            runner.validate_private_ledger(value, authenticated_input_preimages=authenticated_fixture_input_preimages())


def test_private_path_failure_is_closed_enum():
    invalid = private_path(kernel.CANDIDATES[0], valid=False)
    invalid["failure"] = "PATH_FEASIBILITY_FAILURE"
    runner._validate_private_path(invalid, expected_candidate=kernel.CANDIDATES[0])
    invalid["failure"] = "arbitrary internal exception text"
    with pytest.raises(runner.PMO1PhaseBRunnerError):
        runner._validate_private_path(invalid, expected_candidate=kernel.CANDIDATES[0])


@pytest.mark.parametrize("mutation", [
    lambda path: path.update(candidate_id="wrong"),
    lambda path: path["returns"].__setitem__(0, float("inf")),
    lambda path: path["targets"][0].__setitem__(0, 2.0),
    lambda path: path["cost_drag"].update(extra=0.0),
    lambda path: path["reporting_metrics"]["primary"].update(annualized_volatility=float("nan")),
    lambda path: path.update(failure="failure on valid path"),
])
def test_private_path_nested_schema_identity_finiteness_and_cross_fields(mutation):
    path = json.loads(runner.canonical_bytes(private_path(kernel.CANDIDATES[0])))
    mutation(path)
    with pytest.raises(runner.PMO1PhaseBRunnerError):
        runner._validate_private_path(path, expected_candidate=kernel.CANDIDATES[0])


@pytest.mark.parametrize("mutation", [
    lambda frontier: frontier.update(extra=1),
    lambda frontier: frontier["active_l1"].__setitem__(0, float("inf")),
    lambda frontier: frontier["variants"][0].update(variant_id="wrong"),
    lambda frontier: frontier["variants"][0].update(validation_log_growth_difference=float("nan")),
    lambda frontier: frontier["variants"][0].update(input_path_sha256="bad"),
])
def test_frontier_and_variant_nested_schema_identity_and_finiteness(mutation):
    frontier = copy.deepcopy(evaluation_inputs(kernel.CANDIDATES[0])["frontiers"][0])
    mutation(frontier)
    with pytest.raises(runner.PMO1PhaseBRunnerError):
        runner._validate_frontier_evidence(frontier, expected_frontier=tuple(runner.FRONTIERS)[0])


def test_execute_materializes_2700_after_all_transport_evidence_then_selects_once(monkeypatch):
    lineage = runner.canonical_bytes({"variant_definitions": [{"variant_id": v} for v in strategic.CANONICAL_VARIANT_IDS]})
    monkeypatch.setattr(runner, "LINEAGE_SHA256", runner.sha256(lineage)); monkeypatch.setattr(kernel, "LINEAGE_SHA256", runner.sha256(lineage))
    calls = []
    paths = {name: kernel.PathResult(**private_path(name)) for name in ("N0", "N1", "N2", *kernel.CANDIDATES)}
    simulation = kernel.SimulationResult(paths, (-.01,) * 72, ((.45, .2, .1, .1, .05, .1),) * 72)
    monkeypatch.setattr(kernel, "simulate_family", lambda *args: simulation)
    def evaluate(observed_paths, evidence):
        calls.append(evidence)
        assert all(len(evidence[c]) == 5 and all(len(f.variants) == 135 for f in evidence[c]) for c in kernel.CANDIDATES)
        return kernel.EvaluationResult({c: 1.0 for c in kernel.CANDIDATES}, {c: False for c in kernel.CANDIDATES},
            {c: False for c in kernel.CANDIDATES}, {c: False for c in kernel.CANDIDATES},
            {c: None for c in kernel.CANDIDATES}, "N0")
    monkeypatch.setattr(kernel, "evaluate_translation", evaluate)
    raw = forecast_bytes(); forecasts = runner.adapt_forecast_panel(raw, expected_sha256=runner.sha256(raw))
    result, output = runner.execute_research(synthetic_panel(), forecasts, lineage, attempt_id="a" * 64)
    assert result.selected == "N0" and len(calls) == 1 and len(output["records"]) == 2700


def state000(attempt: str | None = None) -> dict:
    identities = {"forecast_panel_sha256": runner.FORECAST_SHA256,
         "lineage_sha256": runner.LINEAGE_SHA256, "prefix_manifest_sha256": "3" * 64, "prefix_panel_sha256": "4" * 64}
    attempt = attempt or runner.runner_attempt_id("4" * 64, "3" * 64, runner.FORECAST_SHA256)
    return runner._state("000", attempt, "2026-08-12T00:00:00.000000Z", None, None,
        {"governance_hashes": runner.GOVERNANCE_HASHES, "implementation_hashes": implementation_hashes(),
         "runtime_identity_sha256": "8" * 64, "input_identity_hashes": identities}, None)


def test_state_nested_schemas_edges_and_no_replace(tmp_path):
    started = state000(); runner.validate_state(started, expected_ordinal="000", predecessor=None)
    path = tmp_path / "state.json"; runner.publish_no_replace(path, runner.canonical_bytes(started), mode=0o600)
    with pytest.raises(FileExistsError): runner.publish_no_replace(path, runner.canonical_bytes(started), mode=0o600)
    bad = json.loads(runner.canonical_bytes(started)); bad["output_hashes"]["extra"] = "0" * 64
    with pytest.raises(runner.PMO1PhaseBRunnerError): runner.validate_state(bad, expected_ordinal="000", predecessor=None)


@pytest.mark.parametrize("predecessor_code", ["000", "010", "020", "030"])
def test_every_legal_failure_edge_and_failure_hash_binding(predecessor_code, tmp_path):
    s0 = state000(); chain = {"000": s0}
    if predecessor_code in {"010", "020", "030"}:
        chain["010"] = runner._state("010", s0["attempt_id"], s0["created_at_utc"], tmp_path / "state-000.json", s0,
            {"private_ledger_pending_bytes": 1, "private_ledger_pending_sha256": "6" * 64,
             "private_manifest_pending_bytes": 1, "private_manifest_pending_sha256": "5" * 64}, None)
    if predecessor_code in {"020", "030"}:
        p = chain["010"]; chain["020"] = runner._state("020", s0["attempt_id"], s0["created_at_utc"], tmp_path / "state-010.json", p,
            {"private_ledger_bytes": 1, "private_ledger_sha256": "6" * 64,
             "private_manifest_bytes": 1, "private_manifest_sha256": "5" * 64}, None)
    if predecessor_code == "030":
        p = chain["020"]; receipt = success_receipt(s0["attempt_id"]); raw = runner.canonical_bytes(receipt)
        chain["030"] = runner._state("030", s0["attempt_id"], s0["created_at_utc"], tmp_path / "state-020.json", p,
            {"public_receipt_pending_bytes": len(raw), "public_receipt_pending_sha256": runner.sha256(raw)}, receipt)
    predecessor = chain[predecessor_code]
    failure = {"active_weight": 0, "artifact": "PMO1_phase_B_v1_failure_receipt", "attempt_id": s0["attempt_id"],
        "authority": runner.AUTHORITY, "error_class": "STATE_MISMATCH",
        "error_message_sha256": runner.sha256(b"STATE_MISMATCH:RECOVERY"), "failed_stage": "RECOVERY",
        "governance_hashes": runner.GOVERNANCE_HASHES, "schema_version": "1.0", "status": "failed"}
    raw = runner.canonical_bytes(failure)
    failed = runner._state("900", s0["attempt_id"], s0["created_at_utc"], tmp_path / f"state-{predecessor_code}.json",
        predecessor, {"failure_receipt_bytes": len(raw), "failure_receipt_sha256": runner.sha256(raw)}, failure)
    runner.validate_state(failed, expected_ordinal="900", predecessor=predecessor,
                          predecessor_path=tmp_path / f"state-{predecessor_code}.json")
    failed["embedded_public_artifact"]["error_message_sha256"] = "0" * 64
    with pytest.raises(runner.PMO1PhaseBRunnerError): runner.validate_state(failed, expected_ordinal="900", predecessor=predecessor)


def success_receipt(attempt: str | None = None) -> dict:
    attempt = attempt or runner.runner_attempt_id("4" * 64, "3" * 64, runner.FORECAST_SHA256)
    return {"active_weight": 0, "artifact": "PMO1_phase_B_v1_public_receipt", "attempt_id": attempt,
        "authority": runner.AUTHORITY, "candidate_dispositions": {c: "TRAINING_FAIL" for c in kernel.CANDIDATES},
        "counts": {"candidates": 4, "frontiers": 5, "variants": 135, "records": 2700,
                   "forecast_rows": 288, "phase_B_origins": 72, "prefix_rows": 26055, "selected_count": 0},
        "governance_hashes": runner.GOVERNANCE_HASHES, "holm_rejected": {c: False for c in kernel.CANDIDATES},
        "implementation_hashes": implementation_hashes(), "input_hashes": {"forecast_panel_sha256": runner.FORECAST_SHA256,
        "lineage_sha256": runner.LINEAGE_SHA256, "prefix_manifest_sha256": "3" * 64, "prefix_panel_sha256": "4" * 64},
        "private_manifest_sha256": "5" * 64, "private_ledger_sha256": "6" * 64,
        "raw_p": {c: 1.0 for c in kernel.CANDIDATES}, "schema_version": "1.0", "selected_candidate": "N0",
        "status": "completed_pending_terminal_review"}


def test_public_receipt_recursive_allowlist_enums_redaction_and_nonfinite():
    value = success_receipt(); runner.validate_public_artifact(value, failure=False)
    forbidden = {"returns", "weights", "signals", "probabilities", "targets", "tax", "recommendation"}
    assert forbidden.isdisjoint(json.dumps(value).lower().split('"'))
    value["counts"]["economic_values"] = 1
    with pytest.raises(runner.PMO1PhaseBRunnerError): runner.validate_public_artifact(value, failure=False)
    failure = {"active_weight": 0, "artifact": "PMO1_phase_B_v1_failure_receipt", "attempt_id": "a" * 64,
        "authority": runner.AUTHORITY, "error_class": "INPUT_MISMATCH",
        "error_message_sha256": runner.sha256(b"INPUT_MISMATCH:AUTHENTICATION"), "failed_stage": "AUTHENTICATION",
        "governance_hashes": runner.GOVERNANCE_HASHES, "schema_version": "1.0", "status": "failed"}
    runner.validate_public_artifact(failure, failure=True)
    for key, invalid in (("error_class", "UNKNOWN"), ("failed_stage", "UNKNOWN")):
        changed = dict(failure); changed[key] = invalid
        with pytest.raises(runner.PMO1PhaseBRunnerError): runner.validate_public_artifact(changed, failure=True)
    value = success_receipt(); value["raw_p"][kernel.CANDIDATES[0]] = float("inf")
    with pytest.raises(runner.PMO1PhaseBRunnerError): runner.validate_public_artifact(value, failure=False)


def test_state000_is_consumption_boundary_and_recovery_publishes_redacted_failure(tmp_path):
    layout = runner.RunnerLayout(tmp_path / "private", tmp_path / "states", tmp_path / "public")
    auth = runner.AuthenticatedRunner(layout, required_authorization_sha256="f" * 64,
        prefix_panel_sha256="1" * 64, prefix_manifest_sha256="2" * 64,
        implementation_hashes=implementation_hashes(), runtime_identity=runner.RUNTIME_IDENTITY,
        created_at_utc="2026-08-12T00:00:00.000000Z")
    started = runner._state("000", runner.runner_attempt_id("1" * 64, "2" * 64, runner.FORECAST_SHA256),
        auth.created_at_utc, None, None, {"governance_hashes": runner.GOVERNANCE_HASHES,
        "implementation_hashes": implementation_hashes(), "runtime_identity_sha256": auth.runtime_identity_sha256,
        "input_identity_hashes": {"forecast_panel_sha256": runner.FORECAST_SHA256, "lineage_sha256": runner.LINEAGE_SHA256,
        "prefix_manifest_sha256": "2" * 64, "prefix_panel_sha256": "1" * 64}}, None)
    auth._publish_state("000", started)
    assert auth.recover() == "PUBLIC_FAILED"
    receipt = runner.parse_canonical(layout.failure_final.read_bytes())
    runner.validate_public_artifact(receipt, failure=True)
    assert set(receipt) == runner._FAILURE_KEYS


@pytest.mark.parametrize("point", ["after_state_000_write", "after_state_000_fsync", "after_state_000_parent_fsync"])
def test_state000_crash_boundaries_never_permit_retry(tmp_path, point):
    layout = runner.RunnerLayout(tmp_path / "private", tmp_path / "states", tmp_path / "public")
    def fault(observed):
        if observed == point: raise RuntimeError("synthetic crash")
    auth = runner.AuthenticatedRunner(layout, required_authorization_sha256="f" * 64,
        prefix_panel_sha256="1" * 64, prefix_manifest_sha256="2" * 64,
        implementation_hashes=implementation_hashes(), runtime_identity=runner.RUNTIME_IDENTITY,
        created_at_utc="2026-08-12T00:00:00.000000Z", fault=fault)
    with pytest.raises(RuntimeError): auth.launch("f" * 64, prefix_panel_factory=lambda: b"",
        prefix_manifest_factory=lambda: b"", forecast_factory=lambda: b"", lineage_factory=lambda: b"")
    assert layout.state("000").exists()
    with pytest.raises(runner.PMO1PhaseBRunnerError): auth.launch("f" * 64, prefix_panel_factory=lambda: b"",
        prefix_manifest_factory=lambda: b"", forecast_factory=lambda: b"", lineage_factory=lambda: b"")


@pytest.mark.parametrize("point", ["after_state_000_create", "after_state_000_partial_write"])
def test_torn_state000_publishes_authenticated_terminal_without_private_open(tmp_path, point):
    layout = runner.RunnerLayout(tmp_path / "private", tmp_path / "states", tmp_path / "public")
    opens = {"count": 0}
    def fault(observed):
        if observed == point: raise RuntimeError("synthetic torn state 000")
    def private_factory():
        opens["count"] += 1
        return b"private"
    auth = runner.AuthenticatedRunner(layout, required_authorization_sha256="f" * 64,
        prefix_panel_sha256="1" * 64, prefix_manifest_sha256="2" * 64,
        implementation_hashes=implementation_hashes(), runtime_identity=runner.RUNTIME_IDENTITY,
        created_at_utc="2026-08-12T00:00:00.000000Z", fault=fault)
    with pytest.raises(RuntimeError): auth.launch("f" * 64, prefix_panel_factory=private_factory,
        prefix_manifest_factory=private_factory, forecast_factory=private_factory, lineage_factory=private_factory)
    torn_raw = layout.state("000").read_bytes()
    assert auth.recover() == "PUBLIC_FAILED" and opens["count"] == 0
    receipt_raw = layout.failure_final.read_bytes()
    state900_raw = layout.state("900").read_bytes()
    receipt = runner.parse_canonical(receipt_raw)
    terminal = runner.parse_canonical(state900_raw)
    runner.validate_public_artifact(receipt, failure=True)
    assert terminal["predecessor_sha256"] == runner.sha256(torn_raw)
    assert terminal["embedded_public_artifact"] == receipt
    assert terminal["output_hashes"] == {
        "failure_receipt_bytes": len(receipt_raw), "failure_receipt_sha256": runner.sha256(receipt_raw)}
    assert auth.recover() == "PUBLIC_FAILED"
    assert layout.failure_final.read_bytes() == receipt_raw and layout.state("900").read_bytes() == state900_raw
    with pytest.raises(runner.PMO1PhaseBRunnerError): auth.launch("f" * 64, prefix_panel_factory=private_factory,
        prefix_manifest_factory=private_factory, forecast_factory=private_factory, lineage_factory=private_factory)
    assert opens["count"] == 0


def test_fault_before_state000_creation_remains_fresh_and_opens_nothing(tmp_path):
    layout = runner.RunnerLayout(tmp_path / "private", tmp_path / "states", tmp_path / "public")
    opens = {"count": 0}
    def fault(observed):
        if observed == "before_state_000_write": raise RuntimeError("synthetic pre-consumption crash")
    def private_factory():
        opens["count"] += 1
        return b"private"
    auth = runner.AuthenticatedRunner(layout, required_authorization_sha256="f" * 64,
        prefix_panel_sha256="1" * 64, prefix_manifest_sha256="2" * 64,
        implementation_hashes=implementation_hashes(), runtime_identity=runner.RUNTIME_IDENTITY,
        created_at_utc="2026-08-12T00:00:00.000000Z", fault=fault)
    with pytest.raises(RuntimeError): auth.launch("f" * 64, prefix_panel_factory=private_factory,
        prefix_manifest_factory=private_factory, forecast_factory=private_factory, lineage_factory=private_factory)
    assert auth.recover() == "FRESH" and opens["count"] == 0


def test_bound_production_input_rejects_any_alternate_path_before_read(tmp_path):
    alternate = tmp_path / "alternate"
    with pytest.raises(runner.PMO1PhaseBRunnerError, match="production input path differs"):
        runner.read_bound_production_input(alternate, expected_path=runner.PREFIX_PANEL_PATH,
                                           expected_sha256="1" * 64)


def test_bound_production_input_rejects_intermediate_symlink(tmp_path):
    real = tmp_path / "real"
    real.mkdir(mode=0o700)
    target = real / "input.json"
    target.write_bytes(b"exact")
    os.chmod(target, 0o600)
    link = tmp_path / "linked"
    link.symlink_to(real, target_is_directory=True)
    bound = link / "input.json"
    with pytest.raises(runner.PMO1PhaseBRunnerError, match="directory component differs"):
        runner.read_bound_production_input(bound, expected_path=bound,
                                           expected_sha256=runner.sha256(b"exact"), mode=0o600)


def test_bound_production_input_reads_open_descriptor_across_pathname_swap(tmp_path):
    bound = tmp_path / "input.json"
    replacement = tmp_path / "replacement.json"
    bound.write_bytes(b"authenticated-original")
    replacement.write_bytes(b"pathname-replacement")
    os.chmod(bound, 0o600)
    os.chmod(replacement, 0o600)

    def swap(_descriptor):
        os.replace(replacement, bound)

    raw = runner.read_bound_production_input(bound, expected_path=bound,
        expected_sha256=runner.sha256(b"authenticated-original"), mode=0o600, descriptor_opened=swap)
    assert raw == b"authenticated-original"
    assert bound.read_bytes() == b"pathname-replacement"


@pytest.mark.parametrize("point,final_exists,pending_exists", [
    ("before_x_link", False, True), ("after_x_link", True, True),
    ("after_x_parent_fsync_1", True, True), ("after_x_unlink", True, False),
    ("after_x_parent_fsync_2", True, False)])
def test_no_replace_promotion_crash_boundaries_are_unambiguous(tmp_path, point, final_exists, pending_exists):
    pending, final = tmp_path / ".pending", tmp_path / "final"
    runner.publish_no_replace(pending, b"exact", mode=0o600)
    def fault(observed):
        if observed == point: raise RuntimeError("synthetic crash")
    with pytest.raises(RuntimeError): runner.promote_no_replace(pending, final, mode=0o600, fault=fault, label="x")
    assert final.exists() is final_exists and pending.exists() is pending_exists
    if final.exists(): assert final.read_bytes() == b"exact"


def test_pending_state_is_authenticated_and_promoted_during_recovery_scan(tmp_path):
    layout = runner.RunnerLayout(tmp_path / "private", tmp_path / "states", tmp_path / "public")
    auth = runner.AuthenticatedRunner(layout, required_authorization_sha256="f" * 64,
        prefix_panel_sha256="4" * 64, prefix_manifest_sha256="3" * 64,
        implementation_hashes=implementation_hashes(), runtime_identity=runner.RUNTIME_IDENTITY,
        created_at_utc="2026-08-12T00:00:00.000000Z")
    s0 = state000(); auth._publish_state("000", s0)
    s10 = runner._state("010", s0["attempt_id"], auth.created_at_utc, layout.state("000"), s0,
        {"private_ledger_pending_bytes": 1, "private_ledger_pending_sha256": "1" * 64,
         "private_manifest_pending_bytes": 1, "private_manifest_pending_sha256": "2" * 64}, None)
    runner.publish_no_replace(layout.state_pending("010"), runner.canonical_bytes(s10), mode=0o600)
    states = auth._load_states()
    assert states[-1][0] == "010" and layout.state("010").exists() and not layout.state_pending("010").exists()


def test_terminal_recovery_authenticates_receipt_and_rejects_tamper(tmp_path):
    layout = runner.RunnerLayout(tmp_path / "private", tmp_path / "states", tmp_path / "public")
    auth = runner.AuthenticatedRunner(layout, required_authorization_sha256="f" * 64,
        prefix_panel_sha256="1" * 64, prefix_manifest_sha256="2" * 64,
        implementation_hashes=implementation_hashes(), runtime_identity=runner.RUNTIME_IDENTITY,
        created_at_utc="2026-08-12T00:00:00.000000Z")
    s0 = state000(); auth._publish_state("000", s0); attempt = s0["attempt_id"]
    receipt = success_receipt(attempt); raw = runner.canonical_bytes(receipt)
    runner.publish_no_replace(layout.receipt_final, raw, mode=0o644)
    # Build the exact committed chain with empty private placeholders represented by state hashes.
    s10 = runner._state("010", attempt, auth.created_at_utc, layout.state("000"), s0,
        {"private_ledger_pending_bytes": 1, "private_ledger_pending_sha256": "6" * 64,
         "private_manifest_pending_bytes": 1, "private_manifest_pending_sha256": "5" * 64}, None); auth._publish_state("010", s10)
    s20 = runner._state("020", attempt, auth.created_at_utc, layout.state("010"), s10,
        {"private_ledger_bytes": 1, "private_ledger_sha256": "6" * 64,
         "private_manifest_bytes": 1, "private_manifest_sha256": "5" * 64}, None); auth._publish_state("020", s20)
    s30 = runner._state("030", attempt, auth.created_at_utc, layout.state("020"), s20,
        {"public_receipt_pending_bytes": len(raw), "public_receipt_pending_sha256": runner.sha256(raw)}, receipt); auth._publish_state("030", s30)
    s40 = runner._state("040", attempt, auth.created_at_utc, layout.state("030"), s30,
        {"public_receipt_bytes": len(raw), "public_receipt_sha256": runner.sha256(raw)}, None); auth._publish_state("040", s40)
    assert auth.recover() == "PUBLIC_COMPLETE"
    layout.receipt_final.write_bytes(raw + b" ")
    with pytest.raises(runner.PMO1PhaseBRunnerError): auth.recover()


def test_recovery_rejects_coordinated_private_ledger_and_manifest_forgery(tmp_path):
    layout = runner.RunnerLayout(tmp_path / "private", tmp_path / "states", tmp_path / "public")
    auth = runner.AuthenticatedRunner(layout, required_authorization_sha256="f" * 64,
        prefix_panel_sha256="4" * 64, prefix_manifest_sha256="3" * 64,
        implementation_hashes=implementation_hashes(), runtime_identity=runner.RUNTIME_IDENTITY,
        created_at_utc="2026-08-12T00:00:00.000000Z")
    attempt = runner.runner_attempt_id("4" * 64, "3" * 64, runner.FORECAST_SHA256)
    input_hashes = {"forecast_panel_sha256": runner.FORECAST_SHA256,
        "lineage_sha256": runner.LINEAGE_SHA256, "prefix_manifest_sha256": "3" * 64,
        "prefix_panel_sha256": "4" * 64}
    original = ledger(attempt)
    original_raw = runner.canonical_bytes(original)
    manifest = runner._private_manifest(attempt, input_hashes, implementation_hashes(),
                                        runner.RUNTIME_IDENTITY, original_raw)
    manifest_raw = runner.canonical_bytes(manifest)
    runner.publish_no_replace(layout.ledger_final, original_raw, mode=0o600)
    runner.publish_no_replace(layout.manifest_final, manifest_raw, mode=0o600)
    s0 = runner._state("000", attempt, auth.created_at_utc, None, None,
        {"governance_hashes": runner.GOVERNANCE_HASHES, "implementation_hashes": implementation_hashes(),
         "runtime_identity_sha256": auth.runtime_identity_sha256, "input_identity_hashes": input_hashes}, None)
    auth._publish_state("000", s0)
    s10 = runner._state("010", attempt, auth.created_at_utc, layout.state("000"), s0,
        {"private_ledger_pending_bytes": len(original_raw), "private_ledger_pending_sha256": runner.sha256(original_raw),
         "private_manifest_pending_bytes": len(manifest_raw), "private_manifest_pending_sha256": runner.sha256(manifest_raw)}, None)
    auth._publish_state("010", s10)
    s20 = runner._state("020", attempt, auth.created_at_utc, layout.state("010"), s10,
        {"private_ledger_bytes": len(original_raw), "private_ledger_sha256": runner.sha256(original_raw),
         "private_manifest_bytes": len(manifest_raw), "private_manifest_sha256": runner.sha256(manifest_raw)}, None)
    auth._publish_state("020", s20)

    forged = copy.deepcopy(original)
    entry = forged["input_path_preimages"][0]
    entry["input_path_preimage"]["forecast_rows"][0]["probabilities"][kernel.CLAIMS[0]] = 0.6
    forged_hash = runner.sha256(runner.canonical_bytes(entry["input_path_preimage"]))
    entry["input_path_sha256"] = forged_hash
    frontier, variant = entry["frontier_id"], entry["variant_id"]
    for record in forged["records"]:
        if record["frontier_id"] == frontier and record["variant_id"] == variant:
            record["input_path_sha256"] = forged_hash
        frontier_evidence = next(item for item in record["evaluation_inputs"]["frontiers"]
                                 if item["frontier_id"] == frontier)
        next(item for item in frontier_evidence["variants"] if item["variant_id"] == variant)[
            "input_path_sha256"] = forged_hash
    forged_raw = runner.canonical_bytes(forged)
    forged_manifest = runner._private_manifest(attempt, input_hashes, implementation_hashes(),
                                               runner.RUNTIME_IDENTITY, forged_raw)
    layout.ledger_final.write_bytes(forged_raw)
    layout.manifest_final.write_bytes(runner.canonical_bytes(forged_manifest))
    with pytest.raises(runner.PMO1PhaseBRunnerError, match="committed bytes differ"):
        auth.recover()


def test_modes_are_authenticated_for_state_private_and_public_reads(tmp_path):
    private = tmp_path / "private.json"
    runner.publish_no_replace(private, b"x", mode=0o600)
    os.chmod(private, 0o644)
    with pytest.raises(runner.PMO1PhaseBRunnerError): runner._read_exact(private, runner.sha256(b"x"), 1, mode=0o600)

    layout = runner.RunnerLayout(tmp_path / "private-root", tmp_path / "states", tmp_path / "public")
    auth = runner.AuthenticatedRunner(layout, required_authorization_sha256="f" * 64,
        prefix_panel_sha256="4" * 64, prefix_manifest_sha256="3" * 64,
        implementation_hashes=implementation_hashes(), runtime_identity=runner.RUNTIME_IDENTITY,
        created_at_utc="2026-08-12T00:00:00.000000Z")
    auth._publish_state("000", state000())
    os.chmod(layout.state("000"), 0o644)
    assert auth.recover() == "PUBLIC_FAILED"
    assert layout.failure_final.exists() and layout.state("900").exists()


_PUBLISH_BOUNDARIES = (
    "before_{label}_write", "after_{label}_create", "after_{label}_partial_write", "after_{label}_write",
    "before_{label}_fsync", "after_{label}_fsync", "before_{label}_parent_fsync", "after_{label}_parent_fsync",
)
_PROMOTE_BOUNDARIES = (
    "before_{label}_link", "after_{label}_link", "before_{label}_parent_fsync_1", "after_{label}_parent_fsync_1",
    "before_{label}_unlink", "after_{label}_unlink", "before_{label}_parent_fsync_2", "after_{label}_parent_fsync_2",
)
_SUCCESS_PUBLISH_LABELS = (
    "ledger_pending", "manifest_pending", "state_010_pending", "state_020_pending",
    "receipt_pending", "state_030_pending", "state_040_pending",
)
_SUCCESS_PROMOTE_LABELS = ("state_010", "ledger", "manifest", "state_020", "receipt", "state_030", "state_040")
SUCCESS_LIFECYCLE_BOUNDARIES = (
    *(template.format(label="state_000") for template in _PUBLISH_BOUNDARIES[1:]),
    *(template.format(label=label) for label in _SUCCESS_PUBLISH_LABELS for template in _PUBLISH_BOUNDARIES),
    *(template.format(label=label) for label in _SUCCESS_PROMOTE_LABELS for template in _PROMOTE_BOUNDARIES),
)
FAILURE_LIFECYCLE_BOUNDARIES = (
    *(template.format(label=label) for label in ("failure_pending", "state_900_pending") for template in _PUBLISH_BOUNDARIES),
    *(template.format(label=label) for label in ("failure", "state_900") for template in _PROMOTE_BOUNDARIES),
)


class OneShotFault:
    def __init__(self, target: str) -> None:
        self.target = target
        self.hit = False

    def __call__(self, point: str) -> None:
        if point == self.target and not self.hit:
            self.hit = True
            raise RuntimeError(f"synthetic crash at {point}")


def _lifecycle_evaluation() -> kernel.EvaluationResult:
    return kernel.EvaluationResult({c: 1.0 for c in kernel.CANDIDATES}, {c: False for c in kernel.CANDIDATES},
        {c: False for c in kernel.CANDIDATES}, {c: False for c in kernel.CANDIDATES},
        {c: None for c in kernel.CANDIDATES}, "N0")


def _compact_lifecycle_ledger(attempt: str) -> dict:
    return {"artifact": "PMO1_phase_B_v1_private_ledger", "attempt_id": attempt,
        "candidate_order": list(kernel.CANDIDATES), "claims": list(kernel.CLAIMS), "forecast_rows": 288,
        "frontier_order": list(runner.FRONTIERS), "input_path_preimages": [None] * 675,
        "records": [{"candidate_id": candidate, "valid": True} for candidate in kernel.CANDIDATES],
        "schema_version": "1.0", "selected_candidate": "N0", "sleeve_order": list(kernel.SLEEVES),
        "variant_order": list(strategic.CANONICAL_VARIANT_IDS)}


def _configured_lifecycle(monkeypatch, tmp_path, fault: OneShotFault, *, authentication_failure: bool):
    panel_raw, manifest_raw, forecast_raw, lineage_raw = b"panel", b"manifest", b"forecast", b"lineage"
    lineage_sha = runner.sha256(lineage_raw)
    monkeypatch.setattr(runner, "LINEAGE_SHA256", lineage_sha)
    monkeypatch.setattr(kernel, "LINEAGE_SHA256", lineage_sha)
    if authentication_failure:
        def authenticate(*_args, **_kwargs):
            raise runner.PMO1PhaseBRunnerError("synthetic authentication failure")
    else:
        authenticate = lambda *_args, **_kwargs: (synthetic_panel(), {})
    monkeypatch.setattr(runner, "authenticate_prefix", authenticate)
    monkeypatch.setattr(runner, "adapt_forecast_panel", lambda *_args, **_kwargs: ({},) * 72)
    evaluation = _lifecycle_evaluation()
    monkeypatch.setattr(runner, "execute_research", lambda *_args, attempt_id, **_kwargs:
                        (evaluation, _compact_lifecycle_ledger(attempt_id)))
    monkeypatch.setattr(runner, "validate_private_ledger", lambda _value, **_kwargs: None)
    monkeypatch.setattr(runner, "_evaluation_from_ledger", lambda _value: evaluation)
    layout = runner.RunnerLayout(tmp_path / "private", tmp_path / "states", tmp_path / "public")
    auth = runner.AuthenticatedRunner(layout, required_authorization_sha256="f" * 64,
        prefix_panel_sha256=runner.sha256(panel_raw), prefix_manifest_sha256=runner.sha256(manifest_raw),
        implementation_hashes=implementation_hashes(), runtime_identity=runner.RUNTIME_IDENTITY,
        created_at_utc="2026-08-12T00:00:00.000000Z", fault=fault)
    counts = {"panel": 0, "manifest": 0, "forecast": 0, "lineage": 0}
    def factory(name, raw):
        def opened():
            counts[name] += 1
            return raw
        return opened
    factories = {"prefix_panel_factory": factory("panel", panel_raw),
        "prefix_manifest_factory": factory("manifest", manifest_raw),
        "forecast_factory": factory("forecast", forecast_raw), "lineage_factory": factory("lineage", lineage_raw)}
    return auth, counts, factories


@pytest.mark.parametrize("point", SUCCESS_LIFECYCLE_BOUNDARIES)
def test_success_lifecycle_every_publication_boundary_never_reopens_private_inputs(monkeypatch, tmp_path, point):
    fault = OneShotFault(point)
    auth, counts, factories = _configured_lifecycle(monkeypatch, tmp_path, fault, authentication_failure=False)
    with pytest.raises(RuntimeError): auth.launch("f" * 64, **factories)
    assert fault.hit
    opened_after_attempt = dict(counts)
    if point in {"after_state_000_create", "after_state_000_partial_write"}:
        expected_status = "PUBLIC_FAILED"
    elif (point.startswith("after_state_000_") or point.startswith("before_state_000_")
          or "_ledger_pending_" in point or "_manifest_pending_" in point):
        expected_status = "PUBLIC_FAILED"
    elif point in {"before_state_010_pending_write", "after_state_010_pending_create", "after_state_010_pending_partial_write"}:
        expected_status = "PUBLIC_FAILED"
    else:
        expected_status = "PUBLIC_COMPLETE"
    assert auth.recover() == expected_status
    assert counts == opened_after_attempt
    with pytest.raises(runner.PMO1PhaseBRunnerError): auth.launch("f" * 64, **factories)
    assert counts == opened_after_attempt


@pytest.mark.parametrize("point", FAILURE_LIFECYCLE_BOUNDARIES)
def test_failure_lifecycle_every_publication_boundary_never_reopens_private_inputs(monkeypatch, tmp_path, point):
    fault = OneShotFault(point)
    auth, counts, factories = _configured_lifecycle(monkeypatch, tmp_path, fault, authentication_failure=True)
    with pytest.raises(RuntimeError): auth.launch("f" * 64, **factories)
    assert fault.hit and counts == {"panel": 1, "manifest": 1, "forecast": 0, "lineage": 0}
    opened_after_attempt = dict(counts)
    assert auth.recover() == "PUBLIC_FAILED"
    assert counts == opened_after_attempt
    with pytest.raises(runner.PMO1PhaseBRunnerError): auth.launch("f" * 64, **factories)
    assert counts == opened_after_attempt


def test_lineage_and_attempt_formula_are_stable():
    assert runner.LINEAGE_SHA256 == "48ba25321f3867940dee0e14aa80c3d3e9db57842d04d2410494dae5a8cafc5e"
    assert runner.runner_attempt_id("1" * 64, "2" * 64, "3" * 64) == runner.runner_attempt_id("1" * 64, "2" * 64, "3" * 64)


def test_runner_has_no_full_source_capability_or_post_prefix_utility_literal():
    source = inspect.getsource(runner)
    assert "extended-panels.csv" not in source and "2026-07" not in source

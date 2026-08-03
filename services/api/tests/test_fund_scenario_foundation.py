from __future__ import annotations

import base64
import hashlib
import json
from datetime import date
from dataclasses import replace

from sqlalchemy import create_engine, text
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from app.fund_policy.scenario_foundation import (
    REQUIRED_ACCOUNT_MEASURES,
    REQUIRED_SHOCKS,
    REFERENCE_PORTFOLIOS,
    SCENARIO_REGISTRY,
    ScenarioDefinition,
    run_reference_portfolio_scenarios,
    validate_account_results,
    validate_regime_evidence,
    validate_registry,
    validate_scenario_foundation,
)
from scripts.audit_fund_scenario_foundation import _account_evidence_audit, _regime_audit


def _sign_acceptance(payload):
    private_key = Ed25519PrivateKey.generate()
    public_key = private_key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    payload = {**payload, "reviewer_key_id": "reviewer-1"}
    message = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    payload["signature"] = base64.b64encode(private_key.sign(message)).decode("ascii")
    return payload, {
        "reviewer-1": {
            "public_key": base64.b64encode(public_key).decode("ascii"),
            "identity": payload["reviewer_identity"],
            "roles": [payload["reviewer_role"]],
        }
    }


def test_registry_contains_exactly_eight_required_scenarios_and_shocks():
    result = validate_registry()
    assert result["complete"] is True
    assert result["scenario_count"] == 8
    assert set(result["scenario_ids"]) == {
        "goldilocks",
        "reflation",
        "stagflation",
        "recession_disinflation",
        "fiscal_bond_selloff",
        "technology_drawdown",
        "energy_shock",
        "liquidity_crisis",
    }
    assert all(set(scenario.shocks) == set(REQUIRED_SHOCKS) for scenario in SCENARIO_REGISTRY)


def test_registry_fails_closed_when_a_shock_is_missing():
    original = SCENARIO_REGISTRY[0]
    incomplete = ScenarioDefinition(
        scenario_id=original.scenario_id,
        label=original.label,
        family=original.family,
        horizon=original.horizon,
        growth_state=original.growth_state,
        inflation_state=original.inflation_state,
        shocks={key: value for key, value in original.shocks.items() if key != "gold"},
    )
    result = validate_registry((incomplete, *SCENARIO_REGISTRY[1:]))
    assert result["complete"] is False
    assert "missing_shocks:goldilocks:gold" in result["issues"]


def _complete_account_evidence():
    measures = {measure: 0.01 for measure in REQUIRED_ACCOUNT_MEASURES}
    measures["portfolio_loss_amount"] = 1000.0
    measures["days_to_liquidate_95_pct"] = 1.0
    measures["sleeve_loss_contributions_pct"] = {"global_equity": 0.01}
    return {
        "owner_profile_id": "pilot_project_owner_personal_fund",
        "account_scope_hash": "a" * 64,
        "as_of_date": "2026-08-03",
        "nav": 100000.0,
        "policy_currency": "EUR",
        "position_snapshot_id": "snapshot-1",
        "position_snapshot_hash": "b" * 64,
        "model_version": "scenario-model-1",
        "model_content_hash": "c" * 64,
        "scenario_registry_hash": validate_registry()["content_hash"],
        "sleeve_taxonomy_hash": "f" * 64,
        "scenario_results": [
            {"scenario_id": scenario.scenario_id, "measures": dict(measures)}
            for scenario in SCENARIO_REGISTRY
        ],
    }


def _complete_regime_evidence(as_of="2026-08-03"):
    def observation(value, series_id):
        return {
            "value": value,
            "observation_date": "2026-07-01",
            "available_at": "2026-07-31",
            "source": "fixture",
            "series_id": series_id,
            "retrieved_at": "2026-07-31",
            "release_id": f"release-{series_id}",
            "revision_id": f"revision-{series_id}",
            "source_payload_hash": "d" * 64,
            "source_registry_hash": "9" * 64,
        }

    return {
        "as_of_date": as_of,
        "generated_at": as_of,
        "growth_state": "mixed",
        "inflation_state": "high",
        "regime_confidence": 0.6,
        "regime_dimensions": {
            "evidence_asof_date": as_of,
            "growth_state": "mixed",
            "inflation_state": "high",
            "source_registry_hash": "9" * 64,
            "unresolved_dimensions": [],
            "observations": {
                "growth": {
                    "gdp": observation(1.2, "GDP"),
                    "employment": observation(0.5, "EMPLOYMENT"),
                },
                "inflation": {
                    "hicp": observation(2.8, "HICP"),
                    "wages": observation(3.1, "WAGES"),
                },
            },
        },
    }


def test_account_results_are_distinct_from_registry_completeness():
    assert validate_registry()["complete"] is True
    result = validate_account_results(None)
    assert result["complete"] is False
    assert result["issues"] == ["current_account_scenario_evidence_absent"]


def test_account_results_require_every_measure_for_every_scenario():
    evidence = _complete_account_evidence()
    evidence["scenario_results"][0]["measures"].pop("portfolio_loss_pct")
    result = validate_account_results(evidence)
    assert result["complete"] is False
    assert "missing_account_measure:goldilocks:portfolio_loss_pct" in result["issues"]


def test_provisional_quantitative_foundation_never_claims_review_readiness_or_opens_gate():
    result = validate_scenario_foundation(
        account_evidence=_complete_account_evidence(),
        regime_evidence=_complete_regime_evidence(),
        as_of_date=date(2026, 8, 3),
    )
    assert result["registry"]["complete"] is True
    assert result["registry"]["calibration_accepted"] is False
    assert result["reference_portfolios"]["complete"] is True
    assert result["foundation_ready_for_independent_review"] is False
    assert result["gate_1"]["status"].startswith("closed")
    assert result["gate_1"]["opened_by_this_validator"] is False


def test_stale_regime_evidence_blocks_review_readiness():
    regime = _complete_regime_evidence("2026-06-01")
    for dimension in regime["regime_dimensions"]["observations"].values():
        for observation in dimension.values():
            observation["observation_date"] = "2026-05-01"
            observation["available_at"] = "2026-05-31"
    result = validate_scenario_foundation(
        account_evidence=_complete_account_evidence(),
        regime_evidence=regime,
        as_of_date=date(2026, 8, 3),
    )
    assert result["deployed_regime_evidence"]["fresh"] is False
    assert result["foundation_ready_for_independent_review"] is False


def test_quantitative_registry_has_units_ranges_lineage_and_stable_hash():
    first = validate_registry()
    second = validate_registry()

    assert first["complete"] is True
    assert first["content_hash"] == second["content_hash"]
    assert len(first["content_hash"]) == 64
    for scenario in SCENARIO_REGISTRY:
        for factor, shock in scenario.shocks.items():
            assert shock.lower <= shock.point <= shock.upper
            assert shock.unit
            assert shock.source_vintage == "2026-08-03"
            assert factor in REQUIRED_SHOCKS


def test_reference_portfolio_results_are_deterministic_and_contributions_reconcile():
    first = run_reference_portfolio_scenarios()
    second = run_reference_portfolio_scenarios()

    assert first["complete"] is True
    assert first["result_hash"] == second["result_hash"]
    assert first["capital_deployment_authorized"] is False
    assert set(first["portfolios"]) == {
        "equity_heavy", "balanced", "inflation_aware", "defensive", "diversified_multi_asset"
    }
    assert all(
        row["contributions_reconcile"]
        for portfolio in first["portfolios"].values()
        for row in portfolio["scenario_results"]
    )


def test_reference_portfolios_fail_closed_for_empty_sets_and_unsupported_sleeves():
    assert run_reference_portfolio_scenarios(portfolios={})["complete"] is False
    assert run_reference_portfolio_scenarios(registry=())["complete"] is False
    invalid = dict(REFERENCE_PORTFOLIOS)
    invalid["equity_heavy"] = {"unsupported": 1.0}
    result = run_reference_portfolio_scenarios(portfolios=invalid)
    assert result["complete"] is False
    assert "reference_portfolio_unsupported_sleeve:equity_heavy" in result["issues"]


def test_account_results_require_stage1_identity_hashes_and_arithmetic_reconciliation():
    evidence = _complete_account_evidence()
    acceptance, trusted_keys = _sign_acceptance({
        "artifact_type": "stage1_reconciliation_independent_acceptance",
        "decision": "accepted",
        "reviewer_role": "independent_codex_reviewer",
        "reviewer_identity": "stage1-reviewer-1",
        "signed_reconciliation": True,
        "owner_profile_id": evidence["owner_profile_id"],
        "account_scope_hash": evidence["account_scope_hash"],
        "position_snapshot_hash": evidence["position_snapshot_hash"],
        "stage1_artifact_hash": "e" * 64,
    })
    result = validate_account_results(
        evidence,
        as_of_date=date(2026, 8, 3),
        expected_owner_profile_id=evidence["owner_profile_id"],
        expected_account_scope_hash=evidence["account_scope_hash"],
        expected_sleeve_taxonomy_hash=evidence["sleeve_taxonomy_hash"],
        expected_sleeve_ids={"global_equity"},
        stage1_acceptance=acceptance,
        expected_stage1_artifact_hash="e" * 64,
        expected_registry_hash=evidence["scenario_registry_hash"],
        trusted_reviewer_keys=trusted_keys,
    )
    assert result["complete"] is True

    evidence["scenario_results"][0]["measures"]["portfolio_loss_amount"] = 0.0
    broken = validate_account_results(
        evidence,
        as_of_date=date(2026, 8, 3),
        expected_owner_profile_id=evidence["owner_profile_id"],
        expected_account_scope_hash=evidence["account_scope_hash"],
        expected_sleeve_taxonomy_hash=evidence["sleeve_taxonomy_hash"],
        expected_sleeve_ids={"global_equity"},
        stage1_acceptance=acceptance,
        expected_stage1_artifact_hash="e" * 64,
        expected_registry_hash=evidence["scenario_registry_hash"],
        trusted_reviewer_keys=trusted_keys,
    )
    assert broken["complete"] is False
    assert "account_loss_amount_not_reconciled:goldilocks" in broken["issues"]


def test_registry_calibration_cannot_be_accepted_by_renaming_methods():
    original = SCENARIO_REGISTRY[0]
    renamed = ScenarioDefinition(
        scenario_id=original.scenario_id,
        label=original.label,
        family=original.family,
        horizon=original.horizon,
        growth_state=original.growth_state,
        inflation_state=original.inflation_state,
        shocks={key: type(value)(**{**value.__dict__, "calibration_method": "self_attested"}) for key, value in original.shocks.items()},
    )
    result = validate_registry((renamed, *SCENARIO_REGISTRY[1:]), as_of_date=date(2026, 8, 3))
    assert result["calibration_accepted"] is False
    assert result["ready_for_use"] is False


def test_signed_empirical_calibration_can_flow_to_reference_engine():
    empirical = tuple(
        replace(
            scenario,
            shocks={
                key: replace(shock, calibration_method="empirical_point_in_time_historical_quantiles")
                for key, shock in scenario.shocks.items()
            },
        )
        for scenario in SCENARIO_REGISTRY
    )
    structural = validate_registry(empirical, as_of_date=date(2026, 8, 3))
    evidence = b'{"calibration":"fixture"}'
    acceptance, trusted_keys = _sign_acceptance({
        "artifact_type": "scenario_calibration_independent_acceptance",
        "decision": "accepted",
        "reviewer_role": "independent_codex_reviewer",
        "reviewer_identity": "reviewer-1",
        "calibration_author_identity": "researcher-1",
        "registry_version": structural["registry_version"],
        "registry_content_hash": structural["content_hash"],
        "calibration_evidence_hash": hashlib.sha256(evidence).hexdigest(),
        "accepted_at": "2026-08-03",
    })
    accepted = validate_registry(
        empirical,
        calibration_acceptance=acceptance,
        calibration_evidence=evidence,
        trusted_reviewer_keys=trusted_keys,
        as_of_date=date(2026, 8, 3),
    )
    assert accepted["ready_for_use"] is True
    reference = run_reference_portfolio_scenarios(registry=empirical, calibration_accepted=True)
    assert reference["complete"] is True
    assert reference["calibration_accepted"] is True

    forged = dict(acceptance)
    forged["reviewer_identity"] = "invented-reviewer"
    rejected = validate_registry(
        empirical,
        calibration_acceptance=forged,
        calibration_evidence=evidence,
        trusted_reviewer_keys=trusted_keys,
        as_of_date=date(2026, 8, 3),
    )
    assert rejected["calibration_accepted"] is False


def test_malformed_dates_and_inconsistent_regime_states_fail_closed():
    regime = _complete_regime_evidence()
    regime["as_of_date"] = "2026-08-03junk"
    regime["regime_dimensions"]["growth_state"] = "expansion"
    result = validate_regime_evidence(regime, as_of_date=date(2026, 8, 3))
    assert result["complete"] is False
    assert "regime_dimension_state_mismatch" in result["issues"]


def test_empty_future_or_malformed_regime_observations_fail_closed():
    regime = _complete_regime_evidence()
    regime["regime_confidence"] = 1.5
    regime["regime_dimensions"]["observations"]["growth"]["gdp"]["available_at"] = "2026-08-04"
    regime["regime_dimensions"]["observations"]["inflation"] = {"hicp": {}}

    result = validate_regime_evidence(regime, as_of_date=date(2026, 8, 3))

    assert result["complete"] is False
    assert "invalid_regime_confidence" in result["issues"]
    assert "regime_observation_invalid:growth:gdp" in result["issues"]
    assert "regime_observation_coverage_insufficient:inflation" in result["issues"]


def test_duplicate_unknown_and_out_of_range_account_scenarios_fail_closed():
    evidence = _complete_account_evidence()
    evidence["scenario_results"].append(evidence["scenario_results"][0])
    evidence["scenario_results"].append({"scenario_id": "unknown", "measures": {}})
    evidence["scenario_results"][1]["measures"]["portfolio_loss_pct"] = 2.0

    result = validate_account_results(evidence, as_of_date=date(2026, 8, 3))

    assert result["complete"] is False
    assert "duplicate_account_scenario_ids" in result["issues"]
    assert "unexpected_account_scenarios:unknown" in result["issues"]
    assert "invalid_account_measure:reflation:portfolio_loss_pct" in result["issues"]


def test_audit_reports_legacy_regime_freshness_but_withholds_deployed_evidence():
    engine = create_engine("sqlite:///:memory:")
    with engine.begin() as conn:
        conn.execute(text(
            "CREATE TABLE macro_regime ("
            "asof_date TEXT PRIMARY KEY, regime TEXT, generated_at TEXT)"
        ))
        conn.execute(text(
            "INSERT INTO macro_regime VALUES ('2026-08-03', 'expansion', '2026-08-03')"
        ))
        evidence, audit = _regime_audit(conn, {"macro_regime"})
    assert evidence is None
    assert audit["latest_as_of_date"] == "2026-08-03"
    assert audit["schema_complete"] is False
    assert "regime_dimensions" in audit["missing_columns"]


def test_regime_audit_excludes_rows_after_explicit_as_of_date():
    engine = create_engine("sqlite:///:memory:")
    with engine.begin() as conn:
        conn.execute(text(
            "CREATE TABLE macro_regime (asof_date TEXT, regime TEXT, generated_at TEXT, "
            "growth_state TEXT, inflation_state TEXT, regime_confidence REAL, regime_dimensions TEXT)"
        ))
        conn.execute(text(
            "INSERT INTO macro_regime VALUES "
            "('2026-08-02','expansion','2026-08-02','mixed','high',0.5,'{}'),"
            "('2026-08-04','recession','2026-08-04','falling','high',0.9,'{}')"
        ))
        evidence, audit = _regime_audit(conn, {"macro_regime"}, date(2026, 8, 3))

    assert evidence is not None
    assert evidence["as_of_date"] == "2026-08-02"
    assert audit["latest_as_of_date"] == "2026-08-02"


def test_audit_does_not_infer_account_results_from_positions():
    engine = create_engine("sqlite:///:memory:")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE portfolio_positions (user_id TEXT, account_id TEXT, symbol TEXT)"))
        evidence, audit = _account_evidence_audit(conn, {"portfolio_positions"}, "owner")
    assert evidence is None
    assert audit["table_present"] is False
    assert audit["reason"] == "no_canonical_current_account_scenario_results_table"

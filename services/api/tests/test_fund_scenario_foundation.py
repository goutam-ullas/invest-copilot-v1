from __future__ import annotations

from datetime import date

from sqlalchemy import create_engine, text

from app.fund_policy.scenario_foundation import (
    REQUIRED_ACCOUNT_MEASURES,
    REQUIRED_SHOCKS,
    SCENARIO_REGISTRY,
    ScenarioDefinition,
    validate_account_results,
    validate_registry,
    validate_scenario_foundation,
)
from scripts.audit_fund_scenario_foundation import _account_evidence_audit, _regime_audit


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
    measures = {measure: 1.0 for measure in REQUIRED_ACCOUNT_MEASURES}
    measures["sleeve_loss_contributions_pct"] = {"global_equity_core": 1.0}
    return {
        "user_id": "contact@example.com",
        "account_id": "primary",
        "as_of_date": "2026-08-03",
        "nav": 100000.0,
        "position_snapshot_id": "snapshot-1",
        "model_version": "scenario-model-1",
        "scenario_results": [
            {"scenario_id": scenario.scenario_id, "measures": dict(measures)}
            for scenario in SCENARIO_REGISTRY
        ],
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


def test_foundation_can_be_review_ready_but_never_opens_gate_one():
    regime = {
        "as_of_date": "2026-08-03",
        "growth_state": "mixed",
        "inflation_state": "high",
        "regime_confidence": 0.6,
        "regime_dimensions": {
            "evidence_asof_date": "2026-08-03",
            "unresolved_dimensions": [],
            "observations": {"growth": {"gdp": {}}, "inflation": {"pce": {}}},
        },
    }
    result = validate_scenario_foundation(
        account_evidence=_complete_account_evidence(),
        regime_evidence=regime,
        as_of_date=date(2026, 8, 3),
    )
    assert result["foundation_ready_for_independent_review"] is True
    assert result["gate_1"]["status"].startswith("closed")
    assert result["gate_1"]["opened_by_this_validator"] is False


def test_stale_regime_evidence_blocks_review_readiness():
    result = validate_scenario_foundation(
        account_evidence=_complete_account_evidence(),
        regime_evidence={
            "as_of_date": "2026-06-01",
            "growth_state": "expansion",
            "inflation_state": "high",
            "regime_confidence": 0.5,
            "regime_dimensions": {
                "evidence_asof_date": "2026-06-01",
                "unresolved_dimensions": [],
                "observations": {"growth": {"gdp": {}}, "inflation": {"pce": {}}},
            },
        },
        as_of_date=date(2026, 8, 3),
    )
    assert result["deployed_regime_evidence"]["fresh"] is False
    assert result["foundation_ready_for_independent_review"] is False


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


def test_audit_does_not_infer_account_results_from_positions():
    engine = create_engine("sqlite:///:memory:")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE portfolio_positions (user_id TEXT, account_id TEXT, symbol TEXT)"))
        evidence, audit = _account_evidence_audit(conn, {"portfolio_positions"}, "owner")
    assert evidence is None
    assert audit["table_present"] is False
    assert audit["reason"] == "no_canonical_current_account_scenario_results_table"

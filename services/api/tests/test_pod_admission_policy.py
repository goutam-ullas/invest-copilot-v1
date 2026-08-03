"""Full role-aware admission governs the combined paper roster."""
from __future__ import annotations

from copy import deepcopy

import pytest

from app.evals import combined_book as cb
from app.evals.pod_admission_policy import (
    POD_ADMISSION_EVIDENCE,
    POD_ADMISSION_EVIDENCE_VERSION,
    filter_registered_pod_specs,
)

pytestmark = pytest.mark.unit

PROVENANCE = {
    "source_artifact": "test-evidence.json",
    "measurement_run_id": "test-run-001",
    "measured_at": "2026-08-03",
    "methodology_version": "pod-admission:v2",
}
STRESS = {
    "GFC": {"covered": True, "cum_return": 0.08},
    "COVID": {"covered": True, "cum_return": 0.12},
}
LIQUIDITY = {
    "capacity_usd": 2_000_000,
    "target_allocation_usd": 100_000,
    "stress_exit_days": 2,
    "max_exit_days": 5,
}


def _common(role: str) -> dict:
    return {
        "role": role,
        "evidence_version": POD_ADMISSION_EVIDENCE_VERSION,
        "provenance": deepcopy(PROVENANCE),
        "uncond_corr": 0.05,
        "tail_corr": 0.02,
        "stress": deepcopy(STRESS),
    }


def _alpha() -> dict:
    return {
        **_common("alpha"),
        "corr_to_book": 0.05,
        "deflated_prob": 0.98,
        "net_performance": {"annual_return": 0.06, "sharpe": 0.55, "net_of_costs": True},
        "cost_model": {
            "validated": True,
            "includes_turnover": True,
            "includes_financing": True,
            "estimated_annual_cost_bps": 45,
            "budget_bps": 75,
        },
        "walk_forward": {
            "selection_frozen": True,
            "holdout_complete": True,
            "holdout_net_positive": True,
        },
        "implementation": {
            "feasible": True,
            "borrow_required": True,
            "borrow_evidence": True,
        },
    }


def _diversifier() -> dict:
    return {
        **_common("diversifier"),
        "corr_to_book": 0.05,
        "leave_one_out_risk_reduction": cb.DIVERSIFIER_MIN_RISK_REDUCTION,
        "risk_reduction_metric": "annualized_volatility",
        "turnover": {"annual_turnover": 1.4, "annual_turnover_limit": 2.0},
        "cost_model": {
            "validated": True,
            "includes_turnover": True,
            "net_contribution_positive": True,
            "estimated_annual_cost_bps": 50,
            "budget_bps": 80,
        },
        "liquidity": deepcopy(LIQUIDITY),
        "implementation": {"feasible": True},
    }


def _hedge() -> dict:
    return {
        **_common("hedge"),
        "convexity": {"measured": True, "payoff_slope": 1.4},
        "liquidity": deepcopy(LIQUIDITY),
        "annual_bleed": 0.012,
        "premium_budget": 0.02,
        "implementation_cost": {
            "measured": True,
            "estimated_annual_cost_bps": 35,
            "budget_bps": 50,
        },
        "implementation": {"feasible": True},
        "forward_monitoring": {
            "pre_registered": True,
            "active": True,
            "bleed_and_payoff_tracked": True,
        },
    }


@pytest.mark.parametrize("factory", [_alpha, _diversifier, _hedge])
@pytest.mark.parametrize("field", ["evidence_version", "provenance"])
def test_all_roles_fail_closed_without_versioned_provenance(factory, field):
    evidence = factory()
    evidence.pop(field)

    result = cb.pod_admission_routed(**evidence)

    assert result["admit"] is False
    assert "INCOMPLETE" in result["reason"]


def test_stale_evidence_or_methodology_version_is_rejected():
    stale_schema = _alpha()
    stale_schema["evidence_version"] = "pod-admission-evidence:v1"
    stale_method = _alpha()
    stale_method["provenance"]["methodology_version"] = "pod-admission:v1"

    assert cb.pod_admission_routed(**stale_schema)["admit"] is False
    assert cb.pod_admission_routed(**stale_method)["admit"] is False


def test_complete_alpha_evidence_admits():
    assert cb.pod_admission_routed(**_alpha())["admit"] is True


@pytest.mark.parametrize(
    "field",
    ["net_performance", "cost_model", "walk_forward", "implementation", "deflated_prob"],
)
def test_alpha_missing_required_evidence_fails_closed(field):
    evidence = _alpha()
    evidence.pop(field)

    assert cb.pod_admission_routed(**evidence)["admit"] is False


def test_alpha_requiring_borrow_needs_borrow_evidence():
    evidence = _alpha()
    evidence["implementation"].pop("borrow_evidence")

    result = cb.pod_admission_routed(**evidence)

    assert result["admit"] is False
    assert "implementation_and_borrow" in result["reason"]


def test_diversifier_requires_material_predeclared_risk_reduction():
    complete = cb.pod_admission_routed(**_diversifier())
    below_bar = _diversifier()
    below_bar["leave_one_out_risk_reduction"] = cb.DIVERSIFIER_MIN_RISK_REDUCTION - 0.001

    assert complete["admit"] is True
    assert cb.pod_admission_routed(**below_bar)["admit"] is False


@pytest.mark.parametrize(
    "field",
    ["turnover", "cost_model", "liquidity", "implementation", "risk_reduction_metric"],
)
def test_diversifier_missing_operational_evidence_fails_closed(field):
    evidence = _diversifier()
    evidence.pop(field)

    assert cb.pod_admission_routed(**evidence)["admit"] is False


def test_complete_hedge_evidence_admits_without_sharpe_bar():
    assert cb.pod_admission_routed(**_hedge())["admit"] is True


@pytest.mark.parametrize(
    "field",
    ["convexity", "liquidity", "annual_bleed", "premium_budget",
     "implementation_cost", "implementation", "forward_monitoring"],
)
def test_hedge_missing_required_evidence_fails_closed(field):
    evidence = _hedge()
    evidence.pop(field)

    assert cb.pod_admission_routed(**evidence)["admit"] is False


def test_hedge_bleed_and_implementation_cost_must_fit_budgets():
    expensive = _hedge()
    expensive["annual_bleed"] = 0.021
    costly = _hedge()
    costly["implementation_cost"]["estimated_annual_cost_bps"] = 51

    assert cb.pod_admission_routed(**expensive)["admit"] is False
    assert cb.pod_admission_routed(**costly)["admit"] is False


def test_frozen_long_vol_is_promising_but_not_fully_admitted():
    evidence = POD_ADMISSION_EVIDENCE["long_vol_tail_mt"]
    result = cb.pod_admission_routed(**evidence)
    unresolved = {check["check"] for check in result["checks"] if check["passed"] is None}

    assert result["admit"] is False
    assert {"positive_convexity", "liquidity_evidence",
            "annual_bleed_within_premium_budget",
            "implementation_cost_within_budget", "implementation_feasible",
            "forward_monitoring"} <= unresolved


def test_paper_roster_keeps_structural_core_but_no_unverified_candidate():
    specs = [
        ("core:v1", "qv_factor"),
        ("hedge:v1", "long_vol_tail_mt"),
        ("alpha:v1", "fx_carry"),
        ("trend:v1", "futures_trend"),
        ("unknown:v1", "new_candidate"),
    ]

    kept = filter_registered_pod_specs(specs, gate=cb.pod_admission_routed, who="test")

    assert kept == [("core:v1", "qv_factor")]


def test_every_frozen_record_has_versioned_provenance():
    for evidence in POD_ADMISSION_EVIDENCE.values():
        assert evidence["evidence_version"] == POD_ADMISSION_EVIDENCE_VERSION
        assert set(cb.REQUIRED_PROVENANCE_FIELDS) <= set(evidence["provenance"])
        assert all(evidence["provenance"][field] for field in cb.REQUIRED_PROVENANCE_FIELDS)


def test_production_builders_are_combined_paper_baselines_only():
    assert [book_type for _, book_type in cb.default_multistrat_specs()] == ["neutral_ls"]
    assert [book_type for _, book_type in cb.deterministic_multistrat_specs()] == ["qv_factor"]

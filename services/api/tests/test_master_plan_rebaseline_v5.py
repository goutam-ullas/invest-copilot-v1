import hashlib
import json
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[3]
ARTIFACT_PATH = (
    REPO_ROOT
    / "docs"
    / "fund"
    / "master-plan-rebaseline-v5-probabilistic-macro-overlay-2026-08-11.json"
)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _artifact() -> dict:
    return json.loads(ARTIFACT_PATH.read_text(encoding="utf-8"))


def test_every_authority_binding_matches_exact_bytes() -> None:
    artifact = _artifact()

    for binding in artifact["bindings"].values():
        path = REPO_ROOT / binding["path"]
        assert path.is_file()
        assert _sha256(path) == binding["sha256"]


def test_probabilistic_overlay_preserves_strategic_anchor_and_abstention() -> None:
    artifact = _artifact()
    translation = artifact["portfolio_translation_contract"]
    missingness = artifact["missingness_aware_probability_contract"]

    assert artifact["supersession"]["static_strategic_policy_dependency_on_macro_overlay"] is False
    assert translation["strategic_anchor_always_present"] is True
    assert translation["active_tilt_is_bounded"] is True
    assert missingness["joint_complete_case_required"] is False
    assert missingness["module_level_PIT_admission_required_before_historical_use"] is True
    assert missingness["all_modules_missing_behavior"].endswith("zero_active_tilt")
    assert missingness["missingness_as_predictor"] is False


def test_debt_cycle_is_a_slow_prior_not_a_precise_timer() -> None:
    debt = _artifact()["debt_cycle_contract"]

    assert debt["included"] is True
    assert debt["role"] == "slow_moving_vulnerability_prior_and_conditional_risk_cap"
    assert debt["not_a_precise_crisis_timer"] is True
    assert "no_universal_credit_coefficient_without_held_out_country_support" in debt[
        "required_transfer_controls"
    ]


def test_Claude_results_are_not_silently_promoted() -> None:
    research = _artifact()["research_inputs_not_authority_bindings"]

    assert research["Claude_macro_probability_result"]["allocation_authority"] is False
    assert research["Claude_theme_branch_result"]["allocation_authority"] is False
    assert "failed_conditional_model_cannot_be_consumed" in _artifact()[
        "debt_cycle_contract"
    ]["Claude_credit_gauge_disposition"]
    assert _artifact()["probability_and_claim_governance"][
        "probability_skill_implies_portfolio_skill"
    ] is False


def test_evaluation_has_forecast_portfolio_and_strong_nulls() -> None:
    design = _artifact()["candidate_and_evaluation_design"]

    assert design["results_blind_preregistration_required"] is True
    assert design["candidate_count_must_be_power_bounded_before_outcomes_open"] is True
    assert "expanding_climatology" in design["forecast_benchmarks"]
    assert "canonical_static_strategic_anchor" in design["portfolio_benchmarks"]
    assert "simple_price_trend_and_risk_control" in design["portfolio_benchmarks"]
    assert design["forecast_gates"]
    assert design["portfolio_gates"]
    assert design["failed_or_underpowered_consequence"].endswith(
        "cannot_support_active_weight"
    )


def test_staggering_is_explicit_and_does_not_open_execution_authority() -> None:
    artifact = _artifact()
    translation = artifact["portfolio_translation_contract"]
    authority = artifact["authority"]

    assert "predeclared_fraction" in translation["staggering_rule"]
    assert translation[
        "no_trade_when_expected_incremental_utility_does_not_exceed_cost_and_uncertainty_buffer"
    ] is True
    assert authority["candidate_or_module_admission"] is False
    assert authority["active_portfolio_weight"] is False
    assert authority["allocation"] is False
    assert authority["deployment"] is False
    assert authority["orders"] is False
    assert authority["trades"] is False


def test_static_and_macro_work_are_parallel_but_empirical_combination_is_gated() -> None:
    integration = _artifact()["master_plan_integration"]
    parallelism = integration["parallelism"]

    assert parallelism["static_strategic_candidate_construction_can_continue_without_PMO1"] is True
    assert parallelism["module_lineage_work_can_run_in_parallel_with_static_frontier_work"] is True
    assert parallelism[
        "PMO1_empirical_combination_waits_for_module_admission_and_results_blind_preregistration"
    ] is True
    assert integration["critical_path_order"].index(
        "construct_prior_driven_static_strategic_candidates_and_risk_frontier"
    ) < integration["critical_path_order"].index(
        "research_bounded_probabilistic_directional_and_staggered_macro_overlays"
    )

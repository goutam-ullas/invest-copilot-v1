import hashlib
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
PATH = ROOT / "docs/fund/master-plan-rebaseline-v8-probabilistic-macro-authority-closure-2026-08-11.json"


def value():
    return json.loads(PATH.read_text())


def test_bindings():
    for binding in value()["bindings"].values():
        path = ROOT / binding["path"]
        assert hashlib.sha256(path.read_bytes()).hexdigest() == binding["sha256"]


def test_every_executable_research_phase_is_conditionally_mapped():
    phases = value()["conditional_research_authority"]
    assert set(phases) == {
        "PMO1_2_taxonomy_and_contract_construction",
        "PMO1_3_module_construction_and_power_assessment",
        "PMO1_7_phase_A_forecast_execution",
        "PMO1_9_phase_B_translation_execution",
        "PMO1_10_phase_C_confirmation",
        "PMO1_12_forward_shadow_ledger",
    }
    for phase in phases.values():
        assert phase["authorized"] is True
        assert phase["preconditions"]
        assert phase["data_scope"]


def test_phase_conditions_match_required_order_and_data_separation():
    phases = value()["conditional_research_authority"]
    assert phases["PMO1_2_taxonomy_and_contract_construction"] == {
        "authorized": True,
        "preconditions": ["clean_exact_hash_v8_independent_review"],
        "data_scope": "metadata_lineage_and_synthetic_values_only",
    }
    assert phases["PMO1_3_module_construction_and_power_assessment"] == {
        "authorized": True,
        "preconditions": [
            "clean_exact_hash_v8_independent_review",
            "results_blind_module_contract",
        ],
        "data_scope": "owner_internal_and_public_PIT_inputs_no_portfolio_outcomes",
    }
    assert phases["PMO1_7_phase_A_forecast_execution"]["preconditions"] == [
        "separate_owner_admission_for_every_consumed_module", "exact_anchor_freeze",
        "exact_phase_A_preregistration", "clean_phase_A_implementation_review",
        "sealed_origin_availability_masks",
    ]
    assert phases["PMO1_7_phase_A_forecast_execution"]["data_scope"] == "admitted_PIT_features_and_forecast_outcomes_only_no_portfolio_returns"
    assert phases["PMO1_9_phase_B_translation_execution"]["preconditions"] == [
        "exact_anchor_freeze", "exact_phase_A_forecast_freeze",
        "exact_phase_B_preregistration", "clean_phase_B_implementation_review",
        "final_utility_block_cryptographically_withheld",
    ]
    assert phases["PMO1_9_phase_B_translation_execution"]["data_scope"] == (
        "phase_B_training_and_validation_portfolio_blocks_only"
    )
    assert phases["PMO1_10_phase_C_confirmation"]["preconditions"] == [
        "exact_phase_B_composite_freeze", "clean_pre_execution_confirmation_review",
        "unused_final_utility_block_attestation",
    ]
    assert phases["PMO1_10_phase_C_confirmation"]["data_scope"] == "one_untouched_final_utility_block_one_execution_no_retry"
    assert phases["PMO1_12_forward_shadow_ledger"]["preconditions"] == [
        "clean_independent_terminal_review", "write_once_ledger_implementation_review",
        "paper_only_zero_active_weight_configuration",
    ]
    assert phases["PMO1_12_forward_shadow_ledger"]["data_scope"] == (
        "new_forward_claims_and_paper_targets_no_orders_or_broker_execution"
    )


def test_conditional_authority_cannot_flow_or_self_expand():
    semantics = value()["conditional_execution_semantics"]
    assert semantics == {
        "all_preconditions_conjunctive": True,
        "missing_or_failed_precondition": "not_authorized_abstain_and_stop",
        "authority_is_single_phase_single_version_and_data_scope_bound": True,
        "authority_does_not_flow_to_later_phase": True,
        "execution_result_does_not_self_authorize_admission_or_next_phase": True,
        "database_and_private_research_value_access": (
            "authorized_only_inside_the_named_phase_data_scope_after_all_preconditions"
        ),
        "provider_access": (
            "authorized_only_for_predeclared_owner_entitled_or_public_sources_inside_the_named_phase_contract"
        ),
        "phase_C_retry": False,
    }


def test_current_and_live_authority_remain_closed():
    artifact = value()
    assert artifact["current_effect"]["PMO1_active_weight"] == 0
    for key in ("phase_A_currently_executable", "phase_B_currently_executable", "phase_C_currently_executable", "forward_shadow_currently_executable"):
        assert artifact["current_effect"][key] is False
    assert artifact["authority"] == {
        "conditional_research_phases_exactly_as_mapped": True,
        "candidate_or_module_admission": False,
        "policy_adoption": False,
        "active_portfolio_weight": False,
        "allocation": False,
        "deployment": False,
        "orders": False,
        "trades": False,
    }

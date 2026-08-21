#!/usr/bin/env python3
"""Build the V15 Program A availability and Program B opportunity-set foundations."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[3]
API = ROOT / "services/api"
sys.path.insert(0, str(API))

from app.fund_policy.v15_foundation_v1 import (  # noqa: E402
    assess_origins,
    validate_candidates,
    validate_no_authority,
    validate_product_sources,
)


PLAN = ROOT / "docs/fund/master-plan-v15-current-state-adaptive-allocation-and-expanded-opportunity-set-2026-08-21.md"
PREREG = ROOT / "docs/fund/v15-program-a-preregistration-v1-2026-08-21.md"
A_OUT = ROOT / "docs/fund/v15-program-a-origin-availability-v1-2026-08-21.json"
A_2012 = ROOT / "docs/fund/v15-program-a-2012-source-checkpoint-v1-2026-08-21.md"
B_JSON = ROOT / "docs/fund/v15-program-b-expanded-opportunity-inventory-v1-2026-08-21.json"
B_MEMO = ROOT / "docs/fund/v15-program-b-expanded-opportunity-inventory-v1-2026-08-21.md"
B_PRODUCT_MANIFEST = ROOT / "docs/fund/v15-program-b-exact-product-source-manifest-v1-2026-08-21.json"

BINDINGS = {
    "f9_inventory": ROOT / "docs/fund/f9-local-evidence-inventory-v1-2026-08-21.md",
    "f9_result": ROOT / "docs/fund/f9-historical-future-blind-result-v1-2026-08-21.json",
    "f9_review": ROOT / "docs/fund/f9-independent-adversarial-review-v1-2026-08-21.md",
    "f8_starting_conditions": ROOT / "docs/fund/f8-current-starting-conditions-assessment-v1-2026-08-20.json",
    "f8_scoreability": ROOT / "docs/fund/f8-regime-scoreability-assessment-v1-2026-08-20.json",
    "l4_disposition": ROOT / "docs/fund/v14-l4-terminal-disposition-v1-2026-08-21.md",
    "d5_qv": ROOT / "docs/fund/d5-evidence-pack-qv-v1-2026-08-14.json",
    "d5_managed_futures": ROOT / "docs/fund/d5-evidence-pack-futures-trend-v1-2026-08-14.json",
    "d5_tail": ROOT / "docs/fund/d5-tail-insurance-sizing-and-premium-budget-v1-2026-08-15.md",
    "equity_research": ROOT / "docs/fund/plan-risk-core-and-conviction-sleeve-2026-08-20.md",
}

AUTHORITY = {"selection": False, "allocation": False, "deployment": False, "orders": False, "trades": False}


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def candidate(candidate_id, family, role, exposure, overlap, evidence, data, vehicle, disposition, next_test, blockers):
    return {
        "candidate_id": candidate_id, "family": family, "role": role,
        "economic_exposure": exposure, "base_overlap": overlap,
        "local_evidence": evidence, "data_readiness": data, "vehicle_readiness": vehicle,
        "disposition": disposition, "next_test": next_test, "blockers": blockers,
    }


def main() -> None:
    for path in (PLAN, PREREG, A_2012, B_PRODUCT_MANIFEST, *BINDINGS.values()):
        if not path.is_file():
            raise ValueError(f"missing V15 foundation input: {path}")
    validate_no_authority(AUTHORITY)
    origins = [
        {"origin": "2002", "macro_vintage": "MISSING", "equity_starting_conditions_vintage": "RECONSTRUCTED_NON_VINTAGE", "rates_and_inflation_vintage": "RECONSTRUCTED_NON_VINTAGE", "six_sleeve_successor_outcomes": "MISSING"},
        {"origin": "2007", "macro_vintage": "PARTIAL_PIT", "equity_starting_conditions_vintage": "MISSING", "rates_and_inflation_vintage": "PARTIAL_PIT", "six_sleeve_successor_outcomes": "PARTIAL_PIT"},
        {"origin": "2012", "macro_vintage": "PARTIAL_PIT", "equity_starting_conditions_vintage": "PARTIAL_PIT", "rates_and_inflation_vintage": "PARTIAL_PIT", "six_sleeve_successor_outcomes": "EXACT_PIT"},
        {"origin": "2017", "macro_vintage": "PARTIAL_PIT", "equity_starting_conditions_vintage": "MISSING", "rates_and_inflation_vintage": "PARTIAL_PIT", "six_sleeve_successor_outcomes": "EXACT_PIT"},
        {"origin": "2022", "macro_vintage": "PARTIAL_PIT", "equity_starting_conditions_vintage": "MISSING", "rates_and_inflation_vintage": "PARTIAL_PIT", "six_sleeve_successor_outcomes": "EXACT_PIT"},
    ]
    availability = assess_origins(origins)
    a_result = {
        "schema_version": "1.0", "artifact": "v15_program_a_origin_availability_v1",
        "status": "FULL_COUNTERFACTUAL_BLOCKED_VINTAGE_CORRECT_INPUTS_INCOMPLETE",
        "origin_evidence": origins, "assessment": availability,
        "existing_discovery_evidence": {
            "f9_three_asset_shadow": "MIXED_NOT_REGIME_STABLE_NO_RERUN",
            "f8_regime_panel": "UNDERPOWERED_AND_NO_PORTFOLIO_RETURN_EDGE",
            "v14_l4": "RETIRED_PERMANENT_RISK_INCREASE_NOT_ADAPTATION",
        },
        "minimum_acquisition_gaps": [
            "global_equity_dividend_buyback_earnings_and_valuation_snapshots_at_each_origin",
            "vintage_correct_EUR_real_yield_term_premium_credit_liquidity_and_fiscal_inputs",
            "gold_commodity_and_linker_starting_conditions_with_consistent_successor_returns",
            "automated_post_origin_mutation_and_cutoff_leakage_test",
        ],
        "permitted_next_work": ["source_acquisition_design", "synthetic_policy_translation_kernel", "power_analysis_after_eligible_origins_known"],
        "prohibited_next_work": ["historical_outcome_run", "origin_substitution", "three_asset_shadow_relabeling", "allocation"],
        "bindings": {"plan": sha(PLAN), "preregistration": sha(PREREG), "source_checkpoint_2012": sha(A_2012), **{name: sha(path) for name, path in BINDINGS.items() if name.startswith("f8") or name.startswith("f9") or name == "l4_disposition"}},
        "authority": AUTHORITY,
    }
    A_OUT.write_text(json.dumps(a_result, indent=2, sort_keys=True) + "\n")

    candidates = [
        candidate("regional_equity_buckets", "public_equity", "growth_beta", "regional_equity_premia", "high_global_equity_overlap", "global_expansion_measured_mainly_as_beta", "partial", "ucits_class_available_exact_products_pending", "ADVANCE_CHEAP_RESEARCH", "regional_concentration_valuation_and_cost_decomposition", ["pit_global_bucket_history", "withholding_and_currency_conventions"]),
        candidate("equity_value_quality_profitability", "public_equity", "strategic_factor_tilt", "long_only_value_quality_profitability", "replaces_part_of_global_equity", "quality_and_value_mechanisms_positive_but_etf_fidelity_weak", "partial", "candidate_products_identified_not_admitted", "ADVANCE_EXACT_PRODUCT_AND_DATA_DUE_DILIGENCE", "pit_factor_index_and_etf_fidelity_comparison", ["global_pit_fundamentals", "factor_definition_drift"]),
        candidate("us_qv_long_only", "public_equity", "alpha_candidate", "us_quality_value_long_only", "replaces_part_of_global_equity", "promising_mechanism_long_short_record_not_transferable", "us_pit_partial", "candidate_products_and_direct_path_pending", "ADVANCE_EXACT_PRODUCT_AND_DATA_DUE_DILIGENCE", "etf_pair_vs_direct_qv_pit_and_forward_test", ["exact_long_only_identity", "international_extension", "forward_gate"]),
        candidate("sovereign_duration_buckets", "sovereign", "diversifier_and_carry", "short_intermediate_long_duration", "decomposes_nominal_bonds", "base_duration_role_established", "good", "ucits_class_available_exact_products_pending", "ADVANCE_CHEAP_RESEARCH", "yield_duration_roll_scenario_frontier_shift", ["exact_currency_hedge_and_term_premium"]),
        candidate("global_developed_sovereigns", "sovereign", "diversifier", "currency_hedged_global_government_bonds", "broadens_eur_government_bonds", "not_yet_measured", "partial", "ucits_class_available_exact_products_pending", "ADVANCE_CHEAP_RESEARCH", "currency_hedged_sovereign_diversification_test", ["hedged_index_history", "country_and_duration_mapping"]),
        candidate("eur_investment_grade_credit", "credit", "return_and_diversification", "eur_investment_grade_spread_and_duration", "nominal_duration_plus_credit_spread", "not_yet_measured", "partial", "ucits_class_available_exact_products_pending", "ADVANCE_CHEAP_RESEARCH", "spread_default_duration_and_liquidity_decomposition", ["pit_spreads", "default_and_downgrade_history"]),
        candidate("global_investment_grade_credit", "credit", "return_and_diversification", "hedged_global_investment_grade_credit", "duration_plus_global_credit", "not_yet_measured", "partial", "ucits_class_available_exact_products_pending", "ADVANCE_CHEAP_RESEARCH", "hedged_global_credit_frontier_shift", ["hedged_index_history", "withholding_and_currency"]),
        candidate("high_yield_credit", "credit", "return_premium", "high_yield_spread_and_default_risk", "high_equity_and_liquidity_overlap", "not_yet_measured", "partial", "ucits_class_available_exact_products_pending", "ADVANCE_CHEAP_RESEARCH", "equity_beta_default_and_liquidity_replication_test", ["tail_default_history", "spread_duration"]),
        candidate("emerging_market_debt", "credit", "return_and_currency_premium", "hard_and_local_currency_em_debt", "equity_currency_and_credit_overlap", "not_yet_measured", "partial", "ucits_class_available_exact_products_pending", "ADVANCE_CHEAP_RESEARCH", "hard_vs_local_currency_role_and_tail_test", ["currency_convention", "defaults", "withholding"]),
        candidate("listed_real_estate", "real_assets", "inflation_sensitive_growth", "global_reits", "equity_plus_rate_sensitivity", "only_indirectly_held_in_global_equity", "good", "ucits_class_available_exact_products_pending", "ADVANCE_CHEAP_RESEARCH", "equity_duration_replication_and_inflation_test", ["global_index_pit_history", "tax_leakage"]),
        candidate("listed_infrastructure", "real_assets", "inflation_sensitive_growth", "global_listed_infrastructure", "equity_plus_duration_and_regulation", "only_indirectly_held_in_global_equity", "partial", "ucits_class_available_exact_products_pending", "ADVANCE_CHEAP_RESEARCH", "equity_beta_rate_and_inflation_frontier_shift", ["definition_and_sector_concentration"]),
        candidate("natural_resource_equities", "real_assets", "inflation_sensitive_growth", "resource_producer_equities", "equity_plus_commodity_beta", "not_yet_measured", "partial", "ucits_class_available_exact_products_pending", "ADVANCE_CHEAP_RESEARCH", "commodity_replication_and_drawdown_test", ["sector_concentration", "spot_vs_equity_mechanism"]),
        candidate("funded_managed_futures", "diversifiers", "diversifier", "multi_asset_time_series_trend_vehicle", "economically_distinct_if_product_tracks", "paper_only_product_due_diligence_in_progress", "proxy_only", "exact_selection_and_tax_evidence_pending", "ADVANCE_EXACT_PRODUCT_AND_DATA_DUE_DILIGENCE", "product_net_return_tracking_tax_and_crisis_test", ["investable_product_history", "dutch_tax_evidence", "forward_gate"]),
        candidate("liquid_market_neutral_arp", "diversifiers", "diversifier", "market_neutral_alternative_risk_premia", "potential_hidden_equity_credit_and_short_vol", "no_admitted_candidate", "poor", "opaque_products_and_fees", "HOLD_EVIDENCE_OR_IMPLEMENTATION_BLOCKED", "transparency_factor_replication_and_fee_screen", ["transparent_positions", "financing", "tail_exposure"]),
        candidate("defined_loss_tail_insurance", "hedges", "hedge", "rolled_index_puts_or_defined_loss_vehicle", "explicit_crisis_protection", "current_contract_and_1500_eur_budget_arithmetic_unfavorable", "quotes_pending", "omwn_coarse_oesx_basis_risk", "REJECT_CURRENT_EXPRESSION", "reopen_only_after_budget_or_nav_materially_changes", ["premium_budget", "contract_sizing", "basis_risk"]),
        candidate("insurance_linked_securities", "specialist_liquid_risk", "diversifier", "catastrophe_and_insurance_event_risk", "potentially_low_market_beta", "not_yet_measured", "poor", "eligible_vehicle_liquidity_unknown", "HOLD_EVIDENCE_OR_IMPLEMENTATION_BLOCKED", "ucits_vehicle_data_event_and_liquidity_screen", ["event_loss_data", "valuation_lag", "liquidity", "vehicle_access"]),
        candidate("defensive_currency_overlay", "hedges", "diversifier", "systematic_currency_defense", "overlays_existing_foreign_exposure", "no_admitted_signal", "partial", "implementation_possible_rule_absent", "HOLD_EVIDENCE_OR_IMPLEMENTATION_BLOCKED", "freeze_hedge_vs_active_currency_question", ["signal_rule", "carry_and_tax", "forward_gate"]),
        candidate("crypto", "speculative", "speculative_return", "digital_asset_beta", "uncertain_macro_and_liquidity_overlap", "no_strategic_need_established", "good_price_data_weak_fundamental_anchor", "eligible_products_possible_not_researched", "DEFER_OUTSIDE_FIRST_LIQUID_MANDATE", "none_before_separate_owner_hypothesis", ["role", "valuation_anchor", "tail_and_custody"]),
        candidate("private_assets", "illiquid", "illiquidity_premium", "private_equity_credit_and_real_assets", "stale_marks_and_public_beta_overlap", "outside_liquid_mandate", "poor_comparable_pit", "access_fees_and_lockups", "DEFER_OUTSIDE_FIRST_LIQUID_MANDATE", "future_scale_and_liquidity_case", ["access", "fees", "valuation", "liquidity", "small_nav"]),
    ]
    counts = validate_candidates(candidates)
    product_source_counts = validate_product_sources(json.loads(B_PRODUCT_MANIFEST.read_text())["products"])
    b_result = {
        "schema_version": "1.0", "artifact": "v15_program_b_expanded_opportunity_inventory_v1",
        "status": "LOCAL_EVIDENCE_CHEAP_SCREEN_COMPLETE_EXACT_PRODUCTS_AND_DATA_PENDING",
        "candidate_count": len(candidates), "disposition_counts": counts,
        "exact_product_source_count": sum(product_source_counts.values()),
        "product_source_grade_counts": product_source_counts,
        "candidates": candidates,
        "rules": {
            "base_frontier_is_control": True,
            "one_candidate_at_a_time_before_combinations": True,
            "historical_best_weight_search": False,
            "alpha_requires_forward_gate": True,
        },
        "bindings": {"plan": sha(PLAN), "exact_product_source_manifest": sha(B_PRODUCT_MANIFEST), **{name: sha(path) for name, path in BINDINGS.items() if name.startswith("d5") or name == "equity_research"}},
        "authority": AUTHORITY,
    }
    B_JSON.write_text(json.dumps(b_result, indent=2, sort_keys=True) + "\n")
    lines = [
        "# V15 Program B Expanded Opportunity Inventory v1", "",
        "**Status:** local-evidence cheap screen complete; exact products and data remain pending.", "",
        f"Candidates screened: **{len(candidates)}**.", "",
        "| Candidate | Family | Role | Disposition | Next test |", "|---|---|---|---|---|",
    ]
    for item in candidates:
        lines.append(f"| `{item['candidate_id']}` | {item['family']} | {item['role']} | `{item['disposition']}` | {item['next_test']} |")
    lines += [
        "", "## Immediate Research Queue", "",
        "1. Sovereign duration buckets and EUR investment-grade credit: cheapest clean extensions of the existing bond sleeve.",
        "2. Equity factor/region implementation: compare broad global, multi-ETF, and U.S. QV satellite without transferring long/short evidence.",
        "3. Listed real estate, infrastructure, and natural-resource equities: test whether they add anything beyond equity, duration, and commodity replication.",
        "4. Funded managed futures: continue exact-product, tax, and net-history due diligence; no proxy promotion.",
        "5. High yield and emerging-market debt: evaluate as return-risk exposures, not presumed diversifiers.",
        "", "No selection, allocation, deployment, orders, or trades are authorized.", "",
    ]
    B_MEMO.write_text("\n".join(lines))
    print(json.dumps({
        "program_a_status": a_result["status"],
        "program_a_sha256": sha(A_OUT),
        "program_b_status": b_result["status"],
        "program_b_sha256": sha(B_JSON),
        "candidate_count": len(candidates),
        "disposition_counts": counts,
    }, sort_keys=True))


if __name__ == "__main__":
    main()

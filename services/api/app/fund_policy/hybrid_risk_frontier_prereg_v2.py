"""Results-blind hybrid strategic frontier and active-overlay preregistration."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / "docs/fund/stage4-hybrid-risk-frontier-prereg-v2-2026-08-08.json"
ARTIFACT_SHA256 = "414f7150bc7b7ce4f6e1297c961dc546bd4b0fa7cdbb416a3f824132e744d004"
TIERS = ("defensive", "balanced", "growth", "aggressive", "maximum_liquid_growth")
SLEEVES = ("global_public_equity", "eur_high_quality_nominal_bonds", "global_inflation_linked_bonds_eur_hedged", "gold", "broad_commodities", "eur_cash_and_short_sovereigns")
CURRENT_ELIGIBLE = {"defensive": True, "balanced": True, "growth": False, "aggressive": False, "maximum_liquid_growth": False}
AUTHORITY = {"research_candidates_and_rules_declared": True, "outcome_access_authorized": False, "optimizer_execution_authorized": False, "empirical_winner_selection_authorized": False, "policy_weights_approved": False, "active_overlay_approved": False, "instrument_selection_authorized": False, "allocation_authorized": False, "capital_deployment_authorized": False, "orders_authorized": False, "trades_authorized": False}


def _validate_payload(payload: Mapping[str, Any], *, repo_root: Path) -> Mapping[str, Any]:
    required = {"schema_version", "artifact", "as_of_date", "owner_profile_id", "status", "supersession", "bindings", "research_question", "sleeve_order", "strategic_risk_frontier", "risk_preference_policy", "common_ex_ante_risk_scaler", "active_challengers", "robust_optimizer_program", "matched_risk_evaluation", "Pareto_option_contract", "execution_sequence", "authority"}
    if set(payload) != required:
        raise ValueError("hybrid prereg schema differs")
    identity = (payload["schema_version"], payload["artifact"], payload["as_of_date"], payload["owner_profile_id"], payload["status"])
    if identity != ("2.0", "stage4_hybrid_risk_frontier_prereg_v2", "2026-08-08", "pilot_project_owner_personal_fund", "results_blind_hybrid_successor_pending_independent_review_and_owner_acceptance"):
        raise ValueError("hybrid prereg identity differs")
    if payload["authority"] != AUTHORITY:
        raise ValueError("hybrid prereg authority differs")
    if payload["sleeve_order"] != list(SLEEVES):
        raise ValueError("hybrid sleeve order differs")
    for binding in payload["bindings"].values():
        if set(binding) != {"path", "sha256"}:
            raise ValueError("hybrid binding schema differs")
        path = repo_root / binding["path"]
        if hashlib.sha256(path.read_bytes()).hexdigest() != binding["sha256"]:
            raise ValueError("hybrid bound artifact differs")
    frontier = payload["strategic_risk_frontier"]
    if tuple(frontier) != TIERS:
        raise ValueError("hybrid risk tiers differ")
    previous_upper = 0.0
    for tier, candidate in frontier.items():
        lower, upper = candidate["research_volatility_band"]
        if lower < previous_upper or lower >= upper or upper > 0.22:
            raise ValueError("hybrid risk bands overlap or differ")
        previous_upper = upper
        weights = candidate["weights"]
        if tuple(weights) != SLEEVES or abs(sum(weights.values()) - 1.0) > 1e-12 or any(value < 0 or value > 1 for value in weights.values()):
            raise ValueError("hybrid frontier weights differ")
        if candidate["current_mandate_eligible_if_evidence_passes"] is not CURRENT_ELIGIBLE[tier]:
            raise ValueError("hybrid mandate eligibility differs")
    preference = payload["risk_preference_policy"]
    if preference["current_owner_hard_volatility_ceiling"] != 0.10 or preference["capital_policy_above_current_ceiling_authorized"] is not False or preference["mandate_amendment_and_owner_acceptance_required_above"] != 0.10:
        raise ValueError("hybrid owner risk boundary differs")
    scaler = payload["common_ex_ante_risk_scaler"]
    if scaler["leverage_permitted"] is not False or scaler["same_scaler_required_for_active_and_static_matched_pair"] is not True:
        raise ValueError("hybrid common risk scaler differs")
    active = payload["active_challengers"]
    if active["long_cash_trend_common_volatility_control"]["shorting_permitted"] is not False:
        raise ValueError("hybrid trend shorting differs")
    for challenger in ("regime_bounded_tilt_common_volatility_control", "valuation_bounded_tilt_common_volatility_control", "managed_futures"):
        if active[challenger]["capital_weight"] != 0.0 or not active[challenger]["status"].startswith("paper_only"):
            raise ValueError("hybrid paper challenger boundary differs")
    matched = payload["matched_risk_evaluation"]
    if matched["unit_of_comparison"] != "active_rule_vs_named_static_reference_on_same_anchor_with_same_common_ex_ante_risk_scaler" or matched["historical_pass_grants_capital_authority"] is not False:
        raise ValueError("hybrid matched-risk rule differs")
    optimizer = payload["robust_optimizer_program"]
    if optimizer["exact_solver_and_uncertainty_set_required_before_outcome_access"] is not True or optimizer["optimizer_weights_authorized"] is not False:
        raise ValueError("hybrid optimizer gate differs")
    return {"valid": True, "tier_count": 5, "current_mandate_eligible_tiers": ["defensive", "balanced"], "above_mandate_research_tiers": ["growth", "aggressive", "maximum_liquid_growth"], "outcome_access_authorized": False, "allocation_authorized": False}


def validate_raw(raw: bytes, *, repo_root: Path = REPO_ROOT) -> Mapping[str, Any]:
    if hashlib.sha256(raw).hexdigest() != ARTIFACT_SHA256:
        raise ValueError("hybrid prereg exact artifact differs")
    payload = json.loads(raw.decode("ascii"))
    if not isinstance(payload, dict):
        raise ValueError("hybrid prereg JSON object required")
    return _validate_payload(payload, repo_root=repo_root)


def load_and_validate(path: Path = DEFAULT_PATH) -> Mapping[str, Any]:
    return validate_raw(path.read_bytes())

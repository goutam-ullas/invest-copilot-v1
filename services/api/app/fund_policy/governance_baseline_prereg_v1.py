"""Results-blind governance baseline preregistration v1."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / "docs/fund/stage4-governance-baseline-policy-prereg-v1-2026-08-08.json"
ARTIFACT_SHA256 = "f2f6bbcbd35efd9b8a8656c69ae4668321f9e239a09f116cdc5aabdadae8dd19"
SLEEVES = ("global_public_equity", "eur_high_quality_nominal_bonds", "global_inflation_linked_bonds_eur_hedged", "gold", "broad_commodities", "eur_cash_and_short_sovereigns")
CAPS = {"global_public_equity": 0.60, "eur_high_quality_nominal_bonds": 0.35, "global_inflation_linked_bonds_eur_hedged": 0.20, "gold": 0.15, "broad_commodities": 0.10, "eur_cash_and_short_sovereigns": 0.15}
AUTHORITY = {"candidate_research_weights_declared": True, "outcome_access_authorized": False, "empirical_candidate_selection_authorized": False, "policy_weights_approved": False, "instrument_selection_authorized": False, "allocation_authorized": False, "capital_deployment_authorized": False, "orders_authorized": False, "trades_authorized": False}


def _validate_payload(payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT) -> Mapping[str, Any]:
    required = {"schema_version", "artifact", "as_of_date", "owner_profile_id", "status", "bindings", "design", "sleeves", "fixed_candidate_grid", "owner_constraints", "stress_contract", "measurement_and_rebalancing", "gates", "authority"}
    if set(payload) != required:
        raise ValueError("baseline prereg schema differs")
    if (payload["schema_version"], payload["artifact"], payload["owner_profile_id"], payload["status"]) != ("1.0", "stage4_governance_baseline_policy_prereg_v1", "pilot_project_owner_personal_fund", "results_blind_draft_pending_independent_review_and_owner_acceptance"):
        raise ValueError("baseline prereg identity differs")
    if payload["design"]["primary_candidate_id"] != "baseline_balanced_prior" or payload["design"]["outcomes_used_to_define_candidates"] is not False or payload["design"]["backtest_winner_switching_permitted"] is not False:
        raise ValueError("baseline selection rule differs")
    if payload["authority"] != AUTHORITY:
        raise ValueError("baseline prereg authority differs")
    for binding in payload["bindings"].values():
        path = repo_root / binding["path"]
        if hashlib.sha256(path.read_bytes()).hexdigest() != binding["sha256"]:
            raise ValueError("baseline prereg binding differs")
    candidates = payload["fixed_candidate_grid"]
    if len(candidates) != 7:
        raise ValueError("fixed seven-candidate grid required")
    for weights in candidates.values():
        if tuple(weights) != SLEEVES or abs(sum(weights.values()) - 1.0) > 1e-12:
            raise ValueError("candidate sleeve order or sum differs")
        if any(weight < 0 or weight > CAPS[sleeve] for sleeve, weight in weights.items()):
            raise ValueError("candidate cap violation")
    stress = payload["stress_contract"]
    if set(stress["scenarios"]) != {"global_equity_crash", "inflation_rate_shock", "stagflation", "liquidity_crisis"} or stress["maximum_candidate_loss"] != -0.20:
        raise ValueError("stress contract differs")
    losses = {
        candidate: {scenario: sum(weights[sleeve] * shocks[sleeve] for sleeve in SLEEVES) for scenario, shocks in stress["scenarios"].items()}
        for candidate, weights in candidates.items()
    }
    if min(losses["baseline_balanced_prior"].values()) < stress["maximum_candidate_loss"]:
        raise ValueError("primary baseline fails preregistered stress survival")
    return {"valid": True, "candidate_count": 7, "primary_candidate": "baseline_balanced_prior", "outcome_access_authorized": False, "allocation_authorized": False, "stress_losses": losses}


def validate_raw(raw: bytes, *, repo_root: Path = REPO_ROOT) -> Mapping[str, Any]:
    if hashlib.sha256(raw).hexdigest() != ARTIFACT_SHA256:
        raise ValueError("baseline prereg exact artifact differs")
    payload = json.loads(raw.decode("ascii"))
    if not isinstance(payload, dict):
        raise ValueError("baseline prereg JSON object required")
    return _validate_payload(payload, repo_root=repo_root)


def load_and_validate(path: Path = DEFAULT_PATH) -> Mapping[str, Any]:
    return validate_raw(path.read_bytes())

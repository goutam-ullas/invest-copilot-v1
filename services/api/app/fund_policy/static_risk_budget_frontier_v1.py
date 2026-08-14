"""Results-blind static risk-budget frontier."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / "docs/fund/stage4-static-risk-budget-frontier-prereg-v1-2026-08-08.json"
ARTIFACT_SHA256 = "75317a7b5984ede32bd16b6d49d06b4c75a5f7ca90a10ec615e38a26e048472e"
SLEEVES = ("global_public_equity", "eur_high_quality_nominal_bonds", "global_inflation_linked_bonds_eur_hedged", "gold", "broad_commodities", "eur_cash_and_short_sovereigns")
ANCHORS = ("F1_defensive_25_equity", "F2_balanced_45_equity", "F3_growth_65_equity", "F4_aggressive_80_equity", "F5_maximum_liquid_growth_100_equity")
AUTHORITY = {"static_research_anchors_declared": True, "outcome_access_authorized": False, "candidate_mandate_eligibility_established": False, "policy_weights_approved": False, "allocation_authorized": False, "capital_deployment_authorized": False, "orders_authorized": False, "trades_authorized": False}


def validate_raw(raw: bytes, *, repo_root: Path = REPO_ROOT) -> Mapping[str, Any]:
    if hashlib.sha256(raw).hexdigest() != ARTIFACT_SHA256:
        raise ValueError("static frontier exact artifact differs")
    payload = json.loads(raw.decode("ascii"))
    required = {"schema_version", "artifact", "as_of_date", "owner_profile_id", "status", "bindings", "interpretation", "sleeve_order", "anchors", "mandate_classification_rule", "common_static_policy", "required_measurements", "pre_outcome_dependencies", "authority"}
    if not isinstance(payload, dict) or set(payload) != required:
        raise ValueError("static frontier schema differs")
    if payload["authority"] != AUTHORITY or payload["sleeve_order"] != list(SLEEVES) or tuple(payload["anchors"]) != ANCHORS:
        raise ValueError("static frontier boundary differs")
    for binding in payload["bindings"].values():
        if hashlib.sha256((repo_root / binding["path"]).read_bytes()).hexdigest() != binding["sha256"]:
            raise ValueError("static frontier binding differs")
    prior_equity = -1.0
    for index, anchor in enumerate(payload["anchors"].values(), start=1):
        weights = anchor["weights"]
        if anchor["order"] != index or tuple(weights) != SLEEVES or abs(sum(weights.values()) - 1.0) > 1e-12:
            raise ValueError("static frontier anchor differs")
        if weights["global_public_equity"] <= prior_equity:
            raise ValueError("static frontier equity order differs")
        prior_equity = weights["global_public_equity"]
    rule = payload["mandate_classification_rule"]
    if rule["all_candidate_status_before_measurement"] != "undetermined_not_mandate_eligible" or rule["historical_realized_volatility_alone_may_establish_eligibility"] is not False or rule["candidate_label_may_establish_eligibility"] is not False:
        raise ValueError("static frontier mandate rule differs")
    if payload["interpretation"]["candidate_order_is_expected_volatility_claim"] is not False or payload["interpretation"]["historical_outcomes_used"] is not False:
        raise ValueError("static frontier interpretation differs")
    return {"valid": True, "anchor_count": 5, "mandate_eligibility_established": False, "outcome_access_authorized": False}


def load_and_validate(path: Path = DEFAULT_PATH) -> Mapping[str, Any]:
    return validate_raw(path.read_bytes())

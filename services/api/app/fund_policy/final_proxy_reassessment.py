"""Validation for the results-blind final proxy reassessment proposal."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / "docs/fund/stage3-final-proxy-reassessment-proposal-2026-08-06.json"
DEFAULT_ACCEPTANCE_PATH = REPO_ROOT / "docs/fund/stage3-final-proxy-reassessment-owner-acceptance-2026-08-06.json"
CANONICAL_SHA256 = "0b9f7a69d828d6fd4dc5563ac47c3aac00fc39de0d35fb6156b27c2e851de3e6"
ACCEPTANCE_CANONICAL_SHA256 = "db4e9feb7d0da73f0bea46eddde671fe7ca1685e64334f5d9c74e31a010756ba"


def canonical_hash(payload: Any) -> str:
    return hashlib.sha256(json.dumps(
        payload, allow_nan=False, ensure_ascii=True, sort_keys=True, separators=(",", ":")
    ).encode("ascii")).hexdigest()


def _file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def validate_final_proxy_reassessment(
    payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT
) -> dict[str, Any]:
    expected_fields = {
        "schema_version", "artifact", "as_of_date", "owner_profile_id", "status", "purpose",
        "bindings", "reassessment_method", "existing_alternative_inventory", "proxy_decisions",
        "recommended_successor_architecture", "owner_decision_requested", "authority",
    }
    if not isinstance(payload, Mapping) or set(payload) != expected_fields:
        raise ValueError("final proxy reassessment fields differ from the exact contract")
    if canonical_hash(payload) != CANONICAL_SHA256:
        raise ValueError("final proxy reassessment differs from frozen content")
    for binding in payload["bindings"].values():
        relative = Path(str(binding.get("path") or ""))
        path = repo_root / relative
        if (
            relative.is_absolute() or ".." in relative.parts or path.is_symlink()
            or repo_root.resolve() not in path.resolve().parents
            or not path.is_file() or _file_hash(path) != binding.get("sha256")
        ):
            raise ValueError("final proxy reassessment binding is missing or changed")
    method = payload["reassessment_method"]
    if any(method[key] is not False for key in (
        "scenario_outcomes_inspected", "issuer_outcome_values_reopened",
        "market_price_values_inspected", "calibration_run", "candidate_parameters_selected",
        "new_data_fetched", "database_rows_read", "database_rows_written",
    )):
        raise ValueError("final proxy reassessment crossed the no-results boundary")
    decisions = {item["factor_id"]: item for item in payload["proxy_decisions"]}
    expected = {
        "credit_spreads", "energy_commodities", "global_equity", "growth", "inflation",
        "real_yield", "technology_equity", "technology_relative_equity",
    }
    if len(payload["proxy_decisions"]) != 8 or len(decisions) != 8 or set(decisions) != expected:
        raise ValueError("final proxy reassessment must decide exactly eight unique proxies")
    retained = {"growth", "inflation", "real_yield"}
    market = {"energy_commodities", "global_equity", "technology_equity", "technology_relative_equity"}
    if any("retain_as_successor_core_candidate" not in decisions[item]["decision"] for item in retained):
        raise ValueError("macro proxy disposition differs")
    if decisions["credit_spreads"]["decision"] != (
        "replace_with_BAMLH0A0HYM2_as_successor_core_candidate_pending_successor_binding_and_owner_acceptance"
    ):
        raise ValueError("credit proxy replacement disposition differs")
    if any(
        decisions[item]["decision"]
        != "deny_strict_historical_core_admission_retain_prospective_diagnostic_only"
        for item in market
    ):
        raise ValueError("market proxy disposition differs")
    architecture = payload["recommended_successor_architecture"]
    scenario_binding = payload["bindings"]["scenario_registry"]
    scenario_payload = json.loads((repo_root / scenario_binding["path"]).read_text(encoding="utf-8"))
    unavailable_factors = market | {"fiscal_stress", "market_liquidity"}
    expected_abstentions = {
        scenario["scenario_id"] for scenario in scenario_payload["scenarios"]
        if any(rule["factor"] in unavailable_factors for rule in scenario["criteria"])
    }
    expected_remaining = {
        scenario["scenario_id"] for scenario in scenario_payload["scenarios"]
    } - expected_abstentions
    if (
        architecture["silent_market_proxy_carry_forward"] is not False
        or architecture["silent_macro_substitution_for_market_returns"] is not False
        or set(architecture["strict_scenario_abstentions_until_all_bound_factor_dependencies_are_eligible"])
        != expected_abstentions
        or set(architecture["strict_scenarios_remaining_candidate_eligible_after_successor_binding"])
        != expected_remaining
        or set(architecture["strict_historical_core_candidates_within_this_eight_proxy_decision"])
        != {"credit_spreads", "growth", "inflation", "real_yield"}
        or architecture["factors_outside_this_eight_proxy_acceptance_scope"] != ["ten_year_yield"]
    ):
        raise ValueError("successor abstention policy differs")
    if payload["owner_decision_requested"]["owner_acceptance_recorded"] is not False:
        raise ValueError("owner acceptance cannot be inferred")
    authority = payload["authority"]
    if authority["reassessment_proposal_complete"] is not True or any(
        authority[key] is not False for key in authority if key != "reassessment_proposal_complete"
    ):
        raise ValueError("final proxy reassessment grants premature authority")
    return {
        "valid": True,
        "macro_core_candidates": 4,
        "market_proxies_denied_strict_core": 4,
        "owner_acceptance_required": True,
        "calibration_authorized": False,
    }


def load_and_validate_final_proxy_reassessment(path: Path = DEFAULT_PATH) -> dict[str, Any]:
    return validate_final_proxy_reassessment(json.loads(path.read_text(encoding="utf-8")))


def validate_final_proxy_reassessment_acceptance(
    payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT
) -> dict[str, Any]:
    expected_fields = {
        "schema_version", "artifact", "owner_profile_id", "decision", "accepted_at",
        "accepted_timezone", "owner_decision_source", "accepted_proposal",
        "accepted_independent_review", "accepted_effect", "preserved_gates", "authority",
    }
    if not isinstance(payload, Mapping) or set(payload) != expected_fields:
        raise ValueError("final proxy acceptance fields differ from the exact contract")
    if canonical_hash(payload) != ACCEPTANCE_CANONICAL_SHA256:
        raise ValueError("final proxy acceptance differs from frozen owner decision")
    for binding_key in ("accepted_proposal", "accepted_independent_review"):
        binding = payload[binding_key]
        relative = Path(binding["reference"])
        path = repo_root / relative
        if (
            relative.is_absolute() or ".." in relative.parts or path.is_symlink()
            or repo_root.resolve() not in path.resolve().parents
            or not path.is_file() or _file_hash(path) != binding["file_sha256"]
        ):
            raise ValueError("final proxy acceptance binding is missing or changed")
    if payload["decision"] != "accept_final_proxy_reassessment_for_successor_binding":
        raise ValueError("final proxy owner decision differs")
    if payload["accepted_independent_review"]["disposition"] != "clean_for_explicit_owner_decision_only":
        raise ValueError("accepted independent review disposition differs")
    source = payload["owner_decision_source"]
    if (
        source["verbatim_response"] != "accepted"
        or source["cryptographic_signature_present"] is not False
        or source["authentication_level"]
        != "procedural_owner_attestation_not_cryptographically_signed"
    ):
        raise ValueError("final proxy owner attestation differs")
    effect = payload["accepted_effect"]
    if (
        effect["credit_spread_successor_proxy"] != "BAMLH0A0HYM2"
        or set(effect["retained_macro_successor_candidates"])
        != {"INDPRO", "CPIAUCSL", "DGS10_minus_T10YIE"}
        or set(effect["strict_historical_market_proxy_admission_denied"])
        != {"USO", "SPY", "XLK", "XLK_minus_SPY"}
        or effect["market_proxy_role"] != "prospective_diagnostic_only"
        or set(effect["strict_scenario_abstentions"])
        != {"fiscal_bond_selloff", "technology_drawdown", "energy_shock", "liquidity_crisis"}
        or set(effect["strict_scenario_candidates_after_successor_binding"])
        != {"goldilocks", "reflation", "stagflation", "recession_disinflation"}
        or effect["ten_year_yield_decision_included"] is not False
    ):
        raise ValueError("accepted proxy effect differs")
    gates = payload["preserved_gates"]
    if set(gates) != {
        "exact_successor_factor_binding_required", "results_blind_preregistration_v3_required",
        "same_timestamp_FX_or_separately_accepted_fixed_reference_rate_policy_required_for_USD_outcomes",
        "separate_threshold_power_and_economic_loss_budget_protocol_required",
        "independent_successor_review_required", "outcome_access_requires_a_later_explicit_gate",
        "factor_admission_requires_a_later_explicit_owner_decision",
    } or any(value is not True for value in gates.values()):
        raise ValueError("accepted proxy preserved gates differ")
    authority = payload["authority"]
    permitted_true = {
        "final_proxy_reassessment_owner_accepted",
        "successor_binding_development_authorized",
        "preregistration_v3_development_authorized",
    }
    if any(authority[key] is not True for key in permitted_true) or any(
        authority[key] is not False for key in authority if key not in permitted_true
    ):
        raise ValueError("final proxy acceptance grants premature authority")
    return {
        "valid": True,
        "owner_accepted": True,
        "successor_development_authorized": True,
        "outcome_value_access_authorized": False,
        "calibration_authorized": False,
    }


def load_and_validate_final_proxy_reassessment_acceptance(
    path: Path = DEFAULT_ACCEPTANCE_PATH,
) -> dict[str, Any]:
    return validate_final_proxy_reassessment_acceptance(
        json.loads(path.read_text(encoding="utf-8"))
    )

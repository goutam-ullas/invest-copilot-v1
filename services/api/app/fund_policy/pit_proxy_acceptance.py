"""Fail-closed validation for provisional Stage 3 proxy owner acceptance."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_ACCEPTANCE_PATH = REPO_ROOT / "docs/fund/stage3-proxy-provisional-owner-acceptance-2026-08-06.json"
DEFAULT_STATUS_PATH = REPO_ROOT / "docs/fund/stage3-proxy-provisional-acceptance-status-2026-08-06.json"
BINDING_PATH = "services/api/config/fund_factor_bindings/pilot_project_owner_personal_fund-v2.json"
BINDING_FILE_SHA256 = "bddc5e3e63bf33196364ea83c26430917a0d73d8c7ce50d9fc004c7ef3b559bc"
BINDING_CANONICAL_SHA256 = "a5884b6b16f121ccf2a05eefab34126c3ae9bb72cd9e1a5682bd0440254d53af"
ACCEPTANCE_FILE_SHA256 = "09963196d6f5f2cbfe532c73f862d52ec1e398b52127fb40a3a954453c4f8c3d"
ACCEPTANCE_CANONICAL_SHA256 = "1476e642ee7a9c09006a58ed33e148c36b060cc6cbb5b2677fa088e5414b827b"
EXPECTED_PROXIES = {
    "credit_spreads": ("BAA10Y", "investment_grade_corporate_minus_treasury_spread"),
    "energy_commodities": ("USO", "roll_sensitive_oil_futures_etf_total_return"),
    "global_equity": ("SPY", "us_large_cap_equity_total_return"),
    "growth": ("INDPRO", "us_industrial_production_growth_acceleration"),
    "inflation": ("CPIAUCSL", "us_headline_cpi_inflation_acceleration"),
    "real_yield": ("DGS10_minus_T10YIE", "implied_us_ten_year_real_yield"),
    "technology_equity": ("XLK", "us_technology_sector_equity_total_return"),
    "technology_relative_equity": ("XLK_minus_SPY", "us_technology_relative_to_us_large_cap_equity"),
}
TOP_FIELDS = {
    "schema_version", "artifact", "owner_profile_id", "decision", "accepted_at",
    "accepted_timezone", "owner_decision_source", "accepted_factor_binding",
    "accepted_proxies", "accepted_scope", "preserved_limitations",
    "reassessment_policy", "controls",
}
FORBIDDEN_KEYS = {"calibration_results", "scenario_outcomes", "account_results", "trade_recommendations"}


def canonical_hash(payload: Any) -> str:
    return hashlib.sha256(json.dumps(
        payload, allow_nan=False, ensure_ascii=True, sort_keys=True, separators=(",", ":")
    ).encode()).hexdigest()


def _exact_fields(value: Any, expected: set[str], label: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping) or set(value) != expected:
        raise ValueError(f"{label} fields differ from the provisional acceptance contract")
    return value


def _reject_results(value: Any) -> None:
    if isinstance(value, Mapping):
        for key, child in value.items():
            if str(key).lower() in FORBIDDEN_KEYS:
                raise ValueError(f"results field is prohibited: {key}")
            _reject_results(child)
    elif isinstance(value, list):
        for child in value:
            _reject_results(child)


def _file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def validate_proxy_acceptance(
    payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT
) -> dict[str, Any]:
    _reject_results(payload)
    record = _exact_fields(payload, TOP_FIELDS, "acceptance")
    expected_identity = {
        "schema_version": "1.0",
        "artifact": "stage3_proxy_provisional_owner_acceptance",
        "owner_profile_id": "pilot_project_owner_personal_fund",
        "decision": "accepted_for_provisional_research_only",
        "accepted_at": "2026-08-06T18:08:03+02:00",
        "accepted_timezone": "Europe/Amsterdam",
    }
    for field, expected in expected_identity.items():
        if record[field] != expected:
            raise ValueError(f"acceptance identity differs: {field}")
    source = _exact_fields(record["owner_decision_source"], {
        "channel", "verbatim_response", "authentication_level", "cryptographic_signature_present"
    }, "owner_decision_source")
    if source["verbatim_response"] != "1. proxies accepted provisionally, to be revisited once full plan implemented, similar to NL tax":
        raise ValueError("owner decision text differs")
    if source["channel"] != "codex_task_owner_response":
        raise ValueError("owner decision channel differs")
    if source["authentication_level"] != "procedural_owner_attestation_not_cryptographically_signed":
        raise ValueError("owner authentication level differs")
    if source["cryptographic_signature_present"] is not False:
        raise ValueError("procedural acceptance cannot claim a signature")
    binding = _exact_fields(record["accepted_factor_binding"], {
        "reference", "file_sha256", "canonical_content_sha256"
    }, "accepted_factor_binding")
    if binding != {
        "reference": BINDING_PATH,
        "file_sha256": BINDING_FILE_SHA256,
        "canonical_content_sha256": BINDING_CANONICAL_SHA256,
    }:
        raise ValueError("accepted factor binding differs")
    binding_path = repo_root / BINDING_PATH
    if not binding_path.is_file():
        raise ValueError("accepted factor binding file is missing")
    if _file_sha256(binding_path) != BINDING_FILE_SHA256:
        raise ValueError("accepted factor binding file hash differs")
    try:
        binding_payload = json.loads(binding_path.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("accepted factor binding is not valid JSON") from exc
    if canonical_hash(binding_payload) != BINDING_CANONICAL_SHA256:
        raise ValueError("accepted factor binding canonical hash differs")
    proxies = record["accepted_proxies"]
    if not isinstance(proxies, list) or len(proxies) != len(EXPECTED_PROXIES):
        raise ValueError("accepted proxy set differs")
    actual = {}
    for item in proxies:
        proxy = _exact_fields(item, {"factor_id", "proxy", "accepted_role"}, "accepted_proxy")
        factor_id = str(proxy["factor_id"])
        if factor_id in actual:
            raise ValueError("accepted proxy factors must be unique")
        actual[factor_id] = (proxy["proxy"], proxy["accepted_role"])
    if actual != EXPECTED_PROXIES:
        raise ValueError("accepted proxy mapping differs")
    scope = _exact_fields(record["accepted_scope"], {
        "proxy_semantic_governance_for_research", "no_results_preregistration_development",
        "future_calibration_research_after_all_pit_and_method_gates",
        "provisional_labels_required", "final_proxy_admission", "candidate_ranking",
        "capital_deployment",
    }, "accepted_scope")
    if any(scope[field] is not True for field in (
        "proxy_semantic_governance_for_research", "no_results_preregistration_development",
        "future_calibration_research_after_all_pit_and_method_gates", "provisional_labels_required"
    )) or any(scope[field] is not False for field in (
        "final_proxy_admission", "candidate_ranking", "capital_deployment"
    )):
        raise ValueError("provisional research scope overstates authority")
    limitations = _exact_fields(record["preserved_limitations"], {
        "historical_as_known_market_lineage_resolved", "fiscal_stress_method_and_pit_resolved",
        "market_liquidity_source_and_semantics_resolved", "technology_relative_operator_implemented",
        "preregistration_v3_produced", "calibration_input_emitted", "scenario_outcomes_inspected",
    }, "preserved_limitations")
    if any(value is not False for value in limitations.values()):
        raise ValueError("unresolved foundations cannot be promoted")
    reassessment = _exact_fields(record["reassessment_policy"], {
        "mandatory_before_final_factor_admission", "mandatory_before_candidate_ranking",
        "mandatory_before_capital_deployment", "trigger",
        "reassess_against_available_eur_netherlands_and_global_alternatives",
        "silent_carry_forward_permitted", "owner_profile_reuse_authorized",
    }, "reassessment_policy")
    if reassessment["trigger"] != "full_plan_implemented_before_foundation_convergence":
        raise ValueError("reassessment trigger differs")
    if any(reassessment[field] is not True for field in (
        "mandatory_before_final_factor_admission", "mandatory_before_candidate_ranking",
        "mandatory_before_capital_deployment", "reassess_against_available_eur_netherlands_and_global_alternatives"
    )) or reassessment["silent_carry_forward_permitted"] is not False or reassessment["owner_profile_reuse_authorized"] is not False:
        raise ValueError("reassessment policy is not fail-closed")
    controls = _exact_fields(record["controls"], {
        "provisional_proxy_research_owner_accepted", "final_factor_admission_authorized",
        "scenario_results_authorized", "candidate_admission_authorized",
        "capital_deployment_authorized", "orders_authorized", "trades_authorized",
    }, "controls")
    if controls["provisional_proxy_research_owner_accepted"] is not True or any(
        controls[field] is not False for field in controls if field != "provisional_proxy_research_owner_accepted"
    ):
        raise ValueError("acceptance controls overstate authority")
    content_hash = canonical_hash(record)
    if content_hash != ACCEPTANCE_CANONICAL_SHA256:
        raise ValueError("acceptance canonical content differs")
    return {
        "valid": True,
        "content_hash": content_hash,
        "accepted_proxy_count": len(actual),
        "provisional_research_only": True,
        "final_admission_authorized": False,
    }


def load_and_validate_proxy_acceptance(path: Path = DEFAULT_ACCEPTANCE_PATH) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    return validate_proxy_acceptance(payload)


def validate_proxy_acceptance_status(
    payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT
) -> dict[str, Any]:
    expected_fields = {
        "schema_version", "artifact", "as_of_date", "owner_profile_id", "status",
        "owner_acceptance", "accepted_scope", "closed_current_owner_decisions",
        "preserved_foundation_blockers", "mandatory_reassessment", "controls",
    }
    status = _exact_fields(payload, expected_fields, "status")
    identity = {
        "schema_version": "1.0",
        "artifact": "stage3_proxy_provisional_acceptance_status",
        "as_of_date": "2026-08-06",
        "owner_profile_id": "pilot_project_owner_personal_fund",
        "status": "owner_accepted_provisional_research_proxy_governance",
    }
    for field, expected in identity.items():
        if status[field] != expected:
            raise ValueError(f"status identity differs: {field}")
    acceptance = _exact_fields(status["owner_acceptance"], {
        "reference", "file_sha256", "canonical_content_sha256"
    }, "status owner_acceptance")
    if acceptance != {
        "reference": "docs/fund/stage3-proxy-provisional-owner-acceptance-2026-08-06.json",
        "file_sha256": ACCEPTANCE_FILE_SHA256,
        "canonical_content_sha256": ACCEPTANCE_CANONICAL_SHA256,
    }:
        raise ValueError("status acceptance binding differs")
    acceptance_path = repo_root / acceptance["reference"]
    if not acceptance_path.is_file() or _file_sha256(acceptance_path) != ACCEPTANCE_FILE_SHA256:
        raise ValueError("status acceptance evidence is missing or hash-mismatched")
    acceptance_payload = json.loads(acceptance_path.read_text(encoding="utf-8"))
    validate_proxy_acceptance(acceptance_payload, repo_root=repo_root)
    if canonical_hash(acceptance_payload) != ACCEPTANCE_CANONICAL_SHA256:
        raise ValueError("status acceptance canonical hash differs")
    scope = _exact_fields(status["accepted_scope"], {
        "accepted_proxy_count", "proxy_semantic_governance_for_research",
        "no_results_preregistration_development", "calibration_research",
        "final_proxy_admission", "candidate_ranking", "capital_deployment",
    }, "status accepted_scope")
    if scope != {
        "accepted_proxy_count": 8,
        "proxy_semantic_governance_for_research": "provisionally_closed",
        "no_results_preregistration_development": "permitted",
        "calibration_research": "blocked_until_new_preregistration_and_all_pit_method_gates_pass",
        "final_proxy_admission": "blocked_pending_mandatory_reassessment",
        "candidate_ranking": "blocked",
        "capital_deployment": "blocked",
    }:
        raise ValueError("status accepted scope differs")
    if status["closed_current_owner_decisions"] != [
        "BAA10Y_credit_spread_proxy_provisionally_accepted",
        "INDPRO_growth_proxy_provisionally_accepted",
        "CPIAUCSL_inflation_proxy_provisionally_accepted",
        "DGS10_minus_T10YIE_real_yield_proxy_provisionally_accepted",
        "SPY_XLK_USO_and_XLK_minus_SPY_market_proxies_provisionally_accepted",
    ]:
        raise ValueError("status closed decision roster differs")
    if status["preserved_foundation_blockers"] != [
        "historical_as_known_market_lineage_absent",
        "fiscal_stress_formula_and_historical_pit_inputs_unresolved",
        "market_liquidity_source_and_semantic_contract_unresolved",
        "technology_relative_two_leg_operator_not_implemented",
        "new_no_results_preregistration_not_produced",
    ]:
        raise ValueError("status preserved blocker roster differs")
    reassessment = _exact_fields(status["mandatory_reassessment"], {
        "trigger", "required_before_final_factor_admission", "required_before_candidate_ranking",
        "required_before_capital_deployment", "must_compare_current_eur_netherlands_and_global_alternatives",
        "silent_carry_forward_permitted",
    }, "status mandatory_reassessment")
    if reassessment["trigger"] != "full_plan_implemented_before_foundation_convergence" or any(
        reassessment[field] is not True for field in (
            "required_before_final_factor_admission", "required_before_candidate_ranking",
            "required_before_capital_deployment", "must_compare_current_eur_netherlands_and_global_alternatives"
        )
    ) or reassessment["silent_carry_forward_permitted"] is not False:
        raise ValueError("status reassessment policy differs")
    controls = _exact_fields(status["controls"], {
        "scenario_outcomes_inspected", "calibration_input_emitted", "preregistration_v3_produced",
        "database_write_performed", "candidate_admission_authorized", "capital_deployment_authorized",
        "orders_authorized", "trades_authorized",
    }, "status controls")
    if any(value is not False for value in controls.values()):
        raise ValueError("status controls overstate authority")
    return {"valid": True, "accepted_proxy_count": 8, "final_admission_authorized": False}

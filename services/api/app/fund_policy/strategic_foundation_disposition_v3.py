"""Descriptor-safe strategic research-to-policy disposition v3."""

from __future__ import annotations

import hashlib
import json
import os
import stat
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / "docs/fund/stage4-strategic-foundation-disposition-v3-2026-08-08.json"
MAX_BYTES = 2_000_000
PACKAGE_PATHS = {
    "validator": "services/api/app/fund_policy/strategic_foundation_disposition_v3.py",
    "tests": "services/api/tests/test_strategic_foundation_disposition_v3.py",
}
UPSTREAM = {
    "accepted_v10_review": ("docs/fund/stage4-strategic-allocation-tournament-prereg-v10-independent-review-2026-08-08.json", "be828322ec0885c3dd24c62f43b26a4fbd9843ed01c059a412355d6fd2efe5d6", {"v10_exact_package_accepted_as_synthetic_executor_foundation": True, "v10_ready_for_inference_power_or_calibration": False, "exact_byte_schedule_authentication_accepted": True, "descriptor_no_follow_authentication_accepted_for_schedule_integrity": True, "v9_schedule_N_numerics_digest_cache_failure_and_batch_preservation_accepted": True, "non_regular_file_availability_hardening_required": True, "runtime_practicality": "P2_closed_gate_separate_from_synthetic_foundation_acceptance", "calendar_applicability": "N148_rejected_separate_blocker", "acceptance_rule_applied": "no_P0_or_P1_accepts_synthetic_executor_foundation_only", "operational_or_capital_authority_granted": False}),
    "accepted_v11_review": ("docs/fund/stage4-strategic-allocation-tournament-prereg-v11-low-data-independent-review-2026-08-08.json", "0cea759d86e920c52fd226901ed97b4b567c3356de8bef329e24129b0ee18694", {"v11_exact_package_accepted_as_lower_data_synthetic_research_executor": True, "v11_accepted_as_replacement_for_five_fold_v10": False, "v11_five_fold_equivalence_accepted": False, "v11_ready_for_fresh_power_execution": False, "v11_ready_for_empirical_use_inference_or_admission": False, "exact_N148_schedule_and_holdout_isolation_accepted": True, "v10_security_numerics_digest_cache_and_failure_preservation_accepted": True, "fresh_power_gate": "separate_P2_blocker_requiring_executable_results_blind_preregistration", "heightened_stability_gate": "separate_P2_blocker_requiring_executable_measurement_definitions", "acceptance_rule_applied": "no_P0_or_P1_accepts_lower_data_synthetic_research_executor_only", "empirical_or_operational_authority_granted": False}),
    "rejected_power_v1_review": ("docs/fund/stage4-strategic-v11-low-data-power-protocol-v1-independent-review-2026-08-08.json", "b670fdf45cea09968bc81f1f363584c982f36a916d50d579320be6cb598e2500", {"exact_package_accepted": False, "capacity_pilot_execution_authorized": False, "synthetic_power_execution_authorized": False, "full_112000_replay_execution_authorized": False, "power_stability_or_capacity_conclusion_authorized": False, "empirical_use_inference_or_admission_authorized": False, "allocation_order_or_trading_authority_granted": False, "acceptance_rule_applied": "P1_findings_reject_exact_package_and_keep_capacity_pilot_closed"}),
    "rejected_power_v2_review": ("docs/fund/stage4-strategic-v11-low-data-power-protocol-v2-independent-review-2026-08-08.json", "34673f81d0f17f3a7bf27f09649b6861c24c21efa66ce551a4fa5bfdea16e655", {"exact_package_accepted": False, "capacity_pilot_execution_authorized": False, "synthetic_power_execution_authorized": False, "full_112000_replay_execution_authorized": False, "power_stability_or_capacity_conclusion_authorized": False, "empirical_use_inference_or_admission_authorized": False, "allocation_order_or_trading_authority_granted": False, "acceptance_rule_applied": "P1_findings_reject_exact_v2_and_keep_capacity_pilot_closed"}),
    "rejected_power_v3_review": ("docs/fund/stage4-strategic-v11-low-data-power-protocol-v3-independent-review-2026-08-08.json", "86dbb2581a245a37241940b7741b04f04bfe197b36c5889c47c2e9bd56ee77df", {"exact_package_accepted": False, "capacity_pilot_execution_authorized": False, "synthetic_power_execution_authorized": False, "full_112000_replay_execution_authorized": False, "power_stability_or_capacity_conclusion_authorized": False, "empirical_use_inference_or_admission_authorized": False, "allocation_order_or_trading_authority_granted": False, "acceptance_rule_applied": "P1_findings_reject_exact_v3_and_keep_capacity_pilot_closed"}),
    "rejected_disposition_v1_review": ("docs/fund/stage4-strategic-foundation-disposition-independent-review-2026-08-08.json", "cb2633b1d9e92dd80af93cd1fc3db91d79b73fddadcb5fbbd6e42be603ff26c4", {"exact_package_accepted": False, "baseline_preregistration_development_authorized": False, "accepted_v10_v11_foundations_changed": False, "rejected_power_v1_v2_v3_chain_changed": False, "power_or_capacity_execution_authorized": False, "outcome_access_or_empirical_tournament_authorized": False, "shadow_tournament_may_change_governance_baseline": False, "baseline_weights_authorized": False, "allocation_or_capital_deployment_authorized": False, "orders_or_trades_authorized": False, "acceptance_rule_applied": "P1_findings_reject_exact_package_and_keep_baseline_preregistration_development_closed"}),
    "rejected_disposition_v2_review": ("docs/fund/stage4-strategic-foundation-disposition-v2-independent-review-2026-08-08.json", "b9350c0e759ec8fc388576a7fddbfcc0aaba74c039763fd2ec6c6618d01845a4", {"exact_package_accepted": False, "baseline_preregistration_development_authorized": False, "weights_authorized": False, "outcome_access_authorized": False, "power_or_calibration_authorized": False, "empirical_winner_selection_authorized": False, "allocation_authorized": False, "capital_deployment_authorized": False, "orders_authorized": False, "trades_authorized": False, "acceptance_rule_applied": "P1_findings_reject_exact_v2_and_keep_baseline_preregistration_development_closed"}),
}
DISPOSITION = {"v10_role": "accepted_five_fold_synthetic_executor_only", "v11_role": "accepted_N148_three_fold_synthetic_research_executor_only", "tournament_capital_policy_role": "none", "power_program_status": "closed_pending_materially_different_external_methodology_or_engine", "capacity_pilot_status": "closed", "full_power_execution_status": "closed"}
BASELINE = {"name": "governance_baseline_policy_portfolio", "development_authorized": True, "method": "owner_constraints_prior_diversification_stress_survival_tax_execution_and_turnover_without_empirical_winner_selection", "required_components": ["fixed_ex_ante_weight_grid", "owner_risk_loss_liquidity_constraints", "asset_and_instrument_caps", "tax_measurement", "execution_measurement", "named_stress_survival", "turnover_and_rebalancing", "forward_monitoring", "independent_review", "owner_acceptance"], "forbidden_claims": ["statistically_optimal", "backtest_selected", "expected_outperformance", "regime_timing_edge", "five_fold_equivalent", "institutional_multi_strategy_equivalent"], "shadow_tournament_can_change_baseline": False, "weights_declared_by_this_artifact": False}
AUTHORITY = {"outcome_access_authorized": False, "power_or_calibration_authorized": False, "capacity_pilot_authorized": False, "empirical_winner_selection_authorized": False, "baseline_weights_authorized": False, "allocation_authorized": False, "capital_deployment_authorized": False, "orders_authorized": False, "trades_authorized": False}


def _read_beneath(repo_root: Path, relative: str) -> bytes:
    parts = Path(relative).parts
    if not parts or any(part in {"", ".", ".."} for part in parts) or Path(relative).is_absolute():
        raise ValueError("unsafe package path")
    flags = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
    directory = os.open(repo_root.resolve(), flags | getattr(os, "O_DIRECTORY", 0))
    try:
        for part in parts[:-1]:
            child = os.open(part, flags | getattr(os, "O_DIRECTORY", 0), dir_fd=directory)
            os.close(directory)
            directory = child
        fd = os.open(parts[-1], flags | getattr(os, "O_NONBLOCK", 0), dir_fd=directory)
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_BYTES:
                raise ValueError("package file must be bounded regular file")
            chunks: list[bytes] = []
            remaining = MAX_BYTES + 1
            while remaining:
                chunk = os.read(fd, min(65536, remaining))
                if not chunk:
                    break
                chunks.append(chunk)
                remaining -= len(chunk)
            raw = b"".join(chunks)
            if len(raw) != info.st_size or len(raw) > MAX_BYTES:
                raise ValueError("package file changed or exceeds size bound")
            return raw
        finally:
            os.close(fd)
    finally:
        os.close(directory)


def _json(raw: bytes) -> Mapping[str, Any]:
    value = json.loads(raw.decode("ascii"))
    if not isinstance(value, dict):
        raise ValueError("JSON object required")
    return value


def validate_raw(raw: bytes, *, repo_root: Path = REPO_ROOT) -> Mapping[str, Any]:
    payload = _json(raw)
    if set(payload) != {"schema_version", "artifact", "as_of_date", "owner_profile_id", "status", "package_bindings", "bindings", "disposition", "baseline_program", "authority"}:
        raise ValueError("disposition v3 schema differs")
    identity = (payload["schema_version"], payload["artifact"], payload["as_of_date"], payload["owner_profile_id"], payload["status"])
    if identity != ("3.0", "stage4_strategic_foundation_disposition_v3", "2026-08-08", "pilot_project_owner_personal_fund", "descriptor_closed_power_program_closed_baseline_preregistration_development_only"):
        raise ValueError("disposition v3 identity differs")
    if set(payload["package_bindings"]) != set(PACKAGE_PATHS):
        raise ValueError("disposition v3 package bindings differ")
    for key, relative in PACKAGE_PATHS.items():
        binding = payload["package_bindings"][key]
        if set(binding) != {"path", "sha256"} or binding["path"] != relative:
            raise ValueError("disposition v3 package binding metadata differs")
        code = _read_beneath(repo_root, relative)
        if hashlib.sha256(code).hexdigest() != binding["sha256"]:
            raise ValueError("disposition v3 package implementation differs")
    if set(payload["bindings"]) != set(UPSTREAM):
        raise ValueError("disposition v3 upstream bindings differ")
    for key, (relative, digest, verdict) in UPSTREAM.items():
        binding = payload["bindings"][key]
        if binding != {"path": relative, "sha256": digest}:
            raise ValueError("disposition v3 upstream metadata differs")
        review_raw = _read_beneath(repo_root, relative)
        if hashlib.sha256(review_raw).hexdigest() != digest:
            raise ValueError("disposition v3 upstream bytes differ")
        if _json(review_raw).get("verdict") != verdict:
            raise ValueError("disposition v3 complete upstream verdict differs")
    if payload["disposition"] != DISPOSITION or payload["baseline_program"] != BASELINE or payload["authority"] != AUTHORITY:
        raise ValueError("disposition v3 semantics differ")
    return {"valid": True, "baseline_development_authorized": True, "weights_authorized": False, "power_program_closed": True}


def load_and_validate(path: Path = DEFAULT_PATH, *, repo_root: Path = REPO_ROOT) -> Mapping[str, Any]:
    relative = path.resolve().relative_to(repo_root.resolve()).as_posix()
    return validate_raw(_read_beneath(repo_root, relative), repo_root=repo_root)

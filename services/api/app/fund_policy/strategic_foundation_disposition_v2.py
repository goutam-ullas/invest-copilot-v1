"""Hash-closed strategic research-to-policy disposition v2."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / "docs/fund/stage4-strategic-foundation-disposition-v2-2026-08-08.json"
ARTIFACT_SHA256 = "86d38ec52f1f807e54b2c3597cd4189a3c8e12617f06083d73a56f9c6378d93f"
TOP_KEYS = {"schema_version", "artifact", "as_of_date", "owner_profile_id", "status", "bindings", "disposition", "baseline_program", "authority"}
BINDINGS = {
    "accepted_v10_review": ("docs/fund/stage4-strategic-allocation-tournament-prereg-v10-independent-review-2026-08-08.json", "be828322ec0885c3dd24c62f43b26a4fbd9843ed01c059a412355d6fd2efe5d6", "v10_exact_package_accepted_as_synthetic_executor_foundation"),
    "accepted_v11_review": ("docs/fund/stage4-strategic-allocation-tournament-prereg-v11-low-data-independent-review-2026-08-08.json", "0cea759d86e920c52fd226901ed97b4b567c3356de8bef329e24129b0ee18694", "v11_exact_package_accepted_as_lower_data_synthetic_research_executor"),
    "rejected_power_v1_review": ("docs/fund/stage4-strategic-v11-low-data-power-protocol-v1-independent-review-2026-08-08.json", "b670fdf45cea09968bc81f1f363584c982f36a916d50d579320be6cb598e2500", "capacity_pilot_execution_authorized"),
    "rejected_power_v2_review": ("docs/fund/stage4-strategic-v11-low-data-power-protocol-v2-independent-review-2026-08-08.json", "34673f81d0f17f3a7bf27f09649b6861c24c21efa66ce551a4fa5bfdea16e655", "capacity_pilot_execution_authorized"),
    "rejected_power_v3_review": ("docs/fund/stage4-strategic-v11-low-data-power-protocol-v3-independent-review-2026-08-08.json", "86dbb2581a245a37241940b7741b04f04bfe197b36c5889c47c2e9bd56ee77df", "capacity_pilot_execution_authorized"),
    "rejected_disposition_v1_review": ("docs/fund/stage4-strategic-foundation-disposition-independent-review-2026-08-08.json", "cb2633b1d9e92dd80af93cd1fc3db91d79b73fddadcb5fbbd6e42be603ff26c4", "baseline_preregistration_development_authorized"),
}
DISPOSITION = {"v10_role": "accepted_five_fold_synthetic_executor_only", "v11_role": "accepted_N148_three_fold_synthetic_research_executor_only", "tournament_capital_policy_role": "none", "power_program_status": "closed_pending_materially_different_external_methodology_or_engine", "capacity_pilot_status": "closed", "full_power_execution_status": "closed"}
BASELINE = {"name": "governance_baseline_policy_portfolio", "development_authorized": True, "method": "owner_constraints_prior_diversification_stress_survival_tax_execution_and_turnover_without_empirical_winner_selection", "required_components": ["fixed_ex_ante_weight_grid", "owner_risk_loss_liquidity_constraints", "asset_and_instrument_caps", "tax_measurement", "execution_measurement", "named_stress_survival", "turnover_and_rebalancing", "forward_monitoring", "independent_review", "owner_acceptance"], "forbidden_claims": ["statistically_optimal", "backtest_selected", "expected_outperformance", "regime_timing_edge", "five_fold_equivalent", "institutional_multi_strategy_equivalent"], "shadow_tournament_can_change_baseline": False, "weights_declared_by_this_artifact": False}
AUTHORITY = {"outcome_access_authorized": False, "power_or_calibration_authorized": False, "capacity_pilot_authorized": False, "empirical_winner_selection_authorized": False, "baseline_weights_authorized": False, "allocation_authorized": False, "capital_deployment_authorized": False, "orders_authorized": False, "trades_authorized": False}


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def validate(payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT, raw_sha256: str | None = None) -> Mapping[str, Any]:
    if set(payload) != TOP_KEYS or raw_sha256 != ARTIFACT_SHA256:
        raise ValueError("disposition v2 exact artifact differs")
    if (payload["schema_version"], payload["artifact"], payload["status"]) != ("2.0", "stage4_strategic_foundation_disposition_v2", "hash_closed_power_program_closed_baseline_preregistration_development_only"):
        raise ValueError("disposition v2 identity differs")
    if set(payload["bindings"]) != set(BINDINGS):
        raise ValueError("disposition v2 bindings differ")
    root = repo_root.resolve()
    for key, (relative, digest, verdict_key) in BINDINGS.items():
        if payload["bindings"][key] != {"path": relative, "sha256": digest}:
            raise ValueError("disposition v2 binding metadata differs")
        path = repo_root / relative
        resolved = path.resolve()
        if path.is_symlink() or root not in resolved.parents or _sha(path) != digest:
            raise ValueError("disposition v2 bound file differs")
        review = json.loads(path.read_text(encoding="ascii"))
        expected = key.startswith("accepted_")
        if review.get("verdict", {}).get(verdict_key) is not expected:
            raise ValueError("disposition v2 bound verdict differs")
    if payload["disposition"] != DISPOSITION or payload["baseline_program"] != BASELINE or payload["authority"] != AUTHORITY:
        raise ValueError("disposition v2 semantics differ")
    return {"valid": True, "baseline_development_authorized": True, "weights_authorized": False, "power_program_closed": True}


def load_and_validate(path: Path = DEFAULT_PATH) -> Mapping[str, Any]:
    raw = path.read_bytes()
    return validate(json.loads(raw.decode("ascii")), raw_sha256=hashlib.sha256(raw).hexdigest())

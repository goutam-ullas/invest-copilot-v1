#!/usr/bin/env python3
"""Seal the initial F11 prospective research ledger baseline."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
OUTPUT = ROOT / "docs/fund/f11-prospective-ledger/2026-08-21-baseline-v1.json"
SOURCES = {
    "frontier": ROOT / "docs/fund/v9-frontier-convergence-kit-v1-2026-08-15.json",
    "f8_structural_prior": ROOT / "docs/fund/f8-structural-prior-preview-v2-2026-08-20.json",
    "f8_forward_distribution": ROOT / "docs/fund/f8-unconditional-forward-simulation-v1-2026-08-20.json",
    "f10_attribution": ROOT / "docs/fund/f10-component-attribution-result-v1-2026-08-21.json",
    "policy_band_kernel": ROOT / "services/api/app/fund_policy/policy_band_simulation_v1.py",
    "exact_six_sleeve_returns": ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/strategic-outcomes/exact-core-monthly-eur-v2.csv",
}


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> None:
    missing = [name for name, path in SOURCES.items() if not path.is_file()]
    if missing:
        raise SystemExit(f"missing sources: {missing}")
    f10 = json.loads(SOURCES["f10_attribution"].read_text())
    payload = {
        "artifact": "f11_prospective_ledger_baseline_v1",
        "forecast_origin": "2026-08-21",
        "evidence_status": "BASELINE_SEAL_NO_PROSPECTIVE_OUTCOME_YET",
        "source_sha256": {name: sha(path) for name, path in SOURCES.items()},
        "component_disposition": {
            "nominal_bond_current_yield": f10["component_tests"]["rates_bonds"]["status"],
            "cash_current_rate": f10["component_tests"]["rates_cash"]["status"],
            "equity_income_growth": f10["component_tests"]["equity_income_growth"]["status"],
            "equity_valuation_normalization": f10["component_tests"]["valuation_normalization"]["status"],
            "combined_R10": f10["combined_R10"]["status"],
        },
        "forecast_package_status": "F8_PREVIEW_RETAINED_AS_BASELINE_NOT_CALIBRATED_EXPECTATION",
        "future_scoring": ["median_bias", "CRPS", "coverage_50", "coverage_90", "lower_tail_exceedance", "drawdown", "decision_regret"],
        "authority": {"selection": False, "allocation": False, "deployment": False, "orders": False, "trades": False},
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("ascii")
    payload["entry_sha256"] = hashlib.sha256(canonical).hexdigest()
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(payload, sort_keys=True, separators=(",", ":")) + "\n", encoding="ascii")
    print(json.dumps({"path": str(OUTPUT.relative_to(ROOT)), "entry_sha256": payload["entry_sha256"]}, sort_keys=True))


if __name__ == "__main__":
    main()

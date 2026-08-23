#!/usr/bin/env python3
"""Audit the exact EOD suite and run its frozen unlevered long/cash diagnostic."""

from __future__ import annotations

import ast
import hashlib
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd


ROOT = Path(__file__).resolve().parents[3]
RESEARCH = ROOT / "research/letf_suite"
OUTPUT = ROOT / "docs/fund/eod-ensemble-evidence-repair-result-v1-2026-08-22.json"
SOURCE_FILES = ("suite_ra.py", "walkforward.py", "backtest.py", "indicators.py", "helpers.py", "audit.py")


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def imported_modules(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    output = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            output.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            output.add(node.module)
    return output


def load_price(name: str) -> pd.Series:
    frame = pd.read_csv(RESEARCH / f"cache/fmp_{name}.csv", parse_dates=["date"])
    frame = frame.sort_values("date").drop_duplicates("date", keep="last").set_index("date")
    return frame["adjClose"].astype(float)


def main() -> int:
    if OUTPUT.exists():
        raise FileExistsError(OUTPUT)
    sys.path.insert(0, str(ROOT / "services/api"))
    sys.path.insert(0, str(RESEARCH))
    import indicators as indicators
    import suite_ra as suite
    from app.fund_policy.eod_ensemble_repair_v1 import execute_long_cash, gate, metrics, split_metrics

    hashes = {name: digest(RESEARCH / name) for name in SOURCE_FILES}
    audit_imports = imported_modules(RESEARCH / "audit.py")
    walkforward_imports = imported_modules(RESEARCH / "walkforward.py")
    audit_target_mismatch = "strategies" in audit_imports and "suite_ra" in walkforward_imports and "suite_ra" not in audit_imports

    qqq = load_price("QQQ")
    returns = qqq.pct_change().fillna(0.0)
    cash = pd.Series(0.0, index=qqq.index)
    features = indicators.build_features(qqq, returns, returns)

    default_signals = {}
    causal_checks = {}
    cutoff = features.index[len(features) // 2]
    shocked = qqq.copy()
    shocked.loc[shocked.index > cutoff] *= np.linspace(1.0, 3.0, int((shocked.index > cutoff).sum()))
    shocked_returns = shocked.pct_change().fillna(0.0)
    shocked_features = indicators.build_features(shocked, shocked_returns, shocked_returns)
    for name, (function, _family, _grid) in suite.REGISTRY.items():
        signal = function(features, vt=1e9, sw=0.0).clip(0.0, 1.0)
        shocked_signal = function(shocked_features, vt=1e9, sw=0.0).clip(0.0, 1.0)
        default_signals[name] = signal
        causal_checks[name] = bool(signal.loc[:cutoff].equals(shocked_signal.loc[:cutoff]))

    ensemble = pd.DataFrame(default_signals).mean(axis=1)
    results = {}
    paths = {}
    for cost in (5.0, 10.0, 20.0, 50.0):
        result = execute_long_cash(ensemble, returns, cash, cost_bps=cost)
        paths[cost] = result
        results[f"{int(cost)}bp"] = {
            "metrics": metrics(result["return"], cash),
            "annual_turnover": float(result["turnover"].sum() / ((result.index[-1] - result.index[0]).days / 365.25)),
        }
    benchmark = metrics(returns, cash)
    splits = split_metrics(paths[5.0]["return"], cash)
    diagnostic_gate = gate(results["5bp"]["metrics"], benchmark, splits, results["50bp"]["metrics"])

    registry_variants = sum(
        int(np.prod([len(values) for values in grid.values()]))
        for _function, _family, grid in suite.REGISTRY.values()
    )
    payload = {
        "artifact": "eod_ensemble_evidence_repair_result_v1",
        "as_of_date": "2026-08-22",
        "source_binding": hashes,
        "e1_exact_suite_audit": {
            "audit_target_mismatch": audit_target_mismatch,
            "published_audit_imports": sorted(audit_imports),
            "walkforward_imports": sorted(walkforward_imports),
            "exact_suite_default_signal_causality": causal_checks,
            "all_default_signals_causal_under_future_mutation": all(causal_checks.values()),
            "execution_convention": "close-t signal earns next session return through one-day position lag",
            "registry_strategy_count": len(suite.REGISTRY),
            "registry_parameter_variants": registry_variants,
            "status": "REPAIRED_BUT_ORIGINAL_CERTIFICATE_INVALID_FOR_EXACT_SUITE" if audit_target_mismatch else "PASS",
        },
        "e2_unlevered_long_cash_successor": {
            "identity": "equal-weight ten authored default direction rules; sw=0; no parameter selection; QQQ/cash expression",
            "span": f"{qqq.index[0].date()}..{qqq.index[-1].date()}",
            "observations": len(qqq),
            "candidate_cost_sensitivity": results,
            "benchmark_qqq_buy_hold": benchmark,
            "candidate_split_metrics_5bp": splits,
            "diagnostic_gate": diagnostic_gate,
            "evidence_grade": "POST_SELECTION_DISCOVERY_DIAGNOSTIC_NOT_CLEAN_HOLDOUT",
        },
        "disposition": {
            "original_leveraged_headline": "INADMISSIBLE_AUDIT_TARGET_MISMATCH_AND_RESEARCHER_CONTAMINATION",
            "unlevered_successor": (
                "PRESERVE_FOR_PROSPECTIVE_LEDGER_AND_EXPRESSION_DILIGENCE"
                if diagnostic_gate["status"] == "PASS_DIAGNOSTIC"
                else "REJECT_NO_COMBINATION_TEST"
            ),
            "leveraged_expression": "NOT_TESTED_IN_THIS_GATE",
            "frontier_combination": "CONDITIONAL_NOT_RUN",
        },
        "limitations": [
            "The QQQ history was available to the authors of the strategy family, so this is not an untouched holdout.",
            "The original walk-forward selected among 270 variants after the strategy family itself had been developed; nested parameter selection does not remove researcher degrees of freedom.",
            "QQQ is a US research proxy and not an admitted EEA implementation.",
            "Cash is set to zero in this bounded diagnostic; EUR currency, tax and execution conventions remain open.",
        ],
        "authority": {
            "research_only": True,
            "selection": False,
            "candidate_admission": False,
            "allocation": False,
            "deployment": False,
            "orders": False,
            "trades": False,
        },
    }
    OUTPUT.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="ascii")
    print(json.dumps(payload, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

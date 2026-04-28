"""Run the Monte Carlo calibration backtest on a fixed reference portfolio.

Used to gate the Phase 7.55-C1/C2 model upgrades. The reference portfolio
is SPY + 5 sector ETFs at fixed weights. Run before and after enabling
GARCH+jumps or t-copula and compare:

  - hit_rate_p5    : target ≈ 0.05 (5% breaches expected by definition)
  - hit_rate_p95   : target ≈ 0.05
  - inside_50      : target ≈ 0.50
  - max_dd_coverage: higher is better (predicted P5 max-DD covers
                     realized DD)
  - ks_statistic   : lower is better (closer to 0)

Usage:
    python -m services.api.scripts.risk_backtest [sampler]
    python -m services.api.scripts.risk_backtest student_t
    python -m services.api.scripts.risk_backtest garch       # once C1 lands
    python -m services.api.scripts.risk_backtest tcopula     # once C2 lands
"""
from __future__ import annotations

import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from app.engines.risk_validation import (  # noqa: E402
    backtest_mc_calibration,
    backtest_mc_multivariate,
)


REFERENCE_PORTFOLIO = {
    "SPY": 0.50,
    "XLK": 0.10,  # Technology
    "XLF": 0.10,  # Financials
    "XLY": 0.10,  # Consumer Discretionary
    "XLE": 0.10,  # Energy
    "XLU": 0.10,  # Utilities
}


def main() -> int:
    sampler = sys.argv[1] if len(sys.argv) > 1 else "student_t"
    mode = sys.argv[2] if len(sys.argv) > 2 else "univariate"
    symbols = list(REFERENCE_PORTFOLIO.keys())
    weights = [REFERENCE_PORTFOLIO[s] for s in symbols]

    print(f"Running calibration backtest with sampler={sampler} mode={mode}...")
    print(f"  Reference portfolio: {REFERENCE_PORTFOLIO}")
    print()

    if mode == "multivariate":
        res = backtest_mc_multivariate(
            symbols=symbols,
            weights=weights,
            sampler=sampler,
            in_sample_days=252,
            out_sample_days=60,
            from_date="2010-01-01",
            to_date="2024-12-31",
            step_days=21,
            num_simulations=1000,
        )
    else:
        res = backtest_mc_calibration(
            symbols=symbols,
            weights=weights,
            sampler=sampler,
            in_sample_days=252,
            out_sample_days=60,
            from_date="2010-01-01",
            to_date="2024-12-31",
            step_days=21,
            num_simulations=1000,
        )

    print(json.dumps(res, indent=2))
    if not res.get("ok"):
        return 1

    print()
    p5 = res["hit_rate_p5"]
    if abs(p5 - 0.05) > 0.03:
        verdict = (
            "OUT OF CALIBRATION (tails too tight)"
            if p5 > 0.08 else "OUT OF CALIBRATION (tails too wide)"
        )
    else:
        verdict = "CALIBRATED"
    print(f"Verdict: {verdict}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

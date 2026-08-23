"""Correctness audit. Run this before trusting any number in the report.

1. Lookahead: corrupt every price AFTER a cut date; no signal BEFORE it may change.
2. Survivability: no single day may wipe out either fund.
3. Execution lag: the position held on day t must be decided from data through t-1.
4. Turnover accounting: a TQQQ -> SQQQ flip must cost two units, not one.
"""
from __future__ import annotations

import sys

import numpy as np
import pandas as pd

import backtest as B
import indicators as I
import strategies as S
import synth

FAILURES: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}{'  -- ' + detail if detail else ''}")
    if not ok:
        FAILURES.append(name)


def main() -> int:
    panel = synth.build(verbose=False)
    rf = synth.rf_daily(panel.index)
    feats = I.build_features(panel["px"], panel["r_idx"], panel["r_tqqq"])

    print("1. Lookahead -- corrupt the future, the past must not move")
    cut = panel.index[len(panel) // 2]
    p2 = panel.copy()
    p2.loc[p2.index > cut, "px"] *= 1.5
    f2 = I.build_features(p2["px"], p2["r_idx"], p2["r_tqqq"])
    for name, (fn, _) in S.REGISTRY.items():
        a = fn(feats).loc[:cut].fillna(0.0)
        b = fn(f2).loc[:cut].fillna(0.0)
        d = float((a - b).abs().max())
        check(name, d <= 1e-12, f"max drift {d:.2e}")

    print("\n2. Survivability -- no single day may take a fund to zero")
    for col in ("r_tqqq", "r_sqqq"):
        worst = float((1 + panel[col]).min())
        check(f"{col} worst day", worst > 0.0, f"multiplier {worst:.4f}")

    print("\n3. Execution lag -- today's position cannot know today's return")
    sig = pd.Series(0.0, index=panel.index)
    sig.iloc[100] = 1.0
    res = B.run(sig, panel, rf)
    check("signal on day t applies to day t+1",
          res["pos"].iloc[100] == 0.0 and res["pos"].iloc[101] == 1.0)

    print("\n4. Turnover -- a long/short flip costs two units")
    flip = pd.Series(1.0, index=panel.index)
    flip.iloc[500:] = -1.0
    res = B.run(flip, panel, rf)
    check("TQQQ -> SQQQ flip charges 2.0", abs(res["turnover"].iloc[501] - 2.0) < 1e-9,
          f"got {res['turnover'].iloc[501]:.3f}")

    print("\n5. Simulation fidelity vs the real funds (2010-2026 overlap)")
    for nm, c in panel.attrs["calibration"].items():
        check(f"{nm} correlation > 0.99", c["corr"] > 0.99, f"{c['corr']:.4f}")
        check(f"{nm} |beta| within 0.2 of 3.0", abs(abs(c["realized_beta"]) - 3.0) < 0.2,
              f"{c['realized_beta']:+.3f}")

    print(f"\n{'ALL CHECKS PASSED' if not FAILURES else f'{len(FAILURES)} FAILURES: {FAILURES}'}")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())

"""Search the suite's rules across leveraged ETF pairs — real fund data only.

Declared in PREREG-multi-instrument-search.md, which states BEFORE the run that
the design is underpowered by ~6x for the effect size on offer (paired MDE@80%
0.25 Sharpe; the suite's measured real-era edge is +0.04). The primary output is
therefore the NOISE CEILING, not the ranking.

The underlying index return is derived as r_long/3 for every pair. Daily reset
makes that exact per day up to fees and financing, and deriving it identically
for all four keeps them comparable — mixing a real index for one pair with a
derived one for another would confound instrument with method.
"""
from __future__ import annotations

import json
import numpy as np
import pandas as pd

import backtest as B
import benchmarks as BM
import indicators as I
import strategies as S

PAIRS = {"SP500_3x": ("SPXL", "SPXS"), "R2000_3x": ("TNA", "TZA"),
         "SEMIS_3x": ("SOXL", "SOXS"), "NDX_3x": ("TQQQ", "SQQQ")}
MIN_ROWS = 1500


def panels(prices: dict) -> dict:
    out = {}
    for name, (lng, sht) in PAIRS.items():
        pl, ps = prices.get(lng, {}), prices.get(sht, {})
        if len(pl) < MIN_ROWS or len(ps) < MIN_ROWS:
            continue
        sl = pd.Series(pl).astype(float); sl.index = pd.to_datetime(sl.index)
        ss = pd.Series(ps).astype(float); ss.index = pd.to_datetime(ss.index)
        idx = sl.index.intersection(ss.index).sort_values()
        rl = sl.reindex(idx).pct_change()
        rs = ss.reindex(idx).pct_change()
        r_idx = rl / 3.0                      # daily-reset inverse, up to fees
        px = (1.0 + r_idx.fillna(0)).cumprod() * 100.0
        out[name] = pd.DataFrame({"px": px, "r_idx": r_idx,
                                  "r_tqqq": rl, "r_sqqq": rs}).dropna()
    return out


def noise_ceiling(panel, rf, feats, n_draws: int, n_boot: int = 200, seed: int = 7):
    """Best-of-n_draws Sharpe from randomised DIRECTION, sizes preserved.

    n_draws mirrors the real search width so the ceiling is comparable to the
    best result actually found. Their single-pair version used 10; a 4-pair x
    10-rule search needs 40.
    """
    rng = np.random.default_rng(seed)
    tmpl = S.REGISTRY["S10 Vol-targeted trend"][0](feats).reindex(panel.index).fillna(0.0)
    mag = tmpl.abs().to_numpy(); n = len(mag); block = 63
    best = []
    for _ in range(n_boot):
        sh = []
        for _ in range(n_draws):
            signs = np.repeat(rng.choice([-1.0, 1.0], size=n // block + 1), block)[:n]
            sh.append(B.metrics(B.run(pd.Series(mag * signs, index=panel.index),
                                      panel, rf), rf)["sharpe"])
        best.append(max(sh))
    return float(np.percentile(best, 95)), float(np.mean(best))

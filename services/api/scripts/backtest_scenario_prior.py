"""Deterministic backtest harness for the per-symbol scenario prior.

Purpose
-------
Phase 0/2 of the scenario-probability calibration. Measures the cross-
sectional spread of p_bull across the screener universe so we can tune the
center/tail mapping multipliers to hit the target stddev(p_bull) >= 0.08
WITHOUT any LLM cost (pure deterministic compute).

Two stages:
  build  — call compute_per_symbol_prior() for every symbol in the latest
           screen_scores run, cache (symbol, center_score, uncertainty_score,
           features_available, was_none) to /tmp/prior_features.json. This is
           the expensive step (DB reads per feature).
  sweep  — load the cache and evaluate a grid of mapping params
           (center_mult, tail_mult, center_scale) cheaply, reporting
           stddev(p_bull), distribution, and constraint violations for each.

Usage (on the worker):
  cd /app && PYTHONPATH=. python scripts/backtest_scenario_prior.py build
  cd /app && PYTHONPATH=. python scripts/backtest_scenario_prior.py sweep
  cd /app && PYTHONPATH=. python scripts/backtest_scenario_prior.py both
"""
from __future__ import annotations

import json
import math
import statistics
import sys

CACHE = "/tmp/prior_features.json"


# ---------------------------------------------------------------------------
# Mapping (mirrors scenario_prior._map_to_probabilities but parameterized so
# we can sweep without touching module globals). Includes an optional
# center_scale applied to the PRE-tanh raw center; since the cache stores the
# post-tanh center we re-derive raw via atanh, then re-saturate.
# ---------------------------------------------------------------------------
def map_probs(center_tanh, uncertainty, *, center_mult, tail_mult, center_scale=1.0):
    # Re-derive pre-tanh raw so a center_scale != 1.0 can re-shape saturation.
    c = max(-0.999999, min(0.999999, float(center_tanh)))
    raw = math.atanh(c)
    center_eff = math.tanh(raw * center_scale)
    mass_shift = center_eff * center_mult
    mass_tails = float(uncertainty) * tail_mult
    p_bull = 0.25 + mass_shift / 2.0 + mass_tails / 2.0
    p_bear = 0.25 - mass_shift / 2.0 + mass_tails / 2.0
    p_bull = max(0.01, min(0.85, p_bull))
    p_bear = max(0.01, min(0.85, p_bear))
    p_base = 1.0 - p_bull - p_bear
    base_violation = p_base < 0.05
    if base_violation:
        spare = 0.05 - p_base
        denom = p_bull + p_bear
        rb = p_bull / denom if denom > 0 else 0.5
        p_bull -= spare * rb
        p_bear -= spare * (1.0 - rb)
        p_base = 1.0 - p_bull - p_bear
    return p_bull, p_base, p_bear, base_violation


def build():
    from sqlalchemy import text
    from app.db import get_engine
    from app.engines.scenario_prior import compute_per_symbol_prior

    eng = get_engine()
    with eng.connect() as conn:
        ts = conn.execute(text(
            "SELECT MAX(run_ts) FROM screen_scores WHERE region='us'"
        )).scalar()
        syms = [r[0] for r in conn.execute(text(
            "SELECT DISTINCT symbol FROM screen_scores "
            "WHERE region='us' AND run_ts=:t ORDER BY symbol"
        ), {"t": ts}).fetchall()]
        print(f"build: universe run_ts={ts}  symbols={len(syms)}")

        out = []
        none_ct = 0
        for i, s in enumerate(syms):
            try:
                p = compute_per_symbol_prior(s, conn=conn)
            except Exception as e:
                p = None
                print(f"  {s}: ERR {e}")
            if p is None:
                none_ct += 1
                out.append({"sym": s, "center": None, "unc": None,
                            "feat": 0, "none": True})
            else:
                out.append({
                    "sym": s,
                    "center": p["center_score"],
                    "unc": p["uncertainty_score"],
                    "feat": p["features_available"],
                    "none": False,
                })
            if (i + 1) % 100 == 0:
                print(f"  ...{i + 1}/{len(syms)}")
        with open(CACHE, "w") as f:
            json.dump(out, f)
        print(f"build: wrote {len(out)} rows ({none_ct} None/flat-fallback) -> {CACHE}")


def _eval(rows, *, center_mult, tail_mult, center_scale, treat_none="flat"):
    bulls, bases, bears = [], [], []
    viol = 0
    for r in rows:
        if r["none"]:
            if treat_none == "skip":
                continue
            bulls.append(0.25); bases.append(0.50); bears.append(0.25)
            continue
        pb, pba, pbe, bv = map_probs(
            r["center"], r["unc"],
            center_mult=center_mult, tail_mult=tail_mult, center_scale=center_scale,
        )
        bulls.append(pb); bases.append(pba); bears.append(pbe)
        if bv:
            viol += 1
    n = len(bulls)
    sd = statistics.pstdev(bulls) if n > 1 else 0.0
    flatish = sum(1 for b in bulls if abs(b - 0.25) < 0.01)
    return {
        "n": n, "sd_bull": sd,
        "mean_bull": statistics.mean(bulls) if n else 0,
        "min_bull": min(bulls) if n else 0, "max_bull": max(bulls) if n else 0,
        "min_base": min(bases) if n else 0, "max_base": max(bases) if n else 0,
        "flatish_pct": 100 * flatish / n if n else 0,
        "base_violations": viol,
    }


def sweep():
    with open(CACHE) as f:
        rows = json.load(f)
    none_ct = sum(1 for r in rows if r["none"])
    feat_rows = [r for r in rows if not r["none"]]
    print(f"sweep: {len(rows)} symbols ({none_ct} flat-fallback, "
          f"{len(feat_rows)} feature-rich)")
    if feat_rows:
        cs = [r["center"] for r in feat_rows]
        us = [r["unc"] for r in feat_rows]
        print(f"  center_score:      mean={statistics.mean(cs):+.3f} "
              f"sd={statistics.pstdev(cs):.3f} range=[{min(cs):+.2f},{max(cs):+.2f}]")
        print(f"  uncertainty_score: mean={statistics.mean(us):.3f} "
              f"sd={statistics.pstdev(us):.3f} range=[{min(us):.2f},{max(us):.2f}]")

    print("\n  CURRENT defaults (center_mult=0.30, tail_mult=0.20, scale=1.0):")
    cur = _eval(rows, center_mult=0.30, tail_mult=0.20, center_scale=1.0)
    print(f"    {cur}")

    print("\n  GRID (target sd_bull >= 0.08, base never < 0.05):")
    hdr = f"  {'cmult':>6} {'tmult':>6} {'scale':>6} | {'sd_bull':>8} {'mean':>6} {'min':>6} {'max':>6} {'flat%':>6} {'baseViol':>8}"
    print(hdr)
    print("  " + "-" * (len(hdr) - 2))
    best = None
    for scale in (1.0, 1.5, 2.0):
        for cmult in (0.30, 0.45, 0.55, 0.65):
            for tmult in (0.20, 0.30, 0.35, 0.45):
                r = _eval(rows, center_mult=cmult, tail_mult=tmult, center_scale=scale)
                flag = ""
                if r["sd_bull"] >= 0.08 and r["base_violations"] == 0:
                    flag = "  <-- meets target"
                    # prefer the smallest multipliers that hit target
                    key = (cmult + tmult + (scale - 1) * 0.2)
                    if best is None or key < best[0]:
                        best = (key, cmult, tmult, scale, r)
                print(f"  {cmult:>6.2f} {tmult:>6.2f} {scale:>6.1f} | "
                      f"{r['sd_bull']:>8.3f} {r['mean_bull']:>6.2f} "
                      f"{r['min_bull']:>6.2f} {r['max_bull']:>6.2f} "
                      f"{r['flatish_pct']:>5.0f}% {r['base_violations']:>8d}{flag}")
    if best:
        _, cmult, tmult, scale, r = best
        print(f"\n  RECOMMENDED (smallest multipliers hitting target): "
              f"center_mult={cmult} tail_mult={tmult} center_scale={scale}")
        print(f"    -> sd_bull={r['sd_bull']:.3f} mean={r['mean_bull']:.2f} "
              f"range=[{r['min_bull']:.2f},{r['max_bull']:.2f}] "
              f"base_range=[{r['min_base']:.2f},{r['max_base']:.2f}] flat={r['flatish_pct']:.0f}%")
    else:
        print("\n  No grid point met target without base violations — widen the grid.")


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "both"
    if mode in ("build", "both"):
        build()
    if mode in ("sweep", "both"):
        sweep()

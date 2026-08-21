"""Measure whether the af value-gap signal survives sector neutralisation.

FREE. Deterministic, offline, no LLM, no prod access. Reproduces
result-af-sector-confound-2026-08-20.md.

    cd services/api && PYTHONPATH=. python scripts/measure_af_sector_confound.py

WHY THIS EXISTS
  assumption_formation._orth_ic residualises only against QV / QV+mom /
  QV+mom+LayerA. QV is computed WITHIN SECTOR, so residualising against it
  removes no sector exposure, and sector never enters the scoring path. The
  kernel that generates the signal has a sector-STRUCTURED bias (Industrials
  -46.3% vs Basic Materials +27.9%), and a sector-structured level bias does
  not cancel in a cross-sectional rank -- it becomes a sector bet.

READING THE OUTPUT
  The claim is the DIFFERENTIAL between af and base, not the levels. sig_base
  is the internal control against mechanical attenuation: it gets identical
  treatment in the identical frame, so a transformation that merely destroyed
  signal would destroy it too. sig_rand is the null control and does NOT read
  zero in this frame (~-0.06), so absolute levels here are unreliable.

  Sector-neutral == demean BOTH the residualised signal and the realised
  return within sector, per anchor (a within-sector IC). Demeaning one side
  only is mis-specified -- corr(demeaned x, raw y) is not a within-group
  correlation -- so do not read those as robustness.

  Sector is CURRENT-VINTAGE (joined once from prod screen_universe and frozen
  to app/evals/results/af_cohort_sectors.json). Sector membership is stable
  over the 18-month cohort window, so this is a diagnostic, not a PIT claim.
  A preregistered confirmation should use PIT sector from pit_ticker_reference
  and a cohort outside 2024-25.

ALSO USABLE AS A KERNEL-REPAIR GATE
  After a kernel repair, af's sector-neutral orth-IC should move back toward
  its raw value. Declare the bar before running.
"""
from __future__ import annotations

import gzip
import json
import os

import numpy as np

import app.evals.alpha_phase_a as pa

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
COHORT = os.path.join(HERE, "app/evals/results/af_def_rows.json.gz")
SECTORS = os.path.join(HERE, "app/evals/results/af_cohort_sectors.json")
SIGNALS = ("sig_ev_div", "sig_base", "sig_rand")
N_BOOT = int(os.getenv("AF_SECTOR_N_BOOT", "2000"))
SEED = int(os.getenv("AF_SECTOR_SEED", "17"))


def load_rows() -> list[dict]:
    rows = json.load(gzip.open(COHORT))
    sec = json.load(open(SECTORS))
    for r in rows:
        r["sector"] = sec.get(r["sym"])
    return [r for r in rows
            if r.get("sector") and r.get("realized") is not None
            and all(r.get(s) is not None for s in SIGNALS)]


def _demean(vals: list[float], keys: list[str]) -> list[float]:
    tot: dict[str, float] = {}
    cnt: dict[str, int] = {}
    for v, k in zip(vals, keys):
        tot[k] = tot.get(k, 0.0) + v
        cnt[k] = cnt.get(k, 0) + 1
    return [v - tot[k] / cnt[k] for v, k in zip(vals, keys)]


def orth_ic(rows: list[dict], sigkey: str, sector_neutral: bool) -> float | None:
    """Mirrors assumption_formation._orth_ic, plus an optional sector control."""
    by_a: dict[str, list[dict]] = {}
    for r in rows:
        by_a.setdefault(r["anchor"], []).append(r)
    orth_all: list[float] = []
    real_all: list[float] = []
    for grp in by_a.values():
        zs = pa._z([g[sigkey] for g in grp])
        zv = pa._z([g["val"] for g in grp])
        zq = pa._z([g["qual"] for g in grp])
        zqv = [0.5 * zv[i] + 0.5 * zq[i] for i in range(len(grp))]
        b = float(np.polyfit(zqv, zs, 1)[0]) if (len(grp) >= 6 and np.std(zqv) > 0) else 0.0
        o = [zs[i] - b * zqv[i] for i in range(len(grp))]
        y = [g["realized"] for g in grp]
        if sector_neutral:
            secs = [g["sector"] for g in grp]
            o = _demean(o, secs)
            y = _demean(y, secs)
        orth_all += o
        real_all += y
    return pa._spearman(orth_all, real_all) if orth_all else None


def block_ci(rows, sigkey, sector_neutral, n_boot=N_BOOT, seed=SEED):
    """Anchor-block bootstrap: resample whole anchors, never individual rows."""
    rng = np.random.default_rng(seed)
    anchors = sorted({r["anchor"] for r in rows})
    by_a = {a: [r for r in rows if r["anchor"] == a] for a in anchors}
    draws = []
    for _ in range(n_boot):
        pick = rng.choice(len(anchors), len(anchors), replace=True)
        samp = [r for i in pick for r in by_a[anchors[i]]]
        v = orth_ic(samp, sigkey, sector_neutral)
        if v is not None:
            draws.append(v)
    arr = np.array(draws)
    return float(np.percentile(arr, 5)), float(np.percentile(arr, 95)), float((arr > 0).mean())


def main() -> None:
    rows = load_rows()
    anchors = {r["anchor"] for r in rows}
    sizes = [sum(1 for r in rows if r["anchor"] == a) for a in anchors]
    print(f"n={len(rows)}  symbols={len({r['sym'] for r in rows})}  "
          f"anchors={len(anchors)}  sectors={len({r['sector'] for r in rows})}")
    print(f"median {int(np.median(sizes))} names/anchor "
          f"-> ~{np.median(sizes)/len({r['sector'] for r in rows}):.1f} names/sector/anchor\n")
    print(f"{'signal':<14}{'control':<20}{'orth-IC':>9}{'p5':>9}{'p95':>9}{'frac>0':>9}")
    print("-" * 70)
    for sig in SIGNALS:
        for sn, label in ((False, "QV only (as built)"), (True, "QV + SECTOR")):
            ic = orth_ic(rows, sig, sn)
            p5, p95, frac = block_ci(rows, sig, sn)
            print(f"{sig:<14}{label:<20}{ic:>9.4f}{p5:>9.4f}{p95:>9.4f}{frac:>9.3f}")
    print("\nsig_base is the internal control (identical treatment, same frame).")
    print("sig_rand does not read 0 -> levels unreliable; the af-vs-base "
          "differential is the claim.")


if __name__ == "__main__":
    main()

#!/usr/bin/env python
"""Pre-declared statistics for the fix-C outcome arbitration.

Consumes the raw per-cell dump produced by
`app.evals.xe_fixc_outcome_panel dump` and computes ONLY the comparison
pre-registered in
`docs/forecasting/fixc-outcome-arbitration-prereg.md`.

Kept separate from the data generation on purpose: the dump is expensive and
runs on the Fly worker, the analysis is cheap and must be re-runnable without
touching prod, and separating them makes it checkable that the statistics were
not chosen after seeing the cells.

    python scripts/xe_fixc_panel_stats.py cells.json [--out results.json]

Zero LLM spend. Zero writes. numpy only.
"""
from __future__ import annotations

import argparse
import json
import math
from collections import defaultdict

import numpy as np

RNG_SEED = 20260801          # pre-declared, so the bootstrap is reproducible
N_BOOT = 10000               # pre-declared
CI = 90                      # pre-declared two-sided coverage, in percent

# Signals, with their PRE-DECLARED sign convention. `sign` maps the raw Spearman
# rho onto a "skill" number that is POSITIVE when the signal predicts in the
# direction the economics say it should.
SIGNALS = {
    # PRIMARY. Re-price the firm's own trailing 5y revenue CAGR through the
    # (arm-specific) kernel: fv/spot - 1. Positive = the kernel says cheap =>
    # should earn MORE. Expected rho > 0, so skill = +rho.
    "value_gap": +1,
    # SECONDARY. implied_5y_cagr - trailing_rev_cagr_5y: how much acceleration
    # the price demands vs what the firm has delivered. Positive = demanding =>
    # should earn LESS. Expected rho < 0, so skill = -rho.
    "demand_gap": -1,
    # EXPLORATORY, not part of the decision rule. The raw implied bar.
    "implied_5y_cagr": -1,
}
PRIMARY = "value_gap"
SECONDARY = "demand_gap"


# ---------------------------------------------------------------------------
def _rank(a: np.ndarray) -> np.ndarray:
    """Average ranks (ties shared), the Spearman convention."""
    order = np.argsort(a, kind="mergesort")
    ranks = np.empty(len(a), dtype=float)
    ranks[order] = np.arange(1, len(a) + 1, dtype=float)
    # average tied ranks
    vals = a[order]
    i = 0
    while i < len(vals):
        j = i
        while j + 1 < len(vals) and vals[j + 1] == vals[i]:
            j += 1
        if j > i:
            ranks[order[i:j + 1]] = ranks[order[i:j + 1]].mean()
        i = j + 1
    return ranks


def spearman(x: np.ndarray, y: np.ndarray) -> float | None:
    if len(x) < 4:
        return None
    rx, ry = _rank(x), _rank(y)
    sx, sy = rx.std(), ry.std()
    if sx <= 0 or sy <= 0:
        return None
    return float(((rx - rx.mean()) * (ry - ry.mean())).mean() / (sx * sy))


# ---------------------------------------------------------------------------
def build_records(dump: dict) -> tuple[list[dict], dict]:
    """Paired usable cells + the solver-health accounting.

    PAIRED SAMPLE (pre-declared): a cell enters the primary analysis only if it
    solves under BOTH arms and carries a realised outcome and a reference
    growth. A cell that drops under either arm is excluded from BOTH — so fix C
    cannot 'improve' the correlation by discarding hard names.
    """
    health = {
        "n_panel": dump.get("n_panel_rows"),
        "shared_drop": defaultdict(int),
        "off": defaultdict(int), "on": defaultdict(int),
        "off_only": [], "on_only": [], "neither": 0,
        "fixc_inactive": 0,
        "no_realized": 0, "no_ref_growth": 0,
    }
    recs = []
    for c in dump.get("cells", []):
        if not c.get("shared_ok"):
            health["shared_drop"][c.get("shared_reason") or "unknown"] += 1
            continue
        off, on = c.get("off") or {}, c.get("on") or {}
        ok_off, ok_on = bool(off.get("ok")), bool(on.get("ok"))
        if not ok_off:
            health["off"][off.get("reason") or "unknown"] += 1
        if not ok_on:
            health["on"][on.get("reason") or "unknown"] += 1
        if ok_off and not ok_on:
            health["on_only"].append({"cell": f"{c['symbol']}@{c['anchor']}",
                                      "lost_reason": on.get("reason")})
        if ok_on and not ok_off:
            health["off_only"].append({"cell": f"{c['symbol']}@{c['anchor']}",
                                       "gained_reason": off.get("reason")})
        if not ok_off and not ok_on:
            health["neither"] += 1
        for arm, d in (("off", off), ("on", on)):
            if d.get("ok"):
                health[arm]["_solved"] += 1
                health[arm]["_converged"] += int(bool(d.get("converged")))
                health[arm]["_capped_at_bound"] += int(bool(d.get("capped_at_bound")))
                health[arm]["_multi_driver"] += int(bool(d.get("multi_driver")))
                health[arm][f"_method:{d.get('method')}"] += 1
        if not (ok_off and ok_on):
            continue
        if not c.get("fixc_active"):
            health["fixc_inactive"] += 1
        if c.get("realized_365d") is None:
            health["no_realized"] += 1
            continue
        if c.get("ref_growth") is None:
            health["no_ref_growth"] += 1
            continue
        rec = {"symbol": c["symbol"], "anchor": c["anchor"],
               "realized_365d": float(c["realized_365d"]),
               "realized_180d": c.get("realized_180d"),
               "fixc_active": bool(c.get("fixc_active")),
               "sector": c.get("sector")}
        usable = True
        for arm, d in (("off", off), ("on", on)):
            rec[f"{arm}_value_gap"] = d.get("value_gap")
            rec[f"{arm}_demand_gap"] = (
                None if d.get("implied_5y_cagr") is None or c.get("ref_growth") is None
                else float(d["implied_5y_cagr"]) - float(c["ref_growth"]))
            rec[f"{arm}_implied_5y_cagr"] = d.get("implied_5y_cagr")
            rec[f"{arm}_capped"] = bool(d.get("capped_at_bound"))
            for s in SIGNALS:
                if rec.get(f"{arm}_{s}") is None:
                    usable = False
        if usable:
            recs.append(rec)
    health["shared_drop"] = dict(health["shared_drop"])
    health["off"] = dict(health["off"])
    health["on"] = dict(health["on"])
    health["n_paired_usable"] = len(recs)
    return recs, health


# ---------------------------------------------------------------------------
def per_anchor_skill(recs: list[dict], signal: str, arm: str) -> dict[str, float]:
    """Spearman skill per anchor cohort. The anchor is the independent unit:
    every name in an anchor shares one market year, so within-anchor errors are
    strongly dependent and pooling 794 rows would overstate n by ~2 orders."""
    sign = SIGNALS[signal]
    by = defaultdict(list)
    for r in recs:
        by[r["anchor"]].append((r[f"{arm}_{signal}"], r["realized_365d"]))
    out = {}
    for a, pairs in sorted(by.items()):
        x = np.array([p[0] for p in pairs], dtype=float)
        y = np.array([p[1] for p in pairs], dtype=float)
        rho = spearman(x, y)
        if rho is not None:
            out[a] = sign * rho
    return out


def boot_anchor(recs: list[dict], signal: str, stat, n_boot: int = N_BOOT) -> dict:
    """Block bootstrap resampling ANCHOR COHORTS with replacement — the level at
    which observations are approximately independent. Annual anchors mean the
    365d windows are contiguous and essentially non-overlapping, so anchor-level
    resampling is the right block; within-anchor cross-sectional dependence is
    preserved by keeping cohorts whole."""
    rng = np.random.default_rng(RNG_SEED)
    anchors = sorted({r["anchor"] for r in recs})
    by = defaultdict(list)
    for r in recs:
        by[r["anchor"]].append(r)
    draws = []
    for _ in range(n_boot):
        pick = rng.choice(len(anchors), size=len(anchors), replace=True)
        sample = []
        for k, idx in enumerate(pick):
            # re-label so each draw's cohorts stay distinct
            for r in by[anchors[idx]]:
                rr = dict(r); rr["anchor"] = f"{anchors[idx]}#{k}"
                sample.append(rr)
        v = stat(sample, signal)
        if v is not None and not math.isnan(v):
            draws.append(v)
    if not draws:
        return {"n_draws": 0}
    d = np.array(draws)
    lo, hi = np.percentile(d, [(100 - CI) / 2, 100 - (100 - CI) / 2])
    return {"n_draws": len(d), "mean": float(d.mean()),
            f"ci{CI}_lo": float(lo), f"ci{CI}_hi": float(hi),
            "p_le_0": float((d <= 0).mean())}


def boot_symbol(recs: list[dict], signal: str, stat, n_boot: int = N_BOOT) -> dict:
    """Cluster bootstrap resampling SYMBOLS with replacement — the other
    dependence axis (a symbol recurs in up to 9 anchors)."""
    rng = np.random.default_rng(RNG_SEED + 1)
    syms = sorted({r["symbol"] for r in recs})
    by = defaultdict(list)
    for r in recs:
        by[r["symbol"]].append(r)
    draws = []
    for _ in range(n_boot):
        pick = rng.choice(len(syms), size=len(syms), replace=True)
        sample = []
        for k, idx in enumerate(pick):
            for r in by[syms[idx]]:
                rr = dict(r); rr["symbol"] = f"{syms[idx]}#{k}"
                sample.append(rr)
        v = stat(sample, signal)
        if v is not None and not math.isnan(v):
            draws.append(v)
    if not draws:
        return {"n_draws": 0}
    d = np.array(draws)
    lo, hi = np.percentile(d, [(100 - CI) / 2, 100 - (100 - CI) / 2])
    return {"n_draws": len(d), "mean": float(d.mean()),
            f"ci{CI}_lo": float(lo), f"ci{CI}_hi": float(hi),
            "p_le_0": float((d <= 0).mean())}


def mean_skill(recs, signal, arm):
    s = per_anchor_skill(recs, signal, arm)
    return float(np.mean(list(s.values()))) if s else None


def delta_stat(recs, signal):
    """ON minus OFF, on the same resampled cells. Positive = fix C helps."""
    a = mean_skill(recs, signal, "on")
    b = mean_skill(recs, signal, "off")
    return None if (a is None or b is None) else a - b


def sign_test(deltas: list[float]) -> dict:
    """Exact two-sided binomial sign test over the anchor-level paired deltas.
    With 9 anchors the smallest attainable two-sided p is 2/2^9 = 0.0039, and
    8-of-9 gives 0.039 — so this test can only ever detect a near-unanimous
    effect. Reported to make that limit explicit."""
    pos = sum(1 for d in deltas if d > 0)
    neg = sum(1 for d in deltas if d < 0)
    n = pos + neg
    if n == 0:
        return {"n": 0}
    k = max(pos, neg)
    tail = sum(math.comb(n, i) for i in range(k, n + 1)) / (2 ** n)
    return {"n": n, "n_pos": pos, "n_neg": neg, "p_two_sided": min(1.0, 2 * tail)}


# ---------------------------------------------------------------------------
def analyse(dump: dict) -> dict:
    recs, health = build_records(dump)
    res: dict = {
        "artifact": "xe_fixc_panel_stats",
        "prereg": "docs/forecasting/fixc-outcome-arbitration-prereg.md",
        "flags": dump.get("flags"),
        "ref_growth_key": dump.get("ref_growth_key"),
        "solver_health": health,
        "signals": {},
    }
    anchors = sorted({r["anchor"] for r in recs})
    syms = sorted({r["symbol"] for r in recs})
    res["sample"] = {
        "n_paired_cells": len(recs), "n_anchors": len(anchors),
        "n_symbols": len(syms), "anchors": anchors,
        "n_fixc_active": sum(1 for r in recs if r["fixc_active"]),
        "effective_n_note": (
            "The independent unit is the ANCHOR COHORT, not the cell. All names "
            "in an anchor share one 365d market window, so cross-sectional "
            f"errors are strongly dependent: effective n = {len(anchors)} "
            f"cohorts, NOT {len(recs)} rows. Anchors are annual, so the return "
            "windows are contiguous and essentially non-overlapping; the "
            "residual dependence is symbol persistence (a name recurs in up to "
            "9 anchors), which the symbol cluster bootstrap addresses."),
    }
    for sig in SIGNALS:
        off = per_anchor_skill(recs, sig, "off")
        on = per_anchor_skill(recs, sig, "on")
        deltas = [on[a] - off[a] for a in sorted(off) if a in on]
        res["signals"][sig] = {
            "sign_convention": ("skill = +rho" if SIGNALS[sig] > 0 else "skill = -rho"),
            "per_anchor_skill_off": off,
            "per_anchor_skill_on": on,
            "mean_skill_off": float(np.mean(list(off.values()))) if off else None,
            "mean_skill_on": float(np.mean(list(on.values()))) if on else None,
            "delta_mean_skill": float(np.mean(deltas)) if deltas else None,
            "sign_test_on_anchor_deltas": sign_test(deltas),
            "boot_anchor_delta": boot_anchor(recs, sig, delta_stat),
            "boot_symbol_delta": boot_symbol(recs, sig, delta_stat),
            "boot_anchor_skill_off": boot_anchor(
                recs, sig, lambda r, s: mean_skill(r, s, "off")),
            "boot_anchor_skill_on": boot_anchor(
                recs, sig, lambda r, s: mean_skill(r, s, "on")),
        }
    # restricted to cells where fix C actually bites (a pre-declared robustness
    # cut, not a substitute primary)
    active = [r for r in recs if r["fixc_active"]]
    res["fixc_active_only"] = {
        "n": len(active),
        PRIMARY: {
            "mean_skill_off": mean_skill(active, PRIMARY, "off"),
            "mean_skill_on": mean_skill(active, PRIMARY, "on"),
            "boot_anchor_delta": boot_anchor(active, PRIMARY, delta_stat)
            if len(active) > 20 else None,
        },
    }
    # how much did fix C move the output at all? (if ~nothing moved, the panel
    # is being asked to resolve a difference that does not exist)
    movers = []
    for r in recs:
        a, b = r["on_implied_5y_cagr"], r["off_implied_5y_cagr"]
        if a is not None and b is not None:
            movers.append(a - b)
    if movers:
        m = np.array(movers)
        res["kernel_movement"] = {
            "d_implied_5y_cagr_pp": {
                "median": float(np.median(m) * 100),
                "p10": float(np.percentile(m, 10) * 100),
                "p90": float(np.percentile(m, 90) * 100),
                "frac_abs_gt_1pp": float((np.abs(m) > 0.01).mean()),
            }
        }
        v = np.array([r["on_value_gap"] - r["off_value_gap"] for r in recs])
        res["kernel_movement"]["d_value_gap"] = {
            "median": float(np.median(v)), "p10": float(np.percentile(v, 10)),
            "p90": float(np.percentile(v, 90)),
        }
        # rank churn: if the within-anchor ORDERING is unchanged, a rank
        # statistic cannot possibly distinguish the arms.
        churn = []
        for a in anchors:
            sub = [r for r in recs if r["anchor"] == a]
            if len(sub) < 4:
                continue
            x = np.array([r["off_value_gap"] for r in sub], dtype=float)
            y = np.array([r["on_value_gap"] for r in sub], dtype=float)
            rho = spearman(x, y)
            if rho is not None:
                churn.append(rho)
        res["kernel_movement"]["within_anchor_rank_corr_off_vs_on_value_gap"] = {
            "per_anchor": [round(c, 4) for c in churn],
            "mean": float(np.mean(churn)) if churn else None,
        }
    return res


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("dump")
    ap.add_argument("--out", default=None)
    a = ap.parse_args()
    with open(a.dump) as f:
        dump = json.load(f)
    res = analyse(dump)
    js = json.dumps(res, indent=2, default=str)
    if a.out:
        with open(a.out, "w") as f:
            f.write(js + "\n")
    print(js)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

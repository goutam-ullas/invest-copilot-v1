# app/evals/forecast_significance.py
"""Reusable significance + power harness for forecast A/Bs (Phase 1 rigor spine).

Every future model comparison (P2 universe widen, P3 information lever) must clear
a significance bar so we never ship a within-noise win (the schema-v2 lesson).
This module operates on `model_scorecard` metric rows — each carrying
{symbol, anchor, horizon, sector, implied_return, realized_return, crps} — and
provides:

  - bootstrap confidence intervals for pooled rank-IC, sector-neutral IC, and
    mean CRPS (cells resampled WITHIN anchor to respect the panel structure),
  - a paired bootstrap of the A-minus-B difference for any of those metrics,
    yielding a CI, a two-sided bootstrap p, and the min-detectable-effect at the
    current sample size,
  - a paired Diebold-Mariano test on per-cell CRPS,
  - per-anchor IC deltas + a sign test (which, at 4 anchors, is deliberately
    underpowered — the readout makes that limitation explicit).

Deterministic: the bootstrap is seeded. No new data, no LLM.
"""
from __future__ import annotations

import math
import random
from typing import Any, Callable

from . import model_scorecard as scorecard

DEFAULT_N_BOOT = 2000
DEFAULT_SEED = 12345
# z(0.975) + z(0.80) — two-sided 5% test at 80% power.
_MDE_Z = 1.959963985 + 0.841621234


def _norm_sf(z: float) -> float:
    """Upper-tail standard-normal (survival) via erfc."""
    return 0.5 * math.erfc(z / math.sqrt(2.0))


def _cell_key(r: dict[str, Any]) -> tuple[str, str, int]:
    return (str(r.get("symbol") or "").upper(),
            str(r.get("anchor"))[:10], int(r.get("horizon") or 0))


# --------------------------------------------------------------------------- #
# Metric functions on a list of metric rows                                   #
# --------------------------------------------------------------------------- #
def pooled_ic(rows: list[dict[str, Any]]) -> float | None:
    return scorecard._rank_ic_by_anchor(rows).get("pooled_rank_ic")


def sn_ic(rows: list[dict[str, Any]]) -> float | None:
    return scorecard._sector_neutral_ic(rows)


def mean_crps(rows: list[dict[str, Any]]) -> float | None:
    xs = [r.get("crps") for r in rows if r.get("crps") is not None]
    return (sum(xs) / len(xs)) if xs else None


def _pairs(rows):
    return [(r["implied_return"], r["realized_return"]) for r in rows
            if r.get("implied_return") is not None and r.get("realized_return") is not None]


def top_bottom_spread(rows: list[dict[str, Any]], top_frac: float = 0.20) -> float | None:
    """Economic value: mean realized return of the top-ranked minus bottom-ranked
    quintile, averaged per anchor (a paper long-short book)."""
    from collections import defaultdict
    by_anchor = defaultdict(list)
    for r in rows:
        if r.get("implied_return") is not None and r.get("realized_return") is not None:
            by_anchor[r["anchor"]].append(r)
    spreads = []
    for ar in by_anchor.values():
        ar = sorted(ar, key=lambda x: x["implied_return"])
        if len(ar) < 5:
            continue
        k = max(1, int(round(len(ar) * top_frac)))
        top = ar[-k:]
        bot = ar[:k]
        spreads.append(sum(x["realized_return"] for x in top) / len(top)
                       - sum(x["realized_return"] for x in bot) / len(bot))
    return (sum(spreads) / len(spreads)) if spreads else None


def directional_hit_rate(rows: list[dict[str, Any]]) -> float | None:
    """Fraction of names where sign(expected return) == sign(realized)."""
    p = _pairs(rows)
    if not p:
        return None
    return sum(1.0 for i, a in p if (i > 0) == (a > 0)) / len(p)


def magnitude_corr(rows: list[dict[str, Any]]) -> float | None:
    """Pearson correlation of expected vs realized return (magnitude skill)."""
    p = _pairs(rows)
    n = len(p)
    if n < 3:
        return None
    xs = [x for x, _ in p]
    ys = [y for _, y in p]
    mx, my = sum(xs) / n, sum(ys) / n
    cov = sum((x - mx) * (y - my) for x, y in p)
    sx = math.sqrt(sum((x - mx) ** 2 for x in xs))
    sy = math.sqrt(sum((y - my) ** 2 for y in ys))
    return (cov / (sx * sy)) if sx > 0 and sy > 0 else None


def mean_abs_error(rows: list[dict[str, Any]]) -> float | None:
    """Mean |expected - realized| return (magnitude error, lower better)."""
    p = _pairs(rows)
    return (sum(abs(i - a) for i, a in p) / len(p)) if p else None


METRICS: dict[str, Callable[[list[dict[str, Any]]], float | None]] = {
    "pooled_ic": pooled_ic,                 # ranking (cross-sector)
    "sn_ic": sn_ic,                         # ranking (within-sector)
    "top_bottom_spread": top_bottom_spread,  # economic value (L/S)
    "directional_hit_rate": directional_hit_rate,  # directional accuracy
    "magnitude_corr": magnitude_corr,       # magnitude skill
    "mean_abs_error": mean_abs_error,       # magnitude error
    "mean_crps": mean_crps,                 # distribution (None for point rankers)
}


def _by_anchor(rows: list[dict[str, Any]]) -> dict[str, list[int]]:
    idx: dict[str, list[int]] = {}
    for i, r in enumerate(rows):
        idx.setdefault(str(r.get("anchor"))[:10], []).append(i)
    return idx


def _resample_indices(anchor_idx: dict[str, list[int]], rng: random.Random) -> list[int]:
    """Resample cells WITH replacement within each anchor (preserve structure).

    NOTE (the limitation that motivated `block="anchor"`): this holds the ANCHOR SET FIXED and only resamples
    the cross-section. So the resulting SE/MDE measure cross-sectional sampling noise ONLY — they are blind to
    ANCHOR/TIME/REGIME variation, which at 15-22 anchors is the dominant uncertainty. Effective sample here is
    ~cells, so MDE shrinks as the universe widens even when the number of independent time periods does not.
    Verdicts about whether a signal GENERALISES ACROSS TIME must use `block="anchor"`.
    """
    out: list[int] = []
    for idxs in anchor_idx.values():
        n = len(idxs)
        out.extend(idxs[rng.randrange(n)] for _ in range(n))
    return out


def _resample_indices_block(anchor_idx: dict[str, list[int]], rng: random.Random) -> list[int]:
    """ANCHOR BLOCK bootstrap: resample ANCHORS with replacement, taking each drawn anchor's cells whole.

    This is the honest sampler for "does this signal hold across time?" — the anchors ARE the independent
    experiments; the names within an anchor are not (they share a market shock). Effective sample = number of
    anchors, so SE/MDE INFLATE substantially vs the within-anchor sampler. That inflation is the correction,
    not a defect: a signal that survives it generalises across regimes; one that doesn't was riding a few
    lucky periods.
    """
    keys = list(anchor_idx.keys())
    if not keys:
        return []
    out: list[int] = []
    for _ in range(len(keys)):
        k = keys[rng.randrange(len(keys))]
        out.extend(anchor_idx[k])
    return out


def _sampler(block: str | None):
    return _resample_indices_block if block == "anchor" else _resample_indices


def _pctl(xs: list[float], q: float) -> float | None:
    if not xs:
        return None
    s = sorted(xs)
    pos = q * (len(s) - 1)
    lo = int(math.floor(pos))
    hi = int(math.ceil(pos))
    if lo == hi:
        return s[lo]
    return s[lo] + (s[hi] - s[lo]) * (pos - lo)


def _std(xs: list[float]) -> float | None:
    if len(xs) < 2:
        return None
    m = sum(xs) / len(xs)
    return math.sqrt(sum((x - m) ** 2 for x in xs) / (len(xs) - 1))


def bootstrap_ci(rows: list[dict[str, Any]], metric: str, *,
                 n_boot: int = DEFAULT_N_BOOT, seed: int = DEFAULT_SEED,
                 block: str | None = None) -> dict[str, Any]:
    """CI for `metric`. block="anchor" -> anchor block bootstrap (tests generalisation ACROSS TIME);
    default -> within-anchor cell resampling (cross-sectional precision only)."""
    fn = METRICS[metric]
    point = fn(rows)
    anchor_idx = _by_anchor(rows)
    sampler = _sampler(block)
    rng = random.Random(seed)
    samples: list[float] = []
    for _ in range(n_boot):
        pick = sampler(anchor_idx, rng)
        val = fn([rows[i] for i in pick])
        if val is not None and math.isfinite(val):
            samples.append(val)
    return {
        "point": point,
        "ci95": [_pctl(samples, 0.025), _pctl(samples, 0.975)],
        "se": _std(samples),
        "n_cells": len(rows),
        "n_anchors": len(anchor_idx),
        "block": block or "within_anchor",
        "n_eff_boot": len(samples),
    }


def paired_diff(rows_a: list[dict[str, Any]], rows_b: list[dict[str, Any]],
                metric: str, *, n_boot: int = DEFAULT_N_BOOT,
                seed: int = DEFAULT_SEED, block: str | None = None) -> dict[str, Any]:
    """Paired bootstrap of metric(A) - metric(B) on the SAME resampled cells.

    block="anchor" resamples ANCHORS (the independent experiments) instead of cells within anchors. Use it for
    any claim that an edge HOLDS ACROSS TIME — the default sampler holds the anchor set fixed and therefore
    reports a cross-sectional MDE that is too optimistic about generalisation.
    """
    fn = METRICS[metric]
    a_by = {_cell_key(r): r for r in rows_a}
    b_by = {_cell_key(r): r for r in rows_b}
    keys = [k for k in a_by if k in b_by]
    a = [a_by[k] for k in keys]
    b = [b_by[k] for k in keys]
    point = None
    if fn(a) is not None and fn(b) is not None:
        point = fn(a) - fn(b)
    anchor_idx = _by_anchor(a)  # a and b share cell order/keys
    sampler = _sampler(block)
    rng = random.Random(seed)
    diffs: list[float] = []
    for _ in range(n_boot):
        pick = sampler(anchor_idx, rng)
        va = fn([a[i] for i in pick])
        vb = fn([b[i] for i in pick])
        if va is not None and vb is not None and math.isfinite(va) and math.isfinite(vb):
            diffs.append(va - vb)
    se = _std(diffs)
    # two-sided bootstrap p: fraction on the opposite side of 0, doubled
    frac_pos = sum(1 for d in diffs if d > 0) / len(diffs) if diffs else None
    boot_p = None
    if frac_pos is not None:
        boot_p = 2.0 * min(frac_pos, 1.0 - frac_pos)
    return {
        "metric": metric,
        "n_paired_cells": len(keys),
        "n_anchors": len(anchor_idx),
        "block": block or "within_anchor",
        "diff_point": point,
        "diff_ci95": [_pctl(diffs, 0.025), _pctl(diffs, 0.975)],
        "diff_se": se,
        "bootstrap_p_two_sided": boot_p,
        "min_detectable_effect_80pw": (_MDE_Z * se) if se else None,
        "significant_5pct": (boot_p is not None and boot_p < 0.05),
    }


def dm_test_crps(rows_a: list[dict[str, Any]], rows_b: list[dict[str, Any]]) -> dict[str, Any]:
    """Diebold-Mariano on per-cell CRPS loss differential d = crps_A - crps_B."""
    a_by = {_cell_key(r): r for r in rows_a if r.get("crps") is not None}
    b_by = {_cell_key(r): r for r in rows_b if r.get("crps") is not None}
    d = [float(a_by[k]["crps"]) - float(b_by[k]["crps"]) for k in a_by if k in b_by]
    n = len(d)
    if n < 2:
        return {"n": n, "mean_diff": None, "t_stat": None, "p_two_sided": None}
    mean = sum(d) / n
    sd = _std(d)
    if not sd:
        return {"n": n, "mean_diff": mean, "t_stat": None, "p_two_sided": None}
    t = mean / (sd / math.sqrt(n))
    return {
        "n": n,
        "mean_diff": mean,           # negative => A has lower CRPS (better)
        "t_stat": t,
        "p_two_sided": 2.0 * _norm_sf(abs(t)),
        "a_better_crps": mean < 0,
        "significant_5pct": (2.0 * _norm_sf(abs(t))) < 0.05,
    }


def per_anchor_ic_delta(rows_a: list[dict[str, Any]], rows_b: list[dict[str, Any]],
                        *, ic: str = "sn_ic") -> dict[str, Any]:
    fn = METRICS[ic]
    a_by = _by_anchor(rows_a)
    b_by = _by_anchor(rows_b)
    anchors = sorted(set(a_by) & set(b_by))
    deltas = []
    for anc in anchors:
        va = fn([rows_a[i] for i in a_by[anc]])
        vb = fn([rows_b[i] for i in b_by[anc]])
        if va is not None and vb is not None:
            deltas.append({"anchor": anc, "a": va, "b": vb, "delta": va - vb})
    pos = sum(1 for d in deltas if d["delta"] > 0)
    n = len(deltas)
    # exact two-sided sign test p (binomial, p=0.5)
    sign_p = None
    if n:
        k = max(pos, n - pos)
        tail = sum(math.comb(n, j) for j in range(k, n + 1)) / (2 ** n)
        sign_p = min(1.0, 2.0 * tail)
    return {"ic": ic, "n_anchors": n, "a_wins": pos, "per_anchor": deltas,
            "sign_test_p": sign_p,
            "note": "4-anchor sign test is deliberately underpowered; read the CI/DM instead"}


def compare(rows_a: list[dict[str, Any]], rows_b: list[dict[str, Any]], *,
            label_a: str = "A", label_b: str = "B",
            n_boot: int = DEFAULT_N_BOOT, seed: int = DEFAULT_SEED) -> dict[str, Any]:
    return {
        "label_a": label_a,
        "label_b": label_b,
        "a_ci": {m: bootstrap_ci(rows_a, m, n_boot=n_boot, seed=seed) for m in METRICS},
        "b_ci": {m: bootstrap_ci(rows_b, m, n_boot=n_boot, seed=seed) for m in METRICS},
        "paired_diff": {m: paired_diff(rows_a, rows_b, m, n_boot=n_boot, seed=seed)
                        for m in METRICS},
        "dm_crps": dm_test_crps(rows_a, rows_b),
        "per_anchor_sn_ic": per_anchor_ic_delta(rows_a, rows_b, ic="sn_ic"),
    }

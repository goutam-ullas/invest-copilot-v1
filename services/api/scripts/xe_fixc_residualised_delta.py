#!/usr/bin/env python
"""POST-HOC: is the repaired fix C's skill gain REAL, or is it a reduced style loading?

**This analysis was NOT pre-registered.** It is labelled post-hoc and reported as
such. It exists because of evidence that did not exist when
`fixc-outcome-arbitration-prereg.md` was written:

  * that pre-registration's decision rule scores the primary signal RAW;
  * the implied-bar audit that landed afterwards (`implied-bar-ic-results.md`,
    `7d388b6e`) established that the raw signal on these same 736 cells is
    largely a STYLE EXPOSURE — rho −0.53 to QV, +0.30 to momentum — and that its
    raw IC dissolves under residualisation.

So a positive raw Δ between the two fix-C arms has two readings that the
pre-declared statistic cannot separate:

  (i)  fix C makes the kernel's output more predictive of forward returns; or
  (ii) fix C reduces the kernel's loading on QV/momentum, moving the raw number
       toward zero without adding any information.

Under (ii) the improvement is real arithmetic about a number nobody should be
publishing. Distinguishing them requires re-running the SAME paired Δ on the
residualised signal, which is what this does.

METHOD — every piece borrowed, nothing invented here:
  * residualisation ladder C0/C1/C2/C3 and the per-anchor z → residualise → pool
    convention: `app/evals/xe_implied_bar_ic.py` (`ic_ladder`, `_controls_for`).
  * paired-cell restriction, per-anchor skill, anchor block bootstrap, seed and
    draw count: `scripts/xe_fixc_panel_stats.py` / the fix-C pre-registration §6.
  * the deterministic null (`_rand_for`) is carried through both arms as a
    placebo: a procedure that manufactures a Δ out of noise will show one here.

Zero LLM spend. Zero writes. Reads two files.

    python scripts/xe_fixc_residualised_delta.py CELLS.json CONTROLS.json [--out X.json]
"""
from __future__ import annotations

import argparse
import json

import numpy as np

from app.evals.xe_implied_bar_ic import (
    _controls_for, _rand_for, _resid_multi, _spearman, _z,
)

# Pre-declared in the FIX-C study, reused verbatim so the two are comparable.
RNG_SEED = 20260801
N_BOOT = 10000
CI = 90
LADDERS = ("C0", "C1", "C2", "C3")
PRIMARY_LADDER = "C2"       # the implied-bar audit's primary rung: QV + momentum


def build_rows(cells_path: str, controls_path: str) -> list[dict]:
    """PAIRED cells only — a cell must solve under BOTH arms, exactly as the
    pre-registration requires, so fix C cannot 'improve' anything by dropping
    hard names."""
    with open(cells_path) as fh:
        dump = json.load(fh)
    with open(controls_path) as fh:
        ctl = json.load(fh)["controls"]

    rows = []
    for c in dump["cells"]:
        sym = c.get("symbol") or c.get("sym")
        off, on = c.get("off") or {}, c.get("on") or {}
        if not (off.get("ok") and on.get("ok")):
            continue
        if c.get("realized_365d") is None:
            continue
        if off.get("value_gap") is None or on.get("value_gap") is None:
            continue
        r = {
            "sym": sym, "anchor": c["anchor"],
            "realized": float(c["realized_365d"]),
            "sector": c.get("sector"),
            "fixc_active": bool(c.get("fixc_active")),
            "off_value_gap": off["value_gap"],
            "on_value_gap": on["value_gap"],
            "off_implied_5y_cagr": off.get("implied_5y_cagr"),
            "on_implied_5y_cagr": on.get("implied_5y_cagr"),
            "null": _rand_for(sym, c["anchor"]),
        }
        got = ctl.get(f"{sym}|{c['anchor']}")
        if not got:
            continue                      # no controls -> cannot residualise
        r.update(got)
        rows.append(r)
    return rows


def orth_ic_per_anchor(rows, sigkey, ladder):
    """Per-anchor IC of the residualised signal. Residualisation happens WITHIN
    the anchor, which is also the block the bootstrap resamples."""
    by_a: dict = {}
    for r in rows:
        by_a.setdefault(r["anchor"], []).append(r)
    out = {}
    for a, grp in sorted(by_a.items()):
        if len(grp) < 5:
            continue
        res = _resid_multi(_z([g[sigkey] for g in grp]), _controls_for(grp, ladder))
        rho = _spearman(res, [g["realized"] for g in grp])
        if rho is not None:
            out[a] = rho
    return out


def mean_skill(rows, sigkey, ladder):
    """Skill convention from the fix-C pre-registration: value_gap positive =>
    kernel says cheap => should earn MORE, so skill = +rho."""
    per = orth_ic_per_anchor(rows, sigkey, ladder)
    return (float(np.mean(list(per.values()))) if per else None), per


def delta(rows, ladder, base="value_gap"):
    on, _ = mean_skill(rows, f"on_{base}", ladder)
    off, _ = mean_skill(rows, f"off_{base}", ladder)
    return None if (on is None or off is None) else on - off


def boot_anchor(rows, ladder, base="value_gap", n_boot=N_BOOT):
    """Block bootstrap over ANCHOR COHORTS — the independent unit (effective
    n = 9), cohorts kept whole."""
    rng = np.random.default_rng(RNG_SEED)
    anchors = sorted({r["anchor"] for r in rows})
    by: dict = {}
    for r in rows:
        by.setdefault(r["anchor"], []).append(r)
    draws = []
    for _ in range(n_boot):
        pick = rng.choice(len(anchors), size=len(anchors), replace=True)
        sample = []
        for k, idx in enumerate(pick):
            for r in by[anchors[idx]]:
                rr = dict(r); rr["anchor"] = f"{anchors[idx]}#{k}"
                sample.append(rr)
        v = delta(sample, ladder, base)
        if v is not None and not np.isnan(v):
            draws.append(v)
    if not draws:
        return {"n_draws": 0}
    d = np.array(draws)
    lo, hi = np.percentile(d, [(100 - CI) / 2, 100 - (100 - CI) / 2])
    return {"n_draws": len(d), "mean": float(d.mean()),
            f"ci{CI}_lo": float(lo), f"ci{CI}_hi": float(hi),
            "p_le_0": float((d <= 0).mean())}


def sign_test(per_off: dict, per_on: dict) -> dict:
    import math
    ds = [per_on[a] - per_off[a] for a in sorted(per_off) if a in per_on]
    pos = sum(1 for d in ds if d > 0)
    neg = sum(1 for d in ds if d < 0)
    n = pos + neg
    if n == 0:
        return {"n": 0}
    k = max(pos, neg)
    tail = sum(math.comb(n, i) for i in range(k, n + 1)) / (2 ** n)
    return {"n": n, "n_pos": pos, "n_neg": neg,
            "p_two_sided": min(1.0, 2 * tail),
            "per_anchor_delta": {a: round(per_on[a] - per_off[a], 4)
                                 for a in sorted(per_off) if a in per_on}}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("cells")
    ap.add_argument("controls")
    ap.add_argument("--out", default=None)
    ap.add_argument("--n-boot", type=int, default=N_BOOT)
    a = ap.parse_args()

    rows = build_rows(a.cells, a.controls)
    res: dict = {
        "artifact": "xe_fixc_residualised_delta",
        "status": "POST-HOC — not pre-registered; see module docstring",
        "n_paired_cells_with_controls": len(rows),
        "n_anchors": len({r["anchor"] for r in rows}),
        "n_symbols": len({r["sym"] for r in rows}),
        "seed": RNG_SEED, "n_boot": a.n_boot, "ci": CI,
        "ladders": {},
    }
    for lad in LADDERS:
        off, per_off = mean_skill(rows, "off_value_gap", lad)
        on, per_on = mean_skill(rows, "on_value_gap", lad)
        res["ladders"][lad] = {
            "mean_skill_off": round(off, 4) if off is not None else None,
            "mean_skill_on": round(on, 4) if on is not None else None,
            "delta": round(on - off, 4) if (off is not None and on is not None) else None,
            "boot_anchor_delta": boot_anchor(rows, lad, n_boot=a.n_boot),
            "sign_test": sign_test(per_off, per_on),
            "per_anchor_off": {k: round(v, 4) for k, v in per_off.items()},
            "per_anchor_on": {k: round(v, 4) for k, v in per_on.items()},
        }

    # PLACEBO. The deterministic null carries no information and is IDENTICAL in
    # both arms, so a correct procedure must return Delta == 0 exactly. Anything
    # else is the machinery manufacturing a difference.
    for r in rows:
        r["off_null"], r["on_null"] = r["null"], r["null"]
    res["placebo_null_delta"] = {
        lad: delta(rows, lad, base="null") for lad in LADDERS
    }

    # How correlated is each arm's signal with the style controls? If fix C's
    # gain is mechanism (ii), the ON arm should load LESS on QV/momentum.
    def _corr_to(sigkey, ctlkey):
        by: dict = {}
        for r in rows:
            by.setdefault(r["anchor"], []).append(r)
        vals = []
        for _a, grp in sorted(by.items()):
            if ctlkey == "qv":
                ctl = [0.5 * x + 0.5 * y for x, y in
                       zip(_z([g.get("val") for g in grp]),
                           _z([g.get("qual") for g in grp]))]
            else:
                ctl = _z([(g.get("mom") if g.get("mom") is not None else 0.0)
                          for g in grp])
            rho = _spearman([g[sigkey] for g in grp], ctl)
            if rho is not None:
                vals.append(rho)
        return round(float(np.mean(vals)), 4) if vals else None

    res["style_loading"] = {
        "value_gap_vs_qv": {"off": _corr_to("off_value_gap", "qv"),
                            "on": _corr_to("on_value_gap", "qv")},
        "value_gap_vs_momentum": {"off": _corr_to("off_value_gap", "mom"),
                                  "on": _corr_to("on_value_gap", "mom")},
    }

    js = json.dumps(res, indent=2, default=str)
    if a.out:
        with open(a.out, "w") as fh:
            fh.write(js + "\n")
    print(js)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

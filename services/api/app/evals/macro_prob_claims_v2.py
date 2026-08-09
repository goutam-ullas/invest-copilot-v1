# app/evals/macro_prob_claims_v2.py
"""M1 — multi-year contraction-probability claims: historical calibration.

Spec frozen by docs/forecasting/prereg-macro-prob-claims-v2.md (committed
BEFORE any statistic; commit f5e6ebb3). Claim: P(>=1 real-GDP contraction
year within Y+1..Y+h), h in {1,2,3}. Rule: expanding climatology P0 blended
with a pooled credit-gauge conditional P1, lambda per horizon selected on
TRAIN (half-A JST countries x anchors <=1965) by Brier; one-shot verify on
V1 (half A x 1966-2017), V2 (half B x 1966-2017), plus the SECONDARY modern
PIT read V3 (WEO outcomes x BIS credit spine, anchors 2008-2022).

Deterministic, numpy-only, zero LLM/network; local scratch SQLite only.

CLI:
  python -m app.evals.macro_prob_claims_v2 --db mining.db --out DIR
"""
from __future__ import annotations

import argparse
import json
import math
import os
from collections import defaultdict

import numpy as np
from sqlalchemy import create_engine, text

from . import macro_pattern_mining as mpm

SEED = 20260810
N_BOOT = 4000
ALPHA_BONF = 0.05 / 3
HORIZONS = (1, 2, 3)
LAMBDA_GRID = (0.0, 0.25, 0.5, 0.75, 1.0)
CLIP = (0.02, 0.98)
MIN_CLIM_OBS = 20
MIN_BUCKET_OBS = 30
WAR_YEARS = set(range(1914, 1920)) | set(range(1939, 1949))
JST_TRAIN_LAST = 1965
JST_VERIFY_LAST_ANCHOR = 2017          # h=3 resolvable within 1870-2020
MODERN_ANCHORS = list(range(2008, 2023))


# ------------------------------------------------------------------ loaders
def load_jst_panel(engine) -> dict[str, dict]:
    """{country: {"growth": {y: g}, "credit_d3": {y: d}}} from JST."""
    with engine.connect() as conn:
        rows = conn.execute(text(
            "SELECT country, series_id, date, value FROM macro_reference_series "
            "WHERE dataset='jst' AND series_id IN "
            "('gdp_lcu','cpi_index','total_loans_lcu') AND value IS NOT NULL"
        )).fetchall()
    raw: dict[str, dict[str, dict[int, float]]] = defaultdict(lambda: defaultdict(dict))
    for c, sid, d, v in rows:
        raw[c][sid][int(str(d)[:4])] = float(v)
    out = {}
    for c, s in raw.items():
        gdp, cpi, loans = s["gdp_lcu"], s["cpi_index"], s["total_loans_lcu"]
        real = {y: gdp[y] / cpi[y] for y in gdp if cpi.get(y)}
        growth = {y: real[y] / real[y - 1] - 1.0
                  for y in real if real.get(y - 1)}
        credit = {y: loans[y] / gdp[y] * 100.0 for y in loans if gdp.get(y)}
        d3 = {y: credit[y] - credit[y - 3] for y in credit if (y - 3) in credit}
        out[c] = {"growth": growth, "credit_d3": d3}
    return out


def load_modern_panel(engine) -> dict[str, dict]:
    """WEO realized growth (as-then-known) + PIT BIS private-credit d3."""
    with engine.connect() as conn:
        rows = conn.execute(text(
            "SELECT region, target_period, vintage_date, value "
            "FROM macro_expectations WHERE subject='gdp_growth' "
            "AND value IS NOT NULL")).fetchall()
    val: dict[tuple[str, int], list[tuple[str, float]]] = defaultdict(list)
    for region, tp, vd, v in rows:
        val[(str(region), int(str(tp)[:4]))].append((str(vd)[:10], float(v)))
    realized: dict[str, dict[int, float]] = defaultdict(dict)
    for (region, ty), vs in val.items():
        after = sorted(v for v in vs if v[0] >= f"{ty + 1}-03-01")
        if after:
            realized[region][ty] = after[0][1]
    grids = mpm.load_monthly_pit(engine, mpm.COUNTRIES_C)
    tc = grids[("bis", "tc_private_pgdp")]
    dec_idx = {y: mpm.A_IDX[f"{y}-12-31"] for y in range(1990, 2026)}
    credit_d3: dict[str, dict[int, float]] = defaultdict(dict)
    for ci, region in enumerate(mpm.COUNTRIES_C):
        for y in range(1996, 2026):
            a, b = tc[ci, dec_idx[y]], tc[ci, dec_idx[y - 3]]
            if np.isfinite(a) and np.isfinite(b):
                credit_d3[region][y] = float(a - b)
    return {r: {"growth": dict(realized[r]), "credit_d3": dict(credit_d3[r])}
            for r in realized}


# ------------------------------------------------------------- cell builder
def build_cells(panel: dict[str, dict], anchors: list[int],
                exclude_wars: bool) -> list[dict]:
    """One cell per (country, anchor Y, horizon h) with outcome + gauge."""
    cells = []
    for c in sorted(panel):
        g = panel[c]["growth"]
        d3 = panel[c]["credit_d3"]
        for y in anchors:
            if exclude_wars and y in WAR_YEARS:
                continue
            for h in HORIZONS:
                window = list(range(y + 1, y + h + 1))
                if exclude_wars and any(w in WAR_YEARS for w in window):
                    continue
                if not all(w in g for w in window):
                    continue
                cells.append({"country": c, "year": y, "h": h,
                              "outcome": int(any(g[w] < 0 for w in window)),
                              "gauge": d3.get(y)})
    return cells


# ------------------------------------------- expanding rule (prereg §2)
def attach_probs(cells: list[dict]) -> None:
    """Attach P0 (climatology) and P1 (gauge-conditional) to every cell,
    using only information from anchor years strictly before the cell's.
    Expanding, pooled per the prereg; mutates cells in place."""
    by_year = defaultdict(list)
    for c in cells:
        by_year[c["year"]].append(c)
    hist_country: dict[tuple[str, int], list[int]] = defaultdict(list)
    hist_pooled: dict[int, list[int]] = defaultdict(list)
    hist_bucket: dict[tuple[int, int], list[int]] = defaultdict(list)
    gauge_hist: list[float] = []
    for y in sorted(by_year):
        garr = np.asarray(gauge_hist) if gauge_hist else None
        for c in by_year[y]:
            h = c["h"]
            own = hist_country[(c["country"], h)]
            pooled = hist_pooled[h]
            if len(own) >= MIN_CLIM_OBS:
                p0 = float(np.mean(own))
            elif pooled:
                p0 = float(np.mean(pooled))
            else:
                p0 = 0.5
            # gauge bucket by pooled expanding percentile
            if c["gauge"] is None or garr is None or len(garr) < MIN_BUCKET_OBS:
                bucket = 1
            else:
                pct = float((garr < c["gauge"]).mean())
                bucket = 0 if pct < 1 / 3 else (2 if pct >= 2 / 3 else 1)
            bk = hist_bucket[(bucket, h)]
            p1 = float(np.mean(bk)) if len(bk) >= MIN_BUCKET_OBS else p0
            c["P0"], c["P1"], c["bucket"] = p0, p1, bucket
        # commit this year's observations to history AFTER scoring the year
        for c in by_year[y]:
            hist_country[(c["country"], c["h"])].append(c["outcome"])
            hist_pooled[c["h"]].append(c["outcome"])
            hist_bucket[(c["bucket"], c["h"])].append(c["outcome"])
            if c["gauge"] is not None and c["h"] == HORIZONS[0]:
                gauge_hist.append(c["gauge"])


def blended(c: dict, lam: float) -> float:
    p = (1 - lam) * c["P0"] + lam * c["P1"]
    return float(min(max(p, CLIP[0]), CLIP[1]))


def brier(p: float, o: int) -> float:
    return (p - o) ** 2


# --------------------------------------------------------------- inference
def year_block_boot(diffs_by_year: dict[int, list[float]], block: int,
                    seed_key: int) -> dict:
    years = sorted(diffs_by_year)
    T = len(years)
    rng = np.random.default_rng([SEED, seed_key])
    n_blocks = int(math.ceil(T / block))
    yearsum = {y: (float(np.sum(diffs_by_year[y])), len(diffs_by_year[y]))
               for y in years}
    means = np.empty(N_BOOT)
    for b in range(N_BOOT):
        starts = rng.integers(0, T, size=n_blocks)
        tot = cnt = 0.0
        picked = 0
        for s in starts:
            for j in range(block):
                if picked >= T:
                    break
                tv, tn = yearsum[years[(s + j) % T]]
                tot += tv
                cnt += tn
                picked += 1
        means[b] = tot / cnt if cnt else np.nan
    means = means[np.isfinite(means)]
    point = float(np.mean([d for ds in diffs_by_year.values() for d in ds]))
    return {"mean_skill": point,
            "p_one": float(min(max((means <= 0).mean(), 1 / N_BOOT), 1.0)),
            "ci95": [float(np.percentile(means, 2.5)),
                     float(np.percentile(means, 97.5))],
            "n_years": T,
            "n_cells": int(sum(len(d) for d in diffs_by_year.values()))}


def ece(probs: list[float], outcomes: list[int], bins: int = 10) -> float:
    probs = np.asarray(probs)
    outcomes = np.asarray(outcomes, dtype=float)
    total = len(probs)
    err = 0.0
    for b in range(bins):
        lo, hi = b / bins, (b + 1) / bins
        m = (probs >= lo) & (probs < hi if b < bins - 1 else probs <= hi)
        if m.sum():
            err += m.sum() / total * abs(outcomes[m].mean() - probs[m].mean())
    return float(err)


# ---------------------------------------------------------------- pipeline
def evaluate(cells: list[dict], lam_by_h: dict[int, float],
             label: str) -> dict:
    out = {}
    for hi, h in enumerate(HORIZONS):
        pc = [c for c in cells if c["h"] == h and "P0" in c]
        if not pc:
            continue
        diffs = defaultdict(list)
        probs, p0s, outs = [], [], []
        for c in pc:
            p = blended(c, lam_by_h[h])
            p0 = blended(c, 0.0)
            diffs[c["year"]].append(brier(p0, c["outcome"])
                                    - brier(p, c["outcome"]))
            probs.append(p)
            p0s.append(p0)
            outs.append(c["outcome"])
        out[f"h{h}"] = {
            "n_cells": len(pc), "base_rate": float(np.mean(outs)),
            "brier": float(np.mean([brier(p, o) for p, o in zip(probs, outs)])),
            "brier_climatology": float(np.mean(
                [brier(p, o) for p, o in zip(p0s, outs)])),
            "skill": year_block_boot(diffs, block=h,
                                     seed_key=hi * 10 + {"TRAIN": 0, "V1": 1,
                                                         "V2": 2, "V3": 3}[label]),
            "ece": ece(probs, outs), "ece_climatology": ece(p0s, outs),
        }
    return out


def run_all(db_path: str, out_dir: str) -> dict:
    engine = create_engine(f"sqlite:///{db_path}")
    jst = load_jst_panel(engine)
    countries = sorted(jst)
    half_a, half_b = set(countries[0::2]), set(countries[1::2])
    all_years = list(range(1873, JST_VERIFY_LAST_ANCHOR + 1))
    cells = build_cells(jst, all_years, exclude_wars=True)
    attach_probs(cells)
    train = [c for c in cells if c["country"] in half_a
             and c["year"] <= JST_TRAIN_LAST]
    v1 = [c for c in cells if c["country"] in half_a
          and JST_TRAIN_LAST < c["year"] <= JST_VERIFY_LAST_ANCHOR]
    v2 = [c for c in cells if c["country"] in half_b
          and JST_TRAIN_LAST < c["year"] <= JST_VERIFY_LAST_ANCHOR]
    # lambda selection on TRAIN only
    lam_by_h: dict[int, float] = {}
    lam_table = {}
    for h in HORIZONS:
        tc = [c for c in train if c["h"] == h and "P0" in c]
        scores = {lam: float(np.mean([brier(blended(c, lam), c["outcome"])
                                      for c in tc]))
                  for lam in LAMBDA_GRID}
        lam_by_h[h] = min(scores, key=scores.get)
        lam_table[f"h{h}"] = {"selected": lam_by_h[h],
                              "grid_brier": scores, "n_train": len(tc)}
    ev = {"TRAIN": evaluate(train, lam_by_h, "TRAIN"),
          "V1": evaluate(v1, lam_by_h, "V1"),
          "V2": evaluate(v2, lam_by_h, "V2")}
    # verdicts (gate: positive skill at Bonferroni alpha in BOTH V1 and V2)
    verd = {}
    passes = 0
    for h in HORIZONS:
        ok = all(
            ev[p].get(f"h{h}", {}).get("skill", {}).get("mean_skill", 0) > 0
            and ev[p][f"h{h}"]["skill"]["p_one"] <= ALPHA_BONF
            for p in ("V1", "V2") if ev[p].get(f"h{h}"))
        ok = ok and all(f"h{h}" in ev[p] for p in ("V1", "V2"))
        verd[f"h{h}"] = "PASS" if ok else "FAIL_ship_climatology_only"
        passes += int(ok)
    # V3 modern (secondary): expanding stats from the modern panel itself
    modern = load_modern_panel(engine)
    mcells = build_cells(modern, MODERN_ANCHORS, exclude_wars=False)
    attach_probs(mcells)
    ev["V3"] = evaluate(mcells, lam_by_h, "V3")
    result = {
        "meta": {"prereg": "prereg-macro-prob-claims-v2.md", "seed": SEED,
                 "jst_countries": countries, "half_a": sorted(half_a),
                 "n_cells_jst": len(cells), "n_train": len(train),
                 "n_v1": len(v1), "n_v2": len(v2), "n_v3": len(mcells),
                 "lambda_selection": lam_table},
        "eval": ev, "verdicts": {**verd, "_passes": passes},
    }
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, "macro_prob_claims_v2_final.json"), "w") as f:
        json.dump(result, f, indent=1, default=float)
    return result


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    res = run_all(a.db, a.out)
    print(json.dumps({"lambdas": res["meta"]["lambda_selection"],
                      "verdicts": res["verdicts"]}, indent=1))


if __name__ == "__main__":
    main()
